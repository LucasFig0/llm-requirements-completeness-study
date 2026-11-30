import unittest
from unittest.mock import Mock

from src.cerebras import ceiling_cost, effective_limits, evidence_diagnostic, spent_credit


class CerebrasTests(unittest.TestCase):
    def test_effective_windows_include_hour(self):
        limits = effective_limits({"rate_limits": {
            "x-ratelimit-limit-requests-minute": "4",
            "x-ratelimit-limit-requests-hour": "150",
            "x-ratelimit-limit-requests-day": "2400",
            "x-ratelimit-limit-tokens-hour": "1000000",
            "x-ratelimit-remaining-tokens-day": "500000",
        }})
        self.assertEqual((limits["rpm"], limits["rph"], limits["rpd"]), (4, 150, 2400))
        self.assertEqual(limits["tpd"], 1_000_000)

    def test_credit_tracks_reconciled_and_indeterminate_requests(self):
        journal = Mock()
        journal.events = {"fixture": [
            {"status": "started", "request_id": "a", "reserved_tokens": 4096},
            {"status": "valid", "request_id": "a", "usage": {"prompt_tokens": 500, "completion_tokens": 720}},
            {"status": "started", "request_id": "b", "reserved_tokens": 4000},
            {"status": "retry", "request_id": "b", "http_status": 429},
            {"status": "started", "request_id": "c", "reserved_tokens": 4500},
        ]}
        self.assertEqual(spent_credit([journal]), 500 * 350 + 720 * 750 + ceiling_cost(4500))

    def test_evidence_diagnostic_is_descriptive(self):
        self.assertEqual(evidence_diagnostic("  ", "The system shall begin."), "evidência vazia")
        self.assertEqual(evidence_diagnostic('“THE SYSTEM shall begin!”', "The system shall begin."),
                         "correspondência após normalizar pontuação ou caixa")
        self.assertEqual(evidence_diagnostic("The system shall begin at once today.", "The system shall begin."),
                         "sobreposição parcial compatível com trecho editado ou composto")
