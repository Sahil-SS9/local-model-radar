"""The shipped machines and hardware sizes are examples. Until the user sets their own, every surface says so:
the status command, the chat tool, the settings choices and the page. A machine or hardware size the user has
changed is theirs and stops counting; the page follows the user's settings, not the shipped list."""
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from model_radar import plugin_cli, surface
from model_radar import settings as st
from model_radar.config import load_config
from tests import test_page_window as tpw
from tests.test_surface import DATA, NOW, make_page

ROOT = Path(__file__).resolve().parents[1]


class ShippedExamplesTests(unittest.TestCase):
    def setUp(self):
        self.conf = load_config()
        self.s = st.defaults(self.conf)

    def test_every_shipped_machine_and_hardware_size_is_marked_as_an_example(self):
        self.assertTrue(self.conf["slots"])
        self.assertEqual([m["id"] for m in self.conf["slots"] if m.get("example") is not True], [])
        self.assertEqual([k for k, b in self.conf["radar"]["boxes"].items() if b.get("example") is not True], [])

    def test_untouched_settings_report_every_example(self):
        setup = st.example_setup(st.effective(self.conf, self.s))
        self.assertEqual(len(setup["machines"]), len(self.conf["slots"]))
        self.assertEqual(len(setup["boxes"]), len(self.conf["radar"]["boxes"]))
        self.assertIn("example", setup["message"])
        self.assertIn("hermes model-radar machines", setup["message"])
        self.assertIn("hermes model-radar hardware", setup["message"])

    def test_a_changed_machine_is_yours_and_a_removed_one_is_gone(self):
        self.s["machines"] = {"swarm": {"label": "My server"}, "deep": {"removed": True}, "tts": {}}
        eff = st.effective(self.conf, self.s)
        ids = {m["id"] for m in st.example_setup(eff)["machines"]}
        self.assertNotIn("swarm", ids)
        self.assertNotIn("deep", ids)
        self.assertIn("tts", ids)  # restored with no change of its own: still the shipped example
        self.assertNotIn("example", next(m for m in eff["slots"] if m["id"] == "swarm"))

    def test_an_added_machine_and_a_set_hardware_size_are_yours(self):
        self.s["boxes"] = {"rig_single": {"label": "my 16 GB card", "usable_gb": 16, "weights_gb": 13}}
        self.s["machines"] = {"mine": {"label": "Mine", "box": "rig_single", "modality": "llm",
                                       "purposes": {"overall": 1.0}}}
        setup = st.example_setup(st.effective(self.conf, self.s))
        self.assertNotIn("rig_single", {b["id"] for b in setup["boxes"]})
        self.assertNotIn("mine", {m["id"] for m in setup["machines"]})

    def test_no_examples_left_means_no_notice(self):
        conf = json.loads(json.dumps(self.conf))
        for m in conf["slots"]:
            m.pop("example", None)
        for b in conf["radar"]["boxes"].values():
            b.pop("example", None)
        self.assertIsNone(st.example_setup(st.effective(conf, st.defaults(conf))))

    def test_the_settings_choices_mark_each_example_and_carry_the_notice(self):
        self.s["machines"] = {"swarm": {"label": "My server"}}
        c = st.choices(self.conf, self.s)
        rows = {m["id"]: m for m in c["machines"]}
        self.assertFalse(rows["swarm"]["example"])
        self.assertTrue(rows["deep"]["example"])
        self.assertIn("example", c["example_setup"]["message"])


class PageFollowsSettingsTests(unittest.TestCase):
    """The page is built from the user's settings (settings.json beside the ledger), not the shipped list."""

    setUp = tpw.DailyPageWindowTests.setUp
    tearDown = tpw.DailyPageWindowTests.tearDown

    def write_settings(self, machines=None, boxes=None):
        conf = load_config()
        s = st.defaults(conf)
        s["machines"], s["boxes"] = machines or {}, boxes or {}
        (self.state / "settings.json").write_text(json.dumps(s))

    def console(self):
        out = self.state / "data.js"
        tpw._load(tpw.PROTOTYPES / "console" / "build_console_data.py", "build_console_data_under_test").main(
            str(self.state), str(out))
        raw = out.read_text()
        return json.loads(raw[raw.index("=") + 1:].strip().rstrip(";"))

    def test_the_page_says_which_machines_are_still_examples(self):
        data = self.console()
        conf = load_config()
        self.assertEqual(len(data["examples"]["machines"]), len(conf["slots"]))
        self.assertEqual(len(data["examples"]["boxes"]), len(conf["radar"]["boxes"]))
        self.assertTrue(all(s["example"] for s in data["slots"]))

    def test_a_renamed_added_and_removed_machine_reach_the_page(self):
        self.write_settings(machines={
            "swarm": {"label": "My server"}, "deep": {"removed": True},
            "mine": {"label": "Mine", "box": "rig_single", "modality": "llm", "purposes": {"overall": 1.0}}})
        data = self.console()
        labels = {s["id"]: s["label"] for s in data["slots"]}
        self.assertEqual(labels["swarm"], "My server")
        self.assertNotIn("deep", labels)
        self.assertEqual(labels["mine"], "Mine")
        examples = {m["id"] for m in data["examples"]["machines"]}
        self.assertFalse({"swarm", "deep", "mine"} & examples)
        self.assertFalse(next(s for s in data["slots"] if s["id"] == "swarm")["example"])

    def test_a_set_hardware_size_reaches_the_page_rules(self):
        self.write_settings(boxes={"rig_single": {"label": "my 16 GB card", "usable_gb": 16, "weights_gb": 13}})
        data = self.console()
        self.assertEqual(data["rules"]["boxes"]["rig_single"]["gb"], 13)
        self.assertNotIn("rig_single", {b["id"] for b in data["examples"]["boxes"]})

    def test_settings_that_cannot_be_read_fall_back_to_the_shipped_list(self):
        (self.state / "settings.json").write_text("{not json")
        self.assertTrue(self.console()["slots"])


class NoticeSurfacesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = plugin_cli.run(list(argv), data_dir=self.data)
        return code, out.getvalue()

    def saved(self):
        return json.loads((self.data / "state" / "settings.json").read_text())

    def page(self, examples):
        data = dict(DATA)
        if examples:
            data["examples"] = examples
        return make_page(self.data, data)

    EX = {"machines": [{"id": "swarm", "label": "Single-box lab server (example)"}],
          "boxes": [{"id": "spark", "label": "one DGX Spark"}],
          "message": "1 machine and 1 hardware size are still the shipped examples."}

    def test_the_chat_summary_carries_the_notice_only_while_examples_remain(self):
        s = surface.summary(self.page(self.EX), now=NOW)
        self.assertEqual(s["example_setup"], {"machines": 1, "hardware_sizes": 1, "message": self.EX["message"]})

    def test_the_chat_summary_has_no_notice_once_the_setup_is_yours(self):
        self.assertNotIn("example_setup", surface.summary(self.page(None), now=NOW))

    def test_status_prints_the_notice(self):
        self.page(self.EX)
        code, text = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn(self.EX["message"], text)

    def test_the_machine_list_tags_examples_and_says_how_to_set_yours(self):
        code, text = self.run_cli("machines", "list")
        self.assertEqual(code, 0)
        self.assertIn("[example]", text)
        self.assertIn("hermes model-radar hardware", text)
        self.run_cli("machines", "set", "swarm", "label=My server")
        line = next(ln for ln in self.run_cli("machines", "list")[1].splitlines() if ln.strip().startswith("swarm"))
        self.assertNotIn("[example]", line)

    def test_hardware_list_shows_each_size_and_whether_it_is_an_example(self):
        code, text = self.run_cli("hardware", "list")
        self.assertEqual(code, 0)
        line = next(ln for ln in text.splitlines() if ln.strip().startswith("rig_single"))
        self.assertIn("24", line)
        self.assertIn("19", line)
        self.assertIn("[example]", line)

    def test_hardware_set_changes_one_size_and_keeps_the_rest_of_it(self):
        code, text = self.run_cli("hardware", "set", "rig_single", "usable=16", "weights=13")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.saved()["boxes"]["rig_single"],
                         {"label": "one RTX 3090", "usable_gb": 16.0, "weights_gb": 13.0})
        line = next(ln for ln in self.run_cli("hardware", "list")[1].splitlines()
                    if ln.strip().startswith("rig_single"))
        self.assertNotIn("[example]", line)
        self.assertIn("[yours]", line)

    def test_hardware_set_adds_a_new_size_and_refuses_a_bad_one(self):
        code, text = self.run_cli("hardware", "set", "mac_studio", "label=Mac Studio", "usable=96", "weights=80")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.saved()["boxes"]["mac_studio"]["weights_gb"], 80.0)
        code, text = self.run_cli("hardware", "set", "tiny", "label=Tiny", "usable=8", "weights=12")
        self.assertEqual(code, 2)
        self.assertIn("weights_gb cannot be more than usable_gb", text)
        self.assertNotIn("tiny", self.saved()["boxes"])
        code, text = self.run_cli("hardware", "set", "rig_single", "usable=lots")
        self.assertEqual(code, 2)
        self.assertIn("number of GB", text)

    def test_hardware_reset_goes_back_to_the_shipped_size(self):
        self.run_cli("hardware", "set", "rig_single", "usable=16", "weights=13")
        code, text = self.run_cli("hardware", "reset", "rig_single")
        self.assertEqual(code, 0, text)
        self.assertNotIn("rig_single", self.saved()["boxes"])
        code, text = self.run_cli("hardware", "reset", "never_set")
        self.assertEqual(code, 2)


class PageAndSettingsScriptTests(unittest.TestCase):
    def test_the_page_shows_the_notice_from_its_data_and_escapes_it(self):
        js = (ROOT / "prototypes" / "console" / "src" / "app.js").read_text()
        html = (ROOT / "prototypes" / "console" / "src" / "index.html").read_text()
        self.assertIn('id="setupNote"', html)
        self.assertIn("D.examples", js)
        self.assertIn("esc(D.examples.message)", js)

    def test_the_settings_page_marks_example_machines(self):
        js = (ROOT / "desktop" / "plugin.js").read_text()
        self.assertIn("m.example", js)
        self.assertIn("example_setup", js)


class ShippedTextTests(unittest.TestCase):
    """Shipped defaults and the sample data describe an example setup, not the author's own machines."""

    PERSONAL = ("Sahil", "Spark 1", "Spark 2", "GPU0", "GPU1", "Severian", "Rig main", "Rig aux")

    def test_config_notes_do_not_describe_the_authors_machines(self):
        for name in ("radar.json", "engines.json", "slots.json"):
            text = (ROOT / "config" / name).read_text()
            self.assertEqual([w for w in self.PERSONAL if w in text], [], name)
            self.assertEqual(re.findall(r"\b[Oo]ur\b[^\n]{0,40}", text), [], name)  # "our rig", "our speech stack"

    def test_the_sample_data_uses_the_example_machine_names(self):
        text = (ROOT / "prototypes" / "data.json").read_text()
        self.assertEqual([w for w in self.PERSONAL if w in text], [])
        shipped = {m["id"]: m["label"] for m in load_config()["slots"]}
        sample = {s["id"]: s["label"] for s in json.loads(text)["slots"]}
        self.assertEqual(sample, shipped)


if __name__ == "__main__":
    unittest.main()
