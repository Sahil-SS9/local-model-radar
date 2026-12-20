import unittest

from model_radar.sort import classify_model
from tests.helpers import real_config

CFG, SLOTS, WATCH = real_config()


def model(**kw):
    base = {"key": "hf:" + kw.get("id", "x/y"), "kind": "model", "id": "x/y", "author": "x", "pipeline_tag": "text-generation",
            "tags": [], "licence": "apache-2.0", "params": None, "likes": 0, "downloads": 0, "gated": False,
            "base_models": [], "base_relation": None, "custom_code": False}
    base.update(kw)
    base["author"] = base["id"].split("/")[0]
    return base


def run(item, **kw):
    return classify_model(item, CFG, SLOTS, WATCH, **kw)


class SortTests(unittest.TestCase):
    def test_new_lab_release_that_fits_is_an_alert(self):
        r = run(model(id="Qwen/Qwen4-14B", params=14_000_000_000))
        self.assertEqual(r["disposition"], "alert")
        self.assertIn("rig-main", r["slots"])
        self.assertIn("swarm", r["slots"])

    def test_trusted_quant_of_incumbent_is_worth_testing_with_best_fit_per_box(self):
        variants = {"variants": [{"label": "UD-Q4_K_XL", "gb": 21.0}, {"label": "Q3_K_M", "gb": 16.5},
                                 {"label": "BF16", "gb": 70.0}], "has_safe": False, "has_pickle": False, "has_gguf": True}
        r = run(model(id="unsloth/Qwen4-35B-A3B-GGUF", pipeline_tag="image-text-to-text",
                      base_models=["Qwen/Qwen4-35B-A3B"], base_relation="quantized", likes=40), variants=variants)
        self.assertEqual(r["disposition"], "test")
        self.assertEqual(r["fit"]["rig_single"], "Q3_K_M (16.5 GB)")
        self.assertEqual(r["fit"]["spark"], "BF16 (70.0 GB)")
        self.assertIn("swarm", r["slots"])

    def test_pickle_only_repo_is_never_worth_testing(self):
        variants = {"variants": [], "has_safe": False, "has_pickle": True, "has_gguf": False}
        r = run(model(id="unsloth/Qwen4-35B-A3B-pickled", params=35_000_000_000, base_models=["Qwen/Qwen4-35B-A3B"],
                      base_relation="quantized", likes=40), variants=variants)
        self.assertEqual(r["disposition"], "watch")
        self.assertIn("pickle-only", r["flags"])

    def test_non_commercial_voice_model_is_ignored(self):
        r = run(model(id="fishaudio/voice-x", pipeline_tag="text-to-speech", licence="cc-by-nc-sa-4.0",
                      params=500_000_000))
        self.assertEqual(r["disposition"], "ignore")
        self.assertTrue(any("licence" in x for x in r["reasons"]))

    def test_param_count_far_above_base_is_flagged(self):
        r = run(model(id="ukisai/Swift-Qwen4-35B-A3B", params=56_800_000_000, base_models=["Qwen/Qwen4-35B-A3B"],
                      base_relation="finetune", likes=600),
                base_params={"Qwen/Qwen4-35B-A3B": 35_000_000_000})
        self.assertIn("param-mismatch", r["flags"])
        self.assertEqual(r["disposition"], "watch")

    def test_base_pretrain_checkpoint_is_ignored(self):
        r = run(model(id="thinkingmachines/Inkling-2-Mini-Base", params=26_000_000_000))
        self.assertEqual(r["disposition"], "ignore")

    def test_task_without_a_slot_is_ignored(self):
        r = run(model(id="ACE-Music/ACE-Music-V1-Flash", pipeline_tag="text-to-audio", params=2_000_000_000))
        self.assertEqual(r["disposition"], "ignore")

    def test_model_that_only_fits_both_sparks_is_watched(self):
        r = run(model(id="deepseek-ai/Big-300B", params=300_000_000_000))
        self.assertEqual(r["disposition"], "watch")
        self.assertEqual(r["slots"], ["pair"])

    def test_low_signal_stranger_is_ignored(self):
        r = run(model(id="nobody/Some-7B-merge", params=7_000_000_000, likes=1, downloads=10))
        self.assertEqual(r["disposition"], "ignore")

    def test_stranger_variant_of_current_model_needs_real_traction(self):
        quiet = run(model(id="someone/Qwen4-35B-A3B-tune", params=35_000_000_000, base_models=["Qwen/Qwen4-35B-A3B"],
                          base_relation="finetune", likes=6))
        popular = run(model(id="someone/Qwen4-35B-A3B-tune2", params=35_000_000_000, base_models=["Qwen/Qwen4-35B-A3B"],
                            base_relation="finetune", likes=25))
        self.assertEqual(quiet["disposition"], "ignore")
        self.assertEqual(popular["disposition"], "test")

    def test_downloads_without_likes_are_not_traction(self):
        r = run(model(id="Bozo/Huihui-Qwen4-35B-A3B-abliterated-GGUF", params=35_000_000_000,
                      base_models=["Qwen/Qwen4-35B-A3B"], base_relation="quantized", likes=0, downloads=1764))
        self.assertEqual(r["disposition"], "ignore")

    def test_quantiser_upload_of_other_model_needs_traction(self):
        quiet = run(model(id="bartowski/Random-12B-GGUF", params=12_000_000_000, base_models=["foo/Random-12B"],
                          base_relation="quantized", likes=3, downloads=50))
        hot = run(model(id="bartowski/Hot-12B-GGUF", params=12_000_000_000, base_models=["foo/Hot-12B"],
                        base_relation="quantized", likes=50))
        self.assertEqual(quiet["disposition"], "ignore")
        self.assertEqual(hot["disposition"], "watch")

    def test_llm_of_unknown_size_gets_no_slots_and_at_most_watch(self):
        r = run(model(id="Qwen/Mystery-Model", params=None, likes=500))
        self.assertEqual(r["slots"], [])
        self.assertIn("size-unknown", r["flags"])
        self.assertEqual(r["disposition"], "watch")

    def test_known_file_sizes_clear_the_size_unknown_flag(self):
        variants = {"variants": [{"label": "Q4_K_M", "gb": 5.0}], "has_safe": False, "has_pickle": False, "has_gguf": True}
        r = run(model(id="Qwen/Mystery-GGUF", params=None, base_models=["Qwen/Mystery"], base_relation="quantized",
                      likes=500), variants=variants)
        self.assertNotIn("size-unknown", r["flags"])
        self.assertIn("rig-main", r["slots"])

    def test_formats_our_engines_do_not_serve_are_ignored(self):
        bnb = run(model(id="unsloth/Qwen4-35B-A3B-unsloth-bnb-4bit", params=35_000_000_000,
                        base_models=["Qwen/Qwen4-35B-A3B"], base_relation="quantized", likes=50))
        mlx = run(model(id="mlx-community/Qwen4-35B-A3B-4bit", tags=["mlx"], params=35_000_000_000,
                        base_models=["Qwen/Qwen4-35B-A3B"], base_relation="quantized", likes=50))
        self.assertEqual(bnb["disposition"], "ignore")
        self.assertEqual(mlx["disposition"], "ignore")

    def _board(self):
        from model_radar.scores import Scoreboard
        recs = []
        for src in ("aa", "blm"):
            for purpose in ("agentic", "coding", "overall"):
                recs += [{"source": src, "purpose": purpose, "name": "Qwen4 35B A3B", "value": 70, "lower_better": False},
                         {"source": src, "purpose": purpose, "name": "Hy4 Flash", "value": 50, "lower_better": False},
                         {"source": src, "purpose": purpose, "name": "GLM-5.3-Flash", "value": 65, "lower_better": False},
                         {"source": src, "purpose": purpose, "name": "Top Model", "value": 100, "lower_better": False}]
        return Scoreboard(recs, min_sources=2, dispute_points=10.0)

    def test_model_beaten_in_every_slot_it_fits_is_dropped(self):
        r = run(model(id="tencent/Hy4-Flash", params=120_000_000_000, likes=900), scoreboard=self._board())
        self.assertEqual(r["disposition"], "ignore")
        self.assertTrue(any("outclassed" in x for x in r["reasons"]))

    def test_one_source_far_behind_is_dropped_and_labelled(self):
        from model_radar.scores import Scoreboard
        recs = [{"source": "blm", "purpose": p, "name": n, "value": v, "lower_better": False}
                for p in ("overall", "coding", "agentic") for n, v in (("Qwen4 35B A3B", 70), ("GLM-5.3-Flash", 68),
                                                                     ("Hy4 Flash", 45), ("Top", 100))]
        r = run(model(id="tencent/Hy4-Flash", params=120_000_000_000, likes=900),
                scoreboard=Scoreboard(recs, min_sources=2, dispute_points=10.0))
        self.assertEqual(r["disposition"], "ignore")
        self.assertIn("dropped-on-one-source", r["flags"])

    def test_quant_repo_packed_param_count_is_not_its_size(self):
        # EXL3/GPTQ/NVFP4 repos report packed tensor counts: 8.7B here for a 35B model.
        item = model(id="Fooly-AI/Quartz-Qwen4-35B-A3B-EXL3-3.35bpw", params=8_726_634_112,
                     base_models=["Qwen/Qwen4-35B-A3B"], base_relation="quantized")
        for kw in ({}, {"base_params": {"Qwen/Qwen4-35B-A3B": 35_100_000_000}}):
            r = run(item, **kw)
            self.assertNotIn("decision", r["fit"])
            self.assertNotIn("decision", r["slots"])

    def test_component_of_current_model_is_capped_and_not_judged_as_the_model(self):
        from model_radar.scores import Scoreboard
        recs = [{"source": s, "purpose": p, "name": n, "value": v, "lower_better": False}
                for s in ("aa", "blm") for p in ("instruction", "overall", "agentic")
                for n, v in (("GLM-5.3-Flash", 90), ("Top", 100))]
        item = model(id="fan/GLM-5.3-Flash-Vision-Encoder-GGUF", base_models=["zai-org/GLM-5.3-Flash"],
                     base_relation="quantized", likes=50)
        r = run(item, variants={"has_gguf": True, "variants": [{"label": "gguf", "gb": 1.1}]},
                scoreboard=Scoreboard(recs, min_sources=2, dispute_points=10.0))
        self.assertIn("partial-model", r["flags"])
        self.assertEqual(r["disposition"], "watch")
        self.assertIsNone(r["benchmark"]["family"])

    def test_unscored_model_is_capped_at_watch_when_benchmarks_are_on(self):
        r = run(model(id="Qwen/Qwen4-14B", params=14_000_000_000), scoreboard=self._board())
        self.assertEqual(r["disposition"], "watch")
        self.assertIn("no-benchmark", r["flags"])

    def test_proven_recipe_beats_size_maths(self):
        item = model(id="deepseek-ai/DeepSeek-V4.1-Flash-1214", params=763_000_000_000)
        self.assertEqual(run(item)["slots"], [])
        r = run(item, proven={"deepseek-v4-1-flash-1214": {"spark"}})
        self.assertIn("swarm", r["slots"])
        self.assertIn("published recipe", r["fit"]["spark"])

    def test_a_recipe_at_low_bits_proves_it_runs_but_not_at_full_quality(self):
        """Audit 18/12: a 763B model 'fitted' one Spark on a 1.55-bit recipe and became Spark 1's best option."""
        item = model(id="deepseek-ai/DeepSeek-V4.1-Flash-1214", params=763_000_000_000)
        proof = {"deepseek-v4-1-flash-1214": {"spark": [{"bits": 1.55, "offload": False, "tok_s": 34.0,
                                                          "url": "https://getrigbase.com/builds/x/"}]}}
        r = run(item, proven=proof)
        self.assertIn("swarm", r["slots"])  # it does run there
        self.assertIn("1.55 bits", r["fit"]["spark"])
        self.assertIn("below the quality floor", r["fit"]["spark"])
        self.assertIn("low-bit-fit:spark", r["flags"])

    def test_a_recipe_without_stated_bits_is_judged_by_the_most_bits_that_fit(self):
        item = model(id="deepseek-ai/DeepSeek-V4.1-Flash-1214", params=763_000_000_000)
        r = run(item, proven={"deepseek-v4-1-flash-1214": {"spark": [{"bits": None, "offload": False}]}})
        self.assertIn("at most ~0.9 bits", r["fit"]["spark"])  # 90 GB of room for 763B weights
        self.assertIn("low-bit-fit:spark", r["flags"])

    def test_a_recipe_at_good_bits_is_a_full_fit(self):
        item = model(id="zai-org/GLM-5.3-Flash")  # size unknown, so only the recipe can place it
        r = run(item, proven={"glm-5-3-flash": {"spark": [{"bits": 4.5, "offload": False}]}})
        self.assertEqual(r["fit"]["spark"], "published recipe at 4.5 bits")
        self.assertFalse(any(f.startswith("low-bit-fit") for f in r["flags"]))

    def test_a_recipe_that_offloads_experts_to_system_ram_says_so(self):
        item = model(id="Qwen/Qwen4-35B-A3B", params=56_800_000_000)
        r = run(item, proven={"qwen4-35b-a3b": {"rig_single": [{"bits": 4.8, "offload": True, "tok_s": 31.0}]}})
        self.assertIn("experts in system RAM", r["fit"]["rig_single"])
        self.assertIn("offload-fit:rig_single", r["flags"])

    def test_recipe_proven_spark_fit_drops_redundant_pair_slot(self):
        item = model(id="deepseek-ai/Big-300B", params=300_000_000_000)
        self.assertEqual(run(item)["slots"], ["pair"])
        r = run(item, proven={"big-300b": {"spark"}})
        self.assertNotIn("pair", r["slots"])
        self.assertNotIn("spark_pair", r["fit"])

    def test_low_bit_fits_count_only_when_quality_holds(self):
        mid = run(model(id="Qwen/Mid-60B", params=60_000_000_000))
        big = run(model(id="Qwen/Big-250B", params=250_000_000_000))
        self.assertNotIn("rig_single", mid["fit"])
        self.assertIn("spark", big["fit"])

    def test_small_lab_embedding_model_alerts_embeddings_slot(self):
        r = run(model(id="Qwen/Qwen4-Embedding-0.6B", pipeline_tag="feature-extraction", params=600_000_000))
        self.assertEqual(r["disposition"], "alert")
        self.assertEqual(r["slots"], ["embeddings"])
