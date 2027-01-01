"""Faults found by the pre-release review of 0.5.0, each pinned here."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "page"))
import build_data
from model_radar import engines, recipes, settings
from model_radar.config import load_config
from tests.helpers import run_cli


def build(gpus, title="Example"):
    return {"builds": [{"slug": "a", "title": title, "gpus": gpus,
                        "results": [{"model": "Example 4B", "engine": "llama.cpp", "tps": 42, "quant": "Q4_K_M"}]}]}


class SavedProofTests(unittest.TestCase):
    """A recipe saved for a size with chip names stops being proof when that size becomes other hardware."""

    def setUp(self):
        self.conf = load_config()

    def boxes(self, **change):
        s = settings.defaults(self.conf)
        s["boxes"] = {"rig_single": dict({"label": "RTX 4090", "usable_gb": 24, "weights_gb": 20, "kind": "nvidia",
                                          "match": ["RTX 4090", "4090"]}, **change)}
        self.assertEqual(settings.validate(s, self.conf), [])
        return settings.effective(self.conf, s)["radar"]["boxes"]

    def proof(self, **change):
        row, = recipes.rigbase(build("RTX 4090"), self.boxes())
        return recipes.recipe_hardware_boxes(json.loads(json.dumps(row)), self.boxes(**change))

    def test_other_memory_or_a_label_naming_another_card_withholds_it(self):
        for change in ({"usable_gb": 48, "weights_gb": 40}, {"label": "RTX 5090"}, {"kind": "other"}):
            with self.subTest(change=change):
                self.assertEqual(self.proof(**change), [])

    def test_an_edited_shipped_size_keeps_the_proof_measured_on_its_own_card(self):
        for change in ({}, {"label": "Gaming PC"}, {"label": "My 4090"}, {"weights_gb": 16}):
            with self.subTest(change=change):
                self.assertEqual(self.proof(**change), ["rig_single"])


class OneChipTests(unittest.TestCase):
    def hits(self, text, *terms):
        return recipes._custom_boxes(text, {"mine": {"match": list(terms)}})

    def test_a_bare_apple_chip_is_not_its_pro_max_or_ultra(self):
        for text in ("MacBook M4 Max", "M4 Pro 48GB", "Mac Studio M4-Ultra"):
            with self.subTest(text=text):
                self.assertEqual(self.hits(text, "M4"), [])
        self.assertEqual(self.hits("Mac mini M4 16GB", "M4"), ["mine"])
        self.assertEqual(self.hits("MacBook M4 Max 128GB", "M4 Max"), ["mine"])

    def test_two_of_the_same_card_are_not_one(self):
        for text in ("RTX 4090; RTX 4090", "RTX 4090, RTX 4090", "RTX 4090 24GB; NVIDIA RTX 4090 24GB",
                     "RTX 4090 and RTX 4090", "RTX 4090 2x", "RTX 4090, 2x"):
            with self.subTest(text=text):
                self.assertEqual(self.hits(text, "RTX 4090", "4090"), [])
                self.assertEqual(recipes.rigbase(build(text), {"mine": {"match": ["RTX 4090", "4090"]}}), [])

    def test_naming_one_card_twice_in_a_sentence_still_matches(self):
        self.assertEqual(self.hits("Example 4B on RTX 4090 with llama.cpp, tested on my 4090", "RTX 4090"), ["mine"])


class HandEditedSettingsTests(unittest.TestCase):
    def test_a_wrong_shape_is_a_plain_problem_and_never_a_crash_or_a_guess(self):
        conf = load_config()
        good = {"label": "Mine", "usable_gb": 24, "weights_gb": 20}
        for where, boxes in (("boxes.x", {"x": None}), ("boxes.x", {"x": "RTX 4090"}),
                             ("boxes.x.match", {"x": dict(good, match="3090")}),
                             ("boxes.x.match", {"x": dict(good, match=5)}),
                             ("boxes.x.match", {"x": dict(good, match=[3090])})):
            with self.subTest(boxes=boxes), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "settings.json"
                path.write_text(json.dumps({"boxes": boxes}))
                with self.assertRaises(settings.SettingsError) as caught:
                    settings.load(path, conf)
                self.assertIn(where, str(caught.exception))
                self.assertEqual(settings.for_state(conf, tmp), conf)


class OwnHardwarePageTests(unittest.TestCase):
    def test_no_machines_left_keeps_the_original_page(self):
        conf = load_config()
        s = settings.defaults(conf)
        s["machines"] = {m["id"]: {"removed": True} for m in conf["slots"]}
        self.assertIsNone(build_data.custom_boxes(settings.effective(conf, s)))

    def test_the_fits_filter_uses_your_largest_size(self):
        self.assertAlmostEqual(build_data.largest_fit(None, 0.97), build_data.max_params(180) / 1e9)
        small = {"mine": {"weights_gb": 12}, "tiny": {"weights_gb": 4}}
        self.assertAlmostEqual(build_data.largest_fit(small, 0.97), build_data.max_params(12) / 1e9)

    def test_a_withdrawn_recipe_leaves_the_headline_too(self):
        text = "published recipe at 4.25 bits"
        saved = {"k": {"fit": {"rig_single": text}, "flags": ["proven-fit"], "reasons": [text, "strong lab release"],
                       "why": text}}
        recipe = {"title": "Example-4B", "family": "example-4b", "boxes": ["rig_single"]}
        item = {"key": "k", "title": "fixture/Example-4B"}
        build_data._project_saved_fits([item], saved, [recipe], {"rig_single": {"repurposed": True}})
        self.assertEqual((saved["k"]["why"], saved["k"]["reasons"], saved["k"]["fit"]),
                         ("strong lab release", ["strong lab release"], {}))

    def test_engine_evidence_counts_your_own_sizes(self):
        rows = [{"engine": "vLLM", "boxes": ["my-4090"], "tok_s": 42.0, "url": "https://example.org/a"},
                {"engine": "vLLM", "boxes": ["other-hw"], "tok_s": 99.0, "url": "https://example.org/b"}]
        got = engines.evidence(rows, [{"name": "vLLM"}], {"my-4090": {}})["engines"]["vLLM"]
        self.assertEqual((got["recipes"], got["best"]["my-4090"]["tok_s"]), (1, 42.0))


class ResetMessageTests(unittest.TestCase):
    def test_resetting_a_size_you_added_says_it_was_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            def run(*args):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(run_cli(list(args), Path(tmp)), 0, out.getvalue())
                return out.getvalue()
            run("hardware", "set", "my-gpu", "label=RTX 4090", "usable=24", "weights=20")
            self.assertIn("is removed", run("hardware", "reset", "my-gpu"))
            run("hardware", "set", "rig_single", "label=RTX 4090")
            self.assertIn("back to the shipped one", run("hardware", "reset", "rig_single"))


if __name__ == "__main__":
    unittest.main()
