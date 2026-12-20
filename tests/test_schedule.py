"""The daily run as a Hermes routine (E10 P5): the plugin keeps the cron job "Model Radar daily" in step with its
settings. The daily time sets the job's schedule; "alert my phone" sends its summary to the Hermes Mobile app (cron's
push delivery). Changes go through `hermes cron edit`; the plugin only ever reads the job file."""
import json
import tempfile
import unittest
from pathlib import Path

from model_radar import schedule


def job(**extra):
    return {"id": "e13f687f0303", "name": "Model Radar daily", "schedule": {"kind": "cron", "expr": "0 6 * * *"},
            "deliver": "local", "timezone": "Europe/London", "enabled": True, "no_agent": True,
            "script": "model-radar-daily.sh", **extra}


class Runner:
    def __init__(self, code=0, out=""):
        self.calls, self.code, self.out = [], code, out

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        return type("R", (), {"returncode": self.code, "stdout": self.out, "stderr": ""})()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / "cron").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def jobs(self, *jobs):
        (self.home / "cron" / "jobs.json").write_text(json.dumps({"jobs": list(jobs)}))


class StatusTests(Base):
    def test_the_job_is_found_by_its_exact_name_and_described_plainly(self):
        self.jobs(job(), {"id": "x", "name": "Model Radar daily (old)"})
        s = schedule.status(self.home)
        self.assertEqual((s["found"], s["id"], s["time"], s["timezone"], s["phone"]),
                         (True, "e13f687f0303", "06:00", "Europe/London", False))

    def test_phone_alerts_are_on_when_the_job_delivers_to_push(self):
        self.jobs(job(deliver="push"))
        self.assertTrue(schedule.status(self.home)["phone"])
        self.jobs(job(deliver="local,push"))
        self.assertTrue(schedule.status(self.home)["phone"])

    def test_no_job_or_two_jobs_are_said_plainly(self):
        self.jobs()
        self.assertEqual(schedule.status(self.home)["found"], False)
        self.jobs(job(), job(id="other"))
        s = schedule.status(self.home)
        self.assertEqual(s["found"], False)
        self.assertIn("2 jobs", s["message"])
        (self.home / "cron" / "jobs.json").unlink()
        self.assertEqual(schedule.status(self.home)["found"], False)

    def test_a_schedule_that_is_not_once_a_day_is_shown_as_it_is(self):
        self.jobs(job(schedule={"kind": "cron", "expr": "0 */6 * * *"}))
        s = schedule.status(self.home)
        self.assertEqual((s["time"], s["expr"]), (None, "0 */6 * * *"))


class SyncTests(Base):
    def test_a_new_time_edits_the_jobs_schedule_through_hermes(self):
        self.jobs(job())
        run = Runner()
        out = schedule.sync(self.home, daily_time="07:30", run=run, cmd=["hermes"])
        self.assertEqual((out["ok"], out["changed"]), (True, True))
        self.assertEqual(run.calls, [["hermes", "cron", "edit", "e13f687f0303", "--schedule", "30 7 * * *"]])

    def test_the_same_time_changes_nothing(self):
        self.jobs(job())
        run = Runner()
        out = schedule.sync(self.home, daily_time="06:00", run=run, cmd=["hermes"])
        self.assertEqual((out["ok"], out["changed"], run.calls), (True, False, []))

    def test_phone_alerts_switch_the_jobs_delivery(self):
        self.jobs(job())
        run = Runner()
        schedule.sync(self.home, phone=True, run=run, cmd=["hermes"])
        self.assertEqual(run.calls, [["hermes", "cron", "edit", "e13f687f0303", "--deliver", "push"]])
        self.jobs(job(deliver="push"))
        run = Runner()
        schedule.sync(self.home, phone=False, run=run, cmd=["hermes"])
        self.assertEqual(run.calls[0][-2:], ["--deliver", "local"])

    def test_no_job_is_reported_not_created(self):
        self.jobs()
        run = Runner()
        out = schedule.sync(self.home, daily_time="07:30", run=run, cmd=["hermes"])
        self.assertEqual((out["ok"], run.calls), (False, []))
        self.assertIn("no daily job", out["message"])

    def test_a_failed_edit_is_reported_with_what_hermes_said(self):
        self.jobs(job())
        out = schedule.sync(self.home, daily_time="07:30", run=Runner(code=1, out="unknown delivery target"))
        self.assertFalse(out["ok"])
        self.assertIn("unknown delivery target", out["message"])

    def test_a_bad_time_never_reaches_hermes(self):
        self.jobs(job())
        run = Runner()
        with self.assertRaises(ValueError):
            schedule.sync(self.home, daily_time="7pm", run=run)
        self.assertEqual(run.calls, [])


class GuardTests(unittest.TestCase):
    def test_tests_never_see_the_live_hermes_home(self):
        import os
        self.assertIn("model-radar-tests-hermes-", os.environ["HERMES_HOME"])
        self.assertTrue(schedule.hermes_cmd()[0].startswith(os.environ["HERMES_HOME"]))


if __name__ == "__main__":
    unittest.main()
