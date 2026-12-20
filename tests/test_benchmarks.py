import json
import unittest

from model_radar import benchmarks as bm
from model_radar.net import Fetcher


class ParserTests(unittest.TestCase):
    def test_artificial_analysis_free_list(self):
        payload = {"data": [{"name": "GLM-5.3-Flash (Max)", "evaluations": {"artificial_analysis_intelligence_index": 41.2,
                   "artificial_analysis_coding_index": 38.0, "artificial_analysis_agentic_index": None}}]}
        recs = {(r["purpose"], r["value"]) for r in bm.aa_language(payload)}
        self.assertEqual(recs, {("overall", 41.2), ("coding", 38.0)})

    def test_speech_to_text_is_read_once_by_the_media_collector(self):
        """Audit 18/12: the old collector and radar.media both read Artificial Analysis speech-to-text, giving two
        identical lists from one source. The media collector (word accuracy, units) is the one kept."""
        from tests.helpers import FakeFetch
        fetch = FakeFetch({"api/v2/language/models/free": {"data": []},
                           "media/speech-to-text/models/free": {"data": []}})
        bm.collect(fetch, True)
        self.assertFalse(any("speech-to-text" in c for c in fetch.calls))
        self.assertFalse(hasattr(bm, "aa_stt"))

    def test_benchlm_directory_rows(self):
        rows = [["GLM-5.3", "glm-5-3", 13, 1, 0, 1, 63.5, 1, None, 46, 6, -1, []],
                ["Mystery", "mystery", 1, 1, 0, 1, None, 1, None, 0, 0, -1, []]]
        html = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(
            {"props": {"pageProps": {"directory": {"rows": rows}}}}) + "</script>"
        self.assertEqual([(r["name"], r["value"]) for r in bm.benchlm_overall(html)], [("GLM-5.3", 63.5)])

    def test_benchlm_category_table(self):
        html = ("<table><tr><th>Model</th><th>Parameters (B)</th><th>Weighted  Coding</th><th>Overall</th></tr>"
                "<tr><td>8           DeepSeek V4.1 Flash 1214  DeepSeek     Estimated</td><td>-</td><td>81.5</td><td>70</td></tr>"
                "<tr><td>9           Broken  X</td><td>-</td><td>—</td><td>1</td></tr></table>")
        self.assertEqual([(r["name"], r["value"], r["purpose"]) for r in bm.benchlm_category(html, "coding")],
                         [("DeepSeek V4.1 Flash 1214", 81.5, "coding")])

    def test_llmstats_benchmark_table(self):
        html = ("<table><tr><th>Rank</th><th>Model</th><th>Score</th></tr>"
                "<tr><td>1</td><td>Claude Fable 5   Anthropic</td><td>0.950</td></tr>"
                "<tr><td>2</td><td>GLM-5.3-Flash   Zhipu</td><td>0.731</td></tr></table>")
        self.assertEqual([(r["name"], r["value"]) for r in bm.llmstats_table(html, "coding")],
                         [("Claude Fable 5", 0.95), ("GLM-5.3-Flash", 0.731)])


class ModelPageTests(unittest.TestCase):
    def test_benchlm_model_page_categories(self):
        page = {"props": {"pageProps": {"pageData": {"categoryEvidence": [
            {"key": "agentic", "score": 65.3}, {"key": "coding", "score": 63.1}, {"key": "instructionFollowing", "score": 70},
            {"key": "multimodalGrounded", "score": 55.0}, {"key": "math", "score": 80}, {"key": "reasoning", "score": None}]}}}}
        html = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(page) + "</script>"
        got = {(r["purpose"], r["value"]) for r in bm.benchlm_model_page(html, "GLM-5.3")}
        self.assertEqual(got, {("agentic", 65.3), ("coding", 63.1), ("instruction", 70.0), ("vision", 55.0)})

    def test_llmstats_model_page_maps_benchmarks_to_purposes(self):
        html = ("<table><tr><th>Benchmark</th><th>Rank</th><th>Score</th><th>Source</th></tr>"
                "<tr><td>SWE-Bench Verified  *  Real GitHub issues.  More</td><td>12</td><td>0.731  / 1  Methodology: x</td><td>z.ai</td></tr>"
                "<tr><td>GDPval-AA  *  Elo.</td><td>-</td><td>1769.00  / 3000</td><td>z.ai</td></tr>"
                "<tr><td>IFEval  *  Instructions.</td><td>3</td><td>91.5  / 100</td><td>z.ai</td></tr></table>")
        got = {(r["purpose"], r["sub"], round(r["value"], 3)) for r in bm.llmstats_model_page(html, "GLM-5.3-Flash")}
        self.assertEqual(got, {("coding", "swe-bench-verified", 0.731), ("instruction", "ifeval", 0.915)})

    def test_empty_llmstats_page_counts_as_missing_and_next_guess_is_tried(self):
        from tests.helpers import FakeFetch
        good = ("<table><tr><td>IFEval  *  x</td><td>3</td><td>91.5  / 100</td><td>z</td></tr></table>")
        fetch = FakeFetch(text_routes={"llm-stats.com/models/glm-5.3-flash-max": "<html>no table</html>",
                                       "llm-stats.com/models/glm-5.3-flash": good})
        recs, row = bm.collect_models(fetch, ["glm-5-3-flash"], {"glm-5-3-flash": ["GLM-5.3-Flash Max", "GLM-5.3-Flash"]}, {})
        self.assertEqual([r["purpose"] for r in recs], ["instruction"])
        self.assertIn("1 llm-stats pages not found", row["detail"])

    def test_slug_guess_keeps_dots(self):
        self.assertEqual(bm.llmstats_slug("GLM-5.3-Flash"), "glm-5.3-flash")
        self.assertEqual(bm.llmstats_slug("Qwen4 35B A3B (High)"), "qwen4-35b-a3b")


class KeyScopeTests(unittest.TestCase):
    def test_aa_key_only_goes_to_artificial_analysis_api(self):
        f = Fetcher(aa_key="aa-secret")
        self.assertEqual(f.headers_for("https://artificialanalysis.ai/api/v2/language/models/free")["x-api-key"], "aa-secret")
        self.assertNotIn("x-api-key", f.headers_for("https://huggingface.co/api/models"))
        self.assertNotIn("x-api-key", f.headers_for("https://benchlm.ai/models"))
