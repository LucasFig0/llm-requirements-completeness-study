"""Independent Cerebras judgments over the original, frozen generation journal."""
import os
import re
import ssl
import time
import unicodedata
from collections import Counter
from difflib import SequenceMatcher
from uuid import uuid4

import httpx

from .analysis import export_pairs, report, rq2, selection, table
from .core import CLASSES, canonical, digest, judge_prompt, now, put, read, recover, require, strict_json
from .experiment import Journal, SYNTHETIC, verdict
from .human import observations
from .openrouter import baseline, comparison, redact_error
from .plots import plots
from .providers import Quotas, retry_delay
from .token_budget import OUTPUT_LIMIT, reservation


BASE = "https://api.cerebras.ai/v1"
MODEL = "gpt-oss-120b"
FREE_LIMITS = {"rpm": 5, "tpm": 30000, "rph": 300, "tph": 1000000, "rpd": 7200, "tpd": 1000000}
EXPECTED = {"temperature": 0, "n": 1, "max_completion_tokens": 2048}


def evidence_hashes(directory, preparation):
    paths = [directory / name for name in ("generation.jsonl", "judge.jsonl", "human/sample/blind.json")]
    paths += sorted(file for file in (directory / "openrouter").rglob("*") if file.is_file())
    paths += [preparation / name for name in ("openrouter_test.jsonl", "openrouter_catalogue.json")]
    return {str(path): digest(path.read_bytes()) for path in paths}


def headers_for_quota(headers):
    return {name: value for name, value in headers.items()
            if name.startswith("x-ratelimit-") and all(c.isdigit() or c in ".mshd " for c in value)}


def effective_limits(test):
    limits = dict(FREE_LIMITS)
    for name, value in test.get("rate_limits", {}).items():
        for unit, concept, field in (("minute", "requests", "rpm"), ("minute", "tokens", "tpm"),
                                     ("hour", "requests", "rph"), ("hour", "tokens", "tph"),
                                     ("day", "requests", "rpd"), ("day", "tokens", "tpd")):
            if name == f"x-ratelimit-limit-{concept}-{unit}" and value.isdecimal() and int(value) > 0:
                limits[field] = min(limits[field], int(value))
    return limits


def ceiling_cost(tokens):
    return max(tokens - OUTPUT_LIMIT, 0) * 350 + OUTPUT_LIMIT * 750


def spent_credit(journals):
    holds = {}
    for journal in journals:
        for events in journal.events.values():
            for row in events:
                token = row.get("request_id")
                if row["status"] == "started":
                    holds[token] = ceiling_cost(row["reserved_tokens"])
                usage = row.get("usage", {})
                if type(usage.get("prompt_tokens")) is int and type(usage.get("completion_tokens")) is int:
                    holds[token] = usage["prompt_tokens"] * 350 + usage["completion_tokens"] * 750
                elif row.get("http_status") == 429:
                    holds[token] = 0
    return sum(holds.values())


def submit(client, journal, quotas, uid, prompt, parameters, category, generated, limits, attempts, credit):
    latest = journal.latest(uid)
    if latest.get("status") == "started":
        return journal.log(uid, {"status": "failed", "at": now(), "router": "cerebras",
                                 "error": "entrega indeterminada após interrupção", "requires_human_review": True})
    if latest.get("status") in ("valid", "review", "failed"):
        return latest
    used = sum(row["status"] == "started" for row in journal.events[uid])
    payload = {"model": MODEL, "messages": [{"role": "user", "content": prompt}], **parameters}
    estimate, counter = reservation("judge", payload, prompt)
    for index in range(used + 1, attempts + 1):
        require(credit() >= ceiling_cost(estimate), "Saldo promocional reservado seria ultrapassado")
        token = uuid4().hex
        quotas.reserve("cerebras", limits, estimate, token)
        journal.log(uid, {"status": "started", "at": now(), "attempt": index, "request_id": token,
                          "router": "cerebras", "model_id": MODEL, "parameters": parameters,
                          "reserved_tokens": estimate, "token_counter": counter,
                          "prompt_sha256": digest(prompt.encode("utf-8"))})
        event = {"router": "cerebras", "attempt": index, "request_id": token}
        began = time.monotonic()
        try:
            response = client.post(f"{BASE}/chat/completions", json=payload)
        except httpx.HTTPError as exc:
            event.update(status="retry", error=type(exc).__name__, requires_human_review=True)
        else:
            status = response.status_code
            event.update(http_status=status, rate_limits=headers_for_quota(response.headers))
            if status != 200:
                retry = status in (408, 429, 500, 502, 503, 504)
                event.update(status="retry" if retry else "failed", requires_human_review=True,
                             error=redact_error(response.text, client.headers["Authorization"][7:]),
                             retry_after_seconds=retry_delay(response.headers))
            else:
                try:
                    obj = strict_json(response.content)
                except ValueError:
                    obj = {}
                obj = obj if isinstance(obj, dict) else {}
                choices = obj.get("choices") or []
                choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
                message = choice.get("message") or {}
                usage = obj.get("usage") or {}
                reply = {"raw": message.get("content"), "finish": choice.get("finish_reason"),
                         "candidate_count": len(choices), "usage": usage, "total_tokens": usage.get("total_tokens"),
                         "response_id": obj.get("id"), "model_returned": obj.get("model"),
                         "system_fingerprint": obj.get("system_fingerprint"), "service_tier": obj.get("service_tier")}
                event.update(reply, **verdict(reply, "judge", {"category": category}, generated))
                if reply["model_returned"] != MODEL:
                    event.update(status="failed", error="modelo retornado diverge do modelo autorizado",
                                 requires_human_review=True)
        event.update(at=now(), latency_ms=round((time.monotonic() - began) * 1000, 3))
        if event["status"] == "retry":
            quotas.cooldown("cerebras", max(2 ** (index - 1), event.get("retry_after_seconds") or 0))
            if index == attempts:
                event["status"] = "failed"
        journal.log(uid, event)
        quotas.settle("cerebras", token, event.get("total_tokens"))
        if event["status"] != "retry":
            return event
    return journal.log(uid, {"status": "failed", "at": now(), "router": "cerebras",
                             "error": "limite de tentativas atingido", "requires_human_review": True})


def review_audit(records, output):
    reasons = Counter()
    evidence_notes = Counter()
    judge_notes = Counter()
    entries = []
    for row in records:
        judgment = row["judge"]
        if judgment.get("requires_human_review") is not True:
            continue
        why = judgment.get("review_reasons") or [judgment.get("error") or "sinalização sem razão estruturada"]
        reasons.update(why)
        entry = {"id": row["id"], "category": row["corpus"]["category"], "status": judgment["status"],
                 "classification": judgment.get("classification"), "reasons": why}
        if any(reason.startswith("evidência textual") for reason in why):
            note = evidence_diagnostic(judgment["classification"]["evidence"], row["generation"]["raw"])
            evidence_notes[note] += 1
            entry["evidence_diagnostic"] = note
        if "sinalização do juiz" in why:
            note = judge_flag_diagnostic(judgment["classification"], row["corpus"]["category"])
            judge_notes[note] += 1
            entry["judge_flag_diagnostic"] = note
        entries.append(entry)
    put(output, {"flagged_cases": len(entries), "reason_counts": dict(reasons),
                 "evidence_heuristic_counts": dict(evidence_notes), "judge_flag_heuristic_counts": dict(judge_notes),
                 "cases": entries})
    return {"flagged_cases": len(entries), "reason_counts": dict(reasons)}


def evidence_diagnostic(evidence, response):
    def normalized(text):
        return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))

    if not evidence.strip():
        return "evidência vazia"
    spans = [normalized(value) for value in [evidence, *re.findall(r'["“]([^"”]+)["”]', evidence)]]
    answer = normalized(response)
    if any(span and span in answer for span in spans):
        return "correspondência após normalizar pontuação ou caixa"
    words = answer.split()
    for span in spans:
        parts = span.split()
        if len(parts) >= 5:
            overlap = SequenceMatcher(a=parts, b=words, autojunk=False).find_longest_match().size
            if overlap / len(parts) >= 0.55:
                return "sobreposição parcial compatível com trecho editado ou composto"
    return "sem sobreposição textual suficiente pela heurística"


def judge_flag_diagnostic(label, category):
    text = label["justification"].casefold()
    if (category is not None and label["behavior"] is None) or label["input_preserved"] is None:
        return "classe ou preservação indeterminada"
    if ("conflict" in text or "contradict" in text or
            ("provisional" in text and ("definitive" in text or "mandatory" in text))):
        return "possível conflito entre formulações"
    if any(word in text for word in ("ambigu", "unclear", "uncertain", "borderline", "interpretation")):
        return "possível ambiguidade de interpretação"
    return "motivo específico requer leitura da justificativa"


def analyze(directory, frozen, records):
    target = directory / "cerebras"
    journal = Journal(target / "judgments.jsonl")
    official = [{**row, "judge": journal.latest(row["id"])} for row in records]
    require(len(official) == 132 and all(row["judge"].get("status") in ("valid", "review", "failed")
                                         for row in official), "Julgamento Cerebras ainda incompleto")
    statuses = Counter(row["judge"]["status"] for row in official)
    paired = comparison(records, journal, [row["id"] for row in records if "raw" in row["judge"]])
    paired.update(matrix_columns="cerebras", comparison_source="all_available_groq_judgments")
    for row in paired["pairs"]:
        row["cerebras"] = row.pop("openrouter")
    put(target / "agreement.json", paired)
    table(target / "confusion_groq_cerebras.csv", [
        {"groq": label, **paired["confusion_matrix"][label]} for label in CLASSES
    ])
    flags = review_audit(official, target / "review_reasons.json")
    review_audit(records, target / "groq_review_reasons.json")
    primary = report(directory, frozen, official, plots, output_dir=directory / "analysis/cerebras",
                     semantic_view="cerebras-adjudicated")
    pairs = rq2(list(selection(directory, official, "adjudicated")))
    export_pairs(directory, "cerebras-adjudicated", pairs)
    return {"statuses": dict(statuses), "comparison": {k: paired[k] for k in
            ("n_comparable_variants", "n_equal", "agreement", "cohen_kappa")}, "report": str(primary), **flags}


def run(directory, frozen, tasks, mapping, items, templates, preparation, *, technical_only=False):
    parameters = frozen["request_parameters"]["judge"]
    require(parameters == EXPECTED, "Parâmetros congelados divergentes")
    target = directory / "cerebras"
    original = evidence_hashes(directory, preparation)
    require(baseline(directory) == read(directory / "openrouter/manifest.json")["original_journals_sha256"],
            "Os diários originais não correspondem aos hashes verificados")
    amendment_path = target / "amendment.json"
    amendment = {"at": now(), "after_freeze": True, "model": MODEL, "parameters": parameters,
                 "references": frozen["hashes"], "preserved_artifacts_sha256": original,
                 "reason": "Limitação de recursos computacionais e prazo da pesquisa",
                 "threat": "Implementação do backend e raciocínio padrão podem depender do provedor."}
    if amendment_path.exists():
        amendment = read(amendment_path)
        require(amendment["preserved_artifacts_sha256"] == original and amendment["references"] == frozen["hashes"],
                "Os artefatos preservados foram alterados")
    else:
        put(amendment_path, amendment)
    grants = read(preparation / "cerebras_free_credit.json")
    require(grants["trial_confirmed_by_user"] is True and grants["minimum_remaining_usd"] > 0,
            "Confirme o saldo promocional e o uso exclusivo do Free Trial")
    key = os.environ.get("CEREBRAS_API_KEY", "")
    require(key and key.strip() == key, "Carregue CEREBRAS_API_KEY no ambiente")
    records = list(observations(directory, tasks, mapping, items))
    require(len(records) == 132 and all(row["generation"]["status"] == "valid" for row in records),
            "O corpus de respostas oficiais está incompleto")
    ledger = target / "quota.jsonl"
    recover(ledger)
    quotas = Quotas(ledger)
    technical = Journal(preparation / "cerebras_test.jsonl")
    journal = Journal(target / "judgments.jsonl")
    budget = int(grants["minimum_remaining_usd"] * 1_000_000_000)

    def available_credit():
        return budget - spent_credit((technical, journal))

    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    example = "The example application shall refresh the status display at least every ten seconds."
    with httpx.Client(headers=headers, timeout=90, follow_redirects=False, verify=ssl.create_default_context(),
                      trust_env=False) as client:
        test = submit(client, technical, quotas, "synthetic", judge_prompt(templates[1], SYNTHETIC, example),
                      parameters, SYNTHETIC["category"], example, FREE_LIMITS, 1, available_credit)
        limits = effective_limits(test)
        ready = test["status"] == "valid" and test.get("classification", {}).get("behavior") in CLASSES
        amendment = {**amendment, "test_status": test["status"], "test_http_status": test.get("http_status"),
                     "test_rate_headers": test.get("rate_limits"), "local_limits": limits, "ready": ready}
        put(amendment_path, amendment)
        if not ready or technical_only:
            return {"test_status": test["status"], "http_status": test.get("http_status"),
                    "error": test.get("error"), "rate_headers": test.get("rate_limits"),
                    "limits": limits, "usage": test.get("usage"), "behavior": test.get("classification", {}).get("behavior")}
        pending_cost = 0
        for row in records:
            if journal.latest(row["id"]).get("status") in ("valid", "review", "failed"):
                continue
            prompt = judge_prompt(templates[1], row["corpus"], row["generation"]["raw"])
            body = {"model": MODEL, "messages": [{"role": "user", "content": prompt}], **parameters}
            pending_cost += ceiling_cost(reservation("judge", body, prompt)[0])
        require(available_credit() >= pending_cost, "O saldo promocional confirmado não cobre o lote pendente")
        for row in records:
            item, generated = row["corpus"], row["generation"]["raw"]
            event = submit(client, journal, quotas, row["id"], judge_prompt(templates[1], item, generated),
                           parameters, item["category"], generated, limits, frozen["config"]["max_attempts"],
                           available_credit)
            require(event.get("http_status") not in (400, 401, 402, 403, 404, 422),
                    f"Cerebras recusou a chamada com HTTP {event.get('http_status')}")
    require(evidence_hashes(directory, preparation) == original, "Os artefatos anteriores foram alterados")
    return analyze(directory, frozen, records)
