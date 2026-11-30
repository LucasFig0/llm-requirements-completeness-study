import time
from collections import defaultdict
from uuid import uuid4

from .core import (append, canonical, classification, digest, generation_prompt, judge_prompt,
                   now, put, read, recover, require, rows, schedule, strict_json, textual_evidence)
from .providers import ProviderError, Providers, QuotaPause, Quotas, request_parameters
from .token_budget import OUTPUT_LIMIT, reservation


SYNTHETIC = {
    "input": "The example application shall refresh the status display.",
    "original": "The example application shall refresh the status display every five seconds.",
    "removed": "every five seconds", "category": "C2",
}
CONFIRMATIONS = ("isolated_inputs", "req04_approved", "req06_approved", "judge_rules_approved",
                 "sampling_approved", "configuration_approved")


def approval(path, hashes, configuration_hash, technical_hash):
    value = read(path)
    base = {"hashes", "configuration_sha256", "technical_sha256", *CONFIRMATIONS}
    require(isinstance(value, dict) and set(value) in
            (base | {"reviewers", "reconciliation"}, base | {"human_validation"}),
            "Campos incompletos na aprovação")
    require(value["hashes"] == hashes and value["configuration_sha256"] == configuration_hash and
            value["technical_sha256"] == technical_hash, "Aprovação não corresponde aos arquivos congelados")
    require(all(value[key] is True for key in CONFIRMATIONS), "Confirmações pré-coleta incompletas")
    if "human_validation" in value:
        record = value["human_validation"]
        require(isinstance(record, dict) and set(record) ==
                {"source", "date", "statement", "researchers", "originals_approved", "variants_approved"} and
                record["source"] == "user_message" and record["researchers"] == 2 and
                record["originals_approved"] == 10 and record["variants_approved"] == 23 and
                all(isinstance(record[key], str) and record[key].strip() for key in ("date", "statement")),
                "O registro deve preservar a confirmação agregada do usuário")
        return value
    reviewers = value["reviewers"]
    require(isinstance(reviewers, list) and len(reviewers) == 2, "Informe dois pesquisadores")
    for reviewer in reviewers:
        require(isinstance(reviewer, dict) and set(reviewer) == {"name", "independent_record"} and
                all(isinstance(field, str) and field.strip() for field in reviewer.values()),
                "Cada pesquisador precisa de nome e referência ao registro independente")
    for key in ("name", "independent_record"):
        require(len({row[key].strip().casefold() for row in reviewers}) == 2,
                "Nomes e registros independentes devem ser distintos")
    require(isinstance(value["reconciliation"], str) and value["reconciliation"].strip(),
            "Informe o registro da reconciliação")
    return value


def technical_path(results, hashes, config):
    key = digest(canonical({"hashes": hashes, "configuration": config}))
    return results / "technical" / key


def inference_settings(config):
    return {role: {key: value for key, value in model.items() if key != "limits"}
            for role, model in config["models"].items()}


def quota_manager(results):
    path = results / "quota.jsonl"
    recover(path)
    quotas = Quotas(path)
    ledger = rows(path)
    reserved = {event["id"]: event for event in ledger if event["kind"] == "reservation"}
    settled = {event["id"] for event in ledger if event["kind"] == "usage"}
    # Reconcile only explicit HTTP 429 rejections. Interrupted requests retain the full hold.
    official = results / "official"
    for journal in (official / "generation.jsonl", official / "judge.jsonl",
                    *(results / "technical").glob("*/attempts.jsonl")):
        recover(journal)
        for entry in rows(journal):
            token = entry.get("request_id")
            if entry.get("http_status") == 429 and token in reserved and token not in settled:
                hold = reserved[token]
                quotas.settle(hold["role"], token, max(1, hold["tokens"] - OUTPUT_LIMIT), "http_429_input_reservation")
                settled.add(token)
    return quotas


class Journal:
    def __init__(self, path):
        self.path = path
        recover(path)
        self.events = defaultdict(list)
        for row in rows(path):
            self.events[row["id"]].append(row)

    def log(self, uid, event):
        record = {"id": uid, **event}
        append(self.path, record)
        self.events[uid].append(record)
        return record

    def latest(self, uid):
        return self.events[uid][-1] if self.events[uid] else {}

    def finalize_exhausted(self, uid, reason):
        self.log(uid, {"status": "failed", "error": reason, "at": now(),
                       "requires_human_review": True})


def verdict(reply, role, item, generated):
    raw = reply["raw"]
    if (reply["candidate_count"] != 1 or reply["finish"] not in ("STOP", "stop") or
            not isinstance(raw, str) or not raw.strip()):
        status = "review" if role == "judge" else "retry"
        return {"status": status, "error": "sem resposta completa", "requires_human_review": role == "judge"}
    if role != "judge":
        return {"status": "valid"}
    try:
        value = classification(strict_json(raw), item["category"])
    except ValueError as exc:
        error = "JSON inválido" if type(exc).__name__ == "JSONDecodeError" else str(exc)
        return {"status": "review", "error": error, "requires_human_review": True}
    review_reasons = []
    if value["requires_human_review"]:
        review_reasons.append("sinalização do juiz")
    if not textual_evidence(value["evidence"], generated):
        review_reasons.append("evidência textual sem correspondência literal verificável")
    return {"status": "valid", "classification": value, "requires_human_review": bool(review_reasons),
            "review_reasons": review_reasons}


def perform(journal, quotas, providers, config, hashes, uid, role, prompt, item, generated=None):
    latest = journal.latest(uid)
    if latest.get("status") == "started":
        journal.finalize_exhausted(uid, "interrupção após reserva com entrega indeterminada")
        return journal.latest(uid)
    previous = sum(row["status"] == "started" for row in journal.events[uid])
    unsent_quota = (latest.get("status") == "failed" and previous == 0 and
                    latest.get("error", "").startswith("reserva de "))
    if latest.get("status") in ("valid", "review", "failed") and not unsent_quota:
        return latest
    model = config["models"][role]
    payload = providers.payload(role, prompt)
    ceiling = min(model["limits"]["tpm"], model["limits"]["tpd"])
    estimate, counter = reservation(role, payload, prompt)
    if estimate > ceiling:
        reason = f"reserva de {estimate} tokens excede a cota configurada"
        if latest.get("error") != reason:
            journal.finalize_exhausted(uid, reason)
        return journal.latest(uid)
    for index in range(previous + 1, config["max_attempts"] + 1):
        token = uuid4().hex
        quotas.reserve(role, model["limits"], estimate, token)
        journal.log(uid, {"status": "started", "at": now(), "attempt": index, "request_id": token,
                          "provider": "google" if role == "gemini" else "groq", "model_id": model["id"],
                          "hashes": hashes, "prompt_sha256": digest(prompt.encode("utf-8")),
                          "parameters": payload.get("generationConfig") or {
                              key: value for key, value in payload.items() if key not in ("model", "messages")
                          }, "reasoning_default": not model["reasoning"],
                          "temperature_default": model["temperature_unavailable"] is not None,
                          "reserved_tokens": estimate, "token_counter": counter})
        started = time.monotonic()
        try:
            reply = providers.generate(role, payload)
        except ProviderError as exc:
            retryable = exc.retryable
            if exc.status == 429 or (retryable and index < config["max_attempts"]):
                delay = max(2 ** (index - 1), exc.retry_after or 0)
                quotas.cooldown(role, delay)
            event = {"status": "retry" if retryable else "failed", "error": exc.kind, "http_status": exc.status,
                     "retry_after_seconds": exc.retry_after, "requires_human_review": not retryable}
        else:
            event = {**reply, **verdict(reply, role, item, generated)}
        event.update({"at": now(), "attempt": index, "request_id": token,
                      "latency_ms": round((time.monotonic() - started) * 1000, 3)})
        journal.log(uid, event)
        if event.get("http_status") == 429:
            quotas.settle(role, token, max(1, estimate - OUTPUT_LIMIT), "http_429_input_reservation")
        else:
            quotas.settle(role, token, event.get("total_tokens"))
        if event["status"] != "retry":
            if event.get("http_status") in (400, 401, 402, 403, 404, 422):
                require(False, f"Fornecedor recusou o modelo, acesso ou configuração de {role} (HTTP {event['http_status']})")
            return event
        if "http_status" not in event and index < config["max_attempts"]:
            quotas.cooldown(role, 2 ** (index - 1))
    journal.finalize_exhausted(uid, "limite de tentativas atingido")
    return journal.latest(uid)


def technical(results, config, hashes, templates):
    target = technical_path(results, hashes, config)
    proof = target / "proof.json"
    if proof.exists():
        return read(proof)
    providers = Providers(config)
    catalogue = target / "catalogue.json"
    if not catalogue.exists():
        put(catalogue, providers.catalogue())
    quotas = quota_manager(results)
    journal = Journal(target / "attempts.jsonl")
    records = []
    for role in ("gemini", "qwen"):
        response = perform(journal, quotas, providers, config, hashes, role, role,
                           generation_prompt(templates[0], SYNTHETIC), SYNTHETIC)
        if response["status"] != "valid":
            continue
        evaluation = perform(journal, quotas, providers, config, hashes, f"judge-{role}", "judge",
                             judge_prompt(templates[1], SYNTHETIC, response["raw"]), SYNTHETIC, response["raw"])
        if evaluation["status"] == "valid" and evaluation["classification"]["behavior"] is not None:
            records.append({"generation": response["request_id"], "evaluation": evaluation["request_id"]})
    require(len(records) == 2, "Teste técnico incompleto ou inválido. Consulte o diário técnico")
    result = {"success": True, "at": now(), "hashes": hashes, "configuration_sha256": digest(canonical(config)),
              "catalogue": read(catalogue), "attempts_sha256": digest(journal.path.read_bytes()), "requests": records}
    put(proof, result)
    return result


def freeze(results, config, hashes, items, seed, sample_seed, approval_path, technical_config=None):
    directory = results / "official"
    require(not (directory / "freeze.json").exists(), "Protocolo oficial já congelado")
    technical_config = config if technical_config is None else technical_config
    require(inference_settings(config) == inference_settings(technical_config),
            "Os modelos e parâmetros de inferência divergem do teste técnico")
    target = technical_path(results, hashes, technical_config)
    proof_path = target / "proof.json"
    require(proof_path.exists(), "Execute o teste técnico com esta configuração e estas referências")
    proof = read(proof_path)
    require(proof["success"] is True and proof["hashes"] == hashes and
            proof["configuration_sha256"] == digest(canonical(technical_config)) and
            proof["attempts_sha256"] == digest((target / "attempts.jsonl").read_bytes()),
            "Comprovante do teste não corresponde ao diário técnico")
    journal = Journal(target / "attempts.jsonl")
    expected = []
    parameters = {role: request_parameters(role, model) for role, model in config["models"].items()}
    for role in ("gemini", "qwen"):
        generated, evaluated = journal.latest(role), journal.latest(f"judge-{role}")
        require(generated.get("status") == evaluated.get("status") == "valid" and
                evaluated["classification"]["behavior"] is not None, "Diário técnico incompleto")
        expected.append({"generation": generated["request_id"], "evaluation": evaluated["request_id"]})
        for uid, model, result in ((role, role, generated), (f"judge-{role}", "judge", evaluated)):
            start = next((entry for entry in journal.events[uid] if entry["status"] == "started" and
                          entry["request_id"] == result["request_id"]), None)
            require(start and start["model_id"] == config["models"][model]["id"] and
                    start["parameters"] == parameters[model], "Parâmetros do teste técnico divergentes")
    require(proof["requests"] == expected, "Identificadores técnicos não correspondem ao diário")
    record = approval(approval_path, hashes, digest(canonical(config)), digest(proof_path.read_bytes()))
    manifest, mapping = schedule(items, seed, hashes)
    manifest["sample_seed"] = sample_seed
    put(directory / "manifest.json", manifest)
    put(directory / "private" / "mapping.json", mapping)
    frozen = {"at": now(), "config": config, "hashes": hashes, "sample_seed": sample_seed,
              "approval": record, "technical_proof": proof, "technical_config": technical_config,
              "request_parameters": parameters,
              "manifest_sha256": digest(canonical(manifest)), "mapping_sha256": digest(canonical(mapping))}
    put(directory / "freeze.json", frozen)
    return frozen


def frozen_run(results, hashes):
    directory = results / "official"
    require((directory / "freeze.json").exists(), "Protocolo ainda não congelado")
    frozen = read(directory / "freeze.json")
    require(frozen["hashes"] == hashes, "Referências divergentes do congelamento")
    configuration_hash = digest(canonical(frozen["config"]))
    technical_config = frozen.get("technical_config", frozen["config"])
    require(frozen["approval"]["configuration_sha256"] == configuration_hash and
            frozen["technical_proof"]["configuration_sha256"] == digest(canonical(technical_config)) and
            inference_settings(technical_config) == inference_settings(frozen["config"]),
            "Configuração divergente do congelamento")
    if "request_parameters" in frozen:
        require(frozen["request_parameters"] ==
                {role: request_parameters(role, model) for role, model in frozen["config"]["models"].items()},
                "Parâmetros de inferência divergentes do congelamento")
    proof_path = technical_path(results, hashes, technical_config) / "proof.json"
    require(proof_path.exists() and frozen["approval"]["technical_sha256"] == digest(proof_path.read_bytes()),
            "Comprovante técnico ausente ou alterado")
    manifest = read(directory / "manifest.json")
    mapping = read(directory / "private" / "mapping.json")
    require(frozen["manifest_sha256"] == digest(canonical(manifest)) and
            frozen["mapping_sha256"] == digest(canonical(mapping)), "Manifesto ou mapeamento alterado")
    require(frozen["sample_seed"] == manifest["sample_seed"], "Semente amostral divergente")
    return directory, frozen, manifest["tasks"], mapping


def run_stage(results, frozen, tasks, mapping, items, templates, stage):
    directory = results / "official"
    config = frozen["config"]
    generation = Journal(directory / "generation.jsonl")
    evaluations = Journal(directory / "judge.jsonl") if stage == "judge" else None
    if stage == "judge":
        require(all(generation.latest(task["generation_id"]).get("status") in ("valid", "failed") for task in tasks),
                "Conclua a coleta antes da avaliação automática")
    jobs = []
    for task in tasks:
        gen_id, eval_id = task["generation_id"], task["evaluation_id"]
        link = mapping[gen_id]
        item = items[link["item"]]
        if stage == "generate":
            jobs.append((generation, gen_id, link["model"], generation_prompt(templates[0], item), item, None))
        elif generation.latest(gen_id).get("status") == "valid":
            raw = generation.latest(gen_id)["raw"]
            jobs.append((evaluations, eval_id, "judge", judge_prompt(templates[1], item, raw), item, raw))
    outstanding = [job for job in jobs if job[0].latest(job[1]).get("status") not in ("valid", "failed", "review")]
    if outstanding:
        providers, quotas = Providers(config), quota_manager(results)
        for journal, uid, role, prompt, item, raw in outstanding:
            perform(journal, quotas, providers, config, frozen["hashes"], uid, role, prompt, item, raw)
    counts = {state: sum(journal.latest(uid).get("status") == state for journal, uid, *_ in jobs)
              for state in ("valid", "failed", "review")}
    return {"planned": len(tasks), "eligible": len(jobs), **counts}
