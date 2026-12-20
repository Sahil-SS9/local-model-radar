"""X posts for the radar come from the X scout's own output (Sahil 19/12: "X needs to be enabled").

The X scraper is a pinned build of Hermes's repo, checked daily for drift, so the radar never changes it. Instead the
scout's saved posts (content_engine/data/x_scout_candidates.json, rewritten on every scout run) are copied into the
radar's own posts file after each run, keeping the newest. The scout is found through its scheduled job, so a rebuilt
scraper in a new folder is followed.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path

from model_radar import x_collect as xc

SCOUT = {"id": "scout1", "name": "x-manager-quote-scout", "script": "x-runtime-abc123/x_quote_scout.py",
         "schedule": {"kind": "cron", "expr": "20 */4 * * *"}}


def post(tid, author="Teknium", text="new quant https://huggingface.co/org/model", origin="following"):
    return {"id": str(tid), "url": f"https://x.com/{author}/status/{tid}", "text": text, "author": author,
            "origin": origin, "created_at": "2026-12-19T08:00:00+00:00", "thread_context": [], "age_hours": 1.0}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "hermes"
        self.state = Path(self.tmp.name) / "state"
        self.state.mkdir(parents=True)
        (self.home / "cron").mkdir(parents=True)
        self.jobs(SCOUT)
        self.data = self.home / "scripts" / "x-runtime-abc123" / "content_engine" / "data"
        self.data.mkdir(parents=True)
        self.posts = self.state / "x_rows.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def jobs(self, *jobs):
        (self.home / "cron" / "jobs.json").write_text(json.dumps({"jobs": list(jobs)}))

    def scout_saved(self, *rows, age_s=0):
        f = self.data / "x_scout_candidates.json"
        f.write_text(json.dumps(list(rows)))
        t = f.stat().st_mtime - age_s
        os.utime(f, (t, t))
        return f

    def collect(self, on=True):
        return xc.collect(self.state, {"watch": {"x_enabled": on}}, self.home)

    def saved(self):
        return [json.loads(line) for line in self.posts.read_text().splitlines()]


class SourceTests(Base):
    def test_the_scouts_output_is_found_through_its_scheduled_job(self):
        self.scout_saved(post(1857000000000000001))
        path, why = xc.scout_output(self.home)
        self.assertEqual(path, self.data / "x_scout_candidates.json")
        self.assertEqual(why, "")

    def test_a_rebuilt_scraper_in_a_new_folder_is_followed(self):
        self.jobs(dict(SCOUT, script="x-runtime-def456/x_quote_scout.py"))
        new = self.home / "scripts" / "x-runtime-def456" / "content_engine" / "data"
        new.mkdir(parents=True)
        (new / "x_scout_candidates.json").write_text("[]")
        self.assertEqual(xc.scout_output(self.home)[0], new / "x_scout_candidates.json")

    def test_no_scout_job_or_no_saved_posts_is_said_plainly(self):
        self.jobs()
        self.assertIn("no X scout job", xc.scout_output(self.home)[1])
        (self.home / "cron" / "jobs.json").unlink()  # no scheduled jobs at all
        self.assertIn("no X scout job", xc.scout_output(self.home)[1])
        (self.home / "cron" / "jobs.json").write_text("{broken")
        self.assertIn("could not be read", xc.scout_output(self.home)[1])
        self.jobs(SCOUT)
        self.assertIn("has not saved any posts yet", xc.scout_output(self.home)[1])


class CollectTests(Base):
    def test_the_posts_the_scout_read_are_copied_once_each_newest_first(self):
        self.scout_saved(post(1857000000000000001), post(1857000000000000003))
        out = self.collect()
        self.assertEqual((out["ok"], out["read"], out["new"]), (True, 2, 2))
        self.scout_saved(post(1857000000000000003), post(1857000000000000002))
        self.assertEqual(self.collect()["new"], 1)
        rows = self.saved()
        self.assertEqual([r["id"][-1] for r in rows], ["3", "2", "1"])
        self.assertEqual(set(rows[0]), {"id", "url", "created_at", "origin", "author", "text"})
        self.assertEqual(oct(self.posts.stat().st_mode & 0o777), "0o600")

    def test_only_the_newest_posts_are_kept(self):
        self.scout_saved(*[post(1857000000000000000 + i) for i in range(5)])
        xc.collect(self.state, {"watch": {"x_enabled": True}}, self.home, keep=2)
        self.assertEqual([r["id"][-1] for r in self.saved()], ["4", "3"])

    def test_rows_that_are_not_real_posts_are_skipped(self):
        bad = [post(5, author="a"), {"id": "6", "url": "https://evil.example/a/status/6", "text": "x"}, "text", None,
               dict(post(1857000000000000009), url="https://x.com/Teknium/status/1")]
        self.scout_saved(*bad)
        self.assertEqual(self.collect()["new"], 1)  # only post 5: its link matches its id

    def test_the_scouts_own_link_form_without_a_handle_is_kept_with_its_author(self):
        """The real scout saves x.com/i/web/status/<id> links and the author in its own field (found 19/12)."""
        tid = "1857000000000000007"
        self.scout_saved(dict(post(tid, author="Teknium"), url=f"https://x.com/i/web/status/{tid}"),
                         dict(post("1857000000000000008", author="not a handle!"),
                              url="https://x.com/i/web/status/1857000000000000008"))
        self.assertEqual(self.collect()["new"], 2)
        rows = {r["id"]: r for r in self.saved()}
        self.assertEqual(rows[tid]["author"], "Teknium")
        self.assertEqual(rows[tid]["url"], f"https://x.com/i/web/status/{tid}")
        self.assertIsNone(rows["1857000000000000008"]["author"])  # an author that cannot be a handle is dropped

    def test_nothing_is_collected_with_x_switched_off(self):
        self.scout_saved(post(1857000000000000001))
        out = self.collect(on=False)
        self.assertEqual((out["ok"], out.get("off")), (True, True))
        self.assertFalse(self.posts.exists())

    def test_without_a_new_scout_run_the_posts_file_is_left_alone(self):
        """So its age says when the scout last ran: the daily run warns when that is over a day."""
        self.scout_saved(post(1857000000000000001), age_s=3600)
        self.collect()
        before = self.posts.stat().st_mtime_ns
        out = self.collect()
        self.assertEqual((out["new"], out["skipped"]), (0, True))
        self.assertEqual(self.posts.stat().st_mtime_ns, before)

    def test_a_missing_scout_output_is_not_ok_and_changes_nothing(self):
        out = self.collect()
        self.assertFalse(out["ok"])
        self.assertIn("has not saved any posts yet", out["message"])
        self.assertFalse(self.posts.exists())

    def test_a_broken_scout_file_is_not_ok_and_changes_nothing(self):
        (self.data / "x_scout_candidates.json").write_text("{not json")
        out = self.collect()
        self.assertFalse(out["ok"])
        self.assertFalse(self.posts.exists())

    def test_status_says_how_many_posts_and_when_they_were_last_collected(self):
        self.scout_saved(post(1857000000000000001), post(1857000000000000002))
        self.collect()
        s = xc.status(self.state, self.home)
        self.assertEqual((s["posts"], s["source_found"]), (2, True))
        self.assertLess(s["source_age_hours"], 1)
        self.assertIsNotNone(s["collected_at"])


if __name__ == "__main__":
    unittest.main()
