"""Post-freeze, free-only OpenRouter supplement for the GPT-OSS judge."""
import os
import random
import re
import ssl
import time
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from uuid import uuid4

import httpx

from .analysis import rate, report
from .core import (CLASSES, CATEGORIES, MODELS, ProtocolError, canonical, digest, judge_prompt, now,
                   put, read, recover, require, strict_json)
from .experiment import Journal, SYNTHETIC, verdict
from .human import observations
from .plots import plots
from .providers import Quotas, retry_delay


BASE = "https://openrouter.ai/api/v1"
MODEL = "openai/gpt-oss-120b:free"
SEED = 42
LIMITS = {"rpm": 20, "rpd": 50, "tpm": 1_000_000, "tpd": 100_000_000}
FREE_ENDPOINTS = "/models/openai/gpt-oss-120b:free/endpoints"


def baseline(directory):
    return {name: digest((directory / name).read_bytes()) for name in ("generation.jsonl", "judge.jsonl")}


def plan(directory, target, records, frozen):
    hashes = baseline(directory)
    path = target / "manifest.json"
    if path.exists():
        document = read(path)
        require(document["original_journals_sha256"] == hashes, "Os diários originais foram alterados")
        return document
    grouped = defaultdict(list)
    missing = []
    for row in records:
        require(row["generation"].get("status") == "valid", "Geração oficial ausente")
        if not row["judge"]:
            missing.append(row["id"])
        elif isinstance(row["judge"].get("raw"), str):
            grouped[row["model"], row["corpus"]["category"]].append(row["id"])
    require(len(records) == 132 and len(missing) == 21 and sum(map(len, grouped.values())) == 111,
            "O suplemento exige o ponto de partida de 132 gerações e 111 julgamentos Groq")
    rng = random.Random(SEED)
    sample = []
    for role in MODELS:
        for category in (None, *CATEGORIES):
            candidates = sorted(grouped[role, category])
            require(len(candidates) >= 2, "Estrato da comparação tem menos de duas respostas")
            sample.extend(rng.sample(candidates, 2))
    rng.shuffle(sample)
    result = {"at": now(), "seed": SEED, "per_model_category": 2, "model": MODEL,
              "parameters": frozen["request_parameters"]["judge"], "judgment_comparison": sample,
              "judgment_completion": missing, "original_journals_sha256": hashes,
              "reference_sha256": frozen["hashes"], "daily_request_limit": 50}
    put(path, result)
    return result


def comparison(records, journal, identifiers):
    by_id = {row["id"]: row for row in records}
    matrix = {left: {right: 0 for right in CLASSES} for left in CLASSES}
    details = []
    exclusions = Counter()
    for uid in identifiers:
        row = by_id[uid]
        left = row["judge"].get("classification", {}).get("behavior")
        right = journal.latest(uid).get("classification", {}).get("behavior")
        if row["corpus"]["category"] is None:
            exclusion = "control"
        elif left not in CLASSES or right not in CLASSES:
            exclusion = "missing_comparable_class"
        else:
            matrix[left][right] += 1
            exclusion = None
        if exclusion:
            exclusions[exclusion] += 1
        details.append({"id": uid, "base_id": row["corpus"]["base_id"], "category": row["corpus"]["category"],
                        "generation_model": row["model"], "groq": left, "openrouter": right, "exclusion": exclusion})
    n = sum(sum(row.values()) for row in matrix.values())
    equal = sum(matrix[label][label] for label in CLASSES)
    chance = sum(sum(matrix[left].values()) * sum(matrix[right][left] for right in CLASSES) for left in CLASSES)
    return {"sample_size": len(identifiers), "n_comparable_variants": n, "n_equal": equal,
            "agreement": rate(equal, n), "cohen_kappa": rate(equal * n - chance, n * n - chance),
            "matrix_rows": "groq", "matrix_columns": "openrouter", "confusion_matrix": matrix,
            "excluded": dict(exclusions), "pairs": details}


def provider_pin(catalogue):
    free = catalogue.get(FREE_ENDPOINTS, {})
    eligible = []
    for endpoint in free.get("endpoints", []):
        prices = endpoint.get("pricing", {})
        try:
            zero = bool(prices) and all(Decimal(str(prices[key])) == 0 for key in ("prompt", "completion"))
        except (KeyError, InvalidOperation):
            zero = False
        if (zero and endpoint.get("tag") and endpoint.get("provider_name") and
                endpoint.get("max_completion_tokens", 0) >= 2048 and
                "temperature" in endpoint.get("supported_parameters", [])):
            eligible.append((endpoint["tag"], endpoint["provider_name"]))
    return sorted(eligible)[0] if eligible else None


def payload(prompt, parameters, pin):
    require(parameters == {"max_completion_tokens": 2048, "temperature": 0, "n": 1},
            "Parâmetros congelados divergentes")
    routing = {"allow_fallbacks": False, "require_parameters": True,
               "max_price": {"prompt": 0, "completion": 0, "request": 0}}
    if pin:
        routing["only"] = [pin[0]]
        routing["order"] = [pin[0]]
    return {"model": MODEL, "messages": [{"role": "user", "content": prompt}], **parameters, "provider": routing}


def redact_error(content, key):
    cleaned = content.replace(key, "[redigido]")
    cleaned = re.sub(r"sk-or-[A-Za-z0-9_-]+", "[redigido]", cleaned, flags=re.I)
    cleaned = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/-]+", r"\1[redigido]", cleaned)
    cleaned = re.sub(r'(?i)("(?:user_id|account_id|api_key)"\s*:\s*)"[^"]+"',
                     r'\1"[redigido]"', cleaned)
    return cleaned


def submit(client, journal, quota, uid, item, generated, template, parameters, pin):
    previous = journal.latest(uid)
    if previous.get("status") == "started":
        return journal.log(uid, {"status": "failed", "at": now(), "error": "entrega indeterminada após interrupção",
                                 "requires_human_review": True})
    if previous:
        return previous
    prompt = judge_prompt(template, item, generated)
    body = payload(prompt, parameters, pin)
    request_id = uuid4().hex
    quota.reserve("openrouter", LIMITS, 1, request_id)
    journal.log(uid, {"status": "started", "at": now(), "request_id": request_id, "provider": "openrouter",
                      "model_id": MODEL, "parameters": parameters, "routing": body["provider"],
                      "prompt_sha256": digest(prompt.encode("utf-8"))})
    start = time.monotonic()
    event = {"request_id": request_id, "router": "openrouter"}
    try:
        response = client.post(f"{BASE}/chat/completions", json=body)
    except httpx.HTTPError as exc:
        event.update(status="failed", error=type(exc).__name__, requires_human_review=True)
    else:
        event["http_status"] = response.status_code
        if response.status_code != 200:
            event.update(status="failed", error=redact_error(response.text, client.headers["Authorization"][7:]),
                         requires_human_review=True)
            if response.status_code == 429:
                quota.cooldown("openrouter", max(3, retry_delay(response.headers) or 0))
        else:
            try:
                obj = strict_json(response.content)
            except ValueError:
                obj = {}
            if not isinstance(obj, dict):
                obj = {}
            choices = obj.get("choices") or []
            choice = choices[0] if choices else {}
            result = {"raw": choice.get("message", {}).get("content"), "finish": choice.get("finish_reason"),
                      "candidate_count": len(choices), "usage": obj.get("usage") or {},
                      "response_id": obj.get("id"), "model_returned": obj.get("model"),
                      "inference_provider": obj.get("provider") or response.headers.get("X-OpenRouter-Provider")}
            event.update(result, **verdict(result, "judge", item, generated))
            if (result["model_returned"] not in (MODEL, MODEL.removesuffix(":free")) or
                    result["usage"].get("cost") not in (0, None) or
                    (pin and result["inference_provider"] != pin[1])):
                event.update(status="failed", error="modelo, custo ou provedor não corresponde à rota autorizada",
                             requires_human_review=True)
    return journal.log(uid, {**event, "at": now(), "latency_ms": round((time.monotonic() - start) * 1000, 3)})


def run(directory, frozen, tasks, mapping, items, templates, preparation):
    target = directory / "openrouter"
    records = list(observations(directory, tasks, mapping, items))
    manifest = plan(directory, target, records, frozen)
    comparison_log = Journal(target / "comparison.jsonl")
    completion_log = Journal(target / "completion.jsonl")
    ledger = target / "quota.jsonl"
    recover(ledger)
    quota = Quotas(ledger)
    catalogue_file = preparation / "openrouter_catalogue.json"
    catalogue = read(catalogue_file) if catalogue_file.exists() else {}
    key = os.environ.get("OPENROUTER_API_KEY")
    require(key and key.strip() == key, "Carregue OPENROUTER_API_KEY no ambiente")
    technical = Journal(preparation / "openrouter_test.jsonl")
    parameters = manifest["parameters"]
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    synthetic = "The example application shall refresh the status display at least every ten seconds."
    by_id = {row["id"]: row for row in records}
    with httpx.Client(headers=headers, timeout=90, follow_redirects=False,
                      verify=ssl.create_default_context(), trust_env=False) as client:
        try:
            live_catalogue = client.get(BASE + FREE_ENDPOINTS)
            live_catalogue.raise_for_status()
            catalogue[FREE_ENDPOINTS] = live_catalogue.json()["data"]
        except (httpx.HTTPError, ValueError, KeyError):
            raise ProtocolError("Falha ao verificar o catálogo da modalidade gratuita do OpenRouter") from None
        put(catalogue_file, catalogue)
        pin = provider_pin(catalogue)
        test_id = "synthetic" if pin is None else "synthetic-" + digest(canonical(pin))[:24]
        test = submit(client, technical, quota, test_id, SYNTHETIC, synthetic, templates[1], parameters, pin)
        ready = test.get("status") == "valid" and test.get("classification", {}).get("behavior") in CLASSES
        put(target / "amendment.json", {
            "at": now(), "after_freeze": True, "reason": "Limite diário Groq e prazo de entrega informados pelo usuário",
            "model": MODEL, "parameters": parameters, "provider_pin": pin, "test_status": test.get("status"),
            "test_http_status": test.get("http_status"), "tested_inference_provider": test.get("inference_provider"),
            "original_journals_sha256": manifest["original_journals_sha256"], "eligible_for_experimental_calls": bool(ready and pin),
            "threat": "Diferenças de implementação e de cotas podem afetar os julgamentos. Comparação pareada exploratória separada.",
        })
        if ready and pin:
            for journal, group in ((comparison_log, "judgment_comparison"), (completion_log, "judgment_completion")):
                for uid in manifest[group]:
                    row = by_id[uid]
                    event = submit(client, journal, quota, uid, row["corpus"], row["generation"]["raw"], templates[1],
                                   parameters, pin)
                    if event["status"] == "failed":
                        break
                if any(journal.latest(uid).get("status") == "failed" for uid in manifest[group]):
                    break
    paired = comparison(records, comparison_log, manifest["judgment_comparison"])
    put(target / "agreement.json", paired)
    report(directory, frozen, records, plots, output_dir=directory / "analysis" / "groq_only")
    combined = [{**row, "judge": row["judge"] or completion_log.latest(row["id"])} for row in records]
    if any(completion_log.latest(uid).get("raw") for uid in manifest["judgment_completion"]):
        report(directory, frozen, combined, plots, output_dir=directory / "analysis" / "combined")
    require(baseline(directory) == manifest["original_journals_sha256"], "Os diários originais foram alterados")
    return {"test_status": test.get("status"), "http_status": test.get("http_status"), "error": test.get("error"),
            "inference_provider": test.get("inference_provider"), "pin": pin,
            "comparison_received": sum("raw" in comparison_log.latest(uid) for uid in manifest["judgment_comparison"]),
            "pending_received": sum("raw" in completion_log.latest(uid) for uid in manifest["judgment_completion"]),
            "n_comparable_variants": paired["n_comparable_variants"]}
