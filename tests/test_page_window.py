"""The review page under daily runs (Sahil 18/12/2026: once a day, reporting only).

A daily run judges only what is new since the previous run, so the run's own lists hold today's changes. The page
must show the current picture instead: every upload's latest verdict, over the radar's own look-back window.
"""
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from model_radar.ledger import Ledger

PROTOTYPES = Path(__file__).resolve().parents[1] / "prototypes"
NOW = datetime(2026, 12, 19, 6, 0, tzinfo=timezone.utc)
SINCE = NOW - timedelta(days=7)
DAY = 86400
ENTRY_KEYS = {"key", "title", "url", "slots", "reasons", "why", "flags", "fit", "likes", "source", "type"}


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader, path
    module = importlib.util.module_from_spec(spec)
    saved = list(sys.path)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = saved
    return module


def _model(key, created, likes=5):
    item = {"key": key, "kind": "model", "source": "hf-labs", "id": f"acme/{key}-7B", "title": f"acme/{key}-7B",
            "url": f"https://huggingface.co/acme/{key}-7B", "author": "acme", "likes": likes, "downloads": 100,
            "tags": [], "pipeline_tag": "text-generation"}
    if created:
        item["created_at"] = created
    return item


def _verdict(disposition, flags=()):
    return {"disposition": disposition, "reasons": [f"judged {disposition}"], "flags": list(flags), "fit": {},
            "slots": ["rig-main"], "type": "llm"}


class DailyPageWindowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        now = NOW.timestamp()
        ledger = Ledger(self.state / "ledger.db")
        rows = [  # key, created, first seen, judged, verdict
            ("old-test", "2026-12-01T10:00:00Z", now - 18 * DAY, now - 18 * DAY, _verdict("test")),
            ("kept-test", "2026-12-15T10:00:00Z", now - 4 * DAY, now - 2 * DAY, _verdict("test")),
            ("new-watch", "2026-12-18T22:00:00Z", now, now, _verdict("watch")),
            ("no-date", None, now - 2 * DAY, now - 2 * DAY, _verdict("watch")),
            ("old-ignore", "2026-11-20T10:00:00Z", now - 29 * DAY, now - 29 * DAY, _verdict("ignore")),
            ("kept-drop", "2026-12-16T10:00:00Z", now - 3 * DAY, now - 3 * DAY,
             _verdict("ignore", ["dropped-on-one-source"])),
        ]
        for key, created, seen, judged, verdict in rows:
            ledger.upsert_item(_model(key, created), seen)
            ledger.set_disposition(key, verdict, judged)
        ledger.close()
        latest = self.state / "reports" / "latest"
        latest.mkdir(parents=True)
        today = {k: v for k, v in _verdict("watch").items() if k != "disposition"}
        (latest / "run.json").write_text(json.dumps({  # today's run judged only the one new upload
            "generated_at": NOW.isoformat(), "since": SINCE.isoformat(),
            "counts": {"new": 1, "test": 0, "watch": 1, "ignore": 0}, "slots": [], "tests": [],
            "watch": [dict(today, key="new-watch", title="acme/new-watch-7B", url=None, likes=5, source="hf-labs")],
            "engines": [], "recipes": [], "health": [], "dropped": []}))
        (self.state / "bench-cache.json").write_text(json.dumps({"records": []}))
        (self.state / "bench-pages.json").write_text("{}")

    def tearDown(self):
        self.tmp.cleanup()

    def build(self):
        out = self.state / "page.json"
        _load(PROTOTYPES / "build_data.py", "build_data_under_test").main(str(self.state), str(out))
        return json.loads(out.read_text())

    def test_worth_testing_keeps_what_an_earlier_run_judged_inside_the_window(self):
        data = self.build()
        self.assertEqual([e["key"] for e in data["tests"]], ["kept-test"])
        self.assertEqual(set(data["tests"][0]), ENTRY_KEYS)

    def test_watching_lists_the_latest_verdicts_newest_first(self):
        self.assertEqual([e["key"] for e in self.build()["watch"]], ["new-watch", "no-date"])

    def test_dropped_on_one_source_is_read_from_the_ledger_too(self):
        self.assertEqual([e["key"] for e in self.build()["dropped"]], ["kept-drop"])

    def test_uploads_older_than_the_window_leave_the_page(self):
        data = self.build()
        self.assertTrue(data["timeline"])
        self.assertTrue(all(d["day"] >= SINCE.strftime("%Y-%m-%d") for d in data["timeline"]), data["timeline"])

    def issue(self, key, days_ago, legacy=False):
        ledger = Ledger(self.state / "ledger.db")
        ledger.add_suggestion(key, f"fp-{key}-{days_ago}-{legacy}", NOW.timestamp() - days_ago * DAY,
                              "legacy" if legacy else "one-source", key, legacy=legacy)
        ledger.db.commit()
        ledger.close()

    def test_a_suggestion_issued_this_week_shows_even_when_the_upload_is_older_than_the_window(self):
        """21/12 rehearsal on real data: the top suggestion was an upload from 12 Dec, older than the 7-day page
        window, so the page listed one worth-testing model while the run had issued two."""
        self.issue("old-test", days_ago=1)
        data = self.build()
        self.assertEqual(sorted(e["key"] for e in data["tests"]), ["kept-test", "old-test"])
        self.assertTrue(all(d["day"] >= SINCE.strftime("%Y-%m-%d") for d in data["timeline"]), data["timeline"])

    def test_an_old_upload_whose_suggestion_is_over_a_week_old_or_legacy_stays_off_the_page(self):
        self.issue("old-test", days_ago=8)
        self.assertEqual([e["key"] for e in self.build()["tests"]], ["kept-test"])
        self.issue("old-test", days_ago=1, legacy=True)
        self.assertEqual([e["key"] for e in self.build()["tests"]], ["kept-test"])

    def test_the_console_lists_the_issued_older_upload_too(self):
        self.issue("old-test", days_ago=1)
        out = self.state / "data.js"
        _load(PROTOTYPES / "console" / "build_console_data.py", "build_console_data_under_test").main(
            str(self.state), str(out))
        raw = out.read_text()
        data = json.loads(raw[raw.index("=") + 1:].strip().rstrip(";"))
        self.assertIn("old-test-7B", [v["name"] for v in data["variants"]])
        self.assertEqual(sorted(e["key"] for e in data["tests"]), ["kept-test", "old-test"])

    def test_the_console_variants_use_the_same_window(self):
        out = self.state / "data.js"
        _load(PROTOTYPES / "console" / "build_console_data.py", "build_console_data_under_test").main(
            str(self.state), str(out))
        raw = out.read_text()
        data = json.loads(raw[raw.index("=") + 1:].strip().rstrip(";"))
        self.assertEqual(sorted(v["name"] for v in data["variants"]),
                         ["kept-drop-7B", "kept-test-7B", "new-watch-7B", "no-date-7B"])
        self.assertEqual([e["key"] for e in data["dropped"]], ["kept-drop"])


if __name__ == "__main__":
    unittest.main()
