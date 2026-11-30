import random
from collections import defaultdict

from .core import CATEGORIES, MODELS, canonical, classification, digest, now, put, read, require
from .experiment import Journal


ALLOCATIONS = {None: 6, "C1": 3, "C2": 4, "C3": 3, "C4": 4}


def observations(directory, tasks, mapping, items):
    generation = Journal(directory / "generation.jsonl")
    judge = Journal(directory / "judge.jsonl")
    for task in tasks:
        generation_id, evaluation_id = task["generation_id"], task["evaluation_id"]
        link = mapping[generation_id]
        yield {"id": evaluation_id, "generation_id": generation_id, **link, "corpus": items[link["item"]],
               "generation": generation.latest(generation_id), "judge": judge.latest(evaluation_id)}


def flagged(row):
    return row["judge"].get("requires_human_review") is True


def paths(directory, kind):
    return directory / "human" / kind / "blind.json", directory / "private" / f"{kind}.json"


def export(directory, frozen, records, kind):
    blind_path, map_path = paths(directory, kind)
    if blind_path.exists():
        require(map_path.exists(), "Mapeamento privado da avaliação humana ausente")
        return blind_path
    require(all(row["generation"].get("status") in ("valid", "failed") for row in records),
            "Conclua a coleta antes da exportação humana")
    valid = [row for row in records if row["generation"].get("status") == "valid"]
    rng = random.Random(frozen["sample_seed"])
    if kind == "sample":
        strata = defaultdict(list)
        for row in valid:
            strata[row["model"], row["corpus"]["category"]].append(row)
        selected = []
        for model in MODELS:
            for category in (None, *CATEGORIES):
                available = sorted(strata[model, category], key=lambda entry: entry["id"])
                size = ALLOCATIONS[category]
                require(len(available) >= size,
                        f"Amostra de 40 inviável: {model}/{category} tem {len(available)} de {size} respostas")
                selected.extend(rng.sample(available, size))
    else:
        require(all(row["judge"].get("status") in ("valid", "review", "failed") for row in valid),
                "Conclua o julgamento antes de exportar casos sinalizados")
        selected = [row for row in valid if flagged(row)]
    rng.shuffle(selected)
    entries, links = [], {}
    for row in selected:
        blind_id = digest(canonical([kind, frozen["sample_seed"], row["id"]]))[:32]
        item = row["corpus"]
        entries.append({"id": blind_id, "original": item["original"], "input": item["input"],
                        "category": item["category"], "removed": item["removed"], "response": row["generation"]["raw"]})
        links[blind_id] = row["id"]
    require(len(entries) == len(links), "Colisão de IDs humanos")
    packet = {"items": entries}
    put(map_path, {"packet_sha256": digest(canonical(packet)), "links": links})
    put(blind_path, packet)
    return blind_path


def individual_path(directory, kind, name):
    return directory / "human" / kind / "individual" / (digest(name.encode("utf-8")) + ".json")


def reviewer_names(frozen):
    approval = frozen["approval"]
    if "reviewers" in approval:
        return [entry["name"] for entry in approval["reviewers"]]
    return ["Avaliador 1", "Avaliador 2"]


def adjudicated_path(directory, kind):
    return directory / "human" / kind / "consensus.json"


def import_labels(directory, frozen, kind, source, reviewer=None):
    blind_path, map_path = paths(directory, kind)
    require(blind_path.exists() and map_path.exists(), "Exporte o pacote antes de importar")
    packet = read(blind_path)
    packet_hash = digest(canonical(packet))
    require(read(map_path)["packet_sha256"] == packet_hash, "Pacote cego alterado")
    experts = reviewer_names(frozen)
    if reviewer is None:
        source_paths = [individual_path(directory, kind, name) for name in experts]
        require(all(path.exists() for path in source_paths), "Importe as duas avaliações individuais antes do consenso")
        independent = [read(path) for path in source_paths]
        require(all(value["packet_sha256"] == packet_hash for value in independent),
                "Avaliação individual corresponde a outro pacote")
        destination = adjudicated_path(directory, kind)
    else:
        require(reviewer in experts, "Use o nome de um dos pesquisadores autorizados")
        destination = individual_path(directory, kind, reviewer)
    entries = {entry["id"]: entry for entry in packet["items"]}
    incoming = read(source)
    require(isinstance(incoming, dict) and set(incoming) == set(entries),
            "O arquivo deve conter exatamente os IDs do pacote")
    for uid, value in incoming.items():
        item = entries[uid]
        classification(value, item["category"])
    if destination.exists():
        stored = read(destination)
        require(stored["labels"] == incoming and stored["packet_sha256"] == packet_hash,
                "Registro humano existente é imutável")
        return destination
    result = {"at": now(), "packet_sha256": packet_hash, "labels": incoming}
    if reviewer is None:
        result["reviewers"] = experts
        result["individual_sha256"] = [digest(canonical(value)) for value in independent]
    else:
        result["reviewer"] = reviewer
    put(destination, result)
    return destination


def human_labels(directory, kind, source):
    if not source.exists():
        return {}
    blind_path, map_path = paths(directory, kind)
    value = read(source)
    packet_hash = digest(canonical(read(blind_path)))
    mapping = read(map_path)
    require(value["packet_sha256"] == mapping["packet_sha256"] == packet_hash,
            "Rótulos humanos correspondem a outro pacote")
    return {mapping["links"][uid]: label for uid, label in value["labels"].items()}


def labels_by_view(directory):
    return {kind: human_labels(directory, kind, adjudicated_path(directory, kind))
            for kind in ("sample", "review")}
