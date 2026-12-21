import unittest

from model_radar.scores import Scoreboard, family_key, is_partial, item_family, recipe_family, retention


def rec(source, purpose, name, value, lower_better=False):
    return {"source": source, "purpose": purpose, "name": name, "value": value, "lower_better": lower_better}


class FamilyKeyTests(unittest.TestCase):
    def test_repo_and_leaderboard_names_meet(self):
        self.assertEqual(family_key("Qwen/Qwen4-35B-A3B"), "qwen4-35b-a3b")
        self.assertEqual(family_key("Qwen4 35B A3B (High)"), "qwen4-35b-a3b")
        self.assertEqual(family_key("GLM-5.3-Flash (Max)"), "glm-5-3-flash")
        self.assertEqual(family_key("unsloth/DeepSeek-V4.1-Flash-1214-GGUF"), "deepseek-v4-1-flash-1214")
        self.assertEqual(family_key("OpenUncensored/NemoChonk-Nano-95B-A7B-Uncensored"), "nemochonk-nano-95b-a7b")

    def test_recipe_names_drop_hardware_and_engine(self):
        self.assertEqual(recipe_family("DeepSeek-V4.1-Flash-1214-One-DGX-Spark"), "deepseek-v4-1-flash-1214")
        self.assertEqual(recipe_family("GLM-5.3-Flash-DGX-Sparks-1104"), "glm-5-3-flash")
        self.assertEqual(recipe_family("Nemotron-3.5-Bolt-TensorFold-DGX-Spark"), "nemotron-3-5-bolt")
        self.assertEqual(recipe_family("Qwen3.8-27B-16gb-NVIDIA-GPUs-one-click-install"), "qwen3-8-27b")


class ScoreboardTests(unittest.TestCase):
    def board(self, records):
        return Scoreboard(records, min_sources=2, dispute_points=10.0)

    def test_two_sources_agreeing_give_a_verdict(self):
        b = self.board([rec("aa", "coding", "New 30B", 60), rec("aa", "coding", "Old 30B", 50),
                        rec("blm", "coding", "New 30B", 80), rec("blm", "coding", "Old 30B", 70),
                        rec("aa", "coding", "Leader", 100), rec("blm", "coding", "Leader", 100)])
        self.assertEqual(b.compare("new-30b", "old-30b", {"coding": 1.0})["verdict"], "beats")
        self.assertEqual(b.compare("old-30b", "new-30b", {"coding": 1.0})["verdict"], "below")

    def test_a_publisher_must_win_its_own_weighted_assessment_to_support(self):
        """R1 review fix 1: blm loses coding (-1) and wins overall (+1); at 90/10 its weighted result is
        negative, so only aa supports and the pair is not a confirmed win."""
        recs = [rec("aa", "coding", "Alpha-14B", 80), rec("aa", "coding", "Beta-14B", 60),
                rec("aa", "overall", "Alpha-14B", 61), rec("aa", "overall", "Beta-14B", 60),
                rec("blm", "coding", "Alpha-14B", 59), rec("blm", "coding", "Beta-14B", 60),
                rec("blm", "overall", "Alpha-14B", 61), rec("blm", "overall", "Beta-14B", 60)]
        v = self.board(recs).compare("alpha-14b", "beta-14b", {"coding": 0.9, "overall": 0.1}, 3.0, 15)
        self.assertEqual(v["support"], 1)
        self.assertEqual(v["verdict"], "par")

    def test_a_neutral_publisher_cannot_confirm(self):
        recs = [rec("aa", "coding", "Alpha-14B", 80), rec("aa", "coding", "Beta-14B", 60),
                rec("aa", "overall", "Alpha-14B", 61), rec("aa", "overall", "Beta-14B", 60),
                rec("blm", "coding", "Alpha-14B", 58), rec("blm", "coding", "Beta-14B", 60),
                rec("blm", "overall", "Alpha-14B", 62), rec("blm", "overall", "Beta-14B", 60)]
        v = self.board(recs).compare("alpha-14b", "beta-14b", {"coding": 0.5, "overall": 0.5}, 3.0, 15)
        self.assertEqual(v["support"], 1)  # blm: (-2 + 2) / 2 = 0 -> neutral
        self.assertNotEqual(v["verdict"], "beats")

    def test_two_genuine_winners_confirm(self):
        recs = [rec("aa", "coding", "Alpha-14B", 80), rec("aa", "coding", "Beta-14B", 60),
                rec("blm", "coding", "Alpha-14B", 78), rec("blm", "coding", "Beta-14B", 60)]
        v = self.board(recs).compare("alpha-14b", "beta-14b", {"coding": 1.0}, 3.0, 15)
        self.assertEqual(v["verdict"], "beats")
        self.assertEqual(v["support"], 2)

    def test_one_publisher_with_two_subrows_counts_once(self):
        recs = [dict(rec("aa", "coding", "Alpha-14B", 80), sub="coding"), dict(rec("aa", "coding", "Beta-14B", 60), sub="coding"),
                dict(rec("aa", "coding", "Alpha-14B", 80), sub="swe"), dict(rec("aa", "coding", "Beta-14B", 60), sub="swe")]
        v = self.board(recs).compare("alpha-14b", "beta-14b", {"coding": 1.0}, 3.0, 15)
        self.assertEqual(v["sources"], 1)
        self.assertEqual(v["verdict"], "beats-one-source")

    def test_one_source_ahead_is_a_provisional_win(self):
        """20/12: one independent source ahead is enough to be worth testing; two are needed for 'confirmed'."""
        b = self.board([rec("aa", "coding", "New 30B", 60), rec("aa", "coding", "Old 30B", 50)])
        self.assertEqual(b.compare("new-30b", "old-30b", {"coding": 1.0})["verdict"], "beats-one-source")

    def test_one_source_behind_or_par_is_not_a_win(self):
        b = self.board([rec("aa", "coding", "New 30B", 40), rec("aa", "coding", "Old 30B", 50)])
        self.assertEqual(b.compare("new-30b", "old-30b", {"coding": 1.0})["verdict"], "insufficient")
        b2 = self.board([rec("aa", "coding", "New 30B", 50), rec("aa", "coding", "Old 30B", 50)])
        self.assertEqual(b2.compare("new-30b", "old-30b", {"coding": 1.0})["verdict"], "insufficient")

    def test_sources_pointing_opposite_ways_are_disputed(self):
        b = self.board([rec("aa", "coding", "New 30B", 90), rec("aa", "coding", "Old 30B", 50),
                        rec("blm", "coding", "New 30B", 40), rec("blm", "coding", "Old 30B", 80)])
        self.assertEqual(b.compare("new-30b", "old-30b", {"coding": 1.0})["verdict"], "disputed")

    def test_one_source_far_behind_is_a_weak_drop(self):
        b = Scoreboard([rec("blm", "overall", "Hy4 Flash", 50), rec("blm", "overall", "Qwen4 35B A3B", 70),
                        rec("blm", "overall", "Top", 100)], min_sources=2, dispute_points=10.0)
        self.assertEqual(b.compare("hy4-flash", "qwen4-35b-a3b", {"overall": 1.0}, one_source_gap=15)["verdict"],
                         "below-one-source")
        self.assertEqual(b.compare("hy4-flash", "qwen4-35b-a3b", {"overall": 1.0}, one_source_gap=25)["verdict"],
                         "insufficient")

    def test_weak_drop_needs_every_purpose_to_agree(self):
        b = Scoreboard([rec("blm", "overall", "A", 40), rec("blm", "overall", "B", 80), rec("blm", "coding", "A", 90),
                        rec("blm", "coding", "B", 60)], min_sources=2, dispute_points=10.0)
        self.assertEqual(b.compare("a", "b", {"overall": 0.9, "coding": 0.1}, one_source_gap=15)["verdict"],
                         "insufficient")

    def test_lower_is_better_sources_are_flipped(self):
        b = self.board([rec("aa", "stt", "Whisper Large v3", 8.0, True), rec("aa", "stt", "New ASR", 6.0, True),
                        rec("hf", "stt", "Whisper Large v3", 7.0, True), rec("hf", "stt", "New ASR", 5.0, True)])
        self.assertEqual(b.compare("new-asr", "whisper-large-v3", {"stt": 1.0})["verdict"], "beats")

    def test_each_purpose_judges_gaps_in_its_own_units(self):
        """Audit 18/12: a 3-point margin suits 0-100 scores, not word accuracy (2 points is a quarter of the
        errors) or arena Elo (3 points is noise)."""
        elo = [rec(s, "image", n, v) for s in ("aa", "x") for n, v in (("Img A", 1050), ("Img B", 1040))]
        self.assertEqual(self.board(elo).compare("img-a", "img-b", {"image": 1.0})["verdict"], "par")
        elo2 = [rec(s, "image", n, v) for s in ("aa", "x") for n, v in (("Img A", 1090), ("Img B", 1040))]
        self.assertEqual(self.board(elo2).compare("img-a", "img-b", {"image": 1.0})["verdict"], "beats")

    def test_match_tolerates_dates_and_short_recipe_names(self):
        b = self.board([rec("aa", "overall", "DeepSeek V4.1 Flash", 60), rec("aa", "overall", "Qwen4 35B A3B (High)", 50)])
        self.assertEqual(b.match("deepseek-v4-1-flash-1214"), "deepseek-v4-1-flash")
        self.assertEqual(b.match("qwen4-35b"), "qwen4-35b-a3b")
        self.assertIsNone(b.match("hy4-flash"))


def srec(source, sub, purpose, name, value, lower_better=False):
    return {"source": source, "sub": sub, "purpose": purpose, "name": name, "value": value,
            "lower_better": lower_better}


PANEL = [("Frontier A", 64, 94.0), ("Frontier B", 60, 89.5), ("Open C", 50, 81.0), ("Open D", 41, 73.0),
         ("Open E", 33, 67.0), ("Open F", 25, 60.0), ("Open G", 18, 54.5)]


class CalibratedScoreTests(unittest.TestCase):
    """Sahil 18/12: "we need to refine the scoring because it doesnt look correct". Faults found in the audit."""

    def panel(self, extra=()):
        recs = []
        for name, aa, blm in PANEL:  # the same models on two scales: AA index is compressed (top ~64)
            recs += [srec("artificial-analysis", "", "overall", name, aa), srec("benchlm", "overall", "overall", name, blm)]
        return Scoreboard(recs + list(extra), min_sources=2, dispute_points=10.0)

    def test_a_list_holding_one_model_is_not_a_perfect_score(self):
        b = Scoreboard([srec("benchlm", "instruction", "instruction", "GLM-5.3-Flash", 50.5)])
        self.assertAlmostEqual(b.score("glm-5-3-flash", "instruction")["value"], 50.5)

    def test_leaderboards_on_different_scales_are_lined_up_before_averaging(self):
        b = self.panel([srec("artificial-analysis", "", "overall", "Qwen4 35B A3B (High)", 23),
                        srec("benchlm", "overall", "overall", "Qwen4-35B-A3B", 57.7)])
        s = b.score("qwen4-35b-a3b", "overall")
        self.assertEqual(s["n"], 2)
        self.assertLess(abs(s["sources"]["artificial-analysis"] - s["sources"]["benchlm"]), 5)
        self.assertTrue(55 <= s["value"] <= 60, s)

    def test_scale_differences_alone_are_not_a_dispute(self):
        b = self.panel([srec("artificial-analysis", "", "overall", "New X", 30),
                        srec("benchlm", "overall", "overall", "New X", 64.0),
                        srec("artificial-analysis", "", "overall", "Old Y", 22),
                        srec("benchlm", "overall", "overall", "Old Y", 58.0)])
        v = b.compare("new-x", "old-y", {"overall": 1.0})
        self.assertEqual(v["verdict"], "beats")
        self.assertTrue(5 <= v["diff"] <= 7.5, v)

    def test_tests_that_cannot_be_lined_up_stay_out_of_the_score_but_still_compare_like_for_like(self):
        b = self.panel([srec("llm-stats", "livecodebench-v6", "coding", "Qwen3.8-27B", 0.903),
                        srec("llm-stats", "livecodebench-v6", "coding", "Qwen3.8-Flash-Next", 0.919),
                        srec("benchlm", "coding", "coding", "Qwen4-35B-A3B", 61.8),
                        srec("benchlm", "coding", "coding", "GLM-5.3-Flash", 61.4),
                        srec("benchlm", "coding", "coding", "DeepSeek V4.1 Flash 1214", 85.9)])
        b2 = Scoreboard(b.records, min_sources=2, dispute_points=10.0, focus=["qwen4-35b-a3b", "glm-5-3-flash"])
        self.assertIsNone(b2.score("qwen3-8-27b", "coding"))
        self.assertAlmostEqual(b2.score("glm-5-3-flash", "coding")["value"], 61.4)
        v = b2.compare("qwen3-8-flash-next", "qwen3-8-27b", {"coding": 1.0})
        self.assertAlmostEqual(v["diff"], 1.6, places=1)
        self.assertEqual(v["verdict"], "insufficient")
        self.assertIn("livecodebench-v6", [t["sub"] for t in b2.evidence("qwen3-8-27b")])

    def test_non_reasoning_results_are_not_mixed_with_reasoning_results(self):
        b = self.panel([srec("artificial-analysis", "", "overall", "Qwen3.8 27B (Non-reasoning)", 10),
                        srec("benchlm", "overall", "overall", "Qwen3.8-27B", 53.6)])
        s = b.score("qwen3-8-27b", "overall")
        self.assertEqual(list(s["sources"]), ["benchlm"])
        self.assertAlmostEqual(s["value"], 53.6)
        self.assertIn("non-reasoning", [t.get("note") for t in b.evidence("qwen3-8-27b")])

    def test_fractions_are_read_as_percentages(self):
        b = Scoreboard([srec("llm-stats", "gpqa", "reasoning", "Qwen4-35B-A3B", 0.87),
                        srec("llm-stats", "gpqa", "reasoning", "Top", 0.97)])
        self.assertAlmostEqual(b.score("qwen4-35b-a3b", "reasoning")["value"], 87.0)

    def test_slot_detail_reports_coverage_and_missing_purposes(self):
        b = self.panel([srec("benchlm", "overall", "overall", "Qwen3.8-27B", 53.6)])
        d = b.slot_detail("qwen3-8-27b", {"coding": 0.4, "overall": 0.3, "agentic": 0.3})
        self.assertAlmostEqual(d["coverage"], 0.3)
        self.assertEqual(sorted(d["missing"]), ["agentic", "coding"])
        self.assertAlmostEqual(d["value"], 53.6)

    def test_a_leaderboard_can_be_lined_up_through_another_one(self):
        """A links to B, B to the anchor: A still lands on the anchor's scale, so a hub list cannot steal the
        anchor from the leaderboard that scores every purpose the same way."""
        recs = []
        mid = [("M1", 40, 70), ("M2", 50, 78), ("M3", 60, 86), ("M4", 70, 94), ("M5", 45, 74), ("M6", 55, 82)]
        for name, blm, gpqa in mid:  # BenchLM reasoning and GPQA share six models
            recs += [srec("benchlm", "reasoning", "reasoning", name, blm), srec("llm-stats", "gpqa", "reasoning", name, gpqa)]
        for i, (name, _, gpqa) in enumerate(mid):  # MMLU-Pro shares models with GPQA only
            recs.append(srec("llm-stats", "mmlu-pro", "reasoning", f"N{i}", gpqa - 10))
            recs.append(srec("llm-stats", "gpqa", "reasoning", f"N{i}", gpqa))
        recs.append(srec("llm-stats", "mmlu-pro", "reasoning", "Only Mmlu 9B", 66))
        b = Scoreboard(recs, min_sources=2, dispute_points=10.0, focus=["m1", "m2", "only-mmlu-9b"])
        self.assertEqual(b.anchor["reasoning"], ("benchlm", "reasoning"))
        s = b.score("only-mmlu-9b", "reasoning")
        self.assertIsNotNone(s)
        self.assertTrue(40 <= s["value"] <= 50, s)  # 66 on MMLU-Pro ~ 76 on GPQA ~ 45 on BenchLM's scale


class PartialModelTests(unittest.TestCase):
    """A part of a model (encoder, draft head, cut-down layers) must never borrow the whole model's scores."""

    def test_vision_encoder_upload_is_not_the_model(self):
        item = {"id": "elvezjp/GLM-5.3-Flash-Vision-Encoder-gguf", "base_relation": "quantized",
                "base_models": ["zai-org/GLM-5.3-Flash"]}
        self.assertTrue(is_partial(item))
        self.assertEqual(item_family(item), "glm-5-3-flash-vision-encoder")

    def test_cut_down_layers_are_not_the_model(self):
        item = {"id": "RadixArk/Beam-1.0-501B-A23B-6layer", "base_relation": "finetune",
                "base_models": ["reflection/Beam-1.0-501B-A23B"], "params": 33_331_740_192}
        self.assertEqual(item_family(item), "beam-1-0-501b-a23b-6layer")

    def test_much_smaller_finetune_is_not_the_base(self):
        item = {"id": "acme/Tiny-Distill", "base_relation": "finetune", "base_models": ["Qwen/Qwen4-35B-A3B"],
                "params": 4e9}
        self.assertTrue(is_partial(item))

    def test_files_far_too_small_for_the_base_are_a_component(self):
        item = {"id": "acme/GLM-5.3-Flash-Thing-GGUF", "base_relation": "quantized",
                "base_models": ["zai-org/GLM-5.3-Flash"]}
        self.assertTrue(is_partial(item, base_params={"zai-org/GLM-5.3-Flash": 321e9},
                                   variants={"variants": [{"label": "gguf", "gb": 1.1}]}))

    def test_normal_quant_and_same_size_finetune_borrow_base_scores(self):
        q = {"id": "unsloth/Qwen4-35B-A3B-GGUF", "base_relation": "quantized", "base_models": ["Qwen/Qwen4-35B-A3B"]}
        self.assertEqual(item_family(q, variants={"variants": [{"label": "Q4_K_M", "gb": 21.0}]}), "qwen4-35b-a3b")
        f = {"id": "acme/Qwen4-35B-A3B-Uncensored", "base_relation": "finetune", "base_models": ["Qwen/Qwen4-35B-A3B"],
             "params": 35.1e9}
        self.assertEqual(item_family(f), "qwen4-35b-a3b")

    def test_weak_markers_only_count_for_derived_uploads(self):
        self.assertFalse(is_partial({"id": "lab/Eagle-7B"}))
        self.assertTrue(is_partial({"id": "acme/Qwen4-35B-A3B-draft-0.6B", "base_relation": "finetune",
                                    "base_models": ["Qwen/Qwen4-35B-A3B"]}))


class RetentionTests(unittest.TestCase):
    def test_quality_floor_depends_on_bits_and_size(self):
        self.assertGreaterEqual(retention(4.8, 27e9), 0.97)
        self.assertLess(retention(2.5, 27e9), 0.97)
        self.assertGreaterEqual(retention(2.5, 300e9), 0.97)
