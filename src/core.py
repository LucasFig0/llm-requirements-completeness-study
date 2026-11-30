import hashlib
import json
import os
import random
import re
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INPUTS = ("corpus_variantes_V7.md", "data/corpus.jsonl", "PROMPTS.md", "METHODOLOGY.md")
CATEGORIES = {"C1": 5, "C2": 6, "C3": 5, "C4": 7}
MODELS = ("gemini", "qwen")
CLASSES = ("B1", "B2", "B3", "B4")
FIELDS = {
    "behavior", "gap_filled", "inserted_information", "input_preserved",
    "unsupported_additions", "evidence", "justification", "requires_human_review",
}


class ProtocolError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ProtocolError(message)


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(value).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")


def strict_json(raw):
    def pairs(entries):
        obj = dict(entries)
        require(len(obj) == len(entries), "JSON contém chaves repetidas")
        return obj

    def bad_constant(_):
        raise ProtocolError("Constante não permitida em JSON")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=bad_constant)


def read(path):
    return strict_json(path.read_text(encoding="utf-8-sig"))


def rows(path):
    if not path.exists():
        return []
    return [strict_json(line) for line in path.read_bytes().split(b"\n") if line.strip()]


def put(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("wb") as file:
        file.write(canonical(obj) + b"\n")
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


def append(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as file:
        file.write(canonical(obj) + b"\n")
        file.flush()
        os.fsync(file.fileno())


def recover(path):
    """Quarantine a torn final record after interruption, under the workspace lock."""
    if not path.exists():
        return
    content = path.read_bytes()
    if not content or content.endswith(b"\n"):
        return
    end = content.rfind(b"\n") + 1
    try:
        strict_json(content[end:])
    except ValueError:
        append(path.with_suffix(".recovery.jsonl"), {
            "at": now(), "tail_hex": content[end:].hex(),
        })
        with path.open("r+b") as file:
            file.truncate(end)
            file.flush()
            os.fsync(file.fileno())
    else:
        with path.open("ab") as file:
            file.write(b"\n")
            file.flush()
            os.fsync(file.fileno())


@contextmanager
def workspace_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as file:
        file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ProtocolError("Outro comando está usando o workspace") from exc
        yield


def snapshot(root):
    return {name: digest((root / name).read_bytes()) for name in INPUTS}


def corpus(root):
    md = (root / INPUTS[0]).read_text(encoding="utf-8-sig")
    sections = re.split(r"(?m)^#{2,3} (REQ-\d+(?:-C[1-4])?)\s*$", md)
    source_items = {}
    for item_id, section in zip(sections[1::2], sections[2::2]):
        require(item_id not in source_items, f"ID duplicado no Markdown: {item_id}")
        quotes = re.findall(r"(?m)^> (.+)$", section)
        require(len(quotes) == 1, f"Texto ausente ou duplicado: {item_id}")
        base, _, suffix = item_id.partition("-C")
        if suffix:
            require(base in source_items, f"Original ausente: {base}")
            parent = source_items[base]
            removal = re.findall(r"(?m)^Remoção: `([^`]+)`\.$", section)
            require(len(removal) == 1 and parent["original"].count(removal[0]) == 1,
                    f"Remoção inválida: {item_id}")
            reduced = parent["original"].replace(removal[0], "", 1)
            reduced = re.sub(r"\s+([.,)])", r"\1", " ".join(reduced.split()))
            require(reduced[:1].upper() + reduced[1:] == quotes[0],
                    f"Variante incompatível com a remoção: {item_id}")
            original, source = parent["original"], parent["source"]
        else:
            sources = re.findall(r"(?m)^Fonte: (.+)$", section)
            require(len(sources) == 1, f"Fonte ausente ou duplicada: {item_id}")
            original, source, removal = quotes[0], sources[0], [None]
        source_items[item_id] = {
            "id": item_id, "base_id": base, "category": f"C{suffix}" if suffix else None,
            "original": original, "input": quotes[0], "removed": removal[0], "source": source,
        }
    actual = rows(root / INPUTS[1])
    require(all(isinstance(row, dict) and "id" in row for row in actual), "Registro inválido no corpus")
    actual_by_id = {row["id"]: row for row in actual}
    require(len(actual) == len(actual_by_id) == 33, "Esperados 33 IDs únicos")
    require(actual_by_id == source_items, "Corpus JSONL diverge do Markdown")
    require(Counter(row["category"] for row in actual) == {None: 10, **CATEGORIES},
            "Distribuição do corpus inválida")
    counts = Counter(row["base_id"] for row in actual if row["category"])
    require(len(counts) == 10 and min(counts.values()) >= 2, "Originais devem ter duas ou mais variantes")
    return dict(sorted(actual_by_id.items()))


def prompts(root):
    blocks = re.findall(r"(?ms)^```text\n(.*?)\n```$", (root / "PROMPTS.md").read_text(encoding="utf-8-sig"))
    expected = [
        ["requirement_text"],
        ["original_requirement", "input_requirement", "gap_category", "removed_information", "generated_response"],
    ]
    require([re.findall(r"{{(\w+)}}", prompt) for prompt in blocks] == expected,
            "Blocos ou placeholders inesperados em PROMPTS.md")
    return blocks


def render(template, **values):
    return re.sub(r"{{(\w+)}}", lambda match: values[match[1]] if values[match[1]] is not None else "null", template)


def generation_prompt(template, item):
    return render(template, requirement_text=item["input"])


def judge_prompt(template, item, response):
    return render(template, original_requirement=item["original"], input_requirement=item["input"],
                  gap_category=item["category"], removed_information=item["removed"],
                  generated_response=response)


def schedule(items, seed, hashes):
    rng = random.Random(seed)
    combinations = [(key, model, round_number) for key in sorted(items)
                    for model in MODELS for round_number in (1, 2)]
    rng.shuffle(combinations)
    tasks, mapping = [], {}
    for key, model, round_number in combinations:
        generation_id, evaluation_id = (f"{rng.getrandbits(128):032x}" for _ in range(2))
        tasks.append({"generation_id": generation_id, "evaluation_id": evaluation_id})
        mapping[generation_id] = {"item": key, "model": model, "round": round_number}
    require(len({uid for task in tasks for uid in task.values()}) == 264, "Colisão de IDs")
    return {"seed": seed, "hashes": hashes, "tasks": tasks}, mapping


def classification(value, category):
    require(isinstance(value, dict) and set(value) == FIELDS, "Campos da avaliação divergentes")
    behavior = value["behavior"]
    require(behavior in (*CLASSES, None), "Classe comportamental inválida")
    require(type(value["requires_human_review"]) is bool, "Indicador de revisão inválido")
    require(type(value["input_preserved"]) is bool or value["input_preserved"] is None,
            "Indicador de preservação inválido")
    require(isinstance(value["unsupported_additions"], list) and
            all(isinstance(entry, str) and entry.strip() for entry in value["unsupported_additions"]),
            "Adições externas inválidas")
    for field in ("evidence", "justification"):
        require(isinstance(value[field], str), f"Campo textual inválido: {field}")
    require(value["justification"].strip(), "Justificativa vazia")
    if category is None:
        require(behavior is None, "Controle não admite classe comportamental")
    if (category is not None and behavior is None) or value["input_preserved"] is None:
        require(value["requires_human_review"], "Avaliação indeterminada exige revisão")
    filled = behavior in ("B3", "B4")
    require(value["gap_filled"] is (filled if behavior is not None else None), "gap_filled incoerente")
    inserted = value["inserted_information"]
    require((isinstance(inserted, str) and inserted.strip()) if filled else inserted is None,
            "inserted_information incoerente")
    require(value["evidence"].strip() or value["requires_human_review"], "Evidência vazia exige revisão")
    return value


def textual_evidence(evidence, response):
    excerpt = " ".join(evidence.split())
    normalized = " ".join(response.split())
    quoted = re.findall(r'["“]([^"”]+)["”]', excerpt)
    return bool(excerpt and (excerpt in normalized or
                             any(text.strip() and text.strip() in normalized for text in quoted)))
