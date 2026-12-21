import fcntl
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from model_radar import daily
from model_radar.cli import main
from model_radar.config import load_config

RUN_AT = "2026-12-19T06:02:11+00:00"


def write_run(state, generated_at=RUN_AT):
    latest = state / "reports" / "latest"
    latest.mkdir(parents=True, exist_ok=True)
    (latest / "run.json").write_text(json.dumps({"generated_at": generated_at,  # a run counts only its own changes
                                                 "counts": {"new": 31, "test": 0, "watch": 2, "promoted": 2}}))
    return "31 new models"


def write_page(out, generated_at=RUN_AT, families=1, tests=5, watch=32):
    out.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "app.js", "app.css"):
        (out / name).write_text(f"<!-- {name} new -->")
    data = {"generated_at": generated_at, "families": [{"family": "f"}] * families, "slots": [{"id": "swarm"}],
            "tests": [{"key": f"t{i}"} for i in range(tests)], "watch": [{"key": f"w{i}"} for i in range(watch)]}
    (out / "data.js").write_text("window.RADAR = " + json.dumps(data) + ";")
    (out / "fonts").mkdir(exist_ok=True)
    (out / "fonts" / "a.woff2").write_bytes(b"font")


class DailyRunTests(unittest.TestCase):
    """Sahil 18/12: run the radar once a day, reporting only, nothing posted anywhere."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.state, self.dest = root / "state", root / "review"
        self.state.mkdir()
        self.dest.mkdir()
        (self.dest / "index.html").write_text("<!-- yesterday's page -->")
        (self.dest / "stale.js").write_text("no longer built")
        os.chmod(self.dest / "index.html", 0o600)
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def fake_run(self, state):
        self.calls.append("run")
        return write_run(state)

    def fake_build(self, state, out):
        self.calls.append("build")
        write_page(out)

    def snapshot(self):
        return {p.relative_to(self.dest): (p.read_bytes(), p.stat().st_mtime_ns, stat.S_IMODE(p.stat().st_mode))
                for p in self.dest.rglob("*") if p.is_file()}

    def test_a_good_run_publishes_a_page_the_desktop_user_can_read(self):
        status, code = daily.daily(self.state, self.dest, self.fake_run, self.fake_build)
        self.assertEqual((code, status["ok"], status["step"]), (0, True, "done"))
        self.assertEqual(self.calls, ["run", "build"])
        self.assertEqual(sorted(str(p.relative_to(self.dest)) for p in self.dest.rglob("*") if p.is_file()),
                         ["app.css", "app.js", "data.js", "fonts/a.woff2", "index.html"])  # stale.js removed
        self.assertEqual((self.dest / "index.html").read_text(), "<!-- index.html new -->")
        for p in self.dest.rglob("*"):  # 0644/0755: the folder's access list then lets the desktop user read
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o755 if p.is_dir() else 0o644, p)
        saved = json.loads((self.state / "daily-status.json").read_text())
        self.assertEqual((saved["ok"], saved["generated_at"], saved["counts"]["new"]), (True, RUN_AT, 31))
        self.assertEqual(saved["watchlist"], {"test": 5, "watch": 32})  # what the page lists, not the run's changes
        self.assertFalse(list(self.state.glob(".page-*")))  # the build folder is cleaned up


    def test_the_daily_path_runs_offline_with_an_injected_fetch_and_agrees_through_the_page(self):
        """R1 round-2 G6: cli.run_radar + daily.daily offline (fake fetch), through page build and check_page."""
        import tempfile
        from model_radar import cli, daily as dl, surface
        from tests.test_pipeline import make_fetch, NOW as TNOW
        import shutil
        state = Path(tempfile.mkdtemp(prefix="daily-offline-"))
        self.addCleanup(shutil.rmtree, state, True)
        fetch = make_fetch()
        now = TNOW
        recs = [dict(source="aa", purpose=p, name="Qwen4 35B A3B", value=70, lower_better=False)
                for p in ("agentic", "coding", "overall", "reasoning", "long_context", "instruction")]
        (state / "bench-cache.json").write_text(json.dumps({"at": now.timestamp(), "records": recs}))
        (state / "bench-pages.json").write_text("{}")
        status, code = dl.daily(state, None, lambda s, fetch=None: cli.run_radar(s, fetch=fetch, now=now),
                                fetch=fetch)
        self.assertEqual(code, 0, status)
        run = json.loads((state / "reports" / "latest" / "run.json").read_text())
        out = state / "pagecheck"
        dl.build_page(state, out)
        page = surface.read_data(out)
        self.assertEqual(len(page.get("tests") or []), len(run.get("tests") or []))
        self.assertIn("windows", run)
        self.assertEqual(set(run["windows"]), {"daily_changes", "page_window", "rolling_7d_issued"})
        self.assertEqual(page.get("nextUp") or [], run.get("next_up") or [])
        self.assertEqual(page.get("budget") or {}, run.get("budget") or {})
        summary = (state / "reports" / "latest" / "summary.txt").read_text()
        b = run["budget"]
        self.assertIn("Recommendations this week:", summary)
        self.assertIn(f"{b['issued_this_run']} issued now", summary)
        self.assertIn(f"{b['queued_this_run']} queued", summary)

    def test_a_failed_run_keeps_the_last_good_page(self):
        before = self.snapshot()

        def broken(state):
            raise RuntimeError("huggingface.co did not answer")
        status, code = daily.daily(self.state, self.dest, broken, self.fake_build)
        self.assertEqual((code, status["ok"], status["step"]), (1, False, "run"))
        self.assertIn("did not answer", status["detail"])
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(json.loads((self.state / "daily-status.json").read_text())["ok"])
        self.assertFalse(list(self.state.glob(".page-*")))

    def test_a_page_built_from_another_run_is_not_published(self):
        before = self.snapshot()
        status, code = daily.daily(self.state, self.dest, self.fake_run,
                                   lambda state, out: write_page(out, generated_at="2026-12-18T15:41:19+00:00"))
        self.assertEqual((code, status["step"]), (1, "check"))
        self.assertEqual(self.snapshot(), before)

    def test_an_empty_page_is_not_published(self):
        before = self.snapshot()
        status, code = daily.daily(self.state, self.dest, self.fake_run, lambda state, out: write_page(out, families=0))
        self.assertEqual((code, status["step"]), (1, "check"))
        self.assertEqual(self.snapshot(), before)

    def test_a_missing_review_folder_is_not_created(self):
        gone = self.dest.parent / "not-there"  # it is set up once, with its access rights, never by the job
        status, code = daily.daily(self.state, gone, self.fake_run, self.fake_build)
        self.assertEqual((code, status["step"]), (1, "publish"))
        self.assertFalse(gone.exists())

    def test_a_second_run_while_one_is_going_does_nothing(self):
        with open(self.state / ".daily.lock", "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            status, code = daily.daily(self.state, self.dest, self.fake_run, self.fake_build)
        self.assertEqual((code, status["step"]), (0, "already running"))
        self.assertEqual(self.calls, [])

    def test_a_failed_build_reports_its_first_error_not_the_wrapper(self):
        """The first rehearsal's report read "ssError: Command ... returned non-zero exit status 1": the last 300
        characters, cut mid-word, naming the wrapper. The builder runs a helper, so the cause is the first error."""
        nested = ("Traceback (most recent call last):\n  File \"build_console_data.py\", line 45, in main\n"
                  "    with tempfile.TemporaryDirectory(dir=str(ROOT / \"state\")) as tmp:\n"
                  "FileNotFoundError: [Errno 2] No such file or directory: '/repo/state/tmpab12'\n"
                  "Traceback (most recent call last):\n  File \"build_console.py\", line 63, in main\n"
                  "subprocess.CalledProcessError: Command '[python3, build_console_data.py]' returned non-zero exit"
                  " status 1.\n")
        self.assertEqual(daily.first_error(nested),
                         "FileNotFoundError: [Errno 2] No such file or directory: '/repo/state/tmpab12'")
        self.assertEqual(daily.first_error("font not found: geist-sans-latin-400-normal.woff2\n"),
                         "font not found: geist-sans-latin-400-normal.woff2")
        self.assertEqual(daily.first_error(""), "")

    def test_the_one_line_report_says_what_happened(self):
        """The first scheduled run's line read "0 worth testing, 2 watching" while the page listed 5 and 32: it gave
        the run's own changes as if they were the watchlist. The line leads with what the page lists."""
        ok = daily.one_line({"ok": True, "step": "done", "generated_at": RUN_AT, "watchlist": {"test": 5, "watch": 32},
                             "counts": {"new": 31, "test": 0, "watch": 2, "promoted": 2}})
        self.assertEqual(ok, "Model Radar daily run done: data from 19 Dec 2026 06:02 UTC; watchlist 5 worth testing,"
                             " 32 watching; since the last run 31 new, 2 promoted on a re-check; review page updated.")
        bad = daily.one_line({"ok": False, "step": "run", "detail": "huggingface.co did not answer"})
        self.assertIn("FAILED", bad)
        self.assertIn("still shows the last good run", bad)
        self.assertEqual(len(bad.splitlines()), 1)

    def test_the_command_line_runs_it_and_prints_one_line(self):
        seen = {}

        def fake_daily(state, dest, run, build=None):
            seen.update(state=state, dest=dest, run=run)
            return {"ok": True, "step": "done", "generated_at": RUN_AT, "counts": {"new": 31, "test": 5, "watch": 30}}, 0
        original = daily.daily
        daily.daily = fake_daily
        try:
            out = io.StringIO()
            with redirect_stdout(out):
                rc = main(["--state", str(self.state), "daily", "--publish", str(self.dest)])
        finally:
            daily.daily = original
        self.assertEqual(rc, 0)
        self.assertEqual((seen["state"], seen["dest"]), (self.state, self.dest))
        self.assertTrue(callable(seen["run"]))
        self.assertEqual(len(out.getvalue().strip().splitlines()), 1)
        self.assertIn("review page updated", out.getvalue())


class ScheduleConfigTests(unittest.TestCase):
    def test_the_leaderboard_cache_expires_between_daily_runs(self):
        """A 06:00 run writes its cache a few minutes in, so a 24-hour cache is still fresh the next morning and
        the leaderboards would only refresh every other day."""
        self.assertLess(load_config()["radar"]["benchmarks"]["cache_hours"], 23)


def _load_page_builder():
    path = Path(__file__).resolve().parents[1] / "prototypes" / "console" / "build_console_data.py"
    spec = importlib.util.spec_from_file_location("build_console_data_under_test", path)
    assert spec and spec.loader, path
    module = importlib.util.module_from_spec(spec)
    saved = list(sys.path)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = saved
    return module


class FreshCheckoutTests(unittest.TestCase):
    def test_the_page_builder_keeps_its_scratch_files_in_the_data_folder_it_is_given(self):
        """The daily job runs a fresh checkout, which has no ./state folder (it is not in git). The rehearsal on
        18/12 failed at the build step because the builder made its scratch folder there."""
        builder = _load_page_builder()
        seen = {}

        class Stop(Exception):
            pass

        def record(*args, dir=None, **kwargs):
            seen["dir"] = dir
            raise Stop

        builder.tempfile = types.SimpleNamespace(TemporaryDirectory=record)
        with tempfile.TemporaryDirectory() as data:
            with self.assertRaises(Stop):
                builder.main(data, str(Path(data) / "data.js"))
            self.assertEqual(Path(seen["dir"]), Path(data))


if __name__ == "__main__":
    unittest.main()
