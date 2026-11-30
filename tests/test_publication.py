import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from publication_files import allowed
from reproduce_public import PUBLIC, read_observations, summarize
from src.core import read


class PublicReleaseTests(unittest.TestCase):
    def test_published_summary_recomputes_without_corpus(self):
        actual = summarize(read_observations(PUBLIC / "observations.csv"))
        self.assertEqual(actual, read(PUBLIC / "summary.json"))
        self.assertEqual((actual["judge_agreement_all"]["same"], actual["judge_agreement_all"]["n"]), (69, 75))

    def test_publication_allowlist_keeps_local_evidence_private(self):
        for path in (".env", "data/corpus.jsonl", "corpus_variantes_V7.md",
                     "results/official/generation.jsonl", "results/public/not-approved.csv"):
            self.assertFalse(allowed(path))
        self.assertTrue(allowed(".env.example"))
        self.assertTrue(allowed("results/public/observations.csv"))
