"""Published claims: structured numbers a model card, recipe or engine reports about itself.

R1 G2: a claim is evidence for its stated metric only. Records are validated strictly and kept apart from the
independent leaderboard (the Scoreboard refuses claim sources). A claim can support a provisional promotion
only against an explicitly matched control (same metric, version, units, direction, purpose and, for serving,
same hardware, workload, measure, streams and context). No match or no defined margin -> evidence only. Claims
are never an independent source and never confirm anything. Curated records only: automatic ingestion is
deferred.
"""
import datetime as _dt
import json
import math
from pathlib import Path

from model_radar.net import web_url

TYPES = ("task_score", "retention", "serving")
DIRECTIONS = ("higher", "lower")
MEASURES = ("decode", "prefill")
RANGES = {"percent": (0.0, 100.0), "ratio": (0.0, 1.0), "tok/s": (0.0, 100000.0)}
REQUIRED = ("type", "family", "build", "publisher", "url", "date", "metric", "version", "units", "direction",
            "value", "reference", "purpose")
TEXT_FIELDS = ("family", "build", "publisher", "metric", "version", "units", "reference", "purpose")
# a task score needs the benchmark margin in points; a serving claim needs 15% on the same control;
# retention claims are display-only and never recommend anything
MARGIN = {"task_score": 3.0, "serving": 15.0}


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    return v if math.isfinite(v) else None


def _date(v):
    try:
        _dt.date.fromisoformat(str(v))
        return True
    except ValueError:
        return False


def _text(v):
    return isinstance(v, str) and bool(v.strip())


def validate_row(r):
    """A validated claim dict, or (None, problem). Never raises."""
    if not isinstance(r, dict):
        return None, "not an object"
    for k in REQUIRED:
        if k not in r:
            return None, f"missing field: {k}"
    if r.get("type") not in TYPES:
        return None, f"unknown type: {r.get('type')!r}"
    for k in TEXT_FIELDS:
        if not _text(r.get(k)):
            return None, f"bad {k}"
    url = web_url(r.get("url"))
    if not url:
        return None, "unsafe or invalid source url"
    if not _date(r.get("date")):
        return None, "bad date (want YYYY-MM-DD)"
    if r.get("direction") not in DIRECTIONS:
        return None, "bad direction"
    v = _num(r.get("value"))
    if v is None:
        return None, "value is not a finite number"
    rng = RANGES.get(r.get("units"))
    if rng is None:
        return None, f"unknown units: {r.get('units')!r}"
    if not (rng[0] <= v <= rng[1]):
        return None, "value out of range for its units"
    out = dict(r, url=url, value=v)
    if r["type"] == "serving":
        for k in ("hardware", "workload", "measure"):
            if not _text(r.get(k)):
                return None, f"serving claim missing {k}"
        if r["measure"] not in MEASURES:
            return None, "serving measure must be decode or prefill"
        for k in ("streams", "context"):
            n = r.get(k)
            if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
                return None, f"serving claim needs a positive integer {k}"
    return out, None


def load(path):
    """(rows, problems). A malformed file or row is reported, never raised; invalid rows stay out of grading."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        return [], [{"row": None, "problem": f"claims file unreadable: {type(exc).__name__}"}]
    rows = data.get("claims") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return [], [{"row": None, "problem": "claims file has no list of claims"}]
    out, problems = [], []
    for i, r in enumerate(rows):
        row, why = validate_row(r)
        if why:
            problems.append({"row": i, "problem": why,
                             "family": r.get("family") if isinstance(r, dict) else None})
        else:
            out.append(row)
    return out, problems


def control_key(r):
    """The fields that must match before two claims can be compared (matched control)."""
    key = (r.get("type"), r.get("metric"), r.get("version"), r.get("units"), r.get("direction"),
           r.get("purpose"))
    if r.get("type") == "serving":
        key += (r.get("hardware"), r.get("workload"), r.get("measure"), r.get("streams"), r.get("context"))
    return key


def compare(cand_rows, inc_rows, weights=None):
    """Claims versus claims on explicitly matched controls only, weighted by the slot.

    Only matched purposes that carry a positive weight in the slot are used. A win needs the matched purposes
    to cover at least half the slot's positive weights, positive deltas on every matched purpose and a weighted
    mean of at least one margin. Conflicts stay visible and never promote. No matched control or no weight
    coverage -> evidence only. Retention claims are display-only."""
    weights = {p: w for p, w in (weights or {}).items() if w > 0}
    by_key = {}
    for r in inc_rows or []:
        by_key.setdefault(control_key(r), []).append(r)
    matched, per_purpose, unmatched = [], {}, 0
    for a in cand_rows or []:
        if weights and a.get("purpose") not in weights:
            unmatched += 1  # unrelated purpose/slot: not a comparison
            continue
        partners = by_key.get(control_key(a)) or []
        if not partners:
            unmatched += 1
            continue
        for b in partners:
            if a.get("type") == "serving":
                base = b["value"] if b["value"] else None
                d = (a["value"] - base) / base * 100.0 if base else 0.0
            else:
                d = a["value"] - b["value"]
            if a.get("direction") == "lower":
                d = -d
            matched.append({"purpose": a["purpose"], "metric": a["metric"], "version": a["version"],
                            "candidate": a["value"], "control": b["value"], "diff": round(d, 2),
                            "units": a["units"]})
            per_purpose.setdefault((a["type"], a["purpose"]), []).append(d)
    if not matched:
        return {"verdict": None, "matched": [], "unmatched": unmatched, "coverage": 0.0}
    scored, conflicted = [], False
    for (t, p), ds in per_purpose.items():
        if t not in MARGIN:
            continue
        if any(d > 0 for d in ds) and any(d < 0 for d in ds):
            conflicted = True  # a matched loss and win: shown, never averaged into a promotion
        scored.append((t, p, sum(ds) / len(ds)))
    if not scored:
        return {"verdict": None, "matched": matched, "unmatched": unmatched, "coverage": 0.0}  # retention only
    total_w = sum(weights.values()) if weights else 1.0
    cov = sum(weights.get(p, 0.0) for _, p, _ in scored) / total_w if weights else 1.0
    steps = [d / MARGIN[t] for t, _, d in scored]
    mean_step = sum(steps) / len(steps)
    if not conflicted and mean_step >= 1 and all(s > 0 for s in steps) and cov >= 0.5:
        verdict = "claim-win"
    elif not conflicted and mean_step <= -1 and all(s < 0 for s in steps) and cov >= 0.5:
        verdict = "claim-loss"
    else:
        verdict = None
    return {"verdict": verdict, "matched": matched, "unmatched": unmatched, "mean_step": round(mean_step, 2),
            "coverage": round(cov, 2), "conflict": conflicted}
