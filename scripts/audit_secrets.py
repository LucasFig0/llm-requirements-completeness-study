"""Scan local files and, optionally, path-scoped Git objects without displaying values."""
import argparse
import io
import os
import re
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIGNATURES = {
    "Google API key pattern": rb"AIza[0-9A-Za-z_-]{35}",
    "Groq API key pattern": rb"gsk_[0-9A-Za-z_-]{30,}",
    "Cerebras API key pattern": rb"csk-[0-9A-Za-z_-]{20,}",
    "OpenRouter API key pattern": rb"sk-or-v1-[0-9a-f]{48,}",
    "GitHub token pattern": rb"(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})",
    "AWS access key pattern": rb"(?:AKIA|ASIA)[A-Z0-9]{16}",
    "OpenAI service key pattern": rb"sk-(?:proj|svcacct)-[0-9A-Za-z_-]{32,}",
    "Slack token pattern": rb"xox[baprs]-[0-9A-Za-z-]{25,}",
    "private key header": rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----",
}


def secret_values():
    values = set()
    dotenv = ROOT / ".env"
    if dotenv.is_file():
        for line in dotenv.read_text(encoding="utf-8-sig").splitlines():
            match = re.match(r"\s*(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*?)\s*$", line)
            if not match or not any(word in match[1].upper() for word in ("KEY", "TOKEN", "SECRET", "PASSWORD")):
                continue
            raw = match[2]
            if raw.startswith(('"', "'")):
                raw = raw[1:].split(raw[0], 1)[0]
            else:
                raw = raw.split(" #", 1)[0].strip()
            if len(raw) >= 8:
                values.add(raw.encode())
    for key, value in os.environ.items():
        if key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GROQ_API_KEY", "CEREBRAS_API_KEY",
                   "OPENROUTER_API_KEY", "GITHUB_TOKEN", "GH_TOKEN") and len(value) >= 8:
            values.add(value.encode())
    return values


def findings(raw, values):
    hits = {name for name, pattern in SIGNATURES.items() if re.search(pattern, raw)}
    if any(value in raw for value in values):
        hits.add("exact match for a configured secret")
    return hits


def inspected(path, values):
    raw = path.read_bytes()
    result = findings(raw, values)
    if path.suffix.lower() in (".xlsx", ".docx", ".zip"):
        with zipfile.ZipFile(io.BytesIO(raw)) as record:
            for item in record.infolist():
                if not item.is_dir():
                    result.update(findings(record.read(item), values))
    return result


def git_objects(git_dir, scope):
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_CONFIG_NOSYSTEM": "1"}
    command = ["git", f"--git-dir={git_dir}", f"--work-tree={ROOT}", "-c", "core.fsmonitor=false"]

    def git(*args):
        result = subprocess.run([*command, *args], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=False)
        if result.returncode:
            raise RuntimeError(f"Git could not read the requested scope ({args[0]})")
        return result.stdout

    pathspec = f":(top,literal){scope}" if scope != "." else "."
    commits = git("rev-list", "--all", "--", pathspec).decode().splitlines()
    objects = {}
    index_count = 0
    for line in git("ls-files", "--stage", "-z", "--", pathspec).split(b"\0"):
        if line:
            header, name = line.split(b"\t", 1)
            _, oid, _ = header.decode().split()
            objects.setdefault(oid, set()).add(name.decode("utf-8", errors="replace"))
            index_count += 1
    for commit in commits:
        for line in git("ls-tree", "-rz", "--full-tree", commit, "--", scope).split(b"\0"):
            if not line:
                continue
            header, name = line.split(b"\t", 1)
            _, kind, oid = header.decode().split()
            if kind == "blob":
                objects.setdefault(oid, set()).add(name.decode("utf-8", errors="replace"))
    for oid, paths in objects.items():
        yield ",".join(sorted(paths)), git("cat-file", "blob", oid)
    print(f"Git history: {len(commits)} commits and {index_count} index entries in scope; {len(objects)} distinct blobs")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--git-dir", type=Path, help="Explicit Git metadata directory for path-scoped audit")
    parser.add_argument("--scope", default=".")
    parser.add_argument("--only-history", action="store_true")
    parser.add_argument("--staged", action="store_true", help="Audit exact staged blobs, including the file list")
    args = parser.parse_args()
    values = secret_values()
    count = hits = 0
    if args.staged:
        from publication_files import allowed
        commands = ["git", "--no-optional-locks"]
        names = subprocess.check_output([*commands, "ls-files", "--cached", "-z"],
                                        cwd=ROOT).decode("utf-8").strip("\0").split("\0")
        for name in filter(None, names):
            count += 1
            if not allowed(name):
                print(f"Outside the publication allowlist: {name}")
                hits += 1
            raw = subprocess.check_output([*commands, "show", ":" + name], cwd=ROOT)
            for reason in sorted(findings(raw, values)):
                print(f"staged {name}: {reason}")
                hits += 1
    if not args.only_history and not args.staged:
        for directory, dirs, files in os.walk(ROOT):
            dirs[:] = [name for name in dirs if name != ".git" and
                       not (Path(directory) / name).is_symlink() and not (Path(directory) / name).is_junction()]
            for name in files:
                path = Path(directory) / name
                if path == ROOT / ".env" or path.is_symlink():
                    continue
                count += 1
                for reason in sorted(inspected(path, values)):
                    print(f"{path.relative_to(ROOT).as_posix()}: {reason}")
                    hits += 1
    if args.git_dir:
        for path, raw in git_objects(args.git_dir, args.scope):
            count += 1
            for reason in sorted(findings(raw, values)):
                print(f"Git blob {path}: {reason}")
                hits += 1
    print(f"Scanned {count} files or blobs; {hits} findings. Values are suppressed.")
    return 1 if hits else 0


if __name__ == "__main__":
    raise SystemExit(main())
