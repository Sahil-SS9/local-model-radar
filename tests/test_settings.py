"""Model Radar settings (E10 P2, Sahil 18/12-19/12): one validated store, read by the plugin page, the command line
(hermes model-radar ...), the daily run and the chat tools. It lives in the plugin's own data folder, never in Hermes's
config.yaml, and holds no secrets: a server's key is named by its environment variable and resolved through Hermes."""
import json
import tempfile
import unittest
from pathlib import Path

from model_radar import settings as st
from model_radar.config import load_config


class DefaultsTests(unittest.TestCase):
    def test_first_use_starts_from_the_shipped_config(self):
        conf = load_config()
        s = st.defaults(conf)
        self.assertEqual(s["sources"]["x"]["accounts"], conf["watch"]["x_handles"])
        self.assertFalse(s["sources"]["x"]["enabled"])            # X stays off until switched on
        self.assertEqual(s["sources"]["x"], {"enabled": False, "accounts": conf["watch"]["x_handles"]})
        community = conf["watch"]["community"]                    # on only when a lookup command is set up and not off
        self.assertEqual(s["sources"]["discord"]["enabled"],
                         bool(community.get("command")) and community.get("enabled", True) is not False)
        self.assertEqual(s["daily_time"], "06:00")
        self.assertEqual(s["testing"], {"enabled": False, "scope": "speed-and-quality", "machine": None,
                                        "keep_days": 2, "server": None, "downloads": None, "baseline_repo": None,
                                        "launch": None})
        self.assertEqual(st.validate(s, conf), [])

    def test_a_lookup_with_no_command_or_shipped_off_starts_off_and_one_with_a_command_starts_on(self):
        """A stranger's first run showed the shipped-off lookup as a failed source: it was switched on by default
        and tried to run an empty command."""
        conf = load_config()
        conf["watch"]["community"] = {"name": "x", "enabled": False, "command": [], "timeout_s": 5}
        self.assertFalse(st.defaults(conf)["sources"]["discord"]["enabled"])
        conf["watch"]["community"] = {"name": "x", "enabled": False, "command": ["lookup"], "timeout_s": 5}
        self.assertFalse(st.defaults(conf)["sources"]["discord"]["enabled"])
        conf["watch"]["community"] = {"name": "x", "command": [], "timeout_s": 5}
        self.assertFalse(st.defaults(conf)["sources"]["discord"]["enabled"])
        conf["watch"]["community"] = {"name": "x", "command": ["lookup"], "timeout_s": 5}
        self.assertTrue(st.defaults(conf)["sources"]["discord"]["enabled"])

    def test_a_setup_without_a_community_lookup_has_discord_off(self):
        conf = load_config()
        conf["watch"].pop("community")
        self.assertFalse(st.defaults(conf)["sources"]["discord"]["enabled"])


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.conf = load_config()
        self.s = st.defaults(self.conf)

    def problems(self):
        return {p["where"]: p["message"] for p in st.validate(self.s, self.conf)}

    def test_x_accounts_are_checked_one_by_one(self):
        self.s["sources"]["x"]["accounts"] = ["MiaAI_lab", "not a handle", "way_too_long_for_x_handle", "miaai_LAB", ""]
        p = self.problems()
        self.assertIn("sources.x.accounts[1]", p)   # spaces
        self.assertIn("sources.x.accounts[2]", p)   # over 15 characters
        self.assertIn("already listed", p["sources.x.accounts[3]"])  # same account, other case
        self.assertIn("sources.x.accounts[4]", p)   # empty
        self.assertNotIn("sources.x.accounts[0]", p)

    def test_daily_time_must_be_a_clock_time(self):
        for bad in ("6am", "25:00", "06:60", ""):
            self.s["daily_time"] = bad
            self.assertIn("daily_time", self.problems(), bad)
        self.s["daily_time"] = "23:15"
        self.assertNotIn("daily_time", self.problems())

    def test_testing_settings_are_checked(self):
        self.s["testing"].update(scope="everything", machine="no-such-machine", keep_days=0)
        p = self.problems()
        for where in ("testing.scope", "testing.machine", "testing.keep_days"):
            self.assertIn(where, p)
        self.s["testing"].update(scope="speed-only", machine="rig-aux", keep_days=2)
        self.assertEqual(self.problems(), {})

    def test_a_machine_server_needs_a_models_address_and_a_key_name_not_a_key(self):
        self.s["machines"]["swarm"] = {"live": {"url": "ftp://127.0.0.1:8093/v1/models", "key_env": "sk-live-1234"}}
        p = self.problems()
        self.assertIn("ends in /v1/models", p["machines.swarm.live.url"])
        self.assertIn("name of the environment variable", p["machines.swarm.live.key_env"])
        self.s["machines"]["swarm"] = {"live": {"url": "https://10.0.0.5:8000/v1/models", "key_env": "MY_SPARK_KEY"}}
        self.assertEqual(self.problems(), {})

    def test_a_new_machine_needs_a_known_hardware_class_and_purposes(self):
        self.s["machines"]["laptop"] = {"label": "Laptop", "box": "macbook", "modality": "llm",
                                        "purposes": {"coding": 2}}
        p = self.problems()
        self.assertIn("machines.laptop.box", p)
        self.assertIn("machines.laptop.purposes.coding", p)
        self.s["boxes"]["macbook"] = {"label": "MacBook Pro 64 GB", "usable_gb": 48, "weights_gb": 40}
        self.s["machines"]["laptop"]["purposes"] = {"coding": 0.6, "overall": 0.4}
        self.assertEqual(self.problems(), {})

    def test_unknown_settings_are_refused(self):
        self.s["surprise"] = 1
        self.assertIn("surprise", self.problems())


class EffectiveConfigTests(unittest.TestCase):
    def setUp(self):
        self.conf = load_config()
        self.s = st.defaults(self.conf)

    def test_without_changes_the_radar_runs_on_the_shipped_config(self):
        eff = st.effective(self.conf, self.s)
        self.assertEqual([m["id"] for m in eff["slots"]], [m["id"] for m in self.conf["slots"]])
        self.assertEqual(eff["slots"], self.conf["slots"])
        self.assertFalse(eff["watch"]["x_enabled"])

    def test_settings_reach_the_radar(self):
        self.s["sources"]["x"].update(enabled=True, accounts=["@NewLab", "MiaAI_lab"])
        self.s["sources"]["discord"]["enabled"] = False
        self.s["machines"]["swarm"] = {"live": {"url": "https://10.0.0.5:8000/v1/models"}, "incumbent": "Qwen5"}
        self.s["machines"]["decision"] = {"removed": True}
        self.s["boxes"]["mac"] = {"label": "Mac Studio", "usable_gb": 180, "weights_gb": 150}
        self.s["machines"]["studio"] = {"label": "Mac Studio", "box": "mac", "modality": "llm",
                                        "purposes": {"overall": 1.0}, "incumbent": "Llama 5 70B",
                                        "live": {"url": "https://studio.local:1234/v1/models"}}
        eff = st.effective(self.conf, self.s)
        ids = [m["id"] for m in eff["slots"]]
        self.assertNotIn("decision", ids)
        self.assertEqual(ids[-1], "studio")
        swarm = next(m for m in eff["slots"] if m["id"] == "swarm")
        self.assertEqual((swarm["live"]["url"], swarm["live"].get("key_env"), swarm["incumbent"]),
                         ("https://10.0.0.5:8000/v1/models", "EXAMPLE_SERVER_API_KEY", "Qwen5"))  # unset fields kept
        self.assertEqual(eff["watch"]["x_handles"], ["NewLab", "MiaAI_lab"])
        self.assertTrue(eff["watch"]["x_enabled"])
        self.assertIs(eff["watch"]["community"]["enabled"], False)
        self.assertIn("mac", eff["radar"]["boxes"])
        self.assertEqual(st.server_hosts(eff["slots"]) >= {"10.0.0.5", "studio.local"}, True)
        self.assertEqual(self.conf["slots"][0]["live"]["url"], "http://127.0.0.1:8093/v1/models")  # untouched


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "settings.json"
        self.conf = load_config()

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_file_means_the_defaults(self):
        self.assertEqual(st.load(self.path, self.conf), st.defaults(self.conf))

    def test_a_valid_change_is_saved_whole_and_read_back(self):
        s = st.defaults(self.conf)
        s["daily_time"] = "07:30"
        st.save(self.path, s, self.conf)
        self.assertEqual(st.load(self.path, self.conf)["daily_time"], "07:30")
        self.assertEqual(oct(self.path.stat().st_mode & 0o777), "0o600")
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["settings.json"])  # no temp file left

    def test_an_invalid_change_is_refused_and_nothing_is_written(self):
        s = st.defaults(self.conf)
        s["daily_time"] = "late"
        with self.assertRaises(st.SettingsError) as caught:
            st.save(self.path, s, self.conf)
        self.assertEqual(caught.exception.problems[0]["where"], "daily_time")
        self.assertFalse(self.path.exists())

    def test_a_saved_file_missing_newer_keys_still_loads(self):
        self.path.write_text(json.dumps({"version": 1, "daily_time": "05:00"}))
        s = st.load(self.path, self.conf)
        self.assertEqual((s["daily_time"], s["testing"]["scope"]), ("05:00", "speed-and-quality"))

    def test_command_line_changes_use_the_same_rules(self):
        s = st.defaults(self.conf)
        st.apply(s, "x", "on")
        st.apply(s, "daily-time", "05:45")
        st.apply(s, "test-scope", "speed-only")
        st.add_accounts(s, ["@unsloth", "unsloth"])   # one account, given twice
        st.remove_accounts(s, ["MiaAI_lab"])
        self.assertTrue(s["sources"]["x"]["enabled"])
        self.assertEqual(s["sources"]["x"]["accounts"].count("unsloth"), 1)
        self.assertNotIn("MiaAI_lab", s["sources"]["x"]["accounts"])
        with self.assertRaises(st.SettingsError):
            st.apply(s, "x", "maybe")
        with self.assertRaises(st.SettingsError):
            st.apply(s, "colour", "blue")


if __name__ == "__main__":
    unittest.main()
