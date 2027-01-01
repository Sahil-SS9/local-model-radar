"""`hermes model-radar ...`: the same settings and status from the command line . Every change
goes through the same rules as the plugin page."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from model_radar import plugin_cli
from model_radar.net import FetchError
from tests.helpers import run_cli
from tests.test_surface import make_page
from tests.test_x_accounts import Answers, found


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = run_cli(list(argv), data_dir=self.data)
        return code, out.getvalue()

    def saved(self):
        return json.loads((self.data / "state" / "settings.json").read_text())

    def test_settings_show_the_current_values(self):
        code, text = self.run_cli("settings")
        self.assertEqual(code, 0)
        for piece in ("Daily run: 06:00", "X: off", "Community lookup: not set up", "Testing: off", "Single-box lab server (example)"):
            self.assertIn(piece, text)

    def test_set_changes_one_setting_and_refuses_a_bad_value(self):
        code, text = self.run_cli("set", "daily-time", "07:15")
        self.assertEqual(code, 2)  # saved, but this throwaway home has no daily job to move: said, not hidden
        self.assertIn("daily job was not moved", text)
        self.assertEqual(self.saved()["daily_time"], "07:15")
        code, text = self.run_cli("set", "daily-time", "teatime")
        self.assertEqual(code, 2)
        self.assertIn("24-hour clock", text)
        self.assertEqual(self.saved()["daily_time"], "07:15")

    def test_x_accounts_are_added_listed_and_removed(self):
        with mock.patch("model_radar.hermes_plugin.x_fetch",
                        return_value=Answers({"unsloth": found("unsloth"), "bartowski": found("bartowski")})):
            self.assertEqual(self.run_cli("x", "add", "@unsloth", "bartowski")[0], 0)
        self.assertIn("unsloth", self.saved()["sources"]["x"]["accounts"])
        self.assertIn("@bartowski", self.run_cli("x", "list")[1])
        self.assertEqual(self.run_cli("x", "remove", "unsloth")[0], 0)
        self.assertNotIn("unsloth", self.saved()["sources"]["x"]["accounts"])
        code, text = self.run_cli("x", "add", "not a handle")
        self.assertEqual(code, 2)
        self.assertIn("cannot be an X account", text)

    def test_x_add_asks_x_and_refuses_only_the_accounts_x_does_not_know(self):
        answers = Answers({"NewLab": found("NewLab"), "GhostLab": FetchError("HTTP 404", status=404),
                           "SlowLab": FetchError("network error")})
        with mock.patch("model_radar.hermes_plugin.x_fetch", return_value=answers):
            code, text = self.run_cli("x", "add", "@NewLab", "GhostLab", "SlowLab")
        self.assertEqual(code, 2)  # one was refused
        accounts = self.saved()["sources"]["x"]["accounts"]
        self.assertIn("NewLab", accounts)
        self.assertIn("SlowLab", accounts)  # X could not be reached: kept, checked again later
        self.assertNotIn("GhostLab", accounts)
        self.assertIn("X has no public account called @GhostLab", text)
        self.assertIn("not checked yet", text)
        listing = self.run_cli("x", "list")[1]
        self.assertIn("found on X", next(line for line in listing.splitlines() if "@NewLab" in line))
        self.assertIn("not checked yet", next(line for line in listing.splitlines() if "@SlowLab" in line))

    def test_x_check_asks_x_about_every_account_now(self):
        handles = self.run_cli("settings") and plugin_cli.st.defaults(plugin_cli.load_config())["sources"]["x"]["accounts"]
        answers = Answers({h: found(h) for h in handles})
        with mock.patch("model_radar.hermes_plugin.x_fetch", return_value=answers):
            code, text = self.run_cli("x", "check")
        self.assertEqual(code, 0)
        self.assertEqual(sorted(answers.asked()), sorted(handles))
        self.assertIn(f"{len(handles)} found on X", text)

    def test_testing_cannot_be_switched_by_set(self):
        """The testing switch has its own command, which asks first when a test is running (P4)."""
        code, text = self.run_cli("set", "testing", "on")
        self.assertEqual(code, 2)

    def test_x_collect_needs_x_on_and_says_when_the_scout_is_missing(self):
        code, text = self.run_cli("x", "collect")
        self.assertEqual(code, 0)
        self.assertIn("X is switched off", text)
        self.assertEqual(self.run_cli("set", "x", "on")[0], 0)
        code, text = self.run_cli("x", "collect")
        self.assertEqual(code, 2)
        self.assertIn("no X scout job", text)
        self.assertIn("the X scout's posts were not found", self.run_cli("settings")[1])

    def setup_testing(self):
        for key, value in (("test-machine", "swarm"), ("test-server", "https://10.0.0.9:8090/v1/models"),
                           ("test-downloads", "/srv/radar-tests"),
                           ("test-launch", "llama-server -m {model} --port {port} -ngl 99")):
            self.assertEqual(self.run_cli("set", key, value)[0], 0, key)

    def test_testing_on_needs_the_set_up_then_switches_on(self):
        code, text = self.run_cli("testing", "on")
        self.assertEqual(code, 2)
        self.assertIn("launch command", text)
        self.setup_testing()
        self.assertEqual(self.run_cli("testing", "on")[0], 0)
        self.assertIn("Testing: on", self.run_cli("testing", "status")[1])

    def test_testing_off_during_a_test_asks_and_takes_the_answer_as_an_option(self):
        from model_radar import testing
        self.setup_testing()
        self.run_cli("testing", "on")
        state = self.data / "state"
        data = testing.load_state(state)
        data["current"] = {"key": "hf:org/New-GGUF", "kind": "candidate", "phase": "downloading"}
        testing.save_state(state, data)
        code, text = self.run_cli("testing", "off")
        self.assertEqual(code, 3)
        for option in ("--now", "--after", "--cancel", "hf:org/New-GGUF"):
            self.assertIn(option, text)
        self.assertEqual(self.run_cli("testing", "off", "--after")[0], 0)
        self.assertEqual(testing.load_state(state)["stop"], "after-current")
        self.assertIn("Testing: off", self.run_cli("testing", "status")[1])

    def test_testing_run_with_testing_off_does_nothing(self):
        code, text = self.run_cli("testing", "run")
        self.assertEqual(code, 0)
        self.assertIn("off", text)

    def test_set_daily_time_also_moves_the_daily_job(self):
        with mock.patch("model_radar.schedule.sync", return_value={"ok": True, "changed": True, "message": ""}) as sync:
            code, text = self.run_cli("set", "daily-time", "07:15")
        self.assertEqual(code, 0)
        sync.assert_called_once_with(daily_time="07:15")
        self.assertIn("now runs at 07:15", text)

    def test_phone_on_and_off(self):
        job = {"found": True, "id": "j1", "expr": "0 6 * * *", "time": "06:00", "timezone": "Europe/London",
               "deliver": "push", "phone": True, "enabled": True, "message": ""}
        with mock.patch("model_radar.schedule.sync", return_value={"ok": True, "changed": True, "message": ""}) as sync, \
                mock.patch("model_radar.schedule.status", return_value=job):
            code, text = self.run_cli("phone", "on")
        self.assertEqual(code, 0)
        sync.assert_called_once_with(phone=True)
        self.assertIn("phone", text.lower())
        with mock.patch("model_radar.schedule.sync",
                        return_value={"ok": False, "changed": False, "message": "no daily job called 'Model Radar daily' yet"}):
            code, text = self.run_cli("phone", "off")
        self.assertEqual(code, 2)
        self.assertIn("no daily job", text)

    def test_a_machine_server_and_key_name_are_changed_with_the_same_rules(self):
        code, _ = self.run_cli("machines", "set", "swarm", "server=https://10.0.0.5:8000/v1/models", "key=MY_KEY")
        self.assertEqual(code, 0)
        swarm = self.saved()["machines"]["swarm"]
        self.assertEqual(swarm["live"], {"url": "https://10.0.0.5:8000/v1/models", "key_env": "MY_KEY"})
        code, text = self.run_cli("machines", "set", "swarm", "key=sk-abc-123")
        self.assertEqual(code, 2)
        self.assertIn("never the key itself", text)
        self.assertEqual(self.saved()["machines"]["swarm"]["live"]["key_env"], "MY_KEY")
        self.assertIn("https://10.0.0.5:8000/v1/models", self.run_cli("machines")[1])
        self.assertEqual(self.run_cli("machines", "set", "nope", "label=x")[0], 2)

    def test_status_reads_the_built_page(self):
        self.assertIn("has not run yet", self.run_cli("status")[1])
        make_page(self.data)
        code, text = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("3 worth testing", text)
        self.assertIn("meta-models/Muse-Glimmer-1.5-30B", text)

    def test_status_reports_issued_queued_and_7_day_count_from_the_page_data(self):
        from tests.test_surface import DATA
        data = dict(DATA, budget={"cap": 5, "soft_cap": 2, "daily_cap": 2, "issued_this_run": 2,
                                  "queued_this_run": 4, "other_builds_this_run": 3, "suggestions_7d": 12,
                                  "over_ceiling": 7},
                    nextUp=[{"build": "a/b", "category": "traction", "why": "weekly limit reached (12/5)"}])
        make_page(self.data, data=data)
        code, text = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("2 issued now, 4 queued, 3 other builds, 12 in the last 7 days (cap 5)", text)
        self.assertIn("Weekly limit of 5 exceeded by 7", text)


if __name__ == "__main__":
    unittest.main()
