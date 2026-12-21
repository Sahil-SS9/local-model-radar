"""R1 G5: weekly recommendation budget, opportunity grouping and the suggestion ledger."""
import unittest

from model_radar import budget
from model_radar.ledger import Ledger


def cand(opp="fam-a", cat="confirmed", cov=1.0, mar=10.0, key=None, fp=None):
    return {"opportunity": opp, "category": cat, "coverage": cov, "margin": mar,
            "key": key or "hf:" + opp, "fingerprint": fp or f"{opp}-{cat}"}


class BudgetPlanTests(unittest.TestCase):
    NOW = 1000.0 * 86400

    def test_capacity_is_five_new_opportunities_a_week(self):
        out = budget.plan([cand(opp=f"fam-{i}", cat="measured") for i in range(6)], [], self.NOW,
                          caps={"weekly_cap": 5, "soft_cap": 2, "daily_cap": 10})
        self.assertEqual(len(out["issue"]), 5)
        self.assertEqual(len(out["queued"]), 1)
        self.assertIn("weekly limit reached", out["queued"][0]["why"])

    def test_one_opportunity_across_uploads_groups_by_family(self):
        out = budget.plan([cand(opp="fam-a", key="hf:a1", fp="fp1"), cand(opp="fam-a", key="hf:a2", fp="fp2"),
                           cand(opp="fam-b")], [], self.NOW)
        self.assertEqual(sorted(c["key"] for c in out["issue"]), ["hf:a1", "hf:fam-b"])
        self.assertIn(out["queued"][0]["why"], ("grouped under one opportunity (same family)",
                                                "already issued for this evidence"))

    def test_at_most_two_soft_signals_a_week(self):
        cs = [cand(opp="s1", cat="reputation"), cand(opp="s2", cat="traction"), cand(opp="s3", cat="reputation"),
              cand(opp="c1", cat="confirmed")]
        out = budget.plan(cs, [], self.NOW, caps={"weekly_cap": 5, "soft_cap": 2, "daily_cap": 10})
        self.assertEqual(sorted(c["category"] for c in out["issue"]), ["confirmed", "reputation", "traction"])
        self.assertEqual(out["queued"][0]["why"].split("(")[0], "popularity limit reached ")

    def test_rank_order_confirmed_one_source_claim_measured_reputation(self):
        cs = [cand(opp="r", cat="reputation"), cand(opp="m", cat="measured"), cand(opp="c", cat="claim"),
              cand(opp="o", cat="one-source"), cand(opp="f", cat="confirmed")]
        out = budget.plan(cs, [], self.NOW, caps={"weekly_cap": 5, "soft_cap": 2, "daily_cap": 10})
        self.assertEqual([c["opportunity"] for c in out["issue"]], ["f", "o", "c", "m", "r"])

    def test_an_issued_opportunity_does_not_recur_for_the_same_evidence(self):
        existing = [{"opportunity": "fam-a", "fingerprint": "fam-a-confirmed", "issued_at": self.NOW - 86400,
                     "category": "confirmed"}]
        out = budget.plan([cand(opp="fam-a")], existing, self.NOW)
        self.assertEqual(out["issue"], [])
        self.assertEqual(out["queued"][0]["why"], "already issued for this evidence")

    def test_an_over_limit_week_issues_nothing_new(self):
        existing = [{"opportunity": f"o{i}", "fingerprint": f"o{i}-confirmed", "issued_at": self.NOW - 100 + i,
                     "category": "confirmed"} for i in range(5)]
        out = budget.plan([cand(opp="new")], existing, self.NOW)
        self.assertEqual(out["issue"], [])

    def test_the_window_expires_after_exactly_seven_days(self):
        at_edge = [{"opportunity": "o", "fingerprint": "f", "issued_at": self.NOW - budget.WINDOW_S,
                    "category": "confirmed"}]
        self.assertEqual(len(budget.plan([cand(opp="new")], at_edge, self.NOW)["issue"]), 1)  # at the edge: out
        inside = [{"opportunity": "o", "fingerprint": "f", "issued_at": self.NOW - budget.WINDOW_S + 1,
                   "category": "confirmed"}]
        self.assertEqual(len(budget.plan([cand(opp="new")], inside, self.NOW)["issue"]), 1)  # inside: counts
        five = inside + [{"opportunity": "o%d" % i, "fingerprint": "x%d" % i, "issued_at": self.NOW - 10,
                          "category": "confirmed"} for i in range(4)]
        self.assertEqual(budget.plan([cand(opp="new")], five, self.NOW)["issue"], [])

    def test_fingerprint_ignores_numeric_jitter_and_uses_substantive_evidence(self):
        def res(diff=18.0, slots=("swarm",)):
            return {"recommended_slots": list(slots),
                    "benchmark": {"slots": {s: {"coverage": 1.0, "diff": diff} for s in slots}}}
        a = budget.fingerprint("fam", "confirmed", res(4.0))
        self.assertEqual(a, budget.fingerprint("fam", "confirmed", res(4.1)))  # jitter is not a new benefit
        self.assertNotEqual(a, budget.fingerprint("fam", "one-source", res(4.0)))
        self.assertNotEqual(a, budget.fingerprint("fam", "confirmed", res(4.0, ("swarm", "deep"))))

    def test_rank_uses_the_winning_slot_not_another_slots_loss(self):
        r = {"recommended_slots": ["win"],
             "benchmark": {"slots": {"win": {"diff": 4.0, "steps": 4.0 / 3.0, "coverage": 0.6},
                                     "loss": {"diff": -30.0, "steps": -10.0, "coverage": 1.0}}}}
        self.assertAlmostEqual(budget.margin(r), 4.0 / 3.0, places=2)
        self.assertAlmostEqual(budget.coverage(r), 0.6, places=2)


class SuggestionLedgerTests(unittest.TestCase):
    def test_duplicate_opportunity_fingerprint_is_refused_and_counts_are_windowed(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            led = Ledger(Path(d) / "ledger.db")
            self.assertTrue(led.add_suggestion("fam-a", "fp1", 100.0, "confirmed", "hf:a"))
            self.assertFalse(led.add_suggestion("fam-a", "fp1", 200.0, "confirmed", "hf:a"))
            self.assertTrue(led.add_suggestion("fam-b", "fp2", 300.0, "traction", "hf:b"))
            self.assertEqual(len(led.suggestions()), 2)
            self.assertEqual(len(led.suggestions_since(150.0)), 1)
            led.close()



def _at(day, hour=6):
    import datetime as dt
    from zoneinfo import ZoneInfo
    return dt.datetime(2026, 12, day, hour, 0, tzinfo=ZoneInfo("Europe/London")).timestamp()


class PacingTests(unittest.TestCase):
    """Round-2 add-on: daily pace, proven-first, next_up and settings validation."""

    def test_third_candidate_on_the_same_local_day_is_queued_and_issued_next_day(self):
        cs = [cand(opp=f"fam-{i}", cat="confirmed", fp=f"fp{i}") for i in range(3)]
        day1 = budget.plan(cs, [], _at(21))
        self.assertEqual(len(day1["issue"]), 2)
        self.assertEqual(day1["queued"][0]["why"], "daily pace reached (2/2 today)")
        existing = [{"opportunity": c["opportunity"], "fingerprint": c["fingerprint"], "issued_at": _at(21),
                     "category": "confirmed"} for c in day1["issue"]]
        day2 = budget.plan(cs, existing, _at(22))
        self.assertEqual([c["key"] for c in day2["issue"]], ["hf:fam-2"])

    def test_day_boundary_is_the_local_calendar_day_and_follows_dst(self):
        self.assertNotEqual(budget.local_day(_at(21, 23) + 1800), budget.local_day(_at(22, 0) + 1800))
        self.assertEqual(budget.local_day(_at(21, 23), "Europe/London"),
                         budget.local_day(_at(21, 23) + 1799, "Europe/London"))
        # the March and October clock changes keep the local-day boundary right (UTC instants differ by an hour)
        self.assertEqual(str(budget.local_day(1774742400, "Europe/London")), "2026-03-29")  # 00:00 UTC -> 00:00 GMT
        self.assertEqual(str(budget.local_day(1774746000, "Europe/London")), "2026-03-29")  # 01:00 UTC -> 02:00 BST
        self.assertEqual(str(budget.local_day(1792884000, "Europe/London")), "2026-10-25")

    def test_runs_at_0600_05_and_the_next_day_0600_02_each_get_a_fresh_daily_allowance(self):
        first = _at(21, 6) + 5
        nxt = _at(22, 6) + 2
        existing = [{"opportunity": f"old-{i}", "fingerprint": f"f{i}", "issued_at": first - 20, "category": "confirmed"}
                    for i in range(2)]
        out = budget.plan([cand(opp="new", fp="n")], existing, nxt)
        self.assertEqual(len(out["issue"]), 1)

    def test_weekly_ceiling_holds_soft_and_other_but_not_proven(self):
        existing = [{"opportunity": f"o{i}", "fingerprint": f"f{i}", "issued_at": _at(19), "category": "legacy"}
                    for i in range(5)]
        held = budget.plan([cand(opp="soft", cat="reputation", fp="s"), cand(opp="other", cat="claim", fp="o")],
                           existing, _at(21))
        self.assertEqual(held["issue"], [])
        self.assertEqual(held["queued"][0]["why"], "weekly limit reached (5/5)")
        proven = budget.plan([cand(opp="one", cat="one-source", fp="1"), cand(opp="conf", cat="confirmed", fp="c")],
                             existing, _at(21))
        self.assertEqual(sorted(c["category"] for c in proven["issue"]), ["confirmed", "one-source"])

    def test_eleven_legacy_rows_do_not_hold_a_proven_candidate(self):
        existing = [{"opportunity": f"l{i}", "fingerprint": f"f{i}", "issued_at": _at(19), "category": "legacy"}
                    for i in range(11)]
        out = budget.plan([cand(opp="ds", cat="one-source", fp="d"), cand(opp="s1", cat="reputation", fp="s")],
                          existing, _at(21))
        self.assertEqual([c["opportunity"] for c in out["issue"]], ["ds"])
        self.assertTrue(out["queued"][0]["why"].startswith("weekly limit reached"))  # soft waits behind legacy

    def test_proven_still_obeys_the_daily_pace(self):
        cs = [cand(opp=f"p{i}", cat="one-source", fp=f"f{i}") for i in range(3)]
        out = budget.plan(cs, [], _at(21))
        self.assertEqual(len(out["issue"]), 2)
        self.assertEqual(out["queued"][0]["why"], "daily pace reached (2/2 today)")

    def test_soft_limit_unchanged_and_proven_take_the_daily_places_first(self):
        existing = [{"opportunity": f"s{i}", "fingerprint": f"f{i}", "issued_at": _at(19), "category": "reputation"}
                    for i in range(2)]
        out = budget.plan([cand(opp="s3", cat="reputation", fp="s3")], existing, _at(21))
        self.assertEqual(out["queued"][0]["why"], "popularity limit reached (2/2 this week)")
        out2 = budget.plan([cand(opp="sx", cat="reputation", fp="x"), cand(opp="p1", cat="confirmed", fp="p1"),
                            cand(opp="p2", cat="one-source", fp="p2")], [], _at(21))
        self.assertEqual(sorted(c["opportunity"] for c in out2["issue"]), ["p1", "p2"])
        self.assertEqual(out2["queued"][0]["why"], "daily pace reached (2/2 today)")

    def test_bad_budget_settings_report_a_problem_and_use_defaults(self):
        good, problems = budget.settings({"budget": {"weekly_cap": 7, "soft_cap": 2, "daily_cap": 3,
                                                    "timezone": "Europe/Paris"}})
        self.assertEqual(problems, [])
        self.assertEqual((good["weekly_cap"], good["daily_cap"], good["timezone"]), (7, 3, "Europe/Paris"))
        bad, problems = budget.settings({"budget": {"weekly_cap": 4, "soft_cap": 9, "daily_cap": 0,
                                                    "timezone": "Mars/Olympus"}})
        self.assertEqual(len(problems), 3)
        self.assertEqual((bad["weekly_cap"], bad["soft_cap"], bad["daily_cap"], bad["timezone"]),
                         (4, 2, 2, "Europe/London"))

    def test_same_opportunity_is_not_issued_twice_in_the_same_class(self):
        """R3 fix 2: reputation and traction are one class; a higher class may issue once more."""
        day1 = budget.plan([cand(opp="nemo", cat="reputation", fp="r")], [], _at(21))
        self.assertEqual(len(day1["issue"]), 1)
        existing = [{"opportunity": "nemo", "fingerprint": day1["issue"][0]["fingerprint"], "issued_at": _at(21),
                     "category": "reputation"}]
        same = budget.plan([cand(opp="nemo", cat="traction", fp="t")], existing, _at(22))
        self.assertEqual(same["issue"], [])
        self.assertEqual(same["queued"][0]["why"], "already issued for this evidence")
        higher = budget.plan([cand(opp="nemo", cat="one-source", fp="o")], existing, _at(23))
        self.assertEqual([c["category"] for c in higher["issue"]], ["one-source"])
        twice = budget.plan([cand(opp="nemo", cat="one-source", fp="o2")],
                            existing + [{"opportunity": "nemo", "fingerprint": "x", "issued_at": _at(23),
                                         "category": "one-source"}], _at(24))
        self.assertEqual(twice["issue"], [])

    def test_queue_days_setting_and_strict_legacy_seed(self):
        ok, problems = budget.settings({"budget": {"queue_days": 21, "legacy_seed": False}})
        self.assertEqual(problems, [])
        self.assertEqual(ok["queue_days"], 21)
        self.assertFalse(ok["legacy_seed"])
        bad, problems = budget.settings({"budget": {"queue_days": 0, "legacy_seed": "false"}})
        self.assertEqual(len(problems), 2)
        self.assertEqual(bad["queue_days"], 14)
        self.assertTrue(bad["legacy_seed"])
