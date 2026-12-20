"""X accounts are checked when they are added (Sahil 18/12, 3A: validation preferred over a warning label).

The check asks X's public embed lookup (publish.x.com/oembed), the same public service Sahil's X tools already use:
no login, no browser, nothing on his account, no paid or official API. A made-up account is refused; when X cannot be
reached the account is kept as "not checked yet" and the daily run checks it again.
"""
import json
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

from model_radar import x_accounts as xa
from model_radar.net import Fetcher, FetchError

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc)


def found(handle):
    return {"url": f"https://x.com/{handle}", "type": "rich",
            "html": f'<a class="twitter-timeline" href="https://x.com/{handle}?ref_src=twsrc%5Etfw">Posts by {handle}</a>'}


class Answers:
    """A fetch that answers per handle: a dict (what X returned), or a FetchError to raise."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def get_json(self, url):
        self.calls.append(url)
        answer = self.answers[url.split("x.com%2F")[1].split("&")[0]]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def asked(self):
        return [u.split("x.com%2F")[1].split("&")[0] for u in self.calls]


class CheckTests(unittest.TestCase):
    def test_a_real_account_is_found_through_the_public_embed_lookup_only(self):
        f = Answers({"Teknium": found("Teknium")})
        r = xa.check("@Teknium", f)
        self.assertEqual((r["status"], r["handle"]), ("found", "Teknium"))
        self.assertEqual(f.calls, ["https://publish.x.com/oembed?url=https%3A%2F%2Fx.com%2FTeknium&omit_script=true"])

    def test_an_account_x_does_not_know_is_not_found(self):
        r = xa.check("zq9xv7kq2mfh3", Answers({"zq9xv7kq2mfh3": FetchError("HTTP 404", status=404)}))
        self.assertEqual(r["status"], "not_found")
        self.assertIn("X has no public account called @zq9xv7kq2mfh3", r["message"])

    def test_when_x_cannot_be_reached_the_account_is_not_checked_yet(self):
        for err in (FetchError("network error"), FetchError("HTTP 429", status=429), FetchError("HTTP 503", status=503)):
            r = xa.check("Teknium", Answers({"Teknium": err}))
            self.assertEqual(r["status"], "unchecked", err)
            self.assertIn("could not be reached", r["message"])

    def test_a_name_that_cannot_be_an_account_is_refused_without_asking_x(self):
        f = Answers({})
        self.assertEqual(xa.check("not a handle", f)["status"], "invalid")
        self.assertEqual(f.calls, [])

    def test_an_answer_that_is_not_that_accounts_timeline_is_not_taken_as_found(self):
        for odd in ({"html": "something else"}, found("SomeoneElse"), []):
            self.assertEqual(xa.check("Teknium", Answers({"Teknium": odd}))["status"], "unchecked", odd)

    def test_the_case_of_the_name_does_not_matter_to_the_match(self):
        self.assertEqual(xa.check("teknium", Answers({"teknium": found("Teknium")}))["status"], "found")

    def test_a_real_fetcher_keeps_the_http_status_of_an_error(self):
        def opener(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
        with self.assertRaises(FetchError) as caught:
            Fetcher(pause_s=0, opener=opener).get_json("https://publish.x.com/oembed?url=x")
        self.assertEqual(caught.exception.status, 404)


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_results_are_kept_beside_the_settings_whatever_the_case(self):
        xa.record(self.state, {"handle": "Teknium", "status": "found", "message": ""}, now=NOW)
        got = xa.statuses(self.state)
        self.assertEqual(got["teknium"]["status"], "found")
        self.assertEqual(got["teknium"]["checked_at"], NOW.isoformat())
        self.assertEqual(json.loads((self.state / "x_accounts.json").read_text())["teknium"]["handle"], "Teknium")

    def test_no_file_means_nothing_checked_yet(self):
        self.assertEqual(xa.statuses(self.state), {})

    def test_the_daily_run_checks_accounts_not_yet_found_and_old_finds_again(self):
        xa.record(self.state, {"handle": "Teknium", "status": "found"}, now=NOW - timedelta(days=2))
        xa.record(self.state, {"handle": "OldFind", "status": "found"}, now=NOW - timedelta(days=31))
        xa.record(self.state, {"handle": "NewLab", "status": "unchecked"}, now=NOW - timedelta(hours=3))
        f = Answers({"OldFind": found("OldFind"), "NewLab": found("NewLab"),
                     "Unseen": FetchError("HTTP 404", status=404)})
        got = xa.recheck(self.state, ["Teknium", "OldFind", "NewLab", "Unseen"], f, now=NOW)
        self.assertEqual(sorted(f.asked()), ["NewLab", "OldFind", "Unseen"])  # Teknium was found 2 days ago
        self.assertEqual((got["newlab"]["status"], got["unseen"]["status"]), ("found", "not_found"))
        self.assertEqual(got["oldfind"]["checked_at"], NOW.isoformat())

    def test_a_run_checks_at_most_twenty_accounts(self):
        names = [f"lab{i}" for i in range(30)]
        f = Answers({n: found(n) for n in names})
        xa.recheck(self.state, names, f, now=NOW)
        self.assertEqual(len(f.calls), 20)


if __name__ == "__main__":
    unittest.main()
