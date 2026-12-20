"""Catalog review 20/12 (NousResearch/hermes-agent#173612, reviewer whyyagswhy): one regression per finding, written
against the reviewed pin a6bcfb4 before the fix. The reviewer's cited lines are examples: every spawn path, every
Hermes-home read and every outside URL that reaches the page is covered, not only the cited ones."""
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from model_radar import collectors, daily, net, recipes, schedule, x_collect
from model_radar import settings as st
from model_radar import tester as te
from model_radar.config import load_config

ROOT = Path(__file__).resolve().parents[1]
SECRETS = {"OPENAI_API_KEY": "sk-test-not-real", "GH_TOKEN": "ghp_test_not_real", "GITHUB_TOKEN": "ghp_also_fake",
           "HF_TOKEN": "hf_fake", "HERMES_YOLO_MODE": "1", "ANTHROPIC_API_KEY": "fake", "MY_SPARK_KEY": "fake",
           "AWS_SECRET_ACCESS_KEY": "fake", "SOME_PASSWORD": "fake", "DISCORD_BOT_TOKEN": "fake"}


def _leaks(env):
    return sorted(k for k in SECRETS if k in (env or {}))


class ChildEnvironment(unittest.TestCase):
    """Finding 1: no child process gets the parent's keys or Hermes run settings (yolo/approval mode)."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, SECRETS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cron_edit_gets_a_minimal_environment(self):
        seen = {}
        home = Path(tempfile.mkdtemp())
        (home / "cron").mkdir()
        (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": [
            {"id": "abc", "name": schedule.JOB_NAME, "schedule": {"expr": "0 6 * * *"}, "deliver": "local"}]}))

        def run(argv, **kwargs):
            seen.update(kwargs)
            return subprocess.CompletedProcess(argv, 0, "", "")

        out = schedule.sync(home=home, daily_time="07:30", run=run, cmd=["hermes"])
        self.assertTrue(out["ok"], out)
        self.assertIn("env", seen, "the child must get an explicit environment, not the parent's")
        self.assertEqual(_leaks(seen["env"]), [])
        self.assertEqual(seen["env"].get("HERMES_HOME"), str(home))
        self.assertIn("PATH", seen["env"])

    def test_test_server_launch_gets_a_minimal_environment(self):
        seen = {}
        dl = Path(tempfile.mkdtemp())
        (dl / "org--m").mkdir()
        (dl / "org--m" / "m-Q4_K_M.gguf").write_bytes(b"x")

        class Proc:
            returncode = None

            def poll(self):
                return None

            def terminate(self):
                self.returncode = -15

            def kill(self):
                self.returncode = -9

            def wait(self, timeout=None):
                return self.returncode

        def popen(argv, **kwargs):
            seen.update(kwargs)
            return Proc()

        with mock.patch.dict(os.environ, {"CUDA_VISIBLE_DEVICES": "1"}):
            eng = te.LaunchEngine("http://127.0.0.1:8090/v1/models", None, "llama-server -m {model} --port {port}",
                                  str(dl), popen=popen, sleep=lambda s: None, http=lambda *a, **k: (200, b"{}"),
                                  load_timeout=0)
            eng._folder = lambda repo: dl / "org--m"
            try:
                eng.load({"repo": "org/m", "variant": "Q4_K_M"})
            except te.EngineError:
                pass  # load_timeout=0 gives up at once; the spawn is what is checked
        self.assertIn("env", seen, "the test server must get an explicit environment, not the parent's")
        self.assertEqual(_leaks(seen["env"]), [])
        self.assertEqual(seen["env"].get("CUDA_VISIBLE_DEVICES"), "1", "GPU selection still reaches the server")

    def test_community_lookup_gets_a_minimal_environment(self):
        seen = {}

        def run(argv, **kwargs):
            seen.update(kwargs)
            return subprocess.CompletedProcess(argv, 0, '{"items": []}', "")

        with mock.patch.object(collectors.subprocess, "run", run):
            collectors.community_rows({"command": ["true"]}, 7)
        self.assertIn("env", seen)
        self.assertEqual(_leaks(seen["env"]), [])

    def test_page_builder_gets_a_minimal_environment(self):
        seen = {}

        def run(argv, **kwargs):
            seen.update(kwargs)
            return subprocess.CompletedProcess(argv, 0, "", "")

        with mock.patch.dict(os.environ, {"MODEL_RADAR_FONTS": "/fonts"}), \
                mock.patch.object(daily.subprocess, "run", run):
            daily.build_page(Path("/nonexistent-state"), Path("/nonexistent-out"))
        self.assertIn("env", seen)
        self.assertEqual(_leaks(seen["env"]), [])
        self.assertEqual(seen["env"].get("MODEL_RADAR_FONTS"), "/fonts", "the builder's own setting still passes")

    def test_no_spawn_anywhere_inherits_the_environment(self):
        """Class check: every subprocess call in the engine and the page builder names its environment."""
        import re
        missing = []
        for path in [*sorted((ROOT / "src" / "model_radar").glob("*.py")), ROOT / "prototypes" / "console" /
                     "build_console.py"]:
            text = path.read_text()
            for m in re.finditer(r"(subprocess\.(?:run|Popen|call|check_output|check_call)|self\.popen|run)\(", text):
                if m.group(1) == "run" and not re.search(r"\br = run\(|=\s*run\(", text[max(0, m.start() - 12):m.end()]):
                    continue
                call = text[m.start(): text.find(")\n", m.start()) + 1]
                if "env=" not in call:
                    missing.append(f"{path.name}:{text[:m.start()].count(chr(10)) + 1}")
        self.assertEqual(missing, [])


class ActiveProfileHome(unittest.TestCase):
    """Finding 2: the Hermes home is the active profile's (Hermes's own resolver at call time), not HERMES_HOME."""

    def test_hermes_home_follows_the_active_profile(self):
        served = Path(tempfile.mkdtemp())
        fake = types.ModuleType("hermes_constants")
        fake.get_hermes_home = lambda: served
        with mock.patch.dict(sys.modules, {"hermes_constants": fake}), \
                mock.patch.dict(os.environ, {"HERMES_HOME": "/launch/profile-a"}):
            self.assertEqual(schedule.hermes_home(), served)

    def test_status_and_scout_read_the_served_profile(self):
        launch, served = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        for home, job in ((launch, "launch"), (served, "served")):
            (home / "cron").mkdir()
            (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": [
                {"id": job, "name": schedule.JOB_NAME, "schedule": {"expr": "0 6 * * *"}}]}))
        fake = types.ModuleType("hermes_constants")
        fake.get_hermes_home = lambda: served
        with mock.patch.dict(sys.modules, {"hermes_constants": fake}), \
                mock.patch.dict(os.environ, {"HERMES_HOME": str(launch)}):
            self.assertEqual(schedule.status()["id"], "served")
            path, why = x_collect.scout_output()
            self.assertIn("no X scout job", why)  # read from the served profile's list (it has no scout)

    def test_standalone_run_still_uses_hermes_home(self):
        with mock.patch.dict(sys.modules, {"hermes_constants": None}), \
                mock.patch.dict(os.environ, {"HERMES_HOME": "/standalone/home"}):
            self.assertEqual(schedule.hermes_home(), Path("/standalone/home"))


class ServerAddresses(unittest.TestCase):
    """Finding 3: plain http only on loopback, and never an address carrying a user name or password."""

    def setUp(self):
        self.conf = load_config()
        self.s = st.defaults(self.conf)

    def problems(self, url, where="machines"):
        s = json.loads(json.dumps(self.s))
        if where == "machines":
            s["machines"]["swarm"] = {"live": {"url": url, "key_env": "MY_SPARK_KEY"}}
        else:
            s["testing"].update(machine="swarm", server={"url": url}, launch="llama-server -m {model} --port {port}",
                                downloads="~/models")
        return [p for p in st.validate(s, self.conf) if p["where"].endswith(".url")]

    def test_plain_http_beyond_loopback_is_refused(self):
        for url in ("http://192.0.2.10:8093/v1/models", "http://10.0.0.5:8000/v1/models",
                    "http://studio.local:1234/v1/models", "http://127.0.0.1.attacker.example:80/v1/models"):
            self.assertTrue(self.problems(url), url)
            self.assertTrue(self.problems(url, "testing"), url)

    def test_https_anywhere_and_http_on_loopback_are_fine(self):
        for url in ("https://192.0.2.10:8093/v1/models", "http://127.0.0.1:8093/v1/models",
                    "http://localhost:8093/v1/models", "http://[::1]:8093/v1/models", "http://127.0.0.2:8093/v1/models"):
            self.assertEqual(self.problems(url), [], url)

    def test_user_names_and_passwords_in_the_address_are_refused(self):
        for url in ("http://user:password@127.0.0.1:8093/v1/models", "https://user@spark.example/v1/models",
                    "https://:secret@spark.example/v1/models"):
            self.assertTrue(self.problems(url), url)

    def test_the_server_check_refuses_them_at_call_time_too(self):
        f = net.Fetcher(local_hosts={"192.0.2.10", "127.0.0.1"},
                        opener=lambda *a, **k: self.fail("must not be called"))
        for url in ("http://192.0.2.10:8093/v1/models", "http://user:pw@127.0.0.1:8093/v1/models"):
            with self.assertRaises(net.FetchError, msg=url):
                f.get_local_json(url, headers={"Authorization": "Bearer x"})

    def test_server_hosts_never_lists_a_refused_address(self):
        slots = [{"live": {"url": "http://192.0.2.10:8093/v1/models"}},
                 {"live": {"url": "http://user:pw@127.0.0.1:8093/v1/models"}},
                 {"live": {"url": "https://spark.example/v1/models"}}]
        self.assertEqual(st.server_hosts(slots), {"spark.example"})

    def test_testing_never_sends_a_key_over_plain_http_beyond_loopback(self):
        calls = []
        eng = te.LaunchEngine("http://192.0.2.10:8090/v1/models", "http://192.0.2.11:8091/v1/models", "x {model}",
                              tempfile.mkdtemp(), test_key="k", live_key="k2",
                              http=lambda *a, **k: calls.append((a, k)) or (200, b"{}"))
        for url in ("http://192.0.2.10:8090/v1/models", "http://192.0.2.11:8091/metrics"):
            with self.assertRaises(te.EngineError, msg=url):
                eng._http("GET", url)
        self.assertEqual(calls, [])


class OutsideLinks(unittest.TestCase):
    """Finding 4: only http(s) links from outside sources reach the ledger, the page data and the page."""

    HOSTILE = ("javascript:alert(1)", "JavaScript:alert(1)", " javascript:alert(1)", "data:text/html,<script>x</script>",
               "vbscript:msgbox(1)", "jav&#x61;script:alert(1)")

    def test_gpuwerk_drops_non_web_links(self):
        for href in self.HOSTILE:
            html = ("<table><tr><th>Model</th><th>Engine</th><th>Decode</th></tr>"
                    f'<tr><td>Qwen3-30B</td><td>vLLM</td><td><a href="{href}">42</a></td></tr></table>')
            rows = recipes.gpuwerk(html)
            self.assertTrue(rows, href)
            for r in rows:
                for key in ("url", "source_url"):
                    if r.get(key):
                        self.assertRegex(r[key], r"^https?://", f"{href} -> {key}={r[key]}")

    def test_web_url_helper(self):
        for bad in (*self.HOSTILE, "", None, "//evil.example/x", "ftp://x/y", "https://", "https://user:pw@x.example/"):
            self.assertIsNone(net.web_url(bad), bad)
        self.assertEqual(net.web_url("https://gpuwerk.com/docs/x"), "https://gpuwerk.com/docs/x")
        self.assertEqual(net.web_url("HTTP://Example.com/a"), "HTTP://Example.com/a")

    def test_page_data_carries_only_web_links(self):
        sys.path.insert(0, str(ROOT / "prototypes" / "console"))
        try:
            import build_console_data as b
        finally:
            sys.path.pop(0)
        data = {"recipes": [{"url": "javascript:alert(1)", "source_url": "https://ok.example/a", "title": "t"}],
                "nested": {"deep": [{"example": "data:text/html,x", "html_url": "https://github.com/x/y"}]},
                "text_only": "javascript:alert(1) is just a string here"}
        clean = b.web_links_only(data)
        self.assertIsNone(clean["recipes"][0]["url"])
        self.assertEqual(clean["recipes"][0]["source_url"], "https://ok.example/a")
        self.assertIsNone(clean["nested"]["deep"][0]["example"])
        self.assertEqual(clean["nested"]["deep"][0]["html_url"], "https://github.com/x/y")
        self.assertEqual(clean["text_only"], data["text_only"])  # only link fields are links

    def test_every_page_link_goes_through_the_web_url_check(self):
        import re
        app = (ROOT / "prototypes" / "console" / "src" / "app.js").read_text()
        raw = re.findall(r'href="\$\{esc\((?!webUrl\()', app)
        self.assertEqual(raw, [], "every href built from data must pass webUrl()")
        self.assertNotRegex(app, r"window\.open\((?!webUrl\()")
        self.assertIn("const webUrl =", app)


if __name__ == "__main__":
    unittest.main()
