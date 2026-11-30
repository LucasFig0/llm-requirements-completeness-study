import argparse
import json
import sys
from pathlib import Path

from .analysis import export_pairs, import_pairs, report, rq2, selection
from .core import ROOT, ProtocolError, canonical, corpus, digest, prompts, put, require, schedule, snapshot, workspace_lock
from .experiment import CONFIRMATIONS, freeze, frozen_run, run_stage, technical, technical_path
from .human import export, import_labels, observations
from .plots import plots
from .providers import ProviderError, QuotaPause, configuration


def parser():
    result = argparse.ArgumentParser(description="Protocolo experimental de requisitos")
    commands = result.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="Valida referências locais e a estrutura do corpus")
    dry = commands.add_parser("dry-run", help="Gera um manifesto local sem acesso à rede")
    dry.add_argument("--seed", type=int, required=True)
    for name in ("technical", "approval-template", "freeze"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--config", required=True)
        if name == "freeze":
            cmd.add_argument("--technical-config", help="Configuração do teste anterior com os mesmos modelos e parâmetros")
            cmd.add_argument("--seed", type=int, required=True)
            cmd.add_argument("--sample-seed", type=int, required=True)
            cmd.add_argument("--approval", required=True)
    collect = commands.add_parser("collect")
    collect.add_argument("--confirm-collection", required=True, action="store_true")
    commands.add_parser("judge")
    human = commands.add_parser("export-human")
    human.add_argument("--kind", choices=("sample", "review"), required=True)
    for name in ("import-human", "adjudicate-human"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--kind", choices=("sample", "review"), required=True)
        cmd.add_argument("--file", required=True)
        if name == "import-human":
            cmd.add_argument("--reviewer", required=True)
    commands.add_parser("export-rq2")
    pair = commands.add_parser("import-rq2")
    pair.add_argument("--file", required=True)
    commands.add_parser("analyze")
    commands.add_parser("openrouter-supplement", help="Executa o adendo gratuito autorizado, preservando a rodada Groq")
    commands.add_parser("cerebras-technical", help="Valida a Cerebras com uma chamada sintética")
    commands.add_parser("cerebras-judge", help="Executa ou retoma o julgamento exclusivo da Cerebras")
    commands.add_parser("cerebras-analyze", help="Analisa os julgamentos Cerebras já gravados")
    return result


def workspace_path(root, value):
    path = (root / value).resolve()
    require(path.is_relative_to(root), "Use um caminho dentro do workspace")
    return path


def execute(args, root):
    results = workspace_path(root, "results")
    hashes = snapshot(root)
    items = corpus(root)
    templates = prompts(root)
    name = args.command
    if name == "validate":
        return {"items": len(items), "originals": 10, "variants": 23, "categories": {"C1": 5, "C2": 6, "C3": 5, "C4": 7},
                "validation_scope": "correspondência estrutural", "hashes": hashes}
    if name == "dry-run":
        manifest, mapping = schedule(items, args.seed, hashes)
        target = results / "dry-run"
        put(target / "private" / "mapping.json", mapping)
        put(target / "manifest.json", manifest)
        return {"tasks": len(manifest["tasks"]), "manifest": str(target / "manifest.json"), "seed": args.seed}
    if name in ("technical", "approval-template", "freeze"):
        config = configuration(workspace_path(root, args.config))
        target = technical_path(results, hashes, config)
        if name == "technical":
            proof = technical(results, config, hashes, templates)
            return {"success": proof["success"], "proof": str(target / "proof.json")}
        if name == "approval-template":
            path = target / "proof.json"
            require(path.exists(), "Execute o teste técnico antes de gerar o formulário")
            template = {"hashes": hashes, "configuration_sha256": digest(canonical(config)),
                        "technical_sha256": digest(path.read_bytes()), "reconciliation": "",
                        "reviewers": [{"name": "", "independent_record": ""} for _ in range(2)],
                        **dict.fromkeys(CONFIRMATIONS, False)}
            destination = results / "approval.template.json"
            put(destination, template)
            return {"template": str(destination)}
        technical_config = configuration(workspace_path(root, args.technical_config)) if args.technical_config else None
        freeze(results, config, hashes, items, args.seed, args.sample_seed, workspace_path(root, args.approval),
               technical_config=technical_config)
        return {"frozen": str(results / "official" / "freeze.json"), "tasks": 132}
    directory, frozen, tasks, mapping = frozen_run(results, hashes)
    if name == "openrouter-supplement":
        from .openrouter import run
        return run(directory, frozen, tasks, mapping, items, templates, results / "preparation")
    if name in ("cerebras-technical", "cerebras-judge", "cerebras-analyze"):
        from .cerebras import analyze, run
        if name == "cerebras-analyze":
            return analyze(directory, frozen, list(observations(directory, tasks, mapping, items)))
        return run(directory, frozen, tasks, mapping, items, templates, results / "preparation",
                   technical_only=name == "cerebras-technical")
    if name in ("collect", "judge"):
        return run_stage(results, frozen, tasks, mapping, items, templates, "generate" if name == "collect" else "judge")
    if name in ("import-human", "adjudicate-human"):
        path = import_labels(directory, frozen, args.kind, workspace_path(root, args.file), getattr(args, "reviewer", None))
        return {"imported": str(path)}
    records = list(observations(directory, tasks, mapping, items))
    if name == "export-human":
        return {"blind": str(export(directory, frozen, records, args.kind))}
    if name in ("export-rq2", "import-rq2"):
        pairs = rq2(list(selection(directory, records, "adjudicated")))
        if name == "export-rq2":
            return {"blind": str(export_pairs(directory, "adjudicated", pairs))}
        return {"imported": str(import_pairs(directory, "adjudicated", pairs, workspace_path(root, args.file)))}
    return {"report": str(report(directory, frozen, records, plots))}


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        with workspace_lock(workspace_path(ROOT, "results/.lock")):
            value = execute(args, ROOT)
        print(json.dumps(value, ensure_ascii=True, indent=2))
        return 0
    except QuotaPause as exc:
        print(f"Pausa retomável — {exc}", file=sys.stderr)
        return 75
    except ProviderError as exc:
        suffix = f" (HTTP {exc.status})" if exc.status else ""
        print(f"Falha no catálogo do fornecedor: {exc.kind}{suffix}", file=sys.stderr)
    except (ProtocolError, OSError, ValueError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
