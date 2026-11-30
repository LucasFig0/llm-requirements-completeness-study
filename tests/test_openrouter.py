import unittest
from unittest.mock import Mock

from src.openrouter import FREE_ENDPOINTS, MODEL, comparison, payload, provider_pin, redact_error


class OpenRouterTests(unittest.TestCase):
    def test_keeps_frozen_wire_parameters_and_disallows_paid_routes(self):
        parameters = {"max_completion_tokens": 2048, "temperature": 0, "n": 1}
        value = payload("unchanged prompt", parameters, ("example/fp16", "Example"))
        self.assertEqual(value["model"], MODEL)
        self.assertEqual({name: value[name] for name in parameters}, parameters)
        self.assertEqual(value["messages"], [{"role": "user", "content": "unchanged prompt"}])
        self.assertEqual(value["provider"]["order"], ["example/fp16"])
        self.assertEqual(value["provider"]["only"], ["example/fp16"])
        self.assertFalse(value["provider"]["allow_fallbacks"])
        self.assertTrue(value["provider"]["require_parameters"])
        self.assertEqual(set(value["provider"]["max_price"].values()), {0})
        self.assertNotIn("models", value)

    def test_free_pin_does_not_use_paid_model_catalogue(self):
        candidate = {"tag": "fixture", "provider_name": "Fixture", "max_completion_tokens": 2048,
                     "supported_parameters": ["temperature"], "pricing": {"prompt": "0", "completion": "0"}}
        self.assertIsNone(provider_pin({"/models/openai/gpt-oss-120b/endpoints": {"endpoints": [candidate]}}))
        self.assertIsNone(provider_pin({FREE_ENDPOINTS: {"endpoints": [{**candidate, "pricing": {
            "prompt": "0", "completion": "0.01",
        }}]}}))
        self.assertEqual(provider_pin({FREE_ENDPOINTS: {"endpoints": [candidate]}}), ("fixture", "Fixture"))

    def test_agreement_uses_only_comparable_variants(self):
        cases = [("C1", "B1", "B1"), ("C2", "B1", "B2"), ("C3", "B2", "B2"),
                 ("C4", "B2", "B1"), ("C1", "B4", None), (None, None, None)]
        records = [{"id": str(i), "model": "gemini", "corpus": {"category": cat, "base_id": "base"},
                    "judge": {"classification": {"behavior": left}}}
                   for i, (cat, left, _) in enumerate(cases)]
        journal = Mock()
        journal.latest.side_effect = lambda uid: {"classification": {"behavior": cases[int(uid)][2]}}
        value = comparison(records, journal, [row["id"] for row in records])
        self.assertEqual(value["n_comparable_variants"], 4)
        self.assertEqual(value["agreement"], 0.5)
        self.assertEqual(value["cohen_kappa"], 0)
        self.assertEqual(value["confusion_matrix"]["B1"]["B2"], 1)
        self.assertEqual(value["excluded"], {"control": 1, "missing_comparable_class": 1})

    def test_redacts_api_key_and_account_identifier(self):
        self.assertEqual(redact_error('{"user_id":"private","error":"Bearer my-fixture-key"}', "my-fixture-key"),
                         '{"user_id":"[redigido]","error":"Bearer [redigido]"}')
