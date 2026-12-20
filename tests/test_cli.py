import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from model_radar.cli import config_for, discord_fetch_for, main
from model_radar.config import load_config
from model_radar.ledger import Ledger
from model_radar.net import Fetcher, FetchError


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_forward_appends_to_inbox(self):
        with redirect_stdout(io.StringIO()):
            rc = main(["--state", str(self.state), "forward", "https://huggingface.co/a/b", "--note", "look"])
        self.assertEqual(rc, 0)
        rows = [json.loads(x) for x in (self.state / "forwards-inbox.jsonl").read_text().splitlines()]
        self.assertEqual(rows[0]["url"], "https://huggingface.co/a/b")
        self.assertEqual(rows[0]["note"], "look")

    def test_mark_records_verdict(self):
        with redirect_stdout(io.StringIO()):
            rc = main(["--state", str(self.state), "mark", "hf:a/b", "yes"])
        self.assertEqual(rc, 0)
        self.assertEqual(Ledger(self.state / "ledger.db").marks()[0]["verdict"], "yes")

    def test_mark_rejects_other_verdicts(self):
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            main(["--state", str(self.state), "mark", "hf:a/b", "maybe"])


class FetcherTests(unittest.TestCase):
    def test_github_token_only_goes_to_github_api(self):
        f = Fetcher(github_token="secret-token")
        self.assertEqual(f.headers_for("https://api.github.com/repos/a/b")["Authorization"], "Bearer secret-token")
        self.assertNotIn("Authorization", f.headers_for("https://huggingface.co/api/models"))
        self.assertNotIn("Authorization", f.headers_for("https://mia-ai.net/models"))


class CommunitySourceTests(unittest.TestCase):
    """Sahil 18/12 (4B): the daily run reads the Nous Discord's shared models through a community lookup's own lookup."""

    def test_the_shipped_lookup_is_off_until_you_bring_your_own(self):
        """The shipped community source is a disabled example: point community at your own local lookup."""
        conf = load_config()
        spec = conf["watch"]["community"]
        self.assertTrue(spec.get("enabled") is False)
        self.assertIsNone(discord_fetch_for(conf), "off means the ship's own community run stays out")

    def test_the_daily_run_passes_the_lookup_with_the_radar_window(self):
        conf = {"radar": {"lookback_days": 7}, "watch": {"community": {"command": ["x"], "cwd": "/tmp"}}}
        with mock.patch("model_radar.collectors.community_rows", return_value=[{"url": "u"}]) as rows:
            fetch = discord_fetch_for(conf)
            self.assertEqual(fetch(), [{"url": "u"}])
        rows.assert_called_once_with({"command": ["x"], "cwd": "/tmp"}, days=7)

    def test_no_lookup_when_none_is_set_or_it_is_switched_off(self):
        self.assertIsNone(discord_fetch_for({"radar": {"lookback_days": 7}, "watch": {}}))
        off = {"radar": {"lookback_days": 7}, "watch": {"community": {"command": ["x"], "enabled": False}}}
        self.assertIsNone(discord_fetch_for(off))


class SettingsReachTheRunTests(unittest.TestCase):
    """E10 P2: a run reads the settings kept in its state folder; with none it runs on the shipped config."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_settings_file_means_the_shipped_config(self):
        conf = config_for(self.state)
        self.assertEqual([m["id"] for m in conf["slots"]], [m["id"] for m in load_config()["slots"]])
        self.assertFalse(conf["watch"]["x_enabled"])

    def test_saved_settings_reach_the_run(self):
        from model_radar import settings as st
        s = st.defaults(load_config())
        st.apply(s, "x", "on")
        st.apply(s, "discord", "off")
        s["machines"]["swarm"] = {"live": {"url": "http://10.0.0.5:8000/v1/models"}}
        st.save(self.state / "settings.json", s, load_config())
        conf = config_for(self.state)
        self.assertTrue(conf["watch"]["x_enabled"])
        self.assertIsNone(discord_fetch_for(conf))
        self.assertEqual(next(m for m in conf["slots"] if m["id"] == "swarm")["live"]["url"],
                         "http://10.0.0.5:8000/v1/models")

    def test_the_posts_file_is_in_the_state_folder_unless_a_rehearsal_moves_it(self):
        from model_radar.x_collect import posts_path
        self.assertEqual(posts_path(self.state, config_for(self.state)), self.state / "x_rows.jsonl")
        with mock.patch.dict(os.environ, {"RADAR_X_ROWS": "/scratch/rows.jsonl"}):
            self.assertEqual(posts_path(self.state, config_for(self.state)), Path("/scratch/rows.jsonl"))

    def test_x_collect_copies_the_scouts_posts_when_x_is_on(self):
        """The scheduled X collect job runs `python3 -m model_radar --state S x-collect` every 4 hours."""
        from model_radar import settings as st
        home = Path(os.environ["HERMES_HOME"])  # the tests' throwaway Hermes home (tests/__init__.py)
        (home / "cron").mkdir(parents=True, exist_ok=True)
        jobs = home / "cron" / "jobs.json"
        jobs.write_text(json.dumps({"jobs": [{"id": "s1", "name": "x-manager-quote-scout",
                                              "script": "x-runtime-t1/x_quote_scout.py"}]}))
        data = home / "scripts" / "x-runtime-t1" / "content_engine" / "data"
        data.mkdir(parents=True, exist_ok=True)
        tid = "1857000000000000001"
        (data / "x_scout_candidates.json").write_text(json.dumps([{"id": tid, "url": f"https://x.com/Teknium/status/{tid}",
                                                                   "text": "hi", "origin": "following"}]))
        try:
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["--state", str(self.state), "x-collect"]), 0)
            self.assertIn("switched off", out.getvalue())
            self.assertFalse((self.state / "x_rows.jsonl").exists())
            s = st.defaults(load_config())
            st.apply(s, "x", "on")
            st.save(self.state / "settings.json", s, load_config())
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["--state", str(self.state), "x-collect"]), 0)
            self.assertIn("1 posts from the X scout, 1 new", out.getvalue())
            self.assertEqual(json.loads((self.state / "x_rows.jsonl").read_text())["id"], tid)
        finally:
            jobs.unlink()

    def test_the_server_check_may_call_only_the_machines_own_servers(self):
        f = Fetcher(local_hosts={"10.0.0.5"})
        with self.assertRaises(FetchError):
            f.get_local_json("http://127.0.0.1:8093/v1/models")      # not a configured machine any more
        with self.assertRaises(FetchError):
            f.get_local_json("http://attacker.example/v1/models")
