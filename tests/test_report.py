import unittest

from model_radar.report import render_html, render_summary


def sample_run():
    return {
        "generated_at": "2026-12-17T22:00:00+00:00", "since": "2026-12-10T22:00:00+00:00", "testing_enabled": False,
        "counts": {"new": 12, "alert": 1, "test": 1, "watch": 2, "ignore": 8, "engines": 1, "recipes": 1, "people": 0,
                   "x": 0},
        "alerts": [{"title": "Qwen/Qwen4-14B", "url": "https://huggingface.co/Qwen/Qwen4-14B", "slots": ["rig-main"],
                    "reasons": ["new release from Qwen"], "flags": [], "fit": {"rig_single": "~7.7 GB est"}}],
        "tests": [{"title": "<script>alert(1)</script>", "url": "https://huggingface.co/a/b", "slots": ["swarm"],
                   "reasons": ["r"], "flags": [], "fit": {}}],
        "watch": [], "engines": [{"title": "vllm-project/vllm v1", "url": "https://github.com/x", "slots": ["swarm"]}],
        "recipes": [{"title": "Qwen4-35B-FP8-DGX-Spark", "url": "https://mia-ai.net/models/x", "boxes": ["spark"]}],
        "people": [], "x": [], "forwards": [],
        "health": [{"source": "huggingface", "status": "ok", "detail": "62 calls", "count": 40},
                   {"source": "reddit", "status": "blocked", "detail": "HTTP 404", "count": 0}],
        "metrics": {"forwards_total": 0, "forwards_caught": 0, "recs_7d": 1, "marks_yes": 0, "marks_no": 0},
    }


class ReportTests(unittest.TestCase):
    def test_summary_states_reporting_only_and_counts(self):
        s = render_summary(sample_run())
        self.assertIn("Testing is OFF", s)
        self.assertIn("Worth testing: 1", s)
        self.assertIn("Alerts: 1", s)

    def test_html_escapes_external_text(self):
        h = render_html(sample_run())
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", h)
        self.assertNotIn("<script>alert(1)", h)

    def test_html_shows_source_health_and_banner(self):
        h = render_html(sample_run())
        self.assertIn("reddit", h)
        self.assertIn("blocked", h)
        self.assertIn("Testing is OFF", h)
