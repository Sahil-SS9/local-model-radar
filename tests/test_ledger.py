import tempfile
import unittest
from pathlib import Path

from model_radar.ledger import Ledger


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name) / "ledger.db")
        self.item = {"key": "hf:a/b", "kind": "model", "source": "hf-lab", "title": "a/b", "url": "u",
                     "author": "a", "created_at": "2026-12-16T00:00:00+00:00"}

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_upsert_is_new_and_repeat_is_not(self):
        self.assertTrue(self.ledger.upsert_item(self.item, now=100.0))
        self.assertFalse(self.ledger.upsert_item(self.item, now=200.0))

    def test_first_seen_survives_later_sightings(self):
        self.ledger.upsert_item(self.item, now=100.0)
        self.ledger.upsert_item(self.item, now=200.0)
        self.assertEqual(self.ledger.first_seen("hf:a/b"), 100.0)

    def test_disposition_round_trip(self):
        self.ledger.upsert_item(self.item, now=100.0)
        result = {"disposition": "test", "slots": ["swarm"], "reasons": ["r"], "flags": [], "fit": {}}
        self.ledger.set_disposition("hf:a/b", result, now=150.0)
        self.assertEqual(self.ledger.get_disposition("hf:a/b")["disposition"], "test")

    def test_forwards_and_marks_are_recorded(self):
        self.ledger.add_forward("https://huggingface.co/a/b", "hf:a/b", "note", at=300.0, caught=True)
        self.ledger.mark("hf:a/b", "yes", at=310.0)
        self.assertEqual([f["caught"] for f in self.ledger.forwards()], [True])
        self.assertEqual([m["verdict"] for m in self.ledger.marks()], ["yes"])

    def test_meta_round_trip(self):
        self.ledger.meta_set("last_run", "x")
        self.assertEqual(self.ledger.meta_get("last_run"), "x")
