"""The independent review of 19/12/2026 (handoffs/model-radar-review-20261219/out/REVIEW-REPORT.md): one regression
per finding, at the public seam, each seen failing before its fix. P1-1 to P1-3 first, then the P2s that code can
show (P2-1 and P2-8 are wording and page code; P2-12 is a proposal document; P2-13 is the CPU end-to-end check)."""
import copy
import http.server
import io
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import model_radar
from model_radar import net, schedule, tester, testing, x_accounts
from model_radar import settings as st
from model_radar.config import load_config
from tests.test_plugin_api import FastAPI, TestClient, load_router
from tests.test_x_collect import Base as XCollectBase
from tests.test_x_collect import post

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
CAND = {"key": "hf:org/New-35B-GGUF", "slots": ["swarm"], "fit": {"spark": "UD-Q4_K_M (35.2 GB)"}}


class Engine:
    """A stand-in test engine; on_download / on_delete run inside the step, as a user's press would."""

    def __init__(self, on_download=None, on_delete=None):
        self.downloads, self.deleted, self.on_download, self.on_delete = 0, [], on_download, on_delete

    def download(self, cur, should_stop):
        self.downloads += 1
        if self.on_download and self.on_download(self, should_stop):
            return None
        return {"path": "/dl/x", "files": ["m.gguf"], "bytes": 1}

    def delete(self, download):
        self.deleted.append(download["path"])
        if self.on_delete:
            self.on_delete(download)

    def release(self, cur):
        pass

    def idle(self, machine):
        return True, ""

    def load(self, cur):
        return "m"

    def speed(self, cur):
        return {"tokens_per_second": 1.0}

    def quality(self, cur, full):
        return {"passed": 1, "total": 5}


class StateBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        self.conf = load_config()
        self.path = self.state / "settings.json"
        st.save(self.path, st.defaults(self.conf), self.conf)

    def tearDown(self):
        self.tmp.cleanup()

    def set_up_testing(self):
        s = st.defaults(self.conf)
        s["testing"].update(machine="swarm", server={"url": "https://10.0.0.9:8090/v1/models"},
                            downloads="/srv/radar-tests", launch="llama-server -m {model} --port {port}")
        st.save(self.path, s, self.conf)
        self.assertTrue(testing.switch(self.state, self.conf, True)["ok"])

    def tick(self, engine, candidates=(CAND,), now=NOW):
        return testing.tick(self.state, self.conf, engine, list(candidates), now=now)


class StopAndKeepDuringAStepTests(StateBase):
    """P1-1: a step works for a long time (a download can take hours); what the switch and Keep write meanwhile wins."""

    def test_stop_now_pressed_during_a_download_is_honoured(self):
        self.set_up_testing()

        def press_stop(engine, should_stop):
            if engine.downloads > 1:
                return False
            self.assertEqual(testing.switch(self.state, self.conf, False, "stop-now")["stop"], "now")
            return should_stop()  # the engine sees the request and drops the download

        engine = Engine(on_download=press_stop)
        self.tick(engine)  # picks the test
        self.tick(engine)  # the download, with Stop now pressed during it
        self.assertEqual(testing.load_state(self.state)["stop"], "now")
        self.assertEqual(testing.run(self.state, self.conf, engine, [CAND], now=NOW)["state"], "stopped")
        self.assertEqual(engine.downloads, 1)
        self.assertEqual([h["result"] for h in testing.load_state(self.state)["history"]], ["stopped"])

    def test_keep_pressed_during_a_step_survives_the_step(self):
        data = testing.load_state(self.state)
        data["downloads"]["hf:org/Loser"] = {"path": "/dl/loser", "files": ["m.gguf"], "bytes": 1,
                                             "at": NOW.isoformat(), "kept": False, "outcome": "worse"}
        data["downloads"]["hf:org/Other"] = {"path": "/dl/other", "files": ["o.gguf"], "bytes": 1,
                                             "at": (NOW - timedelta(days=9)).isoformat(), "kept": False,
                                             "outcome": "worse"}
        testing.save_state(self.state, data)
        engine = Engine(on_delete=lambda d: d["path"] == "/dl/other" and testing.keep(self.state, "hf:org/Loser"))
        self.tick(engine, ())
        self.assertTrue(testing.load_state(self.state)["downloads"]["hf:org/Loser"]["kept"])
        self.tick(engine, (), now=NOW + timedelta(days=3))
        self.assertNotIn("/dl/loser", engine.deleted)

    def test_a_test_in_progress_stops_when_testing_is_off_without_a_stop_request(self):
        self.set_up_testing()
        engine = Engine()
        self.tick(engine)  # picks the test
        s = st.load(self.path, self.conf)
        s["testing"]["enabled"] = False  # off, with no stop request recorded
        st.save(self.path, s, self.conf)
        self.assertEqual(self.tick(engine)["state"], "stopped")
        self.assertEqual(engine.downloads, 0)

    def test_stop_when_this_test_finishes_still_lets_it_finish(self):
        self.set_up_testing()
        engine = Engine()
        self.tick(engine)
        self.assertEqual(testing.switch(self.state, self.conf, False, "stop-after")["stop"], "after-current")
        self.assertEqual(testing.run(self.state, self.conf, engine, [CAND], now=NOW)["state"], "done")
        self.assertEqual(engine.downloads, 1)
        self.assertEqual(self.tick(engine)["state"], "off")


class DailyJobFromTheDashboardTests(unittest.TestCase):
    """P1-2: the dashboard service runs with PATH=/usr/local/bin:/usr/bin, which holds no `hermes`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.user_home, self.empty_path, self.hermes_home = root / "user", root / "empty-path", root / "hermes"
        for d in (self.user_home, self.empty_path, self.hermes_home / "cron"):
            d.mkdir(parents=True)
        (self.hermes_home / "cron" / "jobs.json").write_text(json.dumps({"jobs": [{
            "id": "e13f687f0303", "name": "Model Radar daily", "schedule": {"kind": "cron", "expr": "0 6 * * *"},
            "deliver": "local", "timezone": "Europe/London", "enabled": True}]}))
        env = {k: v for k, v in os.environ.items() if k != "MODEL_RADAR_HERMES"}
        env.update(PATH=str(self.empty_path), HOME=str(self.user_home))
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_hermes_is_found_in_the_users_own_bin_when_the_service_path_lacks_it(self):
        exe = self.user_home / ".local" / "bin" / "hermes"
        exe.parent.mkdir(parents=True)
        exe.write_text("#!/bin/sh\nexit 0\n")
        exe.chmod(0o755)
        self.assertEqual(schedule.hermes_cmd(), [str(exe)])

    def test_a_missing_hermes_is_reported_not_raised(self):
        for change in ({"daily_time": "07:30"}, {"phone": True}):
            out = schedule.sync(home=self.hermes_home, **change)
            self.assertEqual((out["ok"], out["changed"]), (False, False))
            self.assertIn("hermes", out["message"])

    def test_a_timeout_or_an_os_error_is_reported_not_raised(self):
        for error in (subprocess.TimeoutExpired(["hermes"], 120), PermissionError("denied")):
            def run(*args, error=error, **kwargs):
                raise error
            out = schedule.sync(home=self.hermes_home, daily_time="07:30", run=run, cmd=["hermes"])
            self.assertEqual(out["ok"], False)
            self.assertIn("daily job", out["message"])


class RedirectTests(unittest.TestCase):
    """P1-3: a key goes only to its own server. Loopback only: A answers with a redirect to B on another host name."""

    def setUp(self):
        seen = self.seen = []

        class Other(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.headers.get("Authorization"))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"data": []}')

            def log_message(self, *args):
                pass

        self.other = http.server.HTTPServer(("127.0.0.1", 0), Other)
        target = f"http://localhost:{self.other.server_port}/collect"

        class Redirecting(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", target)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Redirecting)
        for srv in (self.server, self.other):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1/models"

    def tearDown(self):
        for srv in (self.server, self.other):
            srv.shutdown()
            srv.server_close()

    def test_the_server_check_does_not_follow_a_redirect(self):
        fetch = net.Fetcher(local_hosts={"127.0.0.1"})
        with self.assertRaises(net.FetchError) as caught:
            fetch.get_local_json(self.url, headers={"Authorization": "Bearer FAKE-KEY"})
        self.assertEqual(caught.exception.status, 302)
        self.assertIn("redirect", str(caught.exception))
        self.assertEqual(self.seen, [])

    def test_the_test_engine_does_not_follow_a_redirect_from_a_local_server(self):
        status, _ = tester.urllib_http("GET", self.url, headers={"Authorization": "Bearer FAKE-KEY"})
        self.assertEqual(status, 302)
        self.assertEqual(self.seen, [])

    def test_a_public_redirect_keeps_a_key_only_on_the_same_host(self):
        handler = net.SameHostCredentials()
        req = urllib.request.Request("https://huggingface.co/org/m/resolve/main/f.gguf",
                                     headers={"Authorization": "Bearer T", "X-api-key": "K", "User-Agent": "u"})
        elsewhere = handler.redirect_request(req, io.BytesIO(), 302, "Found", {}, "https://cdn-lfs.hf.co/a?sig=1")
        self.assertIsNone(elsewhere.get_header("Authorization"))
        self.assertIsNone(elsewhere.get_header("X-api-key"))
        self.assertEqual(elsewhere.get_header("User-agent"), "u")
        same = handler.redirect_request(req, io.BytesIO(), 307, "Temporary Redirect", {},
                                        "https://huggingface.co/org/m2/resolve/main/f.gguf")
        self.assertEqual(same.get_header("Authorization"), "Bearer T")

    def test_a_key_is_dropped_on_a_different_port_or_scheme_too(self):
        """R2-P2-1: the key follows only the origin (scheme + host) it was meant for, matching the requests library
        (urllib compares hostname only, so it kept the key across ports and schemes)."""
        handler = net.SameHostCredentials()
        req = urllib.request.Request("https://huggingface.co/org/m/resolve/main/f.gguf",
                                     headers={"Authorization": "Bearer T", "X-api-key": "K"})
        for target in ("https://huggingface.co:8443/org/m/f.gguf", "http://huggingface.co/org/m/f.gguf",
                       "https://huggingface.co/org/m/f.gguf"):  # the last one: the origin itself, so the key stays
            gone = handler.redirect_request(req, io.BytesIO(), 302, "Found", {}, target)
            if target.endswith("f.gguf") and target.startswith("https://huggingface.co/org"):
                self.assertEqual(gone.get_header("Authorization"), "Bearer T", target)
            else:
                self.assertIsNone(gone.get_header("Authorization"), target)
                self.assertIsNone(gone.get_header("X-api-key"), target)


class TestingSwitchTests(StateBase):
    def test_turning_testing_off_works_even_when_other_settings_need_fixing(self):
        """P2-2: an update that drops the test machine from the list must not keep testing on."""
        self.set_up_testing()
        conf = copy.deepcopy(self.conf)
        conf["slots"] = [m for m in conf["slots"] if m["id"] != "swarm"]
        out = testing.switch(self.state, conf, False)
        self.assertEqual((out["ok"], out["enabled"]), (True, False))
        self.assertFalse(json.loads(self.path.read_text())["testing"]["enabled"])

    def test_turning_testing_off_with_an_unreadable_settings_file_is_a_plain_settings_problem(self):
        """R2-P2-6: it raised SettingsError, which the page showed as 'testing did not change'; it now says what is
        wrong. Nothing can run (and runs) with an unreadable settings file, so OFF stays refused only here."""
        self.set_up_testing()
        (self.state / "settings.json").write_text("{not json")
        out = testing.switch(self.state, self.conf, False)
        self.assertEqual((out["ok"], out["wants_off"]), (False, True))
        self.assertIn("settings.json", out["problems"][0]["where"])


class BusyReadingTests(unittest.TestCase):
    """P2-3: a busy reading the engine cannot use counts as busy ("can't tell counts as busy")."""

    def idle(self, value):
        body = f"{testing_gauge()} {value}\n".encode()
        eng = tester.LaunchEngine("http://127.0.0.1:1/v1/models", "http://127.0.0.1:2/v1/models", "x {model}", "/srv/t",
                                  http=lambda m, u, **k: (200, body) if u.endswith("/metrics") else (404, b""))
        return eng.idle("swarm")

    def test_an_unreadable_or_impossible_reading_counts_as_busy(self):
        for value in ("garbage", "nan", "inf", "-1"):
            ok, why = self.idle(value)
            self.assertFalse(ok, value)
            self.assertIn("cannot tell", why)

    def test_a_zero_reading_is_idle(self):
        self.assertEqual(self.idle("0"), (True, ""))


def testing_gauge():
    return sorted(tester.BUSY_GAUGES)[0]


class DamagedFilesTests(StateBase):
    """P2-4: a damaged or hand-edited file is reported as a problem, never raised as a crash."""

    def test_a_damaged_settings_file_is_a_settings_problem(self):
        self.path.write_text("{not json")
        with self.assertRaises(st.SettingsError) as caught:
            st.load(self.path, self.conf)
        self.assertIn("settings.json", caught.exception.problems[0]["where"])

    def test_settings_of_the_wrong_shape_are_reported(self):
        for where, value in (("testing", "on"), ("sources", []), ("machines", "x"), ("boxes", 3)):
            s = st.defaults(self.conf)
            s[where] = value
            self.assertIn(where, {p["where"] for p in st.validate(s, self.conf)})
            saved = st.defaults(self.conf)
            saved[where] = value
            self.path.write_text(json.dumps(saved))
            with self.assertRaises(st.SettingsError):
                st.load(self.path, self.conf)

    def test_a_test_in_an_unknown_step_fails_instead_of_sticking(self):
        self.set_up_testing()
        data = testing.load_state(self.state)
        data["current"] = {"key": "hf:o/m", "kind": "candidate", "phase": "sleeping", "machine": "swarm"}
        testing.save_state(self.state, data)
        out = self.tick(Engine(), ())
        self.assertEqual(out["state"], "failed")
        self.assertIn("unknown", out["detail"])
        self.assertIsNone(testing.load_state(self.state)["current"])

    def test_a_damaged_testing_record_does_not_stop_testing(self):
        self.set_up_testing()
        (self.state / testing.FILE).write_text(json.dumps({
            "current": "junk", "stop": "maybe", "history": [{"key": "hf:a/b", "result": "done"}, "junk"],
            "downloads": {"hf:c/d": {"path": "/dl/c"}, "hf:e/f": "junk"}, "baselines": []}))
        self.assertEqual(self.tick(Engine())["state"], "testing")

    def test_hand_edited_testing_settings_are_reported_by_a_step(self):
        s = st.defaults(self.conf)
        s["testing"].update(enabled=True, keep_days="two")
        self.path.write_text(json.dumps(s))
        out = self.tick(Engine())
        self.assertEqual(out["state"], "off")
        self.assertIn("keep_days", out["detail"])

    def test_an_account_check_without_a_time_still_reads(self):
        self.assertEqual(x_accounts.label({"status": "found"}), "found on X")
        self.assertEqual(x_accounts.label({"status": "not_found", "checked_at": "junk"}), "not found on X")

    def test_the_command_line_reports_a_damaged_settings_file(self):
        from model_radar import plugin_cli
        data = self.state / "data"
        (data / "state").mkdir(parents=True)
        (data / "state" / "settings.json").write_text("{not json")
        out = io.StringIO()
        with redirect_stdout(out):
            code = plugin_cli.run(["settings"], data)
        self.assertEqual(code, 2)
        self.assertIn("settings.json", out.getvalue())


@unittest.skipIf(FastAPI is None, "FastAPI is not installed")
class DamagedFilesOnThePageTests(unittest.TestCase):
    """P2-4 on the page: the routes answer with the problem instead of failing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        app = FastAPI()
        app.include_router(load_router(), prefix="/api/plugins/model-radar")
        self.client = TestClient(app)
        self.env = mock.patch.dict(os.environ, {"MODEL_RADAR_DATA_DIR": self.tmp.name})
        self.env.start()
        self.settings = Path(self.tmp.name) / "state" / "settings.json"
        self.settings.parent.mkdir(parents=True)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_testing_routes_report_a_damaged_settings_file(self):
        self.settings.write_text("{not json")
        for method, body in (("get", None), ("post", {"on": False})):
            reply = getattr(self.client, method)("/api/plugins/model-radar/testing", **({"json": body} if body else {}))
            self.assertEqual(reply.status_code, 200)
            self.assertEqual(reply.json()["ok"], False)
            self.assertIn("settings.json", reply.json()["problems"][0]["where"])

    def test_a_settings_save_of_the_wrong_shape_is_refused_not_crashed(self):
        conf = load_config()
        st.save(self.settings, st.defaults(conf), conf)
        body = st.defaults(conf)
        body["testing"] = "on"
        reply = self.client.put("/api/plugins/model-radar/settings", json=body)
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json()["ok"], False)
        self.assertIn("testing", {p["where"] for p in reply.json()["problems"]})


class TestAddressTests(unittest.TestCase):
    def test_a_test_address_without_a_port_is_refused_when_the_launch_command_uses_port(self):
        """P2-5: {port} is filled in from the test server's address."""
        conf = load_config()
        s = st.defaults(conf)
        s["testing"].update(machine="swarm", server={"url": "http://localhost/v1/models"}, downloads="/srv/t",
                            launch="llama-server -m {model} --port {port}")
        self.assertIn("testing.server.url", {p["where"] for p in st.validate(s, conf)})
        s["testing"]["launch"] = "llama-server -m {model} --port 8080"
        self.assertNotIn("testing.server.url", {p["where"] for p in st.validate(s, conf)})

    def test_the_engine_never_fills_port_with_none(self):
        for url, port in (("http://localhost/v1/models", 80), ("https://test.lan/v1/models", 443),
                          ("http://127.0.0.1:18892/v1/models", 18892)):
            self.assertEqual(tester.LaunchEngine(url, None, "x -m {model} --port {port}", "/srv/t").port, port)


class KeyNameTests(unittest.TestCase):
    def test_a_pasted_key_is_not_taken_for_a_key_name(self):
        """P2-6 and R2-P2-5: a key of capitals and digits (however long) is never a name; a name always has an
        underscore."""
        conf = load_config()

        def problems(name):
            s = st.defaults(conf)
            s["machines"] = {"swarm": {"live": {"url": "http://127.0.0.1:8093/v1/models", "key_env": name}}}
            return [p for p in st.validate(s, conf) if p["where"] == "machines.swarm.live.key_env"]

        refused = problems("ZZTESTKEY123456789ABC")
        self.assertTrue(refused)
        self.assertNotIn("ZZTESTKEY", refused[0]["message"])  # never shown back
        for name in ("EXAMPLE_SERVER_API_KEY", "HF_TOKEN"):
            self.assertEqual(problems(name), [], name)
        for name in ("HFTOKEN", "ABCD1234EFGH"):  # capitals with no underscore: refused (the shipped names are below)
            self.assertTrue(problems(name), name)

    def test_the_shipped_slots_use_underscore_names_only(self):
        from model_radar.config import load_config
        conf = load_config()
        names = sorted({slot.get("key_env") for slot in conf["slots"] if slot.get("key_env")} |
                       {m.get("live", {}).get("key_env") for m in st.defaults(conf)["machines"].values()
                        if m.get("live", {}).get("key_env")})
        self.assertTrue(all("_" in n for n in names), names)


class XPostsFileTests(XCollectBase):
    def test_an_unreadable_posts_file_is_left_alone(self):
        """P2-7: a read error other than 'no file yet' must not end with the file replaced. A folder stands where the
        posts file should be: unreadable as a file for any user, root included (a locked file is not)."""
        self.scout_saved(post(1857000000000000009))
        self.posts.mkdir()
        (self.posts / "keep-me").write_text("old")
        out = self.collect()
        self.assertEqual(out["ok"], False)
        self.assertIn("could not be read", out["message"])
        self.assertEqual((self.posts / "keep-me").read_text(), "old")


class ResumedDownloadTests(unittest.TestCase):
    def test_a_server_that_ignores_the_resume_is_handled_without_reading_the_file_into_memory(self):
        """P2-9: the whole file arrived after the partial one; it is put right by streaming, not read_bytes()."""
        with tempfile.TemporaryDirectory() as tmp:
            dl, body = Path(tmp) / "dl", b"y" * 100
            folder = dl / "org__M-GGUF"
            folder.mkdir(parents=True)
            (folder / "M.Q2_K.gguf.part").write_bytes(b"y" * 40)

            def http(method, url, body_=None, headers=None, timeout=30, sink=None, **kw):
                if "/api/models/" in url:
                    return 200, json.dumps({"siblings": [{"rfilename": "M.Q2_K.gguf", "size": 100}]}).encode()
                sink(body)  # the server ignored Range: the whole file, with 200
                return 200, b""
            engine = tester.LaunchEngine("http://127.0.0.1:18892/v1/models", None, "x {model}", str(dl), http=http,
                                         free_bytes=10**12)
            with mock.patch.object(Path, "read_bytes", side_effect=AssertionError("read the whole file")):
                engine.download({"key": "hf:org/M-GGUF", "repo": "org/M-GGUF", "variant": "Q2_K"}, lambda: False)
            self.assertEqual((folder / "M.Q2_K.gguf").read_bytes(), body)


class SimultaneousSavesTests(StateBase):
    """P2-10: two changes at the same moment both land (each reads, changes and writes under one lock)."""

    def test_two_settings_changes_at_the_same_moment_both_land(self):
        real = st.load

        def slow(*args, **kwargs):
            s = real(*args, **kwargs)
            time.sleep(0.2)
            return s
        with mock.patch.object(st, "load", slow):
            threads = [threading.Thread(target=st.update, args=(self.path, self.conf,
                                                                lambda s, h=h: st.add_accounts(s, [h])))
                       for h in ("NewLab", "OtherLab")]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        accounts = st.load(self.path, self.conf)["sources"]["x"]["accounts"]
        self.assertIn("NewLab", accounts)
        self.assertIn("OtherLab", accounts)

    def test_two_account_checks_at_the_same_moment_both_land(self):
        real = x_accounts.statuses

        def slow(state):
            data = real(state)
            time.sleep(0.2)
            return data
        with mock.patch.object(x_accounts, "statuses", slow):
            threads = [threading.Thread(target=x_accounts.record, args=(self.state, {"handle": h, "status": "found"}))
                       for h in ("NewLab", "OtherLab")]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(set(x_accounts.statuses(self.state)), {"newlab", "otherlab"})


class KeepDuringADeletingStepTests(StateBase):
    """R2-P1-1 (review 19/12 round 2): the same step that deletes (speed-only) can also be the step Keep lands in."""

    def test_keep_pressed_during_a_speed_only_step_survives_the_finish(self):
        self.set_up_testing()
        answer = {}

        def press(cur):
            answer["kept"] = testing.keep(self.state, cur["key"])
            return {"tokens_per_second": 1.0}
        engine = Engine()
        engine.speed = press
        final = testing.run(self.state, self.conf, engine, [CAND], now=NOW)  # speed-only: the finish deletes
        self.assertEqual((final["state"], answer["kept"], final["detail"].split(': ')[-1]), ("done", True, "no baseline"))
        self.assertEqual(engine.deleted, [])
        self.assertTrue(testing.load_state(self.state)["downloads"]["hf:org/New-35B-GGUF"]["kept"])

    def test_keep_pressed_as_the_download_is_deleted_is_honoured(self):
        data = testing.load_state(self.state)
        data["downloads"]["hf:org/Loser"] = {"path": "/dl/loser", "files": ["m.gguf"], "bytes": 1,
                                             "at": (NOW - timedelta(days=9)).isoformat(), "kept": False,
                                             "outcome": "worse"}
        testing.save_state(self.state, data)

        def press(download):
            if download["path"] == "/dl/loser":
                testing.keep(self.state, "hf:org/Loser")
        self.tick(Engine(on_delete=press), ())
        self.assertIn("hf:org/Loser", testing.load_state(self.state)["downloads"])

    def test_a_keep_pressed_between_the_recheck_and_the_delete_is_honoured(self):
        """The milliseconds window in the tick's expiry clean-up."""
        self.set_up_testing()
        answer = {}

        def press(download):
            answer["kept"] = testing.keep(self.state, "hf:org/Loser")
            return None
        data = testing.load_state(self.state)
        data["downloads"]["hf:org/Loser"] = {"path": "/dl/loser", "files": ["m.gguf"], "bytes": 1,
                                             "at": (NOW - timedelta(days=9)).isoformat(), "kept": False,
                                             "outcome": "worse"}
        testing.save_state(self.state, data)
        self.tick(Engine(on_delete=press), ())
        self.assertEqual(answer["kept"], True)
        self.assertTrue(testing.load_state(self.state)["downloads"]["hf:org/Loser"]["kept"])


class SmallRound2Tests(unittest.TestCase):
    """The round-2 P2s that code can show. R2-P2-1's credential rule and R2-P2-6's OFF wording are judged in text."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "hermes"
        (self.home / "cron").mkdir(parents=True)
        env = {k: v for k, v in os.environ.items() if k not in ("MODEL_RADAR_HERMES", "HERMES_HOME")}
        env["HERMES_HOME"] = str(self.home)
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_a_daily_job_record_without_its_id_or_schedule_is_skipped(self):
        """R2-P2-2: it raised KeyError; it now reports 'not found' without an id."""
        (self.home / "cron" / "jobs.json").write_text(json.dumps({"jobs": [
            {"name": "Model Radar daily", "schedule": {"expr": "0 6 * * *"}, "deliver": "local"}]}))
        st = schedule.status()
        self.assertEqual((st.get("found"), st.get("id")), (False, None))
        self.assertIn("no id", st["message"])
        out = schedule.sync(daily_time="07:30")
        self.assertEqual((out["ok"], out["changed"]), (False, False))
        self.assertIn("no id", out["message"])

    def test_a_broken_daily_job_list_is_reported(self):
        (self.home / "cron" / "jobs.json").write_text("{not json")
        out = schedule.sync(daily_time="07:30")
        self.assertEqual(out["ok"], False)
        self.assertIn("cron job list", out["message"])

    def test_a_12_capital_key_is_not_a_key_name(self):
        """R2-P2-5: the rule let 12 characters through (ABCD1234EFGH); a name always carries an underscore."""
        self.assertTrue(st._key_name("EXAMPLE_SERVER_API_KEY"))
        self.assertFalse(st._key_name("HFTOKEN"))  # the round-1 rule took it; it is refused with the same message now
        self.assertFalse(st._key_name("ABCD1234EFGH"))
        self.assertFalse(st._key_name("ZZTESTKEY123456789ABC"))

    def test_the_shipped_key_names_pass_the_stricter_rule(self):
        conf = load_config()
        s = st.defaults(conf)
        self.assertFalse([p for p in st.validate(s, conf) if "key_env" in p["where"]])

    def test_the_plain_commands_report_a_damaged_settings_file(self):
        """R2-P2-3: x-collect and run ended in a traceback; they now print the plain problem and exit 2."""
        from model_radar import cli
        state = Path(self.tmp.name) / "state"
        state.mkdir()
        (state / "settings.json").write_text("{not json")
        for argv in (["--state", str(state), "x-collect"], ["--state", str(state), "run"]):
            code = cli.main(argv)
            self.assertEqual(code, 2, argv)  # plain-English problem already printed


class SmallThingsTests(unittest.TestCase):
    def test_the_package_version_is_the_plugins(self):
        """P2-11."""
        shipped = re.search(r"^version:\s*(\S+)", (ROOT / "plugin.yaml").read_text(), re.M).group(1)
        self.assertEqual(model_radar.__version__, shipped)

    def test_no_pause_after_the_last_failed_try(self):
        """P2-14: the pause is between tries, not after the last one."""
        def opener(req, timeout):
            raise urllib.error.URLError("down")
        fetch = net.Fetcher(pause_s=0, opener=opener)
        with mock.patch.object(net.time, "sleep") as slept, self.assertRaises(net.FetchError):
            fetch.get_json("https://example.invalid/x")
        self.assertEqual(slept.call_count, 1)

    def test_one_atomic_writer_for_every_state_file(self):
        """P2-14: the write-whole-file-at-once block lived in five copies that had drifted."""
        from model_radar import files
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.json"
            files.write_atomic(path, "x")
            self.assertEqual((path.read_text(), oct(path.stat().st_mode & 0o777)), ("x", "0o600"))
            with self.assertRaises(TypeError):
                files.write_atomic(path, None)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir() if not p.name.endswith(".lock")), ["a.json"])
        copies = [p.name for p in (ROOT / "src" / "model_radar").glob("*.py") if "mkstemp" in p.read_text()]
        self.assertEqual(copies, ["files.py"])


if __name__ == "__main__":
    unittest.main()
