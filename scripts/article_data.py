"""Read-only reconstruction of the experiment for the article deliverables."""
from collections import Counter, defaultdict

from src.analysis import rq1, rq2, summarize_pairs
from src.core import (CLASSES, CATEGORIES, MODELS, canonical, classification, corpus, digest,
                      generation_prompt, judge_prompt, prompts, read, rows, snapshot, strict_json)


FILLED = ("B3", "B4")
ALL = "Todos os válidos"
CLEAN = "Válidos sem sinalização"
GROQ = "Groq complementar"
MATCHED = "Cerebras no subconjunto comparável da Groq"


def indexed(path):
    return {event["id"]: (index, event) for index, event in enumerate(rows(path), 1)}


def load(root):
    official = root / "results/official"
    freeze = read(official / "freeze.json")
    manifest = read(official / "manifest.json")
    mapping = read(official / "private/mapping.json")
    hashes = snapshot(root)
    assert freeze["hashes"] == manifest["hashes"] == hashes
    assert freeze["manifest_sha256"] == digest(canonical(manifest))
    assert freeze["mapping_sha256"] == digest(canonical(mapping))
    artifacts = read(official / "cerebras/amendment.json")["preserved_artifacts_sha256"]
    for filename, sha in artifacts.items():
        # Original signed evidence records may contain paths from the collection host.
        parts = filename.replace("\\", "/").split("/")
        relative = parts[parts.index("results"):]
        assert relative[1] in ("official", "preparation") and ".." not in relative
        assert digest(root.joinpath(*relative).read_bytes()) == sha
    gp, jp, cp = (official / name for name in ("generation.jsonl", "judge.jsonl", "cerebras/judgments.jsonl"))
    entries = [indexed(path) for path in (gp, jp, cp)]
    gen, groq, cerebras = entries
    starts = [{event["request_id"]: event for event in rows(path) if event["status"] == "started"}
              for path in (gp, jp, cp)]
    items = corpus(root)
    generate, judge = prompts(root)
    latest = []
    for order, task in enumerate(manifest["tasks"], 1):
        gid, uid = task["generation_id"], task["evaluation_id"]
        link = mapping[gid]
        item = items[link["item"]]
        g_line, g = gen[gid]
        c_line, c = cerebras[uid]
        q_line, q = groq.get(uid, (None, {}))
        assert g["status"] == "valid" and c["status"] in ("valid", "review")
        for phase, record, expected in (
            (0, g, generation_prompt(generate, item)),
            (1, q, judge_prompt(judge, item, g["raw"])),
            (2, c, judge_prompt(judge, item, g["raw"])),
        ):
            if record:
                assert starts[phase][record["request_id"]]["prompt_sha256"] == digest(expected.encode("utf-8"))
        for record in (q, c):
            if record.get("status") == "valid":
                assert classification(strict_json(record["raw"]), item["category"]) == record["classification"]
        latest.append({"order": order, "id": uid, "generation_id": gid, **link, "corpus": item,
                       "generation": g, "judge": c, "groq": q, "lines": (g_line, q_line, c_line)})
    assert len(latest) == 132 and len({x["id"] for x in latest}) == 132
    assert sum(bool(x["groq"]) for x in latest) == 111
    assert Counter((x["item"], x["model"], x["round"]) for x in latest) == {
        (item_id, model, run): 1 for item_id in items for model in MODELS for run in (1, 2)
    }
    return official, freeze, manifest, items, latest


def scenario(records, name):
    out = []
    for row in records:
        j = row["groq"] if name == GROQ else row["judge"]
        label = j.get("classification") if j.get("status") == "valid" else None
        if name == CLEAN and j.get("requires_human_review"):
            label = None
        if name == MATCHED and row["groq"].get("classification", {}).get("behavior") not in CLASSES:
            label = None
        out.append({**row, "judge": j, "label": label, "label_source": "judge" if label else None})
    return out


def distributions(cases):
    behavior, quality, _ = rq1(cases)
    for category in (*CATEGORIES, "Todas"):
        group = [x for x in behavior if x["model"] in MODELS and (category == "Todas" or x["category"] == category)]
        for label in CLASSES:
            subgroup = [x for x in group if x["behavior"] == label]
            n = sum(x["n"] for x in subgroup)
            denom = sum(x["denominator"] for x in subgroup)
            behavior.append({"model": "Ambos", "category": category, "behavior": label,
                             "n": n, "denominator": denom, "planned": sum(x["planned"] for x in subgroup),
                             "generated": sum(x["generated"] for x in subgroup),
                             "losses": sum(x["losses"] for x in subgroup),
                             "proportion": n / denom if denom else None})
    for label in ("input_preserved", "unsupported_additions"):
        for group in ("control", "variant"):
            valid = [x for x in quality if x["group"] == group and x["metric"] == label]
            denom, n = (sum(row[key] for row in valid) for key in ("denominator", "n"))
            quality.append({"model": "Ambos", "group": group, "metric": label,
                            "n": n, "denominator": denom, "planned": sum(row["planned"] for row in valid),
                            "losses": sum(row["losses"] for row in valid),
                            "generated": sum(row["generated"] for row in valid),
                            "proportion": n / denom if denom else None})
    return behavior, quality


def agreement(cases, only_clean=False):
    matrix = Counter()
    pairs = []
    for row in cases:
        c, g = (row[x] for x in ("judge", "groq"))
        a, b = (record.get("classification", {}).get("behavior") for record in (g, c))
        if row["corpus"]["category"] is None:
            exclusion = "controle"
        elif not g:
            exclusion = "Groq não executado"
        elif a not in CLASSES or b not in CLASSES:
            exclusion = "classe válida ausente"
        elif only_clean and (g.get("requires_human_review") or c.get("requires_human_review")):
            exclusion = "sinalizado por pelo menos um juiz"
        else:
            exclusion = ""
            matrix[a, b] += 1
        pairs.append({"id_avaliacao": row["id"], "item": row["item"], "requisito_base": row["corpus"]["base_id"],
                      "categoria": row["corpus"]["category"], "modelo": row["model"], "rodada": row["round"],
                      "groq": a, "cerebras": b, "groq_sinalizado": g.get("requires_human_review"),
                      "cerebras_sinalizado": c.get("requires_human_review"), "exclusao": exclusion,
                      "concorda": a == b if not exclusion else None})
    n = sum(matrix.values())
    equal = sum(matrix[c, c] for c in CLASSES)
    chance = sum(sum(matrix[c, b] for b in CLASSES) * sum(matrix[a, c] for a in CLASSES) for c in CLASSES)
    return pairs, matrix, {"comparaveis": n, "iguais": equal, "concordancia": equal / n if n else None,
                           "kappa": (equal * n - chance) / (n * n - chance) if n * n != chance else None}


def transition(pairs):
    return Counter((x["model"], *x["behaviors"]) for x in pairs if x["same_behavior"] is not None)


def measurements(root, official):
    paths = [
        ("Geração oficial", official / "generation.jsonl"),
        ("Juiz Groq complementar", official / "judge.jsonl"),
        ("Juiz Cerebras principal", official / "cerebras/judgments.jsonl"),
        ("Teste sintético Cerebras", root / "results/preparation/cerebras_test.jsonl"),
        ("Teste sintético OpenRouter", root / "results/preparation/openrouter_test.jsonl"),
        ("Teste técnico original", next((root / "results/technical").glob("*/attempts.jsonl"))),
    ]
    output = []
    for stage, path in paths:
        log = rows(path)
        starts = {x["request_id"]: x for x in log if x["status"] == "started"}
        done = {x["request_id"]: x for x in log if "request_id" in x and x["status"] != "started"}
        by_model = defaultdict(list)
        for uid, event in starts.items():
            by_model[event["model_id"]].append((event, done.get(uid, {})))
        for model, group in sorted(by_model.items()):
            costs = Counter()
            known_usage = 0
            http = Counter(r["http_status"] for _, r in group if r.get("http_status") not in (None, 200))
            for _, event in group:
                usage = event.get("usage", {})
                total = usage.get("total_tokens", usage.get("totalTokenCount"))
                if total is not None:
                    known_usage += 1
                    costs.update(input=usage.get("prompt_tokens", usage.get("promptTokenCount", 0)),
                                 output=usage.get("completion_tokens", usage.get("candidatesTokenCount", 0)), total=total)
            # Several original technical calls share the same model and still receive their own attempt count.
            output.append({"fase": stage, "modelo": model, "chamadas": len(group),
                           "retentativas": sum(x.get("attempt", 1) > 1 for x, _ in group),
                           "respostas_brutas": sum(isinstance(y.get("raw"), str) for _, y in group),
                           "validas": sum(y.get("status") == "valid" for _, y in group),
                           "revisao_sem_classe_valida": sum(y.get("status") == "review" for _, y in group),
                           "http_429": http[429], "http_404": http[404], "outros_erros_http": sum(http.values()) - http[429] - http[404],
                           "com_telemetria_tokens": known_usage, "tokens_entrada": costs["input"],
                           "tokens_saida": costs["output"], "tokens_total_reportado": costs["total"],
                           "credito_promocional_estimado_usd": ((costs["input"] * 350 + costs["output"] * 750) / 1e9
                               if model == "gpt-oss-120b" else None),
                           "primeiro_inicio_utc": group[0][0]["at"], "ultimo_evento_utc": group[-1][1].get("at"),
                           "fonte": path.relative_to(root).as_posix()})
    return output


def trace(records):
    return [{"ordem": x["order"], "item": x["item"], "base": x["corpus"]["base_id"],
             "categoria": x["corpus"]["category"], "modelo": x["model"], "rodada": x["round"],
             "id_geracao": x["generation_id"], "id_avaliacao": x["id"],
             "linha_geracao": x["lines"][0], "linha_groq": x["lines"][1], "linha_cerebras": x["lines"][2],
             "requisicao_geracao": x["generation"]["request_id"], "requisicao_groq": x["groq"].get("request_id"),
             "requisicao_cerebras": x["judge"]["request_id"],
             "sha256_resposta_gerada": digest(x["generation"]["raw"].encode("utf-8")),
             "classe_cerebras": x["judge"].get("classification", {}).get("behavior"),
             "status_cerebras": x["judge"]["status"], "cerebras_sinalizado": x["judge"].get("requires_human_review"),
             "classe_groq": x["groq"].get("classification", {}).get("behavior"), "status_groq": x["groq"].get("status")}
            for x in records]


def compute(records):
    outputs = {}
    for name in (ALL, CLEAN, GROQ, MATCHED):
        selected = scenario(records, name)
        behavior, quality = distributions(selected)
        pairs = rq2(selected)
        outputs[name] = {"behavior": behavior, "quality": quality, "pairs": pairs,
                         "consistency": summarize_pairs(pairs), "transition": transition(pairs)}
    return outputs
