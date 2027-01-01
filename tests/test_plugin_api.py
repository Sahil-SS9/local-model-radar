"""The plugin's backend: dashboard/plugin_api.py, loaded the way the gateway loads it (a file, imported on its
own, its router mounted under /api/plugins/model-radar/). Desktop and the web app reach it only through ctx.rest."""
import base64
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

from model_radar import net
from tests.helpers import run_cli
from tests.test_surface import make_page

ROOT = Path(__file__).resolve().parents[1]

try:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
except ImportError:  # the gateway always has FastAPI; a bare test machine may not
    FastAPI = TestClient = None


def load_router():
    path = ROOT / "dashboard" / "plugin_api.py"
    spec = importlib.util.spec_from_file_location(f"plugin_api_{uuid.uuid4().hex}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.router


@unittest.skipIf(FastAPI is None, "FastAPI is not installed")
class PluginApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        app = FastAPI()
        app.include_router(load_router(), prefix="/api/plugins/model-radar")
        self.client = TestClient(app)
        self.env = mock.patch.dict(os.environ, {"MODEL_RADAR_DATA_DIR": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_status_and_page_before_any_run(self):
        status = self.client.get("/api/plugins/model-radar/status")
        page = self.client.get("/api/plugins/model-radar/page")
        self.assertEqual((status.status_code, page.status_code), (200, 200))
        self.assertFalse(status.json()["ready"])
        self.assertFalse(page.json()["ready"])
        self.assertIn("has not run yet", page.json()["message"])

    def test_status_and_page_after_a_run(self):
        make_page(self.tmp.name)
        status = self.client.get("/api/plugins/model-radar/status").json()
        page = self.client.get("/api/plugins/model-radar/page").json()
        self.assertEqual(status["counts"], {"worth_testing": 3, "watching": 1})
        self.assertTrue(page["ready"])
        self.assertIn("window.RADAR = {", page["html"])
        self.assertEqual(page["data_at"], "2026-12-19T06:00:00+00:00")

    def test_a_damaged_page_is_reported_not_raised(self):
        page = make_page(self.tmp.name)
        (page / "app.js").unlink()
        out = self.client.get("/api/plugins/model-radar/page")
        self.assertEqual(out.status_code, 200)
        self.assertFalse(out.json()["ready"])
        self.assertIn("app.js", out.json()["message"])

    def test_the_frame_loader_is_a_small_self_contained_data_document(self):
        """The radar page is too big for a data: URL (Chromium caps URLs at 2 MB and the page was 1983 KB on 19/12),
        so the frame gets a small loader that receives the page by message. The loader comes from the backend, so
        plugin.js holds no markup (catalog rule: no script markup in plugin.js)."""
        out = self.client.get("/api/plugins/model-radar/frame").json()
        self.assertTrue(out["ready"])
        prefix = "data:text/html;charset=utf-8;base64,"
        self.assertTrue(out["src"].startswith(prefix))
        self.assertLess(len(out["src"]), 8_000)
        loader = base64.b64decode(out["src"][len(prefix):]).decode()
        for needed in ("model-radar:ready", "model-radar:boot", "e.source !== parent", "document.write"):
            self.assertIn(needed, loader)
        self.assertNotRegex(loader, r"\b(?:src|href)\s*=")  # nothing fetched from anywhere

    # ---- settings ----

    def settings_file(self):
        return Path(self.tmp.name) / "state" / "settings.json"

    def test_settings_start_from_the_shipped_config_with_the_choices_the_page_needs(self):
        out = self.client.get("/api/plugins/model-radar/settings").json()
        self.assertTrue(out["ready"])
        self.assertEqual(out["settings"]["daily_time"], "06:00")
        self.assertEqual(out["problems"], [])
        swarm = next(m for m in out["choices"]["machines"] if m["id"] == "swarm")
        self.assertEqual((swarm["server"], swarm["key_env"]), ("http://127.0.0.1:8093/v1/models",
                                                               "EXAMPLE_SERVER_API_KEY"))
        self.assertEqual(out["choices"]["scopes"], ["speed-and-quality", "speed-only", "full-suite"])
        self.assertTrue(out["choices"]["discord_available"])
        self.assertIn("spark", out["choices"]["boxes"])

    def test_a_valid_change_is_saved_and_an_invalid_one_is_refused_without_writing(self):
        s = self.client.get("/api/plugins/model-radar/settings").json()["settings"]
        s["daily_time"] = "07:00"
        s["sources"]["x"].update(enabled=True, accounts=["@unsloth", "MiaAI_lab"])
        saved = self.client.put("/api/plugins/model-radar/settings", json=s).json()
        self.assertTrue(saved["ok"])
        self.assertEqual(json.loads(self.settings_file().read_text())["daily_time"], "07:00")
        s["daily_time"] = "teatime"
        refused = self.client.put("/api/plugins/model-radar/settings", json=s).json()
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["problems"][0]["where"], "daily_time")
        self.assertEqual(json.loads(self.settings_file().read_text())["daily_time"], "07:00")

    def test_hardware_size_editor_add_edit_reset_and_cli_validation(self):
        from contextlib import redirect_stdout
        from io import StringIO

        route = '/api/plugins/model-radar/settings'
        reply = self.client.get(route).json()
        hardware = reply['choices'].get('hardware_sizes', {})
        self.assertIn('spark', hardware)
        self.assertEqual(hardware['spark']['kind'], 'nvidia')
        self.assertIn('apple', reply['choices']['hardware_kinds'])
        s = reply['settings']
        with mock.patch('model_radar.schedule.sync', return_value={'ok': True, 'changed': False}):
            s['boxes']['mac'] = dict(label='MacBook Pro 16 GB', kind='apple', usable_gb=16, weights_gb=12)
            added = self.client.put(route, json=s).json()
            self.assertTrue(added['ok'], added)
            self.assertEqual(added['choices']['hardware_sizes']['mac']['weights_gb'], 12)
            s['boxes']['mac']['label'] = 'My Mac'
            edited = self.client.put(route, json=s).json()
            self.assertEqual(edited['choices']['boxes']['mac'], 'My Mac')
            saved = self.settings_file().read_bytes()
            s['boxes']['mac']['weights_gb'] = 17
            bad = self.client.put(route, json=s).json()
            self.assertFalse(bad['ok'], bad)
            problem, = bad['problems']
            out = StringIO()
            with redirect_stdout(out):
                code = run_cli(['hardware', 'set', 'mac', 'weights=17'], Path(self.tmp.name))
            self.assertEqual(code, 2, out.getvalue())
            self.assertIn(f"{problem['where']}: {problem['message']}", out.getvalue())
            self.assertEqual(self.settings_file().read_bytes(), saved)
            del s['boxes']['mac']
            s['boxes']['spark'] = dict(label='Overridden', kind='nvidia', usable_gb=128, weights_gb=80)
            overridden = self.client.put(route, json=s).json()
            self.assertTrue(overridden['ok'], overridden)
            self.assertNotIn('mac', overridden['choices']['hardware_sizes'])
            self.assertEqual(overridden['choices']['hardware_defaults']['spark'], hardware['spark'])
            del s['boxes']['spark']
            reset = self.client.put(route, json=s).json()
            self.assertTrue(reset['ok'], reset)
            self.assertEqual(reset['choices']['hardware_sizes'], hardware)

    def test_the_testing_switch_cannot_be_flipped_by_a_general_save(self):
        """Turning testing off while a test runs must ask first, so it has its own door (P4)."""
        s = self.client.get("/api/plugins/model-radar/settings").json()["settings"]
        s["testing"]["enabled"] = True
        out = self.client.put("/api/plugins/model-radar/settings", json=s).json()
        self.assertTrue(out["ok"])
        self.assertFalse(out["settings"]["testing"]["enabled"])
        self.assertIn("Testing switch", " ".join(out["notes"]))

    def test_a_body_that_is_not_settings_is_refused(self):
        out = self.client.put("/api/plugins/model-radar/settings", json=["not", "settings"])
        self.assertEqual(out.status_code, 200)
        self.assertFalse(out.json()["ok"])

    # ---- X ----

    def test_adding_an_x_account_asks_x_once_and_keeps_the_answer(self):
        from model_radar.net import FetchError
        from tests.test_x_accounts import Answers, found
        answers = Answers({"NewLab": found("NewLab"), "GhostLab": FetchError("HTTP 404", status=404)})
        with mock.patch("model_radar.hermes_plugin.x_fetch", return_value=answers):
            ok = self.client.post("/api/plugins/model-radar/x/check", json={"account": "@NewLab"}).json()
            gone = self.client.post("/api/plugins/model-radar/x/check", json={"account": "GhostLab"}).json()
            bad = self.client.post("/api/plugins/model-radar/x/check", json={"account": "not a handle"}).json()
        self.assertEqual((ok["status"], ok["handle"]), ("found", "NewLab"))
        self.assertEqual(gone["status"], "not_found")
        self.assertEqual(bad["status"], "invalid")
        self.assertEqual(answers.asked(), ["NewLab", "GhostLab"])
        checks = self.client.get("/api/plugins/model-radar/settings").json()["choices"]["x_checks"]
        self.assertEqual((checks["newlab"]["status"], checks["ghostlab"]["status"]), ("found", "not_found"))

    def test_settings_say_where_x_posts_come_from_and_how_many_are_saved(self):
        out = self.client.get("/api/plugins/model-radar/settings").json()["choices"]["x_posts"]
        self.assertEqual((out["source_found"], out["posts"]), (False, 0))  # no X scout in the tests' Hermes home
        self.assertIn("no X scout job", out["message"])
        rows = Path(self.tmp.name) / "state" / "x_rows.jsonl"
        rows.parent.mkdir(parents=True, exist_ok=True)
        rows.write_text('{"id": "1"}\n{"id": "2"}\n')
        out = self.client.get("/api/plugins/model-radar/settings").json()["choices"]["x_posts"]
        self.assertEqual(out["posts"], 2)

    # ---- testing ----

    def configure_testing(self):
        s = self.client.get("/api/plugins/model-radar/settings").json()["settings"]
        s["testing"].update(machine="swarm", server={"url": "https://10.0.0.9:8090/v1/models"},
                            downloads="/srv/radar-tests", launch="llama-server -m {model} --port {port}")
        self.assertTrue(self.client.put("/api/plugins/model-radar/settings", json=s).json()["ok"])

    def test_the_testing_switch_refuses_to_turn_on_until_it_is_set_up(self):
        out = self.client.post("/api/plugins/model-radar/testing", json={"on": True}).json()
        self.assertFalse(out["ok"])
        self.assertIn("testing.launch", {p["where"] for p in out["problems"]})
        self.configure_testing()
        self.assertTrue(self.client.post("/api/plugins/model-radar/testing", json={"on": True}).json()["ok"])
        status = self.client.get("/api/plugins/model-radar/testing").json()
        self.assertEqual((status["enabled"], status["machine"], status["current"]), (True, "swarm", None))

    def test_turning_testing_off_during_a_test_asks_first(self):
        from model_radar import testing
        self.configure_testing()
        self.client.post("/api/plugins/model-radar/testing", json={"on": True})
        state = Path(self.tmp.name) / "state"
        data = testing.load_state(state)
        data["current"] = {"key": "hf:org/New-GGUF", "kind": "candidate", "phase": "measuring-speed"}
        testing.save_state(state, data)
        asked = self.client.post("/api/plugins/model-radar/testing", json={"on": False}).json()
        self.assertEqual((asked["ok"], asked["needs_choice"]), (False, True))
        self.assertEqual([c["id"] for c in asked["choices"]], ["stop-now", "stop-after", "cancel"])
        kept = self.client.post("/api/plugins/model-radar/testing", json={"on": False, "choice": "cancel"}).json()
        self.assertTrue(kept["unchanged"])
        done = self.client.post("/api/plugins/model-radar/testing", json={"on": False, "choice": "stop-after"}).json()
        self.assertEqual((done["enabled"], done["stop"]), (False, "after-current"))

    def test_a_download_can_be_kept(self):
        from model_radar import testing
        state = Path(self.tmp.name) / "state"
        data = testing.load_state(state)
        data["downloads"]["hf:org/New-GGUF"] = {"path": "/x", "files": [], "bytes": 1, "at": "2026-12-19T10:00:00+00:00",
                                                "kept": False, "outcome": "worse"}
        testing.save_state(state, data)
        self.assertTrue(self.client.post("/api/plugins/model-radar/testing/keep", json={"key": "hf:org/New-GGUF"}).json()["ok"])
        self.assertFalse(self.client.post("/api/plugins/model-radar/testing/keep", json={"key": "nope"}).json()["ok"])

    # ---- the daily routine ----

    def test_settings_show_the_daily_jobs_real_time(self):
        job = {"found": True, "id": "j1", "expr": "30 7 * * *", "time": "07:30", "timezone": "Europe/London",
               "deliver": "local", "phone": False, "enabled": True, "message": ""}
        with mock.patch("model_radar.schedule.status", return_value=job):
            out = self.client.get("/api/plugins/model-radar/settings").json()
        self.assertEqual(out["choices"]["job"]["time"], "07:30")
        self.assertEqual(out["settings"]["daily_time"], "07:30")  # the job is the truth for the time

    def test_saving_a_new_time_moves_the_daily_job(self):
        s = self.client.get("/api/plugins/model-radar/settings").json()["settings"]
        s["daily_time"] = "07:15"
        with mock.patch("model_radar.schedule.sync", return_value={"ok": True, "changed": True, "message": ""}) as sync:
            out = self.client.put("/api/plugins/model-radar/settings", json=s).json()
        self.assertTrue(out["ok"])
        sync.assert_called_once_with(daily_time="07:15")
        self.assertIn("07:15", " ".join(out["notes"]))

    def test_when_the_job_cannot_be_moved_the_page_says_so(self):
        s = self.client.get("/api/plugins/model-radar/settings").json()["settings"]
        s["daily_time"] = "07:15"
        with mock.patch("model_radar.schedule.sync",
                        return_value={"ok": False, "changed": False, "message": "no daily job called 'Model Radar daily' yet"}):
            out = self.client.put("/api/plugins/model-radar/settings", json=s).json()
        self.assertTrue(out["ok"])  # the setting itself is saved
        self.assertIn("no daily job", " ".join(out["notes"]))

    def test_phone_alerts_switch_the_jobs_delivery(self):
        with mock.patch("model_radar.schedule.sync", return_value={"ok": True, "changed": True, "message": ""}) as sync:
            out = self.client.post("/api/plugins/model-radar/routine", json={"phone": True}).json()
        self.assertTrue(out["ok"])
        sync.assert_called_once_with(phone=True)
        bad = self.client.post("/api/plugins/model-radar/routine", json={"phone": "yes"}).json()
        self.assertFalse(bad["ok"])


@unittest.skipIf(FastAPI is None, "FastAPI is not installed")
class ServedProfileTests(unittest.TestCase):
    def test_routes_use_the_profile_hermes_is_serving(self):
        """One dashboard process serves several profiles: each request reads the served one's data and keys."""
        with tempfile.TemporaryDirectory() as tmp:
            served = Path(tmp) / "served"
            make_page(served / "plugin-data" / "model-radar")
            constants = types.ModuleType("hermes_constants")
            constants.get_hermes_home = lambda: served
            scope = types.ModuleType("agent.secret_scope")
            scope.get_secret = lambda name, default=None: "scoped"
            app = FastAPI()
            router = load_router()
            seen = []
            router.add_api_route("/probe", lambda: seen.append(net.secret_from_env("ANY_KEY")))
            app.include_router(router, prefix="/api/plugins/model-radar")
            env = {k: v for k, v in os.environ.items() if k != "MODEL_RADAR_DATA_DIR"}
            env["HERMES_HOME"] = str(Path(tmp) / "launch")
            modules = {"hermes_constants": constants, "agent": types.ModuleType("agent"), "agent.secret_scope": scope}
            with mock.patch.dict(sys.modules, modules), mock.patch.dict(os.environ, env, clear=True):
                client = TestClient(app)
                self.assertTrue(client.get("/api/plugins/model-radar/status").json()["ready"])
                client.get("/api/plugins/model-radar/probe")
            self.assertEqual(seen, ["scoped"])
            self.assertFalse((Path(tmp) / "launch").exists())


if __name__ == "__main__":
    unittest.main()
