import json
import unittest
from datetime import datetime, timezone

from model_radar import recipes as rc
from tests.helpers import FakeFetch

SPARKBENCH_ROW = """<table><tr><th>#</th></tr>
<tr data-folded="0" data-engine="eugr" data-toks-4k="70.8" data-has-4k="1" data-swe="79.0" data-tb="67.8"
 data-has-swe="1" data-has-tb="1">
 <td class="lb-name"> <a href="models/ornith-ai_ornith-1.5-35b-a3b/" class="lb-name-link"> Ornith 1.5 35B-A3B &middot; MTP </a>
 <div class="lb-name-meta"> <span class="lab">ornith-ai/ornith-1.5-35b-a3b</span> <span class="tag tag-quant">NVFP4</span>
 <span class="tag tag-spec">MTP &middot; n1</span> </div></td></tr>
<tr
 data-folded="0" data-engine="llamacpp" data-toks-4k="65.8" data-has-4k="1"><td class="lb-name">
 <a href="models/qwen_qwen4-35b-a3b/" class="lb-name-link">Qwen4-35B-A3B</a>
 <div class="lb-name-meta"><span class="lab">Qwen/Qwen4-35B-A3B</span><span class="tag tag-quant">Q4_K_M</span></div></td></tr>
</table>"""
GPUWERK = """<h2>Reported numbers by model</h2><table>
<tr><th>Model</th><th>Format</th><th>Engine</th><th>Decode tok/s</th><th>Prefill tok/s</th><th>Concurrency</th>
<th>Source</th><th>Date</th></tr>
<tr><td>gpt-oss-120b</td><td>MXFP4</td><td>llama.cpp build 7941</td><td>58.7</td><td>2,444</td><td>1</td>
<td><a href="https://github.com/ggml-org/llama.cpp/blob/master/benches/dgx-spark/dgx-spark.md">llama.cpp results</a></td>
<td>2026-02-05</td></tr></table>
<h2>One Spark vs two</h2><table><tr><th>Setup</th><th>Engine</th><th>Decode tok/s</th></tr>
<tr><td>1 Spark</td><td>ds4</td><td>26.7</td></tr></table>
<h2>Why numbers differ</h2><table><tr><th>Factor</th><th>Effect</th></tr><tr><td>Power</td><td>-10%</td></tr></table>"""
RIGBASE = {"builds": [
    {"slug": "dual-3090-ryzen", "title": "Dual RTX 3090 on Ryzen 3700X", "gpus": "2x Zotac RTX 3090",
     "page_url": "https://getrigbase.com/builds/dual-3090-ryzen/", "source": "https://www.reddit.com/r/LocalLLaMA/x",
     "unverified": True, "results": [{"model": "Llama 3 70B", "quant": "AWQ 4-bit", "engine": "vLLM (TP=2)",
                                      "tps": 21.2, "spec_decode": "none"}]},
    {"slug": "spark-qwen4", "title": "1x DGX Spark: Qwen4 35B-A3B on vLLM, 33.6 tok/s",
     "gpus": "1x Nvidia GB10 (unified, DGX Spark)", "page_url": "https://getrigbase.com/builds/spark-qwen4/",
     "source": "https://doesitrunlocal.com/x", "results": [{"model": "Qwen4 35B-A3B", "quant": "NVFP4",
                                                            "engine": "vLLM", "tps": 33.6, "spec_decode": "MTP 3"}]},
    {"slug": "m3-ultra", "title": "Mac Studio M3 Ultra", "gpus": "Apple M3 Ultra", "page_url": "https://x/",
     "results": [{"model": "Qwen4 35B-A3B", "engine": "MLX", "tps": 80}]}]}
FORUM = {"topic_list": {"topics": [
    {"id": 386125, "slug": "deepseek-v4-1-flash-1017-exl3", "created_at": "2026-10-18T10:00:00Z", "like_count": 279,
     "posts_count": 486, "views": 27865,
     "title": "DeepSeek-V4.1-Flash-1017 (EXL3 2.9bpw) on 2x DGX Spark with TensorFold: 57 tok/s text"},
    {"id": 392680, "slug": "mistral-5-nano-and-flash-released", "title": "Mistral 5 Nano and Flash released"},
    {"id": 392732, "slug": "cve", "title": "Detect the CVE-2026-145930 vulnerability on DGX Spark"}]}}
GITHUB = {"items": [
    {"full_name": "tonyd2wild/GLM-5.3-Flash-NVFP4-DFlash2-2x-DGX-Spark", "name": "GLM-5.3-Flash-NVFP4-DFlash2-2x-DGX-Spark",
     "description": "GLM-5.3-Flash (NVFP4) on 2x NVIDIA DGX Spark - vLLM TP2, 262K context, MTP",
     "html_url": "https://github.com/tonyd2wild/GLM-5.3-Flash-NVFP4-DFlash2-2x-DGX-Spark", "stargazers_count": 253,
     "created_at": "2026-09-30T00:00:00Z", "owner": {"login": "tonyd2wild"}},
    {"full_name": "joeynyc/spark-doctor", "name": "spark-doctor",
     "description": "Local diagnostic CLI for NVIDIA DGX Spark (GB10). Detects power caps", "stargazers_count": 166,
     "html_url": "https://github.com/joeynyc/spark-doctor", "owner": {"login": "joeynyc"}}]}


class ParserTests(unittest.TestCase):
    """Sahil 18/12: "the current recipes only really pull from Miaai-labs"."""

    def test_engine_names_are_canonical(self):
        self.assertEqual(rc.engine_of("vLLM 0.26.1 nightly, forum harness"), "vLLM")
        self.assertEqual(rc.engine_of("eugr"), "vLLM")
        self.assertEqual(rc.engine_of("llama.cpp build 7941"), "llama.cpp")
        self.assertEqual(rc.engine_of("ik_llama.cpp"), "ik_llama.cpp")
        self.assertEqual(rc.engine_of("... with TensorFold: 57 tok/s"), "TensorFold")
        self.assertIsNone(rc.engine_of("Mistral 5 Nano and Flash released"))

    def test_boxes_tell_one_spark_from_a_pair_and_one_3090_from_two(self):
        self.assertEqual(rc.box_of("1x Nvidia GB10 (unified, DGX Spark)"), ["spark"])
        self.assertEqual(rc.box_of("on 2x DGX Spark with TensorFold"), ["spark_pair"])
        self.assertEqual(rc.box_of("3x DGX Sparks"), ["more-sparks"])
        self.assertEqual(rc.box_of("2x Zotac RTX 3090"), ["rig_dual"])
        self.assertEqual(rc.box_of("RTX 3090 24GB"), ["rig_single"])
        self.assertEqual(rc.box_of("RTX PRO 6000"), ["other-hw"])

    def test_rigbase_keeps_our_hardware_with_speed_engine_and_source(self):
        got = rc.rigbase(RIGBASE)
        self.assertEqual(len(got), 2)  # the Mac build is not our hardware
        spark = next(i for i in got if i["boxes"] == ["spark"])
        self.assertEqual((spark["family"], spark["engine"], spark["tok_s"], spark["spec"]),
                         ("qwen4-35b-a3b", "vLLM", 33.6, "MTP 3"))
        self.assertEqual(spark["source_url"], "https://doesitrunlocal.com/x")
        rig = next(i for i in got if i["boxes"] == ["rig_dual"])
        self.assertTrue(rig["fits_us"] and rig["unverified"])

    def test_sparkbench_rows_carry_engine_speed_and_agent_scores(self):
        got = rc.sparkbench(SPARKBENCH_ROW)
        self.assertEqual([i["engine"] for i in got], ["vLLM", "llama.cpp"])
        o = got[0]
        self.assertEqual((o["tok_s"], o["quant"], o["spec"], o["boxes"]), (70.8, "NVFP4", "MTP · n1", ["spark"]))
        self.assertIn("SWE 79.0%", o["note"])
        self.assertEqual(got[1]["family"], "qwen4-35b-a3b")

    def test_gpuwerk_reads_tables_that_name_a_model_and_an_engine(self):
        got = rc.gpuwerk(GPUWERK)
        self.assertEqual(len(got), 1)
        g = got[0]
        self.assertEqual((g["family"], g["engine"], g["tok_s"], g["created_at"], g["quant"]),
                         ("gpt-oss-120b", "llama.cpp", 58.7, "2026-02-05", "MXFP4"))
        self.assertTrue(g["source_url"].startswith("https://github.com/ggml-org/llama.cpp"))

    def test_forum_posts_count_only_when_they_name_an_engine_speed_or_quant(self):
        got = rc.nvidia_forum(FORUM)
        self.assertEqual(len(got), 1)
        f = got[0]
        self.assertEqual((f["engine"], f["tok_s"], f["boxes"], f["family"]),
                         ("TensorFold", 57.0, ["spark_pair"], "deepseek-v4-1-flash-1017"))
        self.assertEqual(f["url"], "https://forums.developer.nvidia.com/t/deepseek-v4-1-flash-1017-exl3/386125")

    def test_github_search_keeps_recipes_and_drops_spark_tools(self):
        got = rc.github_repos(GITHUB)
        self.assertEqual([i["title"] for i in got], ["tonyd2wild/GLM-5.3-Flash-NVFP4-DFlash2-2x-DGX-Spark"])
        self.assertEqual((got[0]["engine"], got[0]["boxes"], got[0]["stars"]), ("vLLM", ["spark_pair"], 253))

    def test_messy_values_are_cleaned(self):
        self.assertEqual(rc._speed("12-14"), 12.0)
        self.assertIsNone(rc._engine("not stated"))
        self.assertIsNone(rc.engine_of("GLM-5.3 EXL3 2.75-bit"))  # a file format, not an engine
        self.assertEqual(rc._title_family("DeepSeek V4.1 Flash 1214 EXL3 3.07 bpw on 2x DGX Spark with warpgrid"),
                         "deepseek-v4-1-flash-1214")
        self.assertIsNone(rc._title_family("New Deepseek recipe"))

    def test_engine_names_lose_their_setup_notes(self):
        self.assertEqual(rc._engine("OpenJet megakernel (MTP, 4 drafts)"), "OpenJet")
        self.assertEqual(rc._engine("NVIDIA NIM 2.0.9, 128K ctx, 1 user"), "NVIDIA NIM")
        self.assertEqual(rc._engine("QEngine 1.3.2 (own collectives, P2P over NVLink), MTP head"), "QEngine")
        self.assertEqual(rc._engine("Brand New Engine 2.1 (TP2)"), "Brand New Engine")
        self.assertEqual(rc._engine("chonkengine-serve TP2 over RoCEv2, B=1"), "chonkengine")

    def test_quant_labels_and_their_bit_widths(self):
        self.assertEqual(rc.quant_of("Qwen4 35B-A3B GSQ-RCO IQ2_S, MTP"), "IQ2_S")
        self.assertEqual(rc.quant_of("DeepSeek V4.1 Flash EXL3 3.07 bpw on 2x DGX Spark"), "EXL3 3.07 bpw")
        self.assertIsNone(rc.quant_of("Mistral 5 Nano and Flash released"))
        bits = {"NVFP4": 4.5, "IQ2_S": 2.5, "Q4_K_M": 4.8, "EXL3 2.5 bpw (mul1) + FP8 KV + DFlash2": 2.5,
                "FP8 (Qwen official) + FP8 KV": 8.0, "AutoRound W4A16": 4.25, "MXFP4": 4.25, "NVFP4 + DFlash2": 4.5,
                "UD-Q3_K_XL": None}
        for label, want in bits.items():
            self.assertEqual(rc.quant_bits(label), want, label)

    def test_structured_benchmarks_are_measured_and_free_text_is_a_claim(self):
        self.assertTrue(all(i["measured"] for i in rc.rigbase(RIGBASE) + rc.sparkbench(SPARKBENCH_ROW) + rc.gpuwerk(GPUWERK)))
        self.assertFalse(any(i["measured"] for i in rc.nvidia_forum(FORUM) + rc.github_repos(GITHUB)))

    def test_boxes_from_the_audit_are_filed_correctly(self):
        """Audit 18/12: multi-card rigs and a laptop chip were filed as our hardware."""
        self.assertEqual(rc.box_of("6x RTX 3090 24 GB"), ["more-3090s"])
        self.assertEqual(rc.box_of("4x RTX 3090"), ["more-3090s"])
        self.assertEqual(rc.box_of("Microsoft Surface Laptop Ultra (RTX Spark N1X)"), ["other-hw"])
        self.assertEqual(rc.box_of("Nvidia RTX Spark N1X, 6,144-core Blackwell GPU (unified)"), ["other-hw"])
        self.assertEqual(rc.box_of("1x Nvidia GB10 (unified, DGX Spark)"), ["spark"])

    def test_a_mixed_rig_is_filed_by_the_card_each_result_names(self):
        build = {"slug": "epyc", "title": "EPYC 7532 workstation", "page_url": "https://getrigbase.com/builds/epyc/",
                 "gpus": "RTX Pro 6000 Blackwell (96 GB) + RTX 3090 Ti (24 GB); each test used one card",
                 "results": [{"model": "Qwen3.8 27B", "engine": "llama.cpp (3cf03257), RTX Pro 6000", "tps": 102.9},
                             {"model": "Qwen3.8 27B", "engine": "llama.cpp (3cf03257), RTX 3090 Ti", "tps": 44.0}]}
        got = {i["tok_s"]: i for i in rc.rigbase({"builds": [build]})}
        self.assertEqual(set(got), {44.0})  # the RTX Pro 6000 result is not our hardware
        self.assertEqual((got[44.0]["boxes"], got[44.0]["gpu"]), (["rig_single"], "RTX 3090 Ti"))

    def test_conditions_behind_a_speed_are_kept(self):
        c = rc.conditions("TensorFold Zig, 1 stream", how="bench/ab_bench.py run", context="8 streams x 262,144 (fixed per stream)")
        self.assertEqual((c["concurrency"], c["served_context"]), ("1", 262144))
        c = rc.conditions("OpenJet megakernel (MTP, 4 drafts)", quant="Q4_K_M (unsloth), greedy code prompt")
        self.assertEqual((c["concurrency"], c["prompt"]), (None, "code"))
        c = rc.conditions("vLLM (patched)", context="~55-token prompt")
        self.assertEqual((c["prompt"], c["test_context"]), ("short", 55))
        c = rc.conditions("llama.cpp", how="llama-bench tg128, mean of 3 runs", context="4k tokens")
        self.assertEqual((c["concurrency"], c["test_context"]), ("1", 4096))
        c = rc.conditions("patched vLLM (qwen38-flash-dgx), 128K ctx, 1 user")
        self.assertEqual((c["concurrency"], c["served_context"]), ("1", 131072))

    def test_gpuwerk_marks_aggregate_rows_as_not_single_stream(self):
        page = GPUWERK.replace("<td>1</td>", "<td>16, 1k tokens in, 1k out</td>", 1)
        g = rc.gpuwerk(page)[0]
        self.assertEqual((g["concurrency"], g["single_stream"]), ("16", False))
        self.assertTrue(rc.gpuwerk(GPUWERK)[0]["single_stream"])

    def test_many_at_once_figures_are_read(self):
        self.assertEqual(rc.aggregates("Mean of 3 single-stream runs. 4 streams: 115.6 tok/s aggregate (29.2-30.4 each)."),
                         [{"streams": 4, "tok_s": 115.6}])
        self.assertEqual(rc.aggregates("one stream. Peak throughput 233.2 tok/s ×16 streams. sparkDash prose probe"),
                         [{"streams": 16, "tok_s": 233.2}])
        self.assertEqual(rc.aggregates("single stream only"), [])

    def test_fetch_source_routes_each_kind_to_its_parser(self):
        fetch = FakeFetch()
        fetch.json_routes["getrigbase.com/data/builds.json"] = RIGBASE
        fetch.text_routes["sparkbench.dev"] = SPARKBENCH_ROW
        fetch.json_routes["api.github.com/search/repositories"] = GITHUB
        since = datetime(2026, 12, 11, tzinfo=timezone.utc)
        got = {k: rc.fetch_source(fetch, {"kind": k, "queries": ["topic:dgx-spark"]}, since)
               for k in ("rigbase", "sparkbench", "github")}
        self.assertEqual({k: len(v) for k, v in got.items()}, {"rigbase": 2, "sparkbench": 2, "github": 1})
        self.assertTrue(any("pushed:>=2026-12-11" in u for u in fetch.calls))  # only repos active in the window
        with self.assertRaises(Exception):  # no route here; the pipeline records it as a failed source
            rc.fetch_source(fetch, {"kind": "gpuwerk"}, since)
        with self.assertRaises(ValueError):
            rc.fetch_source(fetch, {"kind": "carrier-pigeon"}, since)
        json.dumps(got)


if __name__ == "__main__":
    unittest.main()
