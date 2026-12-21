"""R1 G2: structured claims — validation, matched-control comparison, and promotion through classify_model."""
import json
import tempfile
import unittest
from pathlib import Path

from model_radar import claims
from model_radar.scores import Scoreboard
from model_radar.sort import classify_model
from tests.helpers import real_config

CFG, SLOTS, WATCH = real_config()


def model(**kw):
    base = {"key": "hf:" + kw.get("id", "x/y"), "kind": "model", "id": "x/y", "author": "x",
            "pipeline_tag": "text-generation", "tags": [], "licence": "apache-2.0", "params": None,
            "likes": 0, "downloads": 0, "gated": False, "base_models": [], "base_relation": None,
            "custom_code": False}
    base.update(kw)
    base["author"] = base["id"].split("/")[0]
    return base


def row(**kw):
    base = {"type": "task_score", "family": "new-family", "build": "org/New 1.0", "publisher": "Org",
            "url": "https://example.test/model", "date": "2026-12-20", "metric": "swe-bench-verified",
            "version": "1.0", "units": "percent", "direction": "higher", "value": 80.0,
            "reference": "matched control", "purpose": "coding"}
    base.update(kw)
    return base


class ClaimValidationTests(unittest.TestCase):
    def _load(self, rows):
        tmp = tempfile.TemporaryDirectory()  # removed when the test ends (it used to leave a folder behind per run)
        self.addCleanup(tmp.cleanup)
        p = Path(tmp.name) / "claims.json"
        p.write_text(json.dumps({"claims": rows}))
        return claims.load(p)

    def test_valid_rows_load_and_malformed_rows_are_reported_not_raised(self):
        rows, problems = self._load([row(), {"family": "x"}, "nope", row(value=float("nan")),
                                     row(value=True), row(units="furlongs"), row(url="javascript:alert(1)"),
                                     row(date="20/12/2026"), row(type="vibes"), row(value=976.28)])
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(problems), 9)
        self.assertTrue(all("problem" in p for p in problems))

    def test_a_missing_file_is_reported_not_raised(self):
        rows, problems = claims.load(Path("/nonexistent/claims.json"))
        self.assertEqual(rows, [])
        self.assertTrue(problems)

    def test_a_bool_is_not_a_number(self):
        self.assertEqual(claims.validate_row(row(value=True))[1], "value is not a finite number")

    def test_serving_needs_its_control_fields(self):
        r = row(type="serving", units="tok/s", value=50.0)
        self.assertIn("missing", claims.validate_row(r)[1])
        ok, why = claims.validate_row(row(type="serving", units="tok/s", value=50.0, hardware="1x DGX Spark",
                                          workload="prose", measure="decode", streams=1, context=262144))
        self.assertIsNone(why)

    def test_unknown_units_and_direction_are_rejected(self):
        self.assertIn("unknown units", claims.validate_row(row(units="points"))[1])
        self.assertIn("bad direction", claims.validate_row(row(direction="up"))[1])


class ClaimCompareTests(unittest.TestCase):
    def test_matched_control_win_and_loss(self):
        win = claims.compare([row(value=90)], [row(value=80)])
        self.assertEqual(win["verdict"], "claim-win")
        self.assertEqual(len(win["matched"]), 1)
        loss = claims.compare([row(value=70)], [row(value=80)])
        self.assertEqual(loss["verdict"], "claim-loss")

    def test_different_versions_or_metrics_are_not_compared(self):
        self.assertIsNone(claims.compare([row(value=90)], [row(value=80, version="2.0")])["verdict"])
        self.assertIsNone(claims.compare([row(value=90)], [row(value=80, metric="aime")])["verdict"])
        self.assertIsNone(claims.compare([row(value=90)], [])["verdict"])

    def test_matching_needs_the_same_units_and_direction(self):
        self.assertIsNone(claims.compare([row(value=90)], [row(value=0.8, units="ratio")])["verdict"])
        flip = claims.compare([row(value=90, direction="lower")], [row(value=80, direction="higher")])
        self.assertIsNone(flip["verdict"])

    def test_reversed_direction_reads_a_smaller_value_as_a_win(self):
        v = claims.compare([row(value=12, direction="lower")], [row(value=20, direction="lower")])
        self.assertEqual(v["verdict"], "claim-win")

    def test_retention_claims_are_display_only(self):
        r = claims.compare([row(type="retention", units="ratio", value=0.97, metric="top-1", version="1.75bpw")],
                           [row(type="retention", units="ratio", value=0.93, metric="top-1", version="1.75bpw")])
        self.assertIsNone(r["verdict"])
        self.assertEqual(len(r["matched"]), 1)

    def test_serving_needs_the_same_setup_and_15_percent(self):
        a = row(type="serving", units="tok/s", value=120.0, hardware="1x DGX Spark", workload="prose",
                measure="decode", streams=1, context=262144)
        b = row(type="serving", units="tok/s", value=100.0, hardware="1x DGX Spark", workload="prose",
                measure="decode", streams=1, context=262144)
        self.assertEqual(claims.compare([a], [b])["verdict"], "claim-win")
        self.assertIsNone(claims.compare([a], [dict(b, streams=4)])["verdict"])  # different setup
        self.assertIsNone(claims.compare([a], [dict(b, measure="prefill")])["verdict"])

    def test_a_conflict_lists_both_pairs_and_does_not_take_the_largest(self):
        r = claims.compare([row(value=90)],
                            [row(value=80), row(value=120, build="org/New 1.0b")])
        self.assertEqual(len(r["matched"]), 2)
        self.assertEqual({m["control"] for m in r["matched"]}, {80.0, 120.0})

    def test_claims_never_enter_the_independent_scoreboard(self):
        recs = [{"source": "claim:model card", "purpose": "coding", "name": "New 30B", "value": 90,
                 "lower_better": False}]
        b = Scoreboard(recs, min_sources=2, dispute_points=10.0)
        self.assertNotIn("new-30b", b.families)
        self.assertEqual(b.compare("new-30b", "old-30b", {"coding": 1.0})["verdict"], "insufficient")


class ClaimSortTests(unittest.TestCase):
    """R1 review fix 2: claim scope — slot weights, exact build identity, no comparison loophole."""

    def _board(self, new_value=None, disputed=False):
        recs = []
        for src in ("aa", "blm"):
            for purpose in ("agentic", "coding", "overall", "reasoning", "long_context", "instruction"):
                for n in ("Qwen4 35B A3B", "GLM-5.3-Flash", "Qwen3.8-27B", "Darwin-36B-Opus"):
                    recs.append({"source": src, "purpose": purpose, "name": n, "value": 70,
                                 "lower_better": False})
                if new_value is not None:
                    v = new_value if not disputed else (90 if src == "aa" else 40)
                    recs.append({"source": src, "purpose": purpose, "name": "New 30B", "value": v,
                                 "lower_better": False})
        return Scoreboard(recs, min_sources=2, dispute_points=10.0)

    def _pair(self, build="someone/New-30B", inc_build="Qwen/Qwen4-35B-A3B", purposes=("agentic", "coding")):
        cand = [row(family="new-30b", build=build, purpose=p, value=80) for p in purposes]
        inc = [row(family="qwen4-35b-a3b", build=inc_build, purpose=p, value=70) for p in purposes]
        return cand + inc

    def test_a_matched_claim_win_promotes_where_no_independent_comparison_exists(self):
        r = classify_model(model(id="someone/New-30B", params=30_000_000_000, likes=30), CFG, SLOTS, WATCH,
                           scoreboard=self._board(), claims=self._pair())
        self.assertEqual(r["disposition"], "test")
        self.assertIn("claim-only", r["flags"])
        self.assertEqual(len(r["benchmark"]["slots"]["swarm"]["claim"]["matched"]), 2)

    def test_a_claim_with_no_matched_control_stays_watch(self):
        cand = [row(family="new-30b", build="someone/New-30B", purpose=p, value=80) for p in ("agentic", "coding")]
        r = classify_model(model(id="someone/New-30B", params=30_000_000_000, likes=30), CFG, SLOTS, WATCH,
                           scoreboard=self._board(), claims=cand)
        self.assertEqual(r["disposition"], "watch")
        self.assertNotIn("claim-only", r["flags"])

    def test_a_sibling_build_claim_does_not_promote_this_build(self):
        r = classify_model(model(id="someone/New-30B", params=30_000_000_000, likes=30), CFG, SLOTS, WATCH,
                           scoreboard=self._board(), claims=self._pair(build="someone/New-30B-GGUF"))
        self.assertEqual(r["disposition"], "watch")

    def test_a_claim_on_an_unrelated_purpose_does_not_win_a_slot(self):
        r = classify_model(model(id="someone/New-30B", params=30_000_000_000, likes=30), CFG, SLOTS, WATCH,
                           scoreboard=self._board(), claims=self._pair(purposes=("vision",)))
        self.assertEqual(r["disposition"], "watch")

    def test_a_claim_needs_half_the_slot_weights(self):
        r = classify_model(model(id="someone/New-30B", params=30_000_000_000, likes=30), CFG, SLOTS, WATCH,
                           scoreboard=self._board(), claims=self._pair(purposes=("coding",)))
        self.assertEqual(r["disposition"], "watch")  # coding is 0.3 of the swarm slot

    def test_a_disputed_slot_is_never_promoted_by_a_claim(self):
        r = classify_model(model(id="someone/New-30B", params=30_000_000_000, likes=30), CFG, SLOTS, WATCH,
                           scoreboard=self._board(new_value=90, disputed=True), claims=self._pair())
        self.assertNotEqual(r["disposition"], "test")

    def test_same_family_is_not_promoted_by_a_claim(self):
        r = classify_model(model(id="unsloth/Qwen4-35B-A3B-GGUF", params=35_000_000_000,
                                 base_models=["Qwen/Qwen4-35B-A3B"], base_relation="quantized", likes=40),
                           CFG, SLOTS, WATCH, scoreboard=self._board(), claims=self._pair(
                               build="unsloth/Qwen4-35B-A3B-GGUF"))
        self.assertEqual(r["disposition"], "watch")

    def test_safety_caps_still_hold_on_a_matched_claim_win(self):
        r = classify_model(model(id="someone/New-30B", params=30_000_000_000, likes=30, custom_code=True),
                           CFG, SLOTS, WATCH, scoreboard=self._board(), claims=self._pair())
        self.assertEqual(r["disposition"], "watch")
        self.assertNotIn("claim-only", r["flags"])
