"""Testing (E10 P4; Sahil 18/12 c, decided (2), 19/12 yes): a switch that is off by default and has its own door.

Turning it off while a test runs asks: stop now, stop when this test finishes, or close without applying. A test is
download, measure speed, short quality check against what the machine runs now (or speed only, or the full set). Tests
run on the test server only while the machine is idle and never touch the serving model. Losing downloads are deleted
after keep_days unless kept; a speed-only test deletes its download at once. The incumbent is measured on the same
test server first, so the comparison is like for like.
"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from model_radar import settings as st
from model_radar import testing
from model_radar.config import load_config

NOW = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
CANDIDATE = {"key": "hf:org/New-35B-GGUF", "url": "https://huggingface.co/org/New-35B-GGUF", "slots": ["swarm"],
             "fit": {"spark": "UD-Q4_K_M (35.2 GB)", "rig_single": "published recipe; below the quality floor"}}


class FakeEngine:
    """Stands in for the test server and Hugging Face; records every call. Quality: the share of the set passed."""

    def __init__(self, busy=False, loads_after=0, speed=50.0, quality=None, fail_at=None):
        self.busy, self.loads_after, self.speed_value, self.fail_at = busy, loads_after, speed, fail_at
        self.quality_by_key = quality or {}
        self.calls, self.deleted, self.released = [], [], []

    def _step(self, name, cur):
        self.calls.append((name, cur["key"]))
        if self.fail_at == name:
            raise testing.EngineError(f"{name} broke")

    def idle(self, machine):
        self.calls.append(("idle", machine))
        return (not self.busy, "swarm is serving 2 requests" if self.busy else "")

    def download(self, cur, should_stop):
        self._step("download", cur)
        return {"path": f"/dl/{cur['key'].replace(':', '_').replace('/', '_')}", "files": ["m.gguf"], "bytes": 10}

    def load(self, cur):
        self._step("load", cur)
        if self.loads_after > 0:
            self.loads_after -= 1
            return None
        return cur["key"].split("/")[-1]

    def speed(self, cur):
        self._step("speed", cur)
        return {"tokens_per_second": self.speed_value}

    def quality(self, cur, full):
        self._step("quality", cur)
        passed = self.quality_by_key.get(cur["key"], 4)
        return {"passed": passed, "total": 15 if full else 5}

    def release(self, cur):
        self.released.append(cur["key"])

    def delete(self, download):
        self.deleted.append(download["path"])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        self.conf = load_config()

    def tearDown(self):
        self.tmp.cleanup()

    def configure(self, **testing_settings):
        s = st.defaults(self.conf)
        s["testing"].update({"machine": "swarm", "server": {"url": "https://10.0.0.9:8090/v1/models"},
                             "downloads": "/srv/radar-tests", "baseline_repo": "org/Incumbent-35B-GGUF",
                             "launch": "llama-server -m {model} --port {port} -ngl 99"}, **testing_settings)
        st.save(self.state / "settings.json", s, self.conf)

    def enabled(self):
        return st.load(self.state / "settings.json", self.conf)["testing"]["enabled"]

    def tick(self, engine, now=NOW, candidates=(CANDIDATE,)):
        return testing.tick(self.state, self.conf, engine, list(candidates), now=now)

    def run_until_idle(self, engine, now=NOW, limit=30):
        for _ in range(limit):
            out = self.tick(engine, now=now)
            if out["state"] in ("off", "nothing to test", "stopped"):
                return out
        raise AssertionError("testing never settled")


class SwitchTests(Base):
    def test_testing_starts_off_and_needs_a_machine_and_a_test_server_to_turn_on(self):
        self.assertFalse(st.defaults(self.conf)["testing"]["enabled"])
        out = testing.switch(self.state, self.conf, on=True)
        self.assertFalse(out["ok"])
        self.assertEqual({p["where"] for p in out["problems"]},
                         {"testing.machine", "testing.server", "testing.downloads", "testing.launch"})
        self.configure()
        self.assertTrue(testing.switch(self.state, self.conf, on=True)["ok"])
        self.assertTrue(self.enabled())

    def test_turning_off_with_no_test_running_just_turns_off(self):
        self.configure()
        testing.switch(self.state, self.conf, on=True)
        self.assertEqual(testing.switch(self.state, self.conf, on=False), {"ok": True, "enabled": False, "stop": None})

    def test_turning_off_during_a_test_asks_first_with_the_three_choices(self):
        self.configure()
        testing.switch(self.state, self.conf, on=True)
        self.tick(FakeEngine())  # starts the first test (the incumbent's baseline)
        out = testing.switch(self.state, self.conf, on=False)
        self.assertEqual((out["ok"], out["needs_choice"]), (False, True))
        self.assertEqual([c["id"] for c in out["choices"]], ["stop-now", "stop-after", "cancel"])
        self.assertEqual(out["running"]["kind"], "baseline")
        self.assertTrue(self.enabled())  # asking changed nothing

    def test_close_without_applying_changes_nothing(self):
        self.configure()
        testing.switch(self.state, self.conf, on=True)
        self.tick(FakeEngine())
        before = testing.load_state(self.state)
        out = testing.switch(self.state, self.conf, on=False, choice="cancel")
        self.assertEqual((out["ok"], out.get("unchanged")), (True, True))
        self.assertTrue(self.enabled())
        self.assertEqual(testing.load_state(self.state), before)

    def test_stop_now_ends_the_running_test_at_once(self):
        self.configure()
        testing.switch(self.state, self.conf, on=True)
        engine = FakeEngine()
        self.tick(engine)
        self.tick(engine)  # downloaded
        testing.switch(self.state, self.conf, on=False, choice="stop-now")
        self.assertFalse(self.enabled())
        out = self.tick(engine)
        self.assertEqual(out["state"], "stopped")
        self.assertEqual(testing.load_state(self.state)["history"][-1]["result"], "stopped")
        self.assertIn("hf:org/Incumbent-35B-GGUF", engine.released)
        self.assertEqual(self.tick(engine)["state"], "off")  # and nothing new starts

    def test_stop_after_lets_the_running_test_finish_then_stops(self):
        self.configure()
        testing.switch(self.state, self.conf, on=True)
        engine = FakeEngine()
        self.tick(engine)
        testing.switch(self.state, self.conf, on=False, choice="stop-after")
        self.run_until_idle(engine)
        history = testing.load_state(self.state)["history"]
        self.assertEqual([h["result"] for h in history], ["done"])  # the baseline finished
        self.assertNotIn(("download", CANDIDATE["key"]), engine.calls)  # no new test started
        self.assertIsNone(testing.load_state(self.state)["stop"])

    def test_turning_back_on_cancels_a_pending_stop(self):
        self.configure()
        testing.switch(self.state, self.conf, on=True)
        self.tick(FakeEngine())
        testing.switch(self.state, self.conf, on=False, choice="stop-after")
        self.assertTrue(testing.switch(self.state, self.conf, on=True)["ok"])
        self.assertIsNone(testing.load_state(self.state)["stop"])

    def test_an_unknown_choice_is_refused(self):
        self.configure()
        testing.switch(self.state, self.conf, on=True)
        self.tick(FakeEngine())
        self.assertFalse(testing.switch(self.state, self.conf, on=False, choice="maybe")["ok"])
        self.assertTrue(self.enabled())


class RunnerTests(Base):
    def setUp(self):
        super().setUp()
        self.configure()
        testing.switch(self.state, self.conf, on=True)

    def test_off_means_nothing_happens(self):
        testing.switch(self.state, self.conf, on=False)
        engine = FakeEngine()
        self.assertEqual(self.tick(engine)["state"], "off")
        self.assertEqual(engine.calls, [])

    def test_the_incumbent_is_measured_first_then_the_candidate_against_it(self):
        engine = FakeEngine(quality={"hf:org/New-35B-GGUF": 5, "hf:org/Incumbent-35B-GGUF": 4})
        self.run_until_idle(engine)
        state = testing.load_state(self.state)
        done = [h for h in state["history"] if h["result"] == "done"]
        self.assertEqual([h["key"] for h in done], ["hf:org/Incumbent-35B-GGUF", "hf:org/New-35B-GGUF"])
        self.assertEqual(state["baselines"]["swarm"]["passed"], 4)
        verdict = done[-1]
        self.assertEqual((verdict["quality"]["passed"], verdict["versus"]["passed"]), (5, 4))
        self.assertEqual(verdict["outcome"], "better")
        self.assertEqual(verdict["variant"], "UD-Q4_K_M")

    def test_a_busy_machine_is_never_loaded_and_the_test_waits(self):
        engine = FakeEngine(busy=True)
        for _ in range(6):
            out = self.tick(engine)
        self.assertEqual(out["state"], "waiting")
        self.assertIn("serving", out["detail"])
        self.assertFalse([c for c in engine.calls if c[0] in ("load", "speed", "quality")])

    def test_when_the_machine_gets_busy_mid_test_the_test_model_is_released_and_waits(self):
        engine = FakeEngine()
        for _ in range(3):  # pick, download, idle -> loading
            self.tick(engine)
        engine.busy = True
        out = self.tick(engine)
        self.assertEqual(out["state"], "waiting")
        self.assertIn("hf:org/Incumbent-35B-GGUF", engine.released)
        self.assertEqual(testing.load_state(self.state)["current"]["phase"], "waiting-for-idle")

    def test_a_model_the_test_server_never_loads_fails_cleanly(self):
        engine = FakeEngine(loads_after=99)
        self.run_until_idle(engine, limit=40)
        failed = [h for h in testing.load_state(self.state)["history"] if h["result"] == "failed"]
        self.assertIn("never loaded", failed[0]["reason"])

    def test_an_engine_error_fails_that_test_and_moves_on(self):
        engine = FakeEngine(fail_at="speed")
        self.tick(engine)
        out = self.run_until_idle(engine)
        self.assertEqual(out["state"], "nothing to test")
        self.assertTrue(all(h["result"] == "failed" and "speed broke" in h["reason"]
                            for h in testing.load_state(self.state)["history"]))

    def test_a_candidate_is_not_tested_twice_within_30_days(self):
        engine = FakeEngine()
        self.run_until_idle(engine)
        engine.calls.clear()
        self.assertEqual(self.tick(engine, now=NOW + timedelta(days=5))["state"], "nothing to test")
        self.assertEqual(self.tick(engine, now=NOW + timedelta(days=31))["state"], "testing")

    def test_only_candidates_that_fit_the_test_machine_are_picked(self):
        no_fit = dict(CANDIDATE, key="hf:org/Too-Big", fit={"spark": "needs 140 GB; does not fit"})
        other_slot = dict(CANDIDATE, key="hf:org/Other", slots=["deep"])
        self.assertEqual(testing.pick([no_fit, other_slot], testing.load_state(self.state),
                                      st.load(self.state / "settings.json", self.conf), self.conf, NOW), None)

    def test_a_candidate_with_no_baseline_repo_is_still_tested_and_says_so(self):
        s = st.load(self.state / "settings.json", self.conf)
        s["testing"]["baseline_repo"] = None
        st.save(self.state / "settings.json", s, self.conf)
        engine = FakeEngine()
        self.run_until_idle(engine)
        done = testing.load_state(self.state)["history"]
        self.assertEqual([h["key"] for h in done], ["hf:org/New-35B-GGUF"])
        self.assertEqual(done[0]["outcome"], "no baseline")

    def test_the_test_server_cannot_be_the_machines_serving_server(self):
        s = st.load(self.state / "settings.json", self.conf)
        s["testing"]["server"] = {"url": "http://127.0.0.1:8093/v1/models"}
        problems = {p["where"]: p["message"] for p in st.validate(s, self.conf)}
        self.assertIn("would interrupt", problems["testing.server.url"])

    def test_speed_only_skips_the_quality_check_and_deletes_the_download_at_once(self):
        s = st.load(self.state / "settings.json", self.conf)
        s["testing"]["scope"] = "speed-only"
        st.save(self.state / "settings.json", s, self.conf)
        engine = FakeEngine()
        self.run_until_idle(engine)
        self.assertFalse([c for c in engine.calls if c[0] == "quality"])
        self.assertEqual(len(engine.deleted), 2)
        self.assertEqual(testing.load_state(self.state)["downloads"], {})


class DownloadTests(Base):
    def setUp(self):
        super().setUp()
        self.configure()
        testing.switch(self.state, self.conf, on=True)

    def test_losing_downloads_go_after_keep_days_unless_kept_and_winners_stay(self):
        engine = FakeEngine(quality={"hf:org/New-35B-GGUF": 3, "hf:org/Incumbent-35B-GGUF": 4})
        self.run_until_idle(engine)
        downloads = testing.load_state(self.state)["downloads"]
        self.assertEqual(downloads["hf:org/New-35B-GGUF"]["outcome"], "worse")
        self.tick(engine, now=NOW + timedelta(days=1))
        self.assertEqual(engine.deleted, [])
        self.tick(engine, now=NOW + timedelta(days=2, minutes=1))
        self.assertEqual(engine.deleted, ["/dl/hf_org_New-35B-GGUF"])  # the losing candidate
        self.assertIn("hf:org/Incumbent-35B-GGUF", testing.load_state(self.state)["downloads"])  # the baseline stays

    def test_a_kept_download_is_never_deleted(self):
        engine = FakeEngine(quality={"hf:org/New-35B-GGUF": 3})
        self.run_until_idle(engine)
        self.assertTrue(testing.keep(self.state, "hf:org/New-35B-GGUF"))
        self.tick(engine, now=NOW + timedelta(days=10))
        self.assertEqual(engine.deleted, [])
        self.assertFalse(testing.keep(self.state, "hf:org/Not-Downloaded"))

    def test_cleanup_happens_even_with_testing_off(self):
        engine = FakeEngine(quality={"hf:org/New-35B-GGUF": 3})
        self.run_until_idle(engine)
        testing.switch(self.state, self.conf, on=False)
        self.assertEqual(self.tick(engine, now=NOW + timedelta(days=3))["state"], "off")
        self.assertEqual(engine.deleted, ["/dl/hf_org_New-35B-GGUF"])

    def test_the_state_file_is_plain_json_beside_the_settings(self):
        engine = FakeEngine()
        self.tick(engine)
        data = json.loads((self.state / "testing.json").read_text())
        self.assertEqual(set(data), {"current", "stop", "history", "downloads", "baselines"})


class RunTests(Base):
    """run(): what the scheduled job calls. One test per call, never two runs at once, the test server always
    stopped at the end."""

    def setUp(self):
        super().setUp()
        self.configure()
        testing.switch(self.state, self.conf, on=True)

    def test_a_run_carries_one_test_through_to_its_result(self):
        engine = FakeEngine(quality={"hf:org/Incumbent-35B-GGUF": 4})
        out = testing.run(self.state, self.conf, engine, [CANDIDATE], now=NOW)
        self.assertEqual(out["state"], "done")
        self.assertEqual([h["key"] for h in testing.load_state(self.state)["history"]], ["hf:org/Incumbent-35B-GGUF"])
        out = testing.run(self.state, self.conf, engine, [CANDIDATE], now=NOW)
        self.assertEqual((out["state"], testing.load_state(self.state)["history"][-1]["key"]),
                         ("done", "hf:org/New-35B-GGUF"))

    def test_a_run_stops_at_waiting_and_the_next_run_carries_on(self):
        engine = FakeEngine(busy=True)
        self.assertEqual(testing.run(self.state, self.conf, engine, [CANDIDATE], now=NOW)["state"], "waiting")
        engine.busy = False
        self.assertEqual(testing.run(self.state, self.conf, engine, [CANDIDATE], now=NOW)["state"], "done")

    def test_only_one_run_at_a_time(self):
        with testing.run_lock(self.state) as got:
            self.assertTrue(got)
            out = testing.run(self.state, self.conf, FakeEngine(), [CANDIDATE], now=NOW)
        self.assertEqual(out["state"], "busy")

    def test_the_test_server_is_always_stopped_when_a_run_ends(self):
        class Closing(FakeEngine):
            closed = 0

            def close(self):
                Closing.closed += 1
        engine = Closing(fail_at="quality")
        testing.run(self.state, self.conf, engine, [CANDIDATE], now=NOW)
        self.assertEqual(Closing.closed, 1)

    def test_the_launch_command_is_checked(self):
        s = st.load(self.state / "settings.json", self.conf)
        for bad in ("llama-server --port {port}", "", "x" * 700, "llama-server -m '{model}"):
            s["testing"]["launch"] = bad
            self.assertIn("testing.launch", {p["where"] for p in st.validate(s, self.conf)}, bad)


if __name__ == "__main__":
    unittest.main()
