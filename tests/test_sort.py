import copy
import unittest

from model_radar.sort import classify_model
from tests.helpers import real_config

CFG, SLOTS, WATCH = real_config()
# The creators list ships empty (it is the user's own choice); these tests need one creator on it.
WATCH = dict(WATCH, hf_creators=["AtomicChat"])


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
    def test_new_lab_release_under_the_traction_threshold_is_watched(self):
        """G4: a watched lab release needs >=100 likes (or a qualifying win) to fast-forward; below that it is watch."""
        r = run(model(id="Qwen/Qwen4-14B", params=14_000_000_000))
        self.assertEqual(r["disposition"], "watch")
        self.assertIn("rig-main", r["slots"])
        self.assertIn("swarm", r["slots"])

    def test_new_lab_release_with_traction_is_worth_testing_never_alert_without_a_confirmed_win(self):
        """G1/G4: a no-score lab release is at most test; only a confirmed independent win retains an alert."""
        r = run(model(id="Qwen/Qwen4-14B", params=14_000_000_000, likes=300))
        self.assertEqual(r["disposition"], "test")
        self.assertIn("reputation", r["flags"])

    def test_trusted_quant_of_incumbent_is_worth_testing_with_best_fit_per_box(self):
        variants = {"variants": [{"label": "UD-Q4_K_XL", "gb": 21.0}, {"label": "Q3_K_M", "gb": 16.5},
                                 {"label": "BF16", "gb": 70.0}], "has_safe": False, "has_pickle": False, "has_gguf": True}
        r = run(model(id="unsloth/Qwen4-35B-A3B-GGUF", pipeline_tag="image-text-to-text",
                      base_models=["Qwen/Qwen4-35B-A3B"], base_relation="quantized", likes=40), variants=variants)
        self.assertEqual(r["disposition"], "watch")  # G1: same family is not a win; ordinary variants stay discoverable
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
        self.assertEqual(popular["disposition"], "watch")  # G1: a same-family variant is no longer an automatic test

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
        r = run(model(id="someone/Some-14B", params=14_000_000_000, likes=30), scoreboard=self._board())
        self.assertEqual(r["disposition"], "watch")
        self.assertIn("no-benchmark", r["flags"])

    def test_unscored_lab_release_with_traction_is_worth_testing_with_benchmarks_on(self):
        r = run(model(id="Qwen/Qwen4-14B", params=14_000_000_000, likes=300), scoreboard=self._board())
        self.assertEqual(r["disposition"], "test")
        self.assertIn("reputation", r["flags"])
        self.assertIn("no-benchmark", r["flags"])

    def test_a_community_creator_is_a_discovery_signal_only(self):
        """G4: creators and trusted referrals are discovery signals, not an unconditional test."""
        r = run(model(id="AtomicChat/New-30B-Uncensored", params=30_000_000_000, likes=5, downloads=50))
        self.assertEqual(r["disposition"], "watch")

    def test_strong_traction_fast_forwards_an_unknown_creator(self):
        """G4: strong traction = >=500 likes OR (>=100,000 downloads AND >=200 likes)."""
        r = run(model(id="someone/New-30B", params=30_000_000_000, likes=600, downloads=500))
        self.assertEqual(r["disposition"], "test")
        self.assertIn("traction", r["flags"])

    def test_traction_boundaries(self):
        at = run(model(id="someone/New-30B", params=30_000_000_000, likes=500, downloads=10))
        under = run(model(id="someone/New-30B", params=30_000_000_000, likes=499, downloads=10))
        dl_at = run(model(id="someone/New-30B", params=30_000_000_000, likes=200, downloads=100000))
        dl_under = run(model(id="someone/New-30B", params=30_000_000_000, likes=199, downloads=100000))
        dl_alone = run(model(id="someone/New-30B", params=30_000_000_000, likes=5, downloads=200000))
        self.assertEqual(at["disposition"], "test")
        self.assertEqual(under["disposition"], "watch")
        self.assertEqual(dl_at["disposition"], "test")
        self.assertEqual(dl_under["disposition"], "watch")
        self.assertEqual(dl_alone["disposition"], "watch")  # ordinary watch: 200k downloads with 5 likes

    def test_small_traction_stays_on_watch(self):
        r = run(model(id="someone/New-30B", params=30_000_000_000, likes=30, downloads=200))
        self.assertEqual(r["disposition"], "watch")
        self.assertNotIn("traction", r["flags"])

    def test_strong_traction_unscored_model_keeps_worth_testing_with_benchmarks_on(self):
        r = run(model(id="someone/New-30B", params=30_000_000_000, likes=600, downloads=500),
                scoreboard=self._board())
        self.assertEqual(r["disposition"], "test")
        self.assertIn("traction", r["flags"])
        self.assertIn("no-benchmark", r["flags"])

    def test_allow_listed_model_behind_on_benchmarks_is_still_dropped(self):
        recs = []
        for src in ("aa", "blm"):
            for purpose in ("agentic", "coding", "overall"):
                recs += [{"source": src, "purpose": purpose, "name": n, "value": v, "lower_better": False}
                         for n, v in (("Qwen4 35B A3B", 70), ("GLM-5.3-Flash", 65), ("Qwen3.8-27B", 70),
                                      ("Darwin-36B-Opus", 70), ("New 30B", 40))]
        from model_radar.scores import Scoreboard
        board = Scoreboard(recs, min_sources=2, dispute_points=10.0)
        r = run(model(id="AtomicChat/New-30B-Uncensored", params=30_000_000_000, likes=5, downloads=50),
                scoreboard=board)
        self.assertEqual(r["disposition"], "ignore")
        self.assertIn("outclassed", r["flags"])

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

    def test_small_lab_embedding_model_is_watched_under_the_traction_threshold(self):
        r = run(model(id="Qwen/Qwen4-Embedding-0.6B", pipeline_tag="feature-extraction", params=600_000_000))
        self.assertEqual(r["disposition"], "watch")
        self.assertEqual(r["slots"], ["embeddings"])

    def _one_source_board(self, new_value, sources=("blm",)):
        from model_radar.scores import Scoreboard
        recs = []
        for src in ("aa", "blm"):
            for purpose in ("agentic", "coding", "overall"):
                recs += [{"source": src, "purpose": purpose, "name": "Qwen4 35B A3B", "value": 70,
                          "lower_better": False},
                         {"source": src, "purpose": purpose, "name": "GLM-5.3-Flash", "value": 65,
                          "lower_better": False}]
        for src in sources:
            for purpose in ("agentic", "coding", "overall"):
                recs.append({"source": src, "purpose": purpose, "name": "New 30B", "value": new_value,
                             "lower_better": False})
        return Scoreboard(recs, min_sources=2, dispute_points=10.0)

    def test_one_source_ahead_is_worth_testing_and_marked_one_source(self):
        r = run(model(id="someone/New-30B", params=30_000_000_000, likes=500),
                scoreboard=self._one_source_board(85))
        self.assertEqual(r["disposition"], "test")
        self.assertIn("one-source", r["flags"])
        self.assertNotIn("confirmed", r["flags"])

    def test_two_sources_agreeing_marks_a_confirmed_win(self):
        r = run(model(id="someone/New-30B", params=30_000_000_000, likes=500),
                scoreboard=self._one_source_board(85, ("aa", "blm")))
        self.assertEqual(r["disposition"], "test")
        self.assertIn("confirmed", r["flags"])
        self.assertNotIn("one-source", r["flags"])



    def test_a_winning_reason_leads_with_the_slot_incumbent_margin_and_source(self):
        """R4: the first reason names the winning slot, the model it beats, the margin and the source."""
        r = run(model(id="someone/New-30B", params=30_000_000_000, likes=30), scoreboard=self._one_source_board(90))
        self.assertIn("Qwen4-35B-A3B", r["reasons"][0])
        self.assertRegex(r["reasons"][0], r"\d+ points ahead")
        self.assertIn("one independent source", r["reasons"][0])
        self.assertIn(next(s for s in SLOTS if s["id"] == "swarm")["label"], r["reasons"][0])



    def test_the_result_carries_one_headline_why_chosen_in_the_grader(self):
        """R5: why = win reason; else reputation/traction reason; queue/other-build set by the budget."""
        win = run(model(id="someone/New-30B", params=30_000_000_000, likes=30), scoreboard=self._one_source_board(90))
        self.assertTrue(win["why"].startswith("about 20 points ahead"))
        self.assertEqual(win["why"], win["reasons"][0])
        soft = run(model(id="someone/New-30B", params=30_000_000_000, likes=600))
        self.assertIn("strong traction", soft["why"])


class MeasuredQualityTests(unittest.TestCase):
    """R1 G3: a measured top-1 applies only to its exact build and quant; otherwise the prior is an estimate."""

    def _cfg(self, claims):
        cfg = copy.deepcopy(CFG)
        cfg["quality_claims"] = claims
        return cfg

    def _claim(self, build="x/New-Forty", bits=1.75, value=0.9717, metric="top1_agreement"):
        return {"build": build, "metric": metric, "value": value, "bits": bits, "bits_effective": bits}

    def test_measured_top1_clears_a_low_bit_recipe_only_for_its_exact_build(self):
        item = model(id="x/New-Forty")
        proof = {"new-forty": {"spark": [{"bits": 1.75, "offload": False, "tok_s": 34.0}]}}
        prior = classify_model(item, CFG, SLOTS, WATCH, proven=proof)
        self.assertIn("low-bit-fit:spark", prior["flags"])
        measured = classify_model(item, self._cfg([self._claim()]), SLOTS, WATCH, proven=proof)
        self.assertNotIn("low-bit-fit:spark", measured["flags"])
        self.assertNotIn("below the quality floor", measured["fit"]["spark"])
        other = classify_model(item, self._cfg([self._claim(build="x/Other-Forty")]), SLOTS, WATCH, proven=proof)
        self.assertIn("low-bit-fit:spark", other["flags"])

    def test_a_low_measured_top1_still_fails_the_floor(self):
        item = model(id="x/New-Forty")
        proof = {"new-forty": {"spark": [{"bits": 1.75, "offload": False, "tok_s": 34.0}]}}
        r = classify_model(item, self._cfg([self._claim(value=0.93)]), SLOTS, WATCH, proven=proof)
        self.assertIn("low-bit-fit:spark", r["flags"])

    def test_a_nearby_quant_another_metric_or_an_invalid_value_does_not_count(self):
        item = model(id="x/New-Forty")
        proof = {"new-forty": {"spark": [{"bits": 1.75, "offload": False, "tok_s": 34.0}]}}
        nearby = classify_model(item, self._cfg([self._claim(bits=1.85)]), SLOTS, WATCH, proven=proof)
        kl = classify_model(item, self._cfg([self._claim(metric="kl")]), SLOTS, WATCH, proven=proof)
        invalid = classify_model(item, self._cfg([self._claim(value=1.2)]), SLOTS, WATCH, proven=proof)
        for r in (nearby, kl, invalid):
            self.assertIn("low-bit-fit:spark", r["flags"])

    def test_measured_top1_opens_a_low_bit_fit_on_the_size_ladder(self):
        """A 300B model fits one Spark only at 2 bits: the prior refuses (0.95 < 0.97); a measured 97.5% top-1
        for this exact build lets it through."""
        item = model(id="x/Big-300B", params=300_000_000_000)
        self.assertNotIn("spark", run(item)["fit"])
        r = classify_model(item, self._cfg([self._claim(build="x/Big-300B", bits=2.0, value=0.975)]), SLOTS, WATCH)
        self.assertIn("spark", r["fit"])
        self.assertNotIn("low-bit-fit:spark", r["flags"])

    def test_the_actual_recipe_is_evaluated_even_when_a_size_estimate_exists(self):
        item = model(id="x/Mid-60B", params=60_000_000_000)
        self.assertIn("~6-bit est", run(item)["fit"]["spark"])
        r = run(item, proven={"mid-60b": {"spark": [{"bits": 3.5, "offload": False, "tok_s": 40.0}]}})
        self.assertEqual(r["fit"]["spark"], "published recipe at 3.5 bits")


class DiscoveryThresholdTests(unittest.TestCase):
    """R1 G4: thresholds live in radar.json; exact publisher ids; a comparison blocks the fast-forward."""

    def _board(self, value):
        from model_radar.scores import Scoreboard
        recs = []
        for src in ("aa", "blm"):
            for purpose in ("agentic", "coding", "overall", "reasoning", "long_context", "instruction"):
                for n in ("Qwen4 35B A3B", "GLM-5.3-Flash", "Qwen3.8-27B", "Darwin-36B-Opus"):
                    recs.append({"source": src, "purpose": purpose, "name": n, "value": 70, "lower_better": False})
                recs.append({"source": src, "purpose": purpose, "name": "New 30B", "value": value,
                             "lower_better": False})
        return Scoreboard(recs, min_sources=2, dispute_points=10.0)

    def test_lab_release_boundary_is_100_likes(self):
        at = run(model(id="Qwen/Qwen4-14B", params=14_000_000_000, likes=100))
        under = run(model(id="Qwen/Qwen4-14B", params=14_000_000_000, likes=99))
        self.assertEqual(at["disposition"], "test")
        self.assertIn("reputation", at["flags"])
        self.assertEqual(under["disposition"], "watch")

    def test_quantiser_threshold_needs_both_likes_and_downloads(self):
        at = run(model(id="unsloth/Hot-12B-GGUF", params=12_000_000_000, base_models=["foo/Hot-12B"],
                       base_relation="quantized", likes=200, downloads=10000))
        low_likes = run(model(id="unsloth/Hot-12B-GGUF", params=12_000_000_000, base_models=["foo/Hot-12B"],
                              base_relation="quantized", likes=199, downloads=20000))
        low_downloads = run(model(id="unsloth/Hot-12B-GGUF", params=12_000_000_000, base_models=["foo/Hot-12B"],
                                  base_relation="quantized", likes=300, downloads=9999))
        self.assertEqual(at["disposition"], "test")
        self.assertIn("reputation", at["flags"])
        self.assertNotEqual(low_likes["disposition"], "test")
        self.assertNotEqual(low_downloads["disposition"], "test")

    def test_a_lookalike_account_is_not_the_allow_listed_creator(self):
        self.assertEqual(run(model(id="AtomicChat2/New-30B", params=30_000_000_000, likes=5,
                                   downloads=50))["disposition"], "ignore")
        self.assertEqual(run(model(id="atomicchat/New-30B", params=30_000_000_000, likes=5,
                                   downloads=50))["disposition"], "ignore")
        self.assertEqual(run(model(id="AtomicChat/New-30B", params=30_000_000_000, likes=5,
                                   downloads=50))["disposition"], "watch")

    def test_mia_ai_lab_is_named_by_its_exact_hf_publisher_id(self):
        w = real_config()[2]
        quants = [w[k] for k in w if isinstance(w[k], list) and len(k) == 13 and "unsloth" in w[k]][0]
        self.assertNotIn("MiaAI-Lab", quants)  # the Hugging Face organisation is Mia-AiLab; the old id never matches

    def test_strong_traction_with_a_par_comparison_is_not_fast_forwarded(self):
        r = run(model(id="someone/New-30B", params=30_000_000_000, likes=600), scoreboard=self._board(70))
        self.assertEqual(r["disposition"], "watch")

    def test_a_matched_loss_drops_even_with_strong_traction(self):
        r = run(model(id="someone/New-30B", params=30_000_000_000, likes=600), scoreboard=self._board(40))
        self.assertEqual(r["disposition"], "ignore")
        self.assertIn("outclassed", r["flags"])

    def test_unknown_licence_keeps_the_licence_check_flag(self):
        r = run(model(id="someone/New-30B", params=30_000_000_000, likes=30, licence=None))
        self.assertIn("licence-check", r["flags"])


class SizeUnknownLowSignalTests(unittest.TestCase):
    """21/12 rehearsal on real data: 26 ignored uploads (speech-model conversions with 0 likes) were promoted to
    watch on the daily re-check as "size unknown". An unknown size is a reason to look only when there is a signal."""

    def setUp(self):
        self.tts = next(s for s in SLOTS if s["modality"] == "tts" and s.get("base_repo"))

    def test_a_low_signal_variant_of_a_current_model_with_no_size_stays_ignored(self):
        r = run(model(id="stranger/Voice-ONNX-w8", pipeline_tag="text-to-speech", likes=0, downloads=23,
                      base_models=[self.tts["base_repo"]], base_relation="quantized"))
        self.assertEqual(r["disposition"], "ignore", r["reasons"])
        self.assertIn("low-signal variant", r["reasons"][-1])

    def test_a_low_signal_stranger_with_no_size_stays_ignored(self):
        r = run(model(id="stranger/Some-Voice", pipeline_tag="text-to-speech", likes=1, downloads=40))
        self.assertEqual(r["disposition"], "ignore", r["reasons"])

    def test_an_upload_with_traction_and_no_size_is_still_watched_for_a_look(self):
        r = run(model(id="stranger/Popular-Voice", pipeline_tag="text-to-speech", likes=60, downloads=4000))
        self.assertEqual(r["disposition"], "watch", r["reasons"])
        self.assertIn("size unknown", " ".join(r["reasons"]))


class HeldBackHeadlineTests(unittest.TestCase):
    """21/12 rehearsal on real data: uploads held on watch (uncensored builds, remote code, a comparison that shows
    no win) still led with "worth testing" in the Watching column. A held row says why it is held."""

    def board(self, new_value, sources=("blm",)):
        from model_radar.scores import Scoreboard
        recs = []
        for src in ("aa", "blm"):
            for purpose in ("agentic", "coding", "overall"):
                recs += [{"source": src, "purpose": purpose, "name": n, "value": v, "lower_better": False}
                         for n, v in (("Qwen4 35B A3B", 70), ("GLM-5.3-Flash", 65))]
        for src in sources:
            for purpose in ("agentic", "coding", "overall"):
                recs.append({"source": src, "purpose": purpose, "name": "New 30B", "value": new_value,
                             "lower_better": False})
        return Scoreboard(recs, min_sources=2, dispute_points=10.0)

    def test_an_uncensored_build_with_a_lead_says_it_is_held_and_drops_the_win_sentence(self):
        r = run(model(id="AtomicChat/New-30B-Uncensored", params=30_000_000_000, likes=700, downloads=500_000),
                scoreboard=self.board(92))
        self.assertEqual(r["disposition"], "watch", r["reasons"])
        self.assertTrue(r["why"].startswith("held on watch: "), r["why"])
        self.assertIn("uncensored", r["why"])
        self.assertEqual([x for x in r["reasons"] if "not confirmed" in x or "points ahead" in x], [])
        self.assertNotIn("one-source", r["flags"])

    def test_a_popular_build_that_needs_remote_code_says_it_is_held(self):
        r = run(model(id="stranger/New-30B", params=30_000_000_000, likes=700, downloads=500_000, custom_code=True))
        self.assertEqual(r["disposition"], "watch", r["reasons"])
        self.assertTrue(r["why"].startswith("held on watch: "), r["why"])
        self.assertIn("remote code", r["why"])

    def test_a_popular_build_with_a_comparison_that_shows_no_win_leads_with_that(self):
        r = run(model(id="stranger/New-30B", params=30_000_000_000, likes=700, downloads=500_000),
                scoreboard=self.board(66, sources=("aa", "blm")))  # level with one machine, behind another
        self.assertEqual(r["disposition"], "watch", r["reasons"])
        self.assertTrue(r["why"].startswith("a quality comparison exists"), r["why"])

    def test_a_suggested_lead_still_leads_with_the_win(self):
        r = run(model(id="stranger/New-30B", params=30_000_000_000, likes=30, downloads=2000),
                scoreboard=self.board(92))
        self.assertEqual(r["disposition"], "test", r["reasons"])
        self.assertIn("points ahead of", r["why"])
        self.assertEqual(r["why"], r["reasons"][0])

    def test_a_suggested_popular_build_still_leads_with_its_traction(self):
        r = run(model(id="stranger/New-30B", params=30_000_000_000, likes=700, downloads=500_000))
        self.assertEqual(r["disposition"], "test", r["reasons"])
        self.assertTrue(r["why"].startswith("strong traction"), r["why"])
