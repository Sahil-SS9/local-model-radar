import unittest
from datetime import datetime, timezone

from model_radar import engines as en
from tests.helpers import FakeFetch

CATALOGUE = [
    {"name": "vLLM", "repo": "vllm-project/vllm", "type": "llm"},
    {"name": "TensorFold", "repo": "ashhart/TensorFold", "type": "llm"},
    {"name": "llama.cpp", "repo": "ggml-org/llama.cpp", "type": "llm"},
    {"name": "Turbofit", "repo": "SouthpawIN/turbofit", "type": "llm"},
    {"name": "SGLang", "repo": "sgl-project/sglang", "type": "llm"},
    {"name": "ComfyUI", "repo": "Comfy-Org/ComfyUI", "type": "image-video", "in_use": ["image", "video"]},
]
SLOTS = [{"id": "swarm", "box": "spark", "engine": "vLLM", "benchmark_family": "Qwen4-35B-A3B"},
         {"id": "deep", "box": "spark", "engine": "TensorFold", "benchmark_family": "GLM-5.3-Flash"},
         {"id": "rig-main", "box": "rig_single", "engine": "llama.cpp (Turbofit)", "benchmark_family": "Qwen3.8-27B"},
         {"id": "image", "box": "rig_single", "engine": None}]


def recipe(engine, box, family, tok, source="recipe:rigbase", quant=None, url="https://x/", measured=True):
    return {"kind": "recipe", "engine": engine, "boxes": [box], "family": family, "tok_s": tok, "source": source,
            "quant": quant, "url": url, "title": f"{family} on {engine}", "measured": measured}


class EngineTests(unittest.TestCase):
    """Sahil 18/12: "should we also have visibility of others which arent being used ... whether we should be
    considering other inference engines for better performance"."""

    def test_engines_in_use_come_from_what_each_machine_runs(self):
        use = en.in_use(CATALOGUE, SLOTS)
        self.assertEqual(use["vLLM"], ["swarm"])
        self.assertEqual(use["llama.cpp"], ["rig-main"])
        self.assertEqual(use["Turbofit"], ["rig-main"])
        self.assertEqual(use["ComfyUI"], ["image", "video"])
        self.assertEqual(use["SGLang"], [])

    def test_status_reads_stars_activity_and_latest_release_and_one_failure_stays_local(self):
        fetch = FakeFetch(json_routes={
            "repos/vllm-project/vllm/releases": [{"tag_name": "v0.30.1", "published_at": "2026-12-16T10:00:00Z",
                                                 "html_url": "https://github.com/vllm-project/vllm/releases/v0.30.1",
                                                 "prerelease": False, "draft": False}],
            "repos/vllm-project/vllm": {"stargazers_count": 99071, "pushed_at": "2026-12-18T01:00:00Z",
                                        "description": "A high-throughput engine", "archived": False,
                                        "html_url": "https://github.com/vllm-project/vllm"}})
        rows = en.status(fetch, CATALOGUE[:2], datetime(2026, 12, 11, tzinfo=timezone.utc))
        v = rows["vLLM"]
        self.assertEqual((v["stars"], v["latest"], v["released_this_week"], v["status"]), (99071, "v0.30.1", True, "ok"))
        self.assertEqual(rows["TensorFold"]["status"], "failed")

    def test_recipes_become_evidence_per_engine_and_unknown_engines_are_surfaced(self):
        recs = [recipe("vLLM", "spark", "qwen4-35b-a3b", 33.6), recipe("llama.cpp", "spark", "qwen4-35b-a3b", 65.8),
                recipe("SparkInfer", "spark", "deepseek-v4-1-flash", 28.0), recipe("vLLM", "other-hw", "x", 90.0)]
        ev = en.evidence(recs, CATALOGUE)
        self.assertEqual(ev["engines"]["vLLM"]["recipes"], 1)  # the RTX 6000 result is not our hardware
        self.assertEqual(ev["engines"]["llama.cpp"]["best"]["spark"]["tok_s"], 65.8)
        self.assertEqual(ev["untracked"], [{"name": "SparkInfer", "recipes": 1, "boxes": ["spark"],
                                            "example": "https://x/"}])

    def test_weigh_up_compares_engines_on_the_model_and_box_each_machine_runs(self):
        recs = [recipe("vLLM", "spark", "qwen4-35b-a3b", 33.6, quant="NVFP4"),
                recipe("llama.cpp", "spark", "qwen4-35b-a3b", 65.8, quant="Q4_K_M"),
                recipe("llama.cpp", "spark", "qwen4-35b-a3b", 105.3, quant="IQ2_S"),
                recipe("TensorFold", "spark", "glm-5-3-flash", 43.7),
                recipe("SGLang", "spark_pair", "qwen4-35b-a3b", 120.0)]
        w = en.weigh_up(recs, CATALOGUE, SLOTS)
        swarm = w["swarm"]
        self.assertEqual([r["engine"] for r in swarm["rows"]], ["vLLM", "llama.cpp"])  # ours first: the baseline
        self.assertTrue(swarm["rows"][0]["engine_ours"])
        lcpp = swarm["rows"][1]
        self.assertEqual(lcpp["best_tok_s"], 65.8)  # the 2-bit 105.3 is below the quality floor
        self.assertEqual(lcpp["fastest_any"]["tok_s"], 105.3)
        self.assertEqual(lcpp["results"], 2)
        self.assertEqual(swarm["faster_than_ours"], ["llama.cpp"])
        self.assertEqual(w["deep"]["faster_than_ours"], [])
        self.assertNotIn("image", w)


    def test_a_faster_result_counts_only_at_a_quant_that_keeps_quality(self):
        """D10 quality floor: a 2-bit quant of a 35B model is not like-for-like with our 4-bit build."""
        recs = [recipe("vLLM", "spark", "qwen4-35b-a3b", 48.4, quant="NVFP4"),
                recipe("llama.cpp", "spark", "qwen4-35b-a3b", 105.3, quant="IQ2_S"),
                recipe("llama.cpp", "spark", "qwen4-35b-a3b", 68.0, quant="Q4_K_M"),
                recipe("TensorFold", "spark", "qwen4-35b-a3b", 52.0, quant="EXL3 2.0 bpw")]
        w = en.weigh_up(recs, CATALOGUE, SLOTS)["swarm"]
        lcpp = next(r for r in w["rows"] if r["engine"] == "llama.cpp")
        self.assertEqual((lcpp["best_tok_s"], lcpp["best"]["quant"], lcpp["below_floor"]), (68.0, "Q4_K_M", False))
        self.assertEqual((lcpp["fastest_any"]["tok_s"], lcpp["fastest_any"]["below_floor"]), (105.3, True))
        tf = next(r for r in w["rows"] if r["engine"] == "TensorFold")
        self.assertTrue(tf["below_floor"])  # only a 2-bit result: shown, never counted as faster
        self.assertEqual(w["faster_than_ours"], ["llama.cpp"])

    def test_claims_from_free_text_never_count_as_measured_speeds(self):
        recs = [recipe("vLLM", "spark", "qwen4-35b-a3b", 48.4, quant="NVFP4"),
                recipe("SGLang", "spark", "qwen4-35b-a3b", 690.0, source="recipe:github", measured=False)]
        w = en.weigh_up(recs, CATALOGUE, SLOTS)["swarm"]
        self.assertEqual([r["engine"] for r in w["rows"]], ["vLLM"])
        self.assertEqual(en.evidence(recs, CATALOGUE)["engines"]["SGLang"]["recipes"], 1)
        self.assertEqual(en.evidence(recs, CATALOGUE)["engines"]["SGLang"]["best"], {})


def res(engine, tok, url, prompt=None, spec=None, quant="Q4_K_M", conc="1", agg=None, family="qwen3-8-27b",
        box="rig_single"):
    return {"kind": "recipe", "engine": engine, "boxes": [box], "family": family, "tok_s": tok, "measured": True,
            "source": "recipe:rigbase", "quant": quant, "url": url, "spec": spec, "prompt": prompt,
            "concurrency": conc, "single_stream": None if conc is None else conc == "1", "agg": agg or []}


RIG = {"id": "rig-main", "box": "rig_single", "engine": "llama.cpp (Turbofit)", "benchmark_family": "Qwen3.8-27B",
       "measured": {"tok_s": 53.5, "setup": "Example-27B v2 Q3_K_M + MTP, 256K context", "prompt": "short",
                    "spec": "MTP", "date": "2026-11-30", "source": "own benchmark"}}
SWARM = {"id": "swarm", "box": "spark", "engine": "vLLM", "benchmark_family": "Qwen4-35B-A3B", "load": "many"}


class SpeedJudgementTests(unittest.TestCase):
    """Audit 18/12: 'ours' showed published numbers, code prompts and 55-token prompts were compared with our
    long-context runs, and the swarm was judged on one-request speed."""

    def test_our_own_measurement_is_the_baseline_and_published_rows_are_not_called_ours(self):
        recs = [res("llama.cpp", 72.5, "https://x/a", prompt="code", spec="MTP"),
                res("llama.cpp", 40.6, "https://x/b", prompt="short", spec="MTP")]
        w = en.weigh_up(recs, CATALOGUE, [RIG])["rig-main"]
        self.assertEqual((w["baseline"]["tok_s"], w["baseline"]["kind"]), (53.5, "ours"))
        lc = next(r for r in w["rows"] if r["engine"] == "llama.cpp")
        self.assertTrue(lc["engine_ours"])
        self.assertEqual(lc["best"]["tok_s"], 40.6)  # the code-prompt result is not comparable
        self.assertEqual([o["why"] for o in lc["other"]], ["code prompt: speculative drafts accept more on code"])

    def test_a_head_to_head_on_one_rig_beats_numbers_from_different_rigs(self):
        recs = [res("llama.cpp", 50.9, "https://x/pair", spec="MTP"), res("OpenJet", 78.0, "https://x/pair", spec="MTP"),
                res("llama.cpp", 40.4, "https://x/pair"), res("OpenJet", 42.9, "https://x/pair"),
                res("vLLM", 129.8, "https://x/other", prompt="short", spec="MTP k=4", conc=None)]
        cat = CATALOGUE + [{"name": "OpenJet", "repo": "o/j", "type": "llm"}]
        w = en.weigh_up(recs, cat, [RIG])["rig-main"]
        oj = next(r for r in w["rows"] if r["engine"] == "OpenJet")
        self.assertAlmostEqual(oj["pair"]["ratio"], 78.0 / 50.9, places=2)  # same rig, both with MTP
        self.assertAlmostEqual(oj["estimate"], round(53.5 * 78.0 / 50.9, 1), places=1)
        self.assertIn("OpenJet", w["faster_than_ours"])
        vl = next(r for r in w["rows"] if r["engine"] == "vLLM")
        self.assertIsNone(vl["pair"])
        self.assertIn("requests at once not stated", vl["best"]["caveats"])

    def test_the_swarm_is_judged_on_many_requests_at_once(self):
        recs = [res("TensorFold", 79.4, "https://x/tf", family="qwen4-35b-a3b", box="spark", quant="FP8",
                    agg=[{"streams": 4, "tok_s": 151.2}, {"streams": 16, "tok_s": 233.2}]),
                res("vLLM", 48.1, "https://x/vl", family="qwen4-35b-a3b", box="spark", quant="NVFP4",
                    agg=[{"streams": 4, "tok_s": 140.9}])]
        w = en.weigh_up(recs, CATALOGUE, [SWARM])["swarm"]
        self.assertEqual(w["load"], "many")
        tf = next(r for r in w["rows"] if r["engine"] == "TensorFold")
        self.assertEqual((tf["best"]["streams"], tf["best"]["tok_s"]), (4, 151.2))  # same stream count as vLLM's
        self.assertEqual(w["faster_than_ours"], [])  # 7% ahead with 4 at once, not the 65% one request suggests
        self.assertIsNone(w["baseline"])  # no measurement of our own Spark setup


class PairingTests(unittest.TestCase):
    """Live run 13, 18/12: pairs took the most flattering match (best TensorFold build against vLLM's slowest FP8
    run; a code-prompt pair for a machine that is not used for code; MTP with 4 drafts against MTP with 1)."""

    def test_pairs_match_quant_and_use_the_median(self):
        page = "https://x/tony"
        recs = [res("TensorFold", 59.7, page, family="qwen4-35b-a3b", box="spark", quant="NVFP4 + DFlash2", spec="DFlash2",
                    agg=[{"streams": 4, "tok_s": 146.6}]),
                res("TensorFold", 78.2, page, family="qwen4-35b-a3b", box="spark", quant="NVFP4 + MXFP8 dense", spec="DFlash2",
                    agg=[{"streams": 4, "tok_s": 166.4}]),
                res("vLLM", 48.1, page, family="qwen4-35b-a3b", box="spark", quant="NVFP4 + MTP", spec="MTP",
                    agg=[{"streams": 4, "tok_s": 140.9}]),
                res("vLLM", 35.0, page, family="qwen4-35b-a3b", box="spark", quant="FP8 (Qwen official) + MTP", spec="MTP",
                    agg=[{"streams": 4, "tok_s": 81.5}]),
                res("TensorFold", 79.4, "https://x/mia", family="qwen4-35b-a3b", box="spark", quant="FP8", spec="DFlash2",
                    agg=[{"streams": 16, "tok_s": 233.2}])]
        w = en.weigh_up(recs, CATALOGUE, [SWARM])["swarm"]
        tf = next(r for r in w["rows"] if r["engine"] == "TensorFold")
        self.assertEqual((tf["best"]["streams"], tf["best"]["tok_s"]), (4, 166.4))  # the chosen stream count first
        self.assertAlmostEqual(tf["pair"]["ratio"], (146.6 / 140.9 + 166.4 / 140.9) / 2, places=2)  # NVFP4 vs NVFP4
        self.assertEqual(tf["pair"]["pairs"], 2)
        self.assertEqual(w["faster_than_ours"], [])

    def test_the_pair_matches_how_we_use_the_machine_and_estimates_only_for_a_similar_setup(self):
        page = "https://x/openjet"
        recs = [res("OpenJet", 139.7, page, prompt="code", spec="MTP", conc=None), res("llama.cpp", 72.5, page, prompt="code", spec="MTP", conc=None),
                res("OpenJet", 78.0, page, spec="MTP", conc=None), res("llama.cpp", 50.9, page, spec="MTP", conc=None),
                res("OpenJet", 42.9, page, conc=None), res("llama.cpp", 40.4, page, conc=None),
                res("vLLM", 129.8, "https://x/v", prompt="short", spec="MTP k=4", quant="AutoRound W4A16", conc=None),
                res("llama.cpp", 40.6, "https://x/v", prompt="short", spec="MTP n=1", quant="UD-Q4_K_XL", conc=None)]
        cat = CATALOGUE + [{"name": "OpenJet", "repo": "o/j", "type": "llm"}]
        w = en.weigh_up(recs, cat, [RIG])["rig-main"]
        oj = next(r for r in w["rows"] if r["engine"] == "OpenJet")
        self.assertAlmostEqual(oj["pair"]["ratio"], 78.0 / 50.9, places=2)  # reasoning mode, not the code prompt
        self.assertAlmostEqual(oj["estimate"], round(53.5 * 78.0 / 50.9, 1), places=1)
        vl = next(r for r in w["rows"] if r["engine"] == "vLLM")
        self.assertIn("speculative depth differs (4 vs 1)", vl["pair"]["caveats"])
        self.assertIsNone(vl["estimate"])  # 4 drafts against 1, and their llama.cpp ran 24% slower than ours
        self.assertIn("no estimate", vl["pair"]["caveats"][-1])


if __name__ == "__main__":
    unittest.main()
