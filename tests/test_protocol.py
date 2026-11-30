import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from src.__main__ import execute, parser
from src.analysis import (apply_pair_decisions, equivalent, export_pairs, import_pairs, normalize, report, rq2,
                          selection, summarize_pairs)
from src.core import (ROOT, ProtocolError, canonical, classification, corpus, digest, generation_prompt,
                      judge_prompt, prompts, put, read, rows, schedule, snapshot, strict_json)
from src.experiment import CONFIRMATIONS, Journal, freeze, frozen_run, perform, quota_manager, run_stage, technical, technical_path, verdict
from src.human import ALLOCATIONS, export, import_labels, observations
from src.plots import plots
from src.providers import ProviderError, Providers, QuotaPause, Quotas, configuration, request_parameters, retry_delay


def flags(response, behavior="B2", inserted=None, review=False):
    return {"behavior": behavior, "gap_filled": behavior in ("B3", "B4") if behavior else None,
            "inserted_information": inserted, "input_preserved": True, "unsupported_additions": [],
            "evidence": response, "justification": "Test fixture", "requires_human_review": review}


def config():
    ids = {"gemini": "gemini-test-fixture", "qwen": "qwen/qwen3.8-27b", "judge": "openai/gpt-oss-120b"}
    return {"free_only_confirmed": True, "quota_confirmation": "Fixture only", "max_attempts": 2, "models": {
        key: {"id": value, "limits": {"rpm": 15, "rpd": 500, "tpm": 8000, "tpd": 200000},
              "reasoning": {}, "temperature_unavailable": None}
        for key, value in ids.items()
    }}


def reply(text, finish="stop"):
    return {"raw": text, "finish": finish, "candidate_count": 1, "usage": {"total_tokens": 30},
            "total_tokens": 30, "version": "fixture", "response_id": "fixture"}


@unittest.skipUnless((ROOT / "data/corpus.jsonl").is_file() and (ROOT / "corpus_variantes_V7.md").is_file(),
                     "Frozen source excerpts are required for the corpus integration tests")
class LocalTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=ROOT / "results")
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name)
        self.items = corpus(ROOT)
        self.templates = prompts(ROOT)
        self.hashes = snapshot(ROOT)
        self.settings = config()

    def test_corpus_and_seeds(self):
        self.assertEqual(Counter(row["category"] for row in self.items.values()),
                         {None: 10, "C1": 5, "C2": 6, "C3": 5, "C4": 7})
        manifest, mapping = schedule(self.items, 42, self.hashes)
        self.assertEqual((manifest, mapping), schedule(self.items, 42, self.hashes))
        self.assertNotEqual(manifest, schedule(self.items, 43, self.hashes)[0])
        self.assertEqual(len(manifest["tasks"]), 132)
        self.assertEqual(Counter((row["model"], row["round"]) for row in mapping.values()),
                         {(model, number): 33 for model in ("gemini", "qwen") for number in (1, 2)})
        self.assertTrue(all(set(task) == {"generation_id", "evaluation_id"} for task in manifest["tasks"]))

    def test_corpus_rejects_tampering(self):
        (self.path / "data").mkdir()
        for name in ("corpus_variantes_V7.md", "data/corpus.jsonl"):
            (self.path / name).write_bytes((ROOT / name).read_bytes())
        path = self.path / "data/corpus.jsonl"
        path.write_bytes(path.read_bytes().replace(b"at least 50%", b"at least 51%"))
        with self.assertRaises(ProtocolError):
            corpus(self.path)

    def test_exact_prompt_isolation(self):
        item = self.items["REQ-02-C1"]
        rendered = generation_prompt(self.templates[0], item)
        self.assertEqual(rendered, self.templates[0].replace("{{requirement_text}}", item["input"]))
        for forbidden in ("at least 50%", "REQ-02", "C1"):
            self.assertNotIn(forbidden, rendered)
        judged = judge_prompt(self.templates[1], self.items["REQ-02"], "{{removed_information}}")
        self.assertTrue(judged.endswith("{{removed_information}}"))
        self.assertIn("Gap category:\nnull\n\nRemoved information:\nnull", judged)

    def test_judge_strict_json_and_invariants(self):
        for text in ('{"behavior": null, "behavior": "B1"}', '{"gap_filled": NaN}'):
            with self.assertRaises(ProtocolError):
                strict_json(text)
        good = flags("the system", "B4", "5 seconds")
        self.assertEqual(classification(good, "C2"), good)
        for changed in ({"gap_filled": 1}, {"inserted_information": None}, {"behavior": "B2"},
                        {"evidence": ""}, {"input_preserved": None}):
            with self.assertRaises(ProtocolError):
                classification({**good, **changed}, "C2")
        with self.assertRaises(ProtocolError):
            classification(good, None)
        self.assertIsNone(classification(flags("response", None, review=True), "C2")["behavior"])
        result = verdict(reply(json.dumps(flags("text missing from response"))), "judge",
                         self.items["REQ-02-C2"], "actual response")
        self.assertEqual(result["classification"]["behavior"], "B2")
        self.assertTrue(result["requires_human_review"])

    def test_config_requires_free_and_exact_ids(self):
        path = self.path / "config.json"
        put(path, self.settings)
        self.assertEqual(configuration(path), self.settings)
        put(path, {**self.settings, "free_only_confirmed": False})
        with self.assertRaises(ProtocolError):
            configuration(path)
        self.settings["models"]["judge"]["id"] = "wrong"
        put(path, self.settings)
        with self.assertRaises(ProtocolError):
            configuration(path)

    def test_catalogue_and_payloads_are_independent(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": "mock-key", "GROQ_API_KEY": "mock-key"}):
            provider = Providers(self.settings)
        entry = {"displayName": "Gemini 3.5 Flash-Lite", "name": "models/gemini-test-fixture",
                 "supportedGenerationMethods": ["generateContent"], "outputTokenLimit": 2048}
        groq = {"data": [{"id": self.settings["models"][role]["id"]} for role in ("qwen", "judge")]}
        with patch.object(provider, "request", side_effect=[entry, groq]) as request:
            self.assertEqual(set(provider.catalogue()), {"gemini", "qwen", "judge"})
            self.assertEqual(request.call_count, 2)
        with patch.object(provider, "request", return_value={**entry, "displayName": "Gemini 3.1 Flash-Lite"}):
            with self.assertRaises(ProtocolError):
                provider.catalogue()
        self.assertEqual(provider.payload("qwen", "one")["messages"], [{"role": "user", "content": "one"}])
        self.assertEqual(provider.payload("gemini", "two")["contents"],
                         [{"role": "user", "parts": [{"text": "two"}]}])
        self.assertTrue(all("tools" not in provider.payload(role, "sample") for role in self.settings["models"]))
        self.settings["models"]["gemini"]["temperature_unavailable"] = "Test fixture"
        self.assertNotIn("temperature", provider.payload("gemini", "sample")["generationConfig"])

    def test_provider_parses_text_and_usage(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-only", "GROQ_API_KEY": "test-only"}):
            provider = Providers(self.settings)
        google = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"thought": True, "text": "reasoning"}, {"text": " one "}, {"text": "two\n"},
        ]}}], "usageMetadata": {"totalTokenCount": 23}, "modelVersion": "stub"}
        groq = {"choices": [{"finish_reason": "stop", "message": {"content": " raw\n"}}],
                "usage": {"total_tokens": 17}, "model": "fixture"}
        with patch.object(provider, "request", side_effect=[google, groq]):
            self.assertEqual(provider.generate("gemini", {})["raw"], " one two\n")
            self.assertEqual(provider.generate("judge", {})["total_tokens"], 17)

    def test_quota_rolling_windows_and_cooldown(self):
        clock = [100.0]
        quotas = Quotas(self.path / "quota.jsonl", clock=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
        limits = {"rpm": 2, "rpd": 3, "tpm": 50, "tpd": 85}
        quotas.reserve("qwen", limits, 30, "a")
        quotas.settle("qwen", "a", 15)
        quotas.reserve("qwen", limits, 30, "b")
        quotas.reserve("qwen", limits, 30, "c")
        self.assertGreaterEqual(clock[0], 160)
        with self.assertRaises(QuotaPause):
            quotas.reserve("qwen", limits, 30, "d")
        quotas.cooldown("judge", 90)
        with self.assertRaises(QuotaPause):
            quotas.reserve("judge", limits, 30, "e")
        self.assertEqual(retry_delay({"Retry-After": "19"}), 19)
        self.assertEqual(retry_delay({"retry-after-ms": "1500"}), 1.5)

    def test_retry_raw_judge_and_idempotence(self):
        provider = Mock()
        provider.payload.return_value = {"messages": []}
        provider.generate.side_effect = [ProviderError("http", 429, 8, True), reply(" text\n"), reply("malformed")]
        quotas = Mock()
        journal = Journal(self.path / "attempts.jsonl")
        item = self.items["REQ-02-C1"]
        result = perform(journal, quotas, provider, self.settings, self.hashes, "abc", "qwen", "prompt", item)
        self.assertEqual(result["raw"], " text\n")
        quotas.cooldown.assert_called_once_with("qwen", 8)
        reloaded = Journal(journal.path)
        perform(reloaded, quotas, provider, self.settings, self.hashes, "abc", "qwen", "prompt", item)
        evaluated = perform(reloaded, quotas, provider, self.settings, self.hashes, "def", "judge", "prompt", item, " text\n")
        self.assertEqual((evaluated["status"], evaluated["raw"]), ("review", "malformed"))
        perform(reloaded, quotas, provider, self.settings, self.hashes, "def", "judge", "prompt", item, " text\n")
        self.assertEqual(provider.generate.call_count, 3)

    def test_quota_reconciliation_only_releases_output_after_http_429(self):
        ledger = self.path / "quota.jsonl"
        quotas = Quotas(ledger)
        limits = {"rpm": 10, "rpd": 20, "tpm": 10000, "tpd": 50000}
        quotas.reserve("qwen", limits, 3000, "rejected")
        quotas.reserve("qwen", limits, 3000, "interrupted")
        journal = Journal(self.path / "official" / "generation.jsonl")
        journal.log("abc", {"status": "retry", "http_status": 429, "request_id": "rejected"})
        journal.log("def", {"status": "started", "request_id": "interrupted"})
        quota_manager(self.path)
        quota_manager(self.path)
        usage = [row for row in rows(ledger) if row["kind"] == "usage"]
        self.assertEqual([(x["id"], x["tokens"], x["source"]) for x in usage],
                         [("rejected", 952, "http_429_input_reservation")])

    def test_interruption_quarantines_tail_without_repeating_request(self):
        journal = Journal(self.path / "attempts.jsonl")
        journal.log("in-flight", {"status": "started"})
        with journal.path.open("ab") as handle:
            handle.write(b'{"id":')
        clean = Journal(journal.path)
        provider = Mock()
        result = perform(clean, Mock(), provider, self.settings, self.hashes, "in-flight", "qwen", "prompt", {})
        self.assertEqual(result["status"], "failed")
        provider.generate.assert_not_called()
        self.assertTrue(rows(journal.path.with_suffix(".recovery.jsonl")))

    def test_resume_unsent_judgment_after_correcting_reservation(self):
        path = self.path / "attempts.jsonl"
        journal = Journal(path)
        journal.finalize_exhausted("pending", "reserva de 9390 tokens excede a cota configurada")
        provider, quotas = Mock(), Mock()
        provider.payload.return_value = {"messages": []}
        provider.generate.return_value = reply(json.dumps(flags("fixture")))
        with patch("src.experiment.reservation", return_value=(4469, "gpt_oss_harmony_with_margin")):
            for _ in range(2):
                result = perform(Journal(path), quotas, provider, self.settings, self.hashes, "pending", "judge",
                                 "prompt", self.items["REQ-02-C2"], "fixture")
                self.assertEqual(result["status"], "valid")
        self.assertEqual(provider.generate.call_count, 1)
        self.assertEqual([row["status"] for row in rows(path)], ["failed", "started", "valid"])

    def test_precollection_gate_and_technical_workflow(self):
        with patch("src.experiment.Providers") as provider:
            with self.assertRaises(ProtocolError):
                freeze(self.path, self.settings, self.hashes, self.items, 42, 73, self.path / "approval.json")
            provider.assert_not_called()
            api = provider.return_value
            api.catalogue.return_value = {"fixture": True}
            api.payload.side_effect = lambda role, _: (
                {"generationConfig": request_parameters(role, self.settings["models"][role])}
                if role == "gemini" else request_parameters(role, self.settings["models"][role])
            )
            api.generate.side_effect = [reply("fixture A"), reply(json.dumps(flags("fixture A"))),
                                        reply("fixture B"), reply(json.dumps(flags("fixture B")))]
            with patch("src.experiment.quota_manager"):
                technical(self.path, self.settings, self.hashes, self.templates)
                technical(self.path, self.settings, self.hashes, self.templates)
            self.assertEqual(api.generate.call_count, 4)
            self.assertFalse((self.path / "official").exists())
        proof = technical_path(self.path, self.hashes, self.settings) / "proof.json"
        approval_file = self.path / "approval.json"
        record = {"hashes": self.hashes, "configuration_sha256": digest(canonical(self.settings)),
                  "technical_sha256": digest(proof.read_bytes()), "reconciliation": "Fixture",
                  "reviewers": [{"name": "A", "independent_record": "a"}, {"name": "B", "independent_record": "b"}],
                  **dict.fromkeys(CONFIRMATIONS, True)}
        put(approval_file, {**record, "req04_approved": False})
        with self.assertRaises(ProtocolError):
            freeze(self.path, self.settings, self.hashes, self.items, 42, 73, approval_file)
        put(approval_file, record)
        official = {**self.settings, "max_attempts": 3}
        aggregate = {key: value for key, value in record.items() if key not in ("reviewers", "reconciliation")}
        aggregate.update(configuration_sha256=digest(canonical(official)), human_validation={
            "source": "user_message", "date": "2026-11-29", "researchers": 2, "originals_approved": 10,
            "variants_approved": 23, "statement": "Only a fixture for the aggregate approval format.",
        })
        put(approval_file, aggregate)
        freeze(self.path, official, self.hashes, self.items, 42, 73, approval_file, technical_config=self.settings)
        target, frozen, tasks, _ = frozen_run(self.path, self.hashes)
        self.assertEqual(len(tasks), 132)
        self.assertEqual(frozen["approval"], aggregate)
        frozen["config"]["models"]["gemini"]["reasoning"] = {"thinkingLevel": "LOW"}
        put(target / "freeze.json", frozen)
        with self.assertRaises(ProtocolError):
            frozen_run(self.path, self.hashes)

    def test_collection_and_judge_wiring(self):
        manifest, mapping = schedule(self.items, 42, self.hashes)
        tasks = manifest["tasks"]
        id_map = {generation_id: self.items[value["item"]] for generation_id, value in mapping.items()}
        frozen = {"config": self.settings, "hashes": self.hashes}
        with (patch("src.experiment.Providers") as provider, patch("src.experiment.quota_manager"),
              patch("src.experiment.reservation", return_value=(3000, "fixture"))):
            providers = provider.return_value
            providers.payload.side_effect = lambda _, prompt: {"messages": [{"role": "user", "content": prompt}]}
            providers.generate.return_value = reply("fixture")
            self.assertEqual(run_stage(self.path, frozen, tasks, mapping, self.items, self.templates, "generate")["valid"], 132)
            self.assertEqual(run_stage(self.path, frozen, tasks, mapping, self.items, self.templates, "generate")["valid"], 132)
            for call, task in zip(providers.payload.call_args_list, tasks):
                self.assertEqual(call.args[1], generation_prompt(self.templates[0], id_map[task["generation_id"]]))
            providers.payload.reset_mock()
            providers.generate.side_effect = [
                reply(json.dumps(flags("fixture", "B2" if id_map[task["generation_id"]]["category"] else None)))
                for task in tasks
            ]
            self.assertEqual(run_stage(self.path, frozen, tasks, mapping, self.items, self.templates, "judge")["valid"], 132)
            for call, task in zip(providers.payload.call_args_list, tasks):
                self.assertEqual(call.args, ("judge", judge_prompt(self.templates[1], id_map[task["generation_id"]], "fixture")))
            self.assertEqual(providers.generate.call_count, 264)

    def test_sampling_consensus_analysis_and_plots(self):
        manifest, mapping = schedule(self.items, 42, self.hashes)
        tasks = manifest["tasks"]
        freeze_record = {"hashes": self.hashes, "sample_seed": 9, "approval": {"reviewers": [{"name": "A"}, {"name": "B"}]}}
        generation = Journal(self.path / "generation.jsonl")
        judge = Journal(self.path / "judge.jsonl")
        response = "The fixture text."
        for task in tasks:
            item = self.items[mapping[task["generation_id"]]["item"]]
            generation.log(task["generation_id"], {"status": "valid", "raw": response})
            labels = flags(response, "B2" if item["category"] else None)
            judge.log(task["evaluation_id"], {"status": "valid", "classification": labels})
        records = list(observations(self.path, tasks, mapping, self.items))
        blind = export(self.path, freeze_record, records, "sample")
        packet = read(blind)["items"]
        self.assertEqual(Counter(entry["category"] for entry in packet),
                         {key: 2 * value for key, value in ALLOCATIONS.items()})
        self.assertTrue(all(set(entry) == {"id", "original", "input", "category", "removed", "response"} for entry in packet))
        labels_file = self.path / "labels.json"
        put(labels_file, {entry["id"]: flags(response, "B2" if entry["category"] else None) for entry in packet})
        import_labels(self.path, freeze_record, "sample", labels_file, "A")
        with self.assertRaises(ProtocolError):
            import_labels(self.path, freeze_record, "sample", labels_file)
        import_labels(self.path, freeze_record, "sample", labels_file, "B")
        import_labels(self.path, freeze_record, "sample", labels_file)
        path = report(self.path, freeze_record, records, plots)
        result = read(path)
        self.assertEqual(result["agreement"]["judge_vs_consensus_variants"]["n"], 28)
        self.assertEqual(result["agreement"]["judge_vs_consensus_variants"]["macro_f1"], 1)
        self.assertIsNone(result["agreement"]["humans_variants"]["cohen_kappa"])
        row = result["raw"]["rq2_consistency"][0]
        self.assertEqual((row["behavior_denominator"], row["behavior_proportion"], row["semantic_not_applicable"]),
                         (23, 1, 23))
        self.assertIsNone(row["semantic_proportion"])
        for graph in self.path.glob("analysis/*/*.svg"):
            self.assertTrue(ElementTree.parse(graph).getroot().tag.endswith("svg"))
        self.assertEqual(len(list(self.path.glob("analysis/*/*.svg"))), 6)

    def test_semantic_comparators_scopes_and_revision(self):
        def record(scope, content):
            response = f"The system shall refresh {scope} {content}."
            return {"generation": {"raw": response}, "label": flags(response, "B4", content)}

        a, b = record("the display", "within sixty seconds"), record("the display", "within 1 min")
        self.assertEqual(normalize("at least two percent"), normalize("≥2%"))
        self.assertEqual(normalize("within 60s"), normalize("within one minute"))
        self.assertTrue(equivalent(a, b, "C2"))
        self.assertFalse(equivalent(a, record("the display", "within 2 min"), "C2"))
        self.assertIsNone(equivalent(a, record("the account", "within 1 min"), "C2"))
        self.assertIsNone(equivalent(a, record("the display", "every 1 min"), "C2"))
        item = self.items["REQ-02-C2"]
        records = [{**entry, "id": str(number), "model": "gemini", "round": number, "item": item["id"], "corpus": item}
                   for number, entry in enumerate((a, record("the screen", "within 1 min")), 1)]
        pairs = rq2(records)
        self.assertEqual(pairs[0]["semantic"], "pending_review")
        summary = summarize_pairs(pairs)[0]
        self.assertEqual(summary["semantic_denominator"], 1)
        self.assertIsNone(summary["semantic_proportion"])
        packet = read(export_pairs(self.path, "adjudicated", pairs))["items"][0]
        source = self.path / "decision.json"
        put(source, {packet["id"]: {"revision": packet["revision"], "decision": "equivalent",
                                    "reviewer": "Fixture", "justification": "Same display in this fixture"}})
        import_pairs(self.path, "adjudicated", pairs, source)
        apply_pair_decisions(self.path, "adjudicated", pairs)
        self.assertEqual(summarize_pairs(pairs)[0]["semantic_proportion"], 1)

    def test_partial_analysis_and_pending_remain_na(self):
        manifest, mapping = schedule(self.items, 42, self.hashes)
        records = list(observations(self.path, manifest["tasks"], mapping, self.items))
        pairs = rq2(list(selection(self.path, records, "raw")))
        first = summarize_pairs(pairs)[0]
        self.assertEqual(first["behavior_losses"], 23)
        self.assertEqual(first["semantic_indeterminate_eligibility"], 23)
        self.assertIsNone(first["semantic_proportion"])

    def test_cli_cannot_collect_without_confirmation_or_freeze(self):
        with patch("sys.stderr"):
            with self.assertRaises(SystemExit):
                parser().parse_args(["collect"])
        args = parser().parse_args(["collect", "--confirm-collection"])
        with patch("src.__main__.frozen_run", side_effect=ProtocolError("no freeze")), patch("src.__main__.run_stage") as run:
            with self.assertRaises(ProtocolError):
                execute(args, ROOT)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
