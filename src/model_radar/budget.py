"""R1 G5 + round-2 add-on: opportunity grouping, weekly budget, daily pace and proven-first (pure functions)."""
import hashlib
import json
from datetime import datetime
from zoneinfo import ZoneInfo

RANK = {"confirmed": 5, "one-source": 4, "claim": 3, "measured": 2, "reputation": 1, "traction": 1}
PROVEN = {"confirmed", "one-source"}
SOFT = {"reputation", "traction"}
CAP = 5          # defaults only; the live numbers live in config/radar.json budget
SOFT_CAP = 2
DAILY_CAP = 2
DEFAULTS = {"weekly_cap": CAP, "soft_cap": SOFT_CAP, "daily_cap": DAILY_CAP, "timezone": "Europe/London",
            "queue_days": 14}
CLASS_RANK = {"soft": 1, "claim": 2, "measured": 2, "one-source": 3, "confirmed": 4}


def cls(cat):
    """Evidence class: reputation and traction are one class (soft)."""
    return "soft" if cat in ("reputation", "traction") else cat
WINDOW_S = 7 * 86400


def settings(cfg):
    """Read budget settings from radar.json with validation. A bad value -> default + a reported problem."""
    raw = (cfg or {}).get("budget") or {}
    out, problems = dict(DEFAULTS), []
    for k in ("weekly_cap", "soft_cap", "daily_cap"):
        v = raw.get(k, DEFAULTS[k])
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            problems.append(f"budget.{k}: {v!r} is not a whole number >= 1; default {DEFAULTS[k]} used")
            v = DEFAULTS[k]
        out[k] = v
    if out["soft_cap"] > out["weekly_cap"]:
        problems.append(f"budget.soft_cap {out['soft_cap']} is larger than weekly_cap {out['weekly_cap']}; "
                        f"default {min(DEFAULTS['soft_cap'], out['weekly_cap'])} used")
        out["soft_cap"] = min(DEFAULTS["soft_cap"], out["weekly_cap"])
    tz = raw.get("timezone", DEFAULTS["timezone"])
    try:
        ZoneInfo(str(tz))
        out["timezone"] = str(tz)
    except Exception:
        problems.append(f"budget.timezone: {tz!r} is not a time zone; default {DEFAULTS['timezone']} used")
        out["timezone"] = DEFAULTS["timezone"]
    qd = raw.get("queue_days", DEFAULTS["queue_days"])
    if isinstance(qd, bool) or not isinstance(qd, int) or qd < 1:
        problems.append(f"budget.queue_days: {qd!r} is not a whole number >= 1; default {DEFAULTS['queue_days']} used")
        qd = DEFAULTS["queue_days"]
    out["queue_days"] = qd
    ls = raw.get("legacy_seed", True)
    if not isinstance(ls, bool):
        problems.append(f"budget.legacy_seed: {ls!r} is not true or false; default True used")
        ls = True
    out["legacy_seed"] = ls
    return out, problems


def local_day(ts, tz_name="Europe/London"):
    """The calendar day of an issue timestamp in the radar's local time zone (DST-aware, via zoneinfo)."""
    return datetime.fromtimestamp(float(ts), ZoneInfo(tz_name)).date()


def category(result):
    flags = set(result.get("flags") or [])
    for flag, name in (("confirmed", "confirmed"), ("one-source", "one-source"), ("claim-only", "claim"),
                       ("traction", "traction"), ("reputation", "reputation")):
        if flag in flags:
            return name
    return "measured"


def _slots(result):
    return (result.get("benchmark") or {}).get("slots") or {}


def winning_slots(result):
    """The slots that actually won (recommended_slots, or the detail's win markers)."""
    slots = _slots(result)
    rec = result.get("recommended_slots")
    if rec is None:
        rec = [s for s, d in slots.items() if (d or {}).get("win")]
    return sorted(s for s in rec if s in slots)


def win_slot(result):
    """The best winning slot: highest coverage, then highest signed gain in margin units."""
    slots = _slots(result)
    best = None
    for s in winning_slots(result):
        d = slots.get(s) or {}
        cov = float(d.get("coverage") or 0)
        gain = _gain(d)
        if best is None or (cov, gain) > best[0]:
            best = ((cov, gain), s)
    return best[1] if best else None


def _gain(d):
    """Signed gain of one slot in purpose-margin units (comparable across slots; never another slot's loss)."""
    st = (d or {}).get("steps")
    if st is not None:
        return float(st)
    diff = (d or {}).get("diff")
    return float(diff) / 3.0 if diff is not None else 0.0


def coverage(result):
    d = _slots(result).get(win_slot(result)) or {}
    return float(d.get("coverage") or 0)


def margin(result):
    """Signed gain of the winning slot in margin units (absolute value for ranking)."""
    d = _slots(result).get(win_slot(result)) or {}
    return abs(_gain(d))


def fingerprint(opportunity, cat, result):
    """Substantive evidence identity: category and the winning slots. Numeric jitter, popularity, aliases and
    policy reruns leave it unchanged, so they can never mint a second suggestion (even after the window)."""
    blob = json.dumps({"opportunity": opportunity, "class": cls(cat), "slots": winning_slots(result)},
                      sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def plan(candidates, existing, now_ts, caps=None):
    """candidates: [{opportunity, category, coverage, margin, key, fingerprint, pref}];
    existing: [{opportunity, fingerprint, issued_at, category}] (all suggestions on record).
    Rules (addon): at most daily_cap new suggestions per local calendar day (all categories); soft and other
    candidates need the rolling 7-day total below weekly_cap (soft also soft_cap); proven (confirmed,
    one-source) is never held by the weekly ceiling (only daily pace, one-opportunity and no-repeat rules);
    an unchanged issued opportunity never recurs.
    Returns {"issue": [...], "queued": [{..., 'why': ...}]}."""
    caps = caps or {}
    weekly = int(caps.get("weekly_cap", DEFAULTS["weekly_cap"]))
    soft_cap = int(caps.get("soft_cap", DEFAULTS["soft_cap"]))
    daily_cap = int(caps.get("daily_cap", DEFAULTS["daily_cap"]))
    tz = caps.get("timezone", DEFAULTS["timezone"])
    since = now_ts - WINDOW_S
    in_window = [e for e in existing if since < float(e.get("issued_at") or 0) <= now_ts]
    total = len(in_window)
    soft = sum(1 for e in in_window if e.get("category") in SOFT)
    today = local_day(now_ts, tz)
    daily = sum(1 for e in existing if float(e.get("issued_at") or 0) <= now_ts
                and local_day(e.get("issued_at") or 0, tz) == today)
    seen = {(e.get("opportunity"), e.get("fingerprint")) for e in existing}
    issued_rank = {}
    for e in existing:
        if e.get("category") == "legacy" or "legacy" in str(e.get("fingerprint", "")):
            continue
        r = CLASS_RANK.get(cls(e.get("category") or ""), 0)
        issued_rank[e.get("opportunity")] = max(r, issued_rank.get(e.get("opportunity"), 0))
    order = sorted(candidates, key=lambda c: (-RANK.get(c["category"], 0), c.get("pref", 2), -c["coverage"],
                                               -c["margin"], c["opportunity"], c["key"]))
    taken, issue, queued = set(), [], []
    for c in order:
        if (c["opportunity"], c["fingerprint"]) in seen or (
                c["opportunity"] in issued_rank and CLASS_RANK[cls(c["category"])] <= issued_rank[c["opportunity"]]):
            queued.append(dict(c, why="already issued for this evidence"))
            continue
        if c["opportunity"] in taken:
            queued.append(dict(c, why="grouped under one opportunity (same family)"))
            continue
        if daily >= daily_cap:
            queued.append(dict(c, why=f"daily pace reached ({daily}/{daily_cap} today)"))
            continue
        cat = c["category"]
        if cat not in PROVEN:
            if total >= weekly:
                queued.append(dict(c, why=f"weekly limit reached ({total}/{weekly})"))
                continue
            if cat in SOFT and soft >= soft_cap:
                queued.append(dict(c, why=f"popularity limit reached ({soft}/{soft_cap} this week)"))
                continue
        issue.append(c)
        taken.add(c["opportunity"])
        seen.add((c["opportunity"], c["fingerprint"]))
        issued_rank[c["opportunity"]] = CLASS_RANK[cls(c["category"])]
        total += 1
        daily += 1
        if cat in SOFT:
            soft += 1
    return {"issue": issue, "queued": queued}
