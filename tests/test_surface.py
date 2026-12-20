"""What the Hermes plugin shows (E10, Sahil 18/12): the radar page as one document that travels through the plugin's
own authenticated backend (so it works in Desktop, the web app and a phone browser alike), and the plain summary the
agent tools and the plugin read."""
import base64
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from model_radar import surface

NOW = datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc)
FONT = b"wOF2-not-a-real-font"
INDEX = """<!doctype html>
<html lang="en-GB"><head><meta charset="utf-8"><title>Model Radar</title>
<script>var boot = 1;</script>
<link rel="stylesheet" href="fonts.css">
<link rel="stylesheet" href="app.css?b=1">
</head><body><div class="shell"></div>
<script src="data.js"></script>
<script src="fx.js"></script>
<script src="scope.js"></script>
<script src="charts.js"></script>
<script src="app.js?b=1"></script>
</body></html>
"""
DATA = {
    "generated_at": "2026-12-19T06:00:00+00:00",
    "families": [{"family": "muse-glimmer-1-5-30b", "name": "Muse Glimmer 1.5 30B", "fits": True,
                  "scores": {"coding": {"score": 61.2, "n": 2}}, "slots": ["swarm"]}],
    "slots": [{"id": "swarm", "label": "Single-box lab server (example)"}, {"id": "rig-main", "label": "This machine, GPU 0 (example)"}],
    "tests": [{"key": "hf:meta-models/Muse-Glimmer-1.5-30B", "title": "meta-models/Muse-Glimmer-1.5-30B",
               "url": "https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B", "slots": ["swarm"],
               "reasons": ["beats the Single-box lab server (example) model on coding by 4 points"], "type": "llm"},
              {"key": "hf:a/b", "title": "a/b", "url": "https://huggingface.co/a/b", "slots": ["rig-main"],
               "reasons": ["new quant of the rig model"], "type": "llm"},
              {"key": "hf:c/d", "title": "c/d", "url": "https://huggingface.co/c/d", "slots": [], "reasons": [],
               "type": "llm"}],
    "watch": [{"key": "hf:e/f", "title": "e/f", "url": "https://huggingface.co/e/f", "slots": ["swarm"],
               "reasons": ["only one benchmark so far"], "type": "llm"}],
    "live": [{"slot": "swarm", "label": "Single-box lab server (example)", "status": "ok", "serving": "qwen4-35b-a3b", "match": True},
             {"slot": "rig-main", "label": "This machine, GPU 0 (example)", "status": "needs a login", "serving": None,
              "match": None, "detail": "the key named SPARK_KEY is not set"}],
    "health": [{"source": "hf-labs", "status": "ok", "count": 40, "detail": "12 ok, 0 failed"},
               {"source": "x", "status": "not connected", "count": 0, "detail": "X is switched off in settings"}],
}


def make_page(root, data=None, index=INDEX):
    page = Path(root) / "page"
    (page / "fonts").mkdir(parents=True)
    (page / "fonts" / "geist-sans-latin-400-normal.woff2").write_bytes(FONT)
    (page / "fonts.css").write_text('@font-face{font-family:"Geist";src:url("fonts/geist-sans-latin-400-normal.woff2")'
                                    ' format("woff2")}')
    (page / "app.css").write_text("body{color:red}")
    (page / "data.js").write_text("window.RADAR = " + json.dumps(data or DATA) + ";")
    (page / "fx.js").write_text("var fx = 1;")
    (page / "scope.js").write_text("var tag = '</script>';")
    (page / "charts.js").write_text("var charts = 1;")
    (page / "app.js").write_text("var app = 1;")
    (page / "index.html").write_text(index)
    return page


class InlinePageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.page = make_page(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_page_becomes_one_document_with_nothing_left_to_fetch(self):
        html = surface.inline_page(self.page)
        self.assertNotRegex(html, r"<script[^>]+src=")
        self.assertNotRegex(html, r"<link[^>]+stylesheet")
        self.assertIn("data:font/woff2;base64," + base64.b64encode(FONT).decode(), html)
        for piece in ("body{color:red}", "window.RADAR = {", "var boot = 1;", "var fx = 1;", "var app = 1;"):
            self.assertIn(piece, html)
        self.assertLess(html.index("window.RADAR"), html.index("var app = 1;"))  # data still loads before the app

    def test_script_text_cannot_close_its_own_tag_early(self):
        html = surface.inline_page(self.page)
        self.assertIn("var tag = '<\\/script>';", html)
        self.assertEqual(html.count("</script>"), 6)  # the boot script plus the five files, nothing else

    def test_a_missing_file_is_named(self):
        (self.page / "app.js").unlink()
        with self.assertRaises(surface.PageMissing) as caught:
            surface.inline_page(self.page)
        self.assertIn("app.js", str(caught.exception))

    def test_a_file_outside_the_page_folder_is_refused(self):
        (Path(self.tmp.name) / "secret.js").write_text("var secret = 1;")
        (self.page / "index.html").write_text(INDEX.replace('src="fx.js"', 'src="../secret.js"'))
        with self.assertRaises(surface.PageMissing):
            surface.inline_page(self.page)


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.page = make_page(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_summary_lists_what_is_worth_testing_with_its_reason_and_machines(self):
        s = surface.summary(self.page, now=NOW, limit=2)
        self.assertTrue(s["ready"])
        self.assertEqual((s["data_at"], s["stale"]), ("2026-12-19T06:00:00+00:00", False))
        self.assertEqual(s["counts"], {"worth_testing": 3, "watching": 1})
        self.assertEqual(len(s["worth_testing"]), 2)
        first = s["worth_testing"][0]
        self.assertEqual(first, {"title": "meta-models/Muse-Glimmer-1.5-30B",
                                 "url": "https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B",
                                 "machines": ["Single-box lab server (example)"],
                                 "why": "beats the Single-box lab server (example) model on coding by 4 points"})

    def test_data_older_than_30_hours_is_stale(self):
        page = make_page(Path(self.tmp.name) / "old", dict(DATA, generated_at="2026-12-18T01:00:00+00:00"))
        self.assertTrue(surface.summary(page, now=NOW)["stale"])

    def test_machines_and_source_problems_are_reported_plainly(self):
        s = surface.summary(self.page, now=NOW)
        self.assertEqual(s["machines"][0], {"machine": "Single-box lab server (example)", "status": "ok", "serving": "qwen4-35b-a3b",
                                            "agrees": True})
        self.assertEqual(s["machines"][1]["status"], "needs a login: the key named SPARK_KEY is not set")
        self.assertEqual(s["source_problems"], [{"source": "x", "status": "not connected",
                                                 "detail": "X is switched off in settings"}])

    def test_no_run_yet_is_a_plain_answer_not_an_error(self):
        s = surface.summary(Path(self.tmp.name) / "nothing-here", now=NOW)
        self.assertEqual(s["ready"], False)
        self.assertIn("has not run yet", s["message"])


class ModelDetailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.page = make_page(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_model_is_found_by_part_of_its_name(self):
        found = surface.model_detail(self.page, "glimmer")["found"]
        self.assertEqual(found[0]["title"], "meta-models/Muse-Glimmer-1.5-30B")
        self.assertEqual(found[0]["verdict"], "worth testing")
        self.assertEqual(found[0]["machines"], ["Single-box lab server (example)"])

    def test_nothing_matching_says_so(self):
        out = surface.model_detail(self.page, "no-such-model")
        self.assertEqual(out["found"], [])
        self.assertIn("No model", out["message"])


if __name__ == "__main__":
    unittest.main()
