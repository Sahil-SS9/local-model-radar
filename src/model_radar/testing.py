"""Model Radar testing (E10 P4; Sahil 18/12 c, decided (2), 19/12 yes).

Off by default. Switched on and off only through switch(), never by a general settings save: turning it off while a
test runs asks first (stop now / stop when this test finishes / close without applying). A test, one step per tick():
download the file that fits the test machine, wait until the machine is idle, have the test server load it, measure
speed, run the short quality check (or speed only, or the full set). The current model is measured the same way on the
same test server first, so the comparison is like for like. The serving model is never touched: the test server is a
separate server, every step that uses the machine waits for it to be idle, and a machine that gets busy mid-test has
the test model released. Losing downloads are deleted after keep_days unless kept; a speed-only test deletes its
download at once. All state is plain JSON beside the settings (testing.json).

A step can work for hours (a download), so it never holds a lock while it works: it works on its own copy and, at the
end, saves under a short lock, keeping whatever the switch and Keep wrote meanwhile (the newer stop request and every
kept flag win). The switch and Keep change the record under the same lock.
"""
import contextlib
import copy
import fcntl
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from model_radar import files
from model_radar import settings as st
from model_radar.sort import CPU_FIT

FILE = "testing.json"
HISTORY_MAX = 50
RETEST_DAYS = 30      # a finished test (or baseline) is not repeated sooner
RETRY_DAYS = 2        # a failed or stopped one may be tried again after this
LOAD_WAIT_TICKS = 6   # ticks to wait for the test server to load a model before the test fails
PHASES = ("downloading", "waiting-for-idle", "loading", "measuring-speed", "checking-quality")
STOPS = ("now", "after-current")
FIT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.+-]*) \((\d+(?:\.\d+)?) GB\)$")
CHOICES = [
    {"id": "stop-now", "label": "Stop now",
     "detail": "The running test stops at once and its partial results are dropped."},
    {"id": "stop-after", "label": "Stop when this test finishes",
     "detail": "The running test finishes and is recorded; no new test starts."},
    {"id": "cancel", "label": "Close without applying", "detail": "Nothing changes; testing stays on."},
]


class EngineError(Exception):
    """A test step that cannot go on (the test fails with this reason; testing carries on with the next one)."""


def _defaults():
    return {"current": None, "stop": None, "history": [], "downloads": {}, "baselines": {}}


def _dated(entry, field):
    if not isinstance(entry, dict):
        return False
    try:
        datetime.fromisoformat(entry[field])
        return True
    except (KeyError, TypeError, ValueError):
        return False


def load_state(state_dir):
    """The testing record. A damaged or hand-edited one never stops testing: entries that cannot be read are left
    out (a download left out is never deleted automatically), and a running test without its name or step is
    dropped."""
    try:
        data = json.loads((Path(state_dir) / FILE).read_text())
    except (FileNotFoundError, ValueError):
        return _defaults()
    if not isinstance(data, dict):
        return _defaults()
    cur = data.get("current")
    downloads, baselines = data.get("downloads"), data.get("baselines")
    return {
        "current": cur if isinstance(cur, dict) and isinstance(cur.get("key"), str)
        and isinstance(cur.get("phase"), str) else None,
        "stop": data.get("stop") if data.get("stop") in STOPS else None,
        "history": [h for h in data.get("history") or [] if _dated(h, "finished_at") and isinstance(h.get("key"), str)]
        if isinstance(data.get("history"), list) else [],
        "downloads": {k: d for k, d in downloads.items() if _dated(d, "at") and d.get("path")}
        if isinstance(downloads, dict) else {},
        "baselines": {k: b for k, b in baselines.items() if _dated(b, "at")} if isinstance(baselines, dict) else {},
    }


def save_state(state_dir, data):
    files.write_json(Path(state_dir) / FILE, data)


def _change(state_dir, change):
    """Read, change and save the record under its lock (the switch and Keep)."""
    with files.locked(Path(state_dir) / FILE):
        data = load_state(state_dir)
        out = change(data)
        save_state(state_dir, data)
        return out


def _commit(state_dir, before, mine):
    """Save a step's work without losing what the switch and Keep wrote while it ran: a stop request made during the
    step and every kept flag win; everything else is the step's."""
    with files.locked(Path(state_dir) / FILE):
        disk = load_state(state_dir)
        if disk["stop"] != before["stop"]:
            mine["stop"] = disk["stop"]
        for key, d in mine["downloads"].items():
            if (disk["downloads"].get(key) or {}).get("kept"):
                d["kept"] = True
        save_state(state_dir, mine)


def _settings(state_dir, conf):
    return st.load(Path(state_dir) / "settings.json", conf)


def _set_enabled(state_dir, conf, on):
    """Save the switch's new position under the settings lock. Turning testing off is not refused: when the settings
    can be read but fail their checks (a machine an update removed, a hand edit), only the switch is written. A
    settings file that cannot be read at all is a settings problem, said plainly (nothing runs in that state)."""
    path = Path(state_dir) / "settings.json"
    with files.locked(path):
        s = st.load(path, conf)
        s["testing"]["enabled"] = on
        try:
            st.save(path, s, conf)
        except st.SettingsError:
            if on:
                raise
            st.write(path, s)


def _stop_wanted(data, t):
    """Stop the running test: Stop now was chosen, or testing is off without 'stop when this test finishes'."""
    return data["stop"] == "now" or (not t["enabled"] and data["stop"] != "after-current")


def setup_problems(t):
    """What testing still needs before it can be switched on, or run."""
    return [{"where": w, "message": m} for w, m, missing in (
        ("testing.machine", "choose the test machine first", not t.get("machine")),
        ("testing.server", "set the test server's address first: where the launch command's server answers",
         not (t.get("server") or {}).get("url")),
        ("testing.downloads", "set the downloads folder first", not t.get("downloads")),
        ("testing.launch", "set the launch command first: it starts a test server for one model, and decides "
                           "where it runs", not t.get("launch"))) if missing]


def switch(state_dir, conf, on, choice=None):
    """The testing switch's own door: returns ok, or the problems that stop it turning on, or (turning off during a
    test without a choice) needs_choice with the running test and the three choices. A settings file that cannot be
    read at all is a plain settings problem (with wants_off when OFF was asked, so the page can say what is wrong)."""
    try:
        t = _settings(state_dir, conf)["testing"]
    except st.SettingsError as exc:
        return {"ok": False, "problems": list(exc.problems), "wants_off": on is False}
    if on:
        problems = setup_problems(t)
        if problems:
            return {"ok": False, "problems": problems}
        try:
            _set_enabled(state_dir, conf, True)
        except st.SettingsError as exc:
            return {"ok": False, "problems": exc.problems}
        _change(state_dir, lambda data: data.update(stop=None))
        return {"ok": True, "enabled": True}
    running = load_state(state_dir)["current"]
    if running and choice is None:
        return {"ok": False, "needs_choice": True, "running": running, "choices": CHOICES}
    if running and choice not in {c["id"] for c in CHOICES}:
        return {"ok": False, "problems": [{"where": "choice", "message": "choose stop-now, stop-after or cancel"}]}
    if choice == "cancel":
        return {"ok": True, "enabled": t["enabled"], "unchanged": True}
    try:
        _set_enabled(state_dir, conf, False)
    except st.SettingsError as exc:
        return {"ok": False, "problems": exc.problems, "wants_off": True}  # said plainly; nothing was changed

    def stop(data):
        data["stop"] = ("now" if choice == "stop-now" else "after-current") if data["current"] and choice else None
        return data["stop"]
    return {"ok": True, "enabled": False, "stop": _change(state_dir, stop)}


def keep(state_dir, key):
    """Keep a download: it is never deleted automatically. False when there is no such download, or the key is not
    text (the page always sends its key as text; anything else is refused, never a TypeError)."""
    text = str(key) if isinstance(key, str) else ""
    if not text:
        return False

    def mark(data):
        if text not in data["downloads"]:
            return False
        data["downloads"][text]["kept"] = True
        return True
    return _change(state_dir, mark)


def fit_variant(text):
    """'UD-Q4_K_M (35.2 GB)' -> 'UD-Q4_K_M'; anything else (does not fit, recipe-only) -> None."""
    match = FIT.match(str(text or "").strip().removesuffix(f" — {CPU_FIT}"))
    return match.group(1) if match else None


def _tried(data, key, now, variant=None):
    for h in reversed(data["history"]):
        if h["key"] != key or (variant and h.get("variant") != variant):
            continue
        days = RETEST_DAYS if h["result"] == "done" else RETRY_DAYS
        if now - datetime.fromisoformat(h["finished_at"]) < timedelta(days=days):
            return True
    return False


def _job(kind, key, repo, variant, t, now):
    return {"kind": kind, "key": key, "repo": repo, "variant": variant, "machine": t["machine"], "scope": t["scope"],
            "phase": "downloading", "started_at": now.isoformat(), "load_waits": 0}


def pick(candidates, data, s, conf, now):
    """The next test: the first worth-testing candidate that fits the test machine and was not tried lately; when
    a baseline repo is set and the current model has no recent result at that quant, the current model goes first."""
    t = s["testing"]
    machine = next((m for m in st.effective(conf, s)["slots"] if m["id"] == t.get("machine")), None)
    if not machine:
        return None
    for cand in candidates:
        key = str(cand.get("key") or "")
        if t["machine"] not in (cand.get("slots") or []) or not key.startswith("hf:"):
            continue
        variant = fit_variant((cand.get("fit") or {}).get(machine.get("box")))
        if not variant or _tried(data, key, now):
            continue
        repo = t.get("baseline_repo")
        base = data["baselines"].get(t["machine"])
        stale = not base or base.get("variant") != variant or \
            now - datetime.fromisoformat(base["at"]) >= timedelta(days=RETEST_DAYS)
        if repo and stale and not _tried(data, "hf:" + repo, now, variant=variant):
            return _job("baseline", "hf:" + repo, repo, variant, t, now)
        return _job("candidate", key, key[3:], variant, t, now)
    return None


def _kept_now(state_dir, key, data):
    """The kept flag as it is on disk right now (another writer, such as Keep, may have changed it during the step)."""
    disk = load_state(state_dir)["downloads"].get(key)
    if isinstance(disk, dict) and disk.get("kept"):
        if key in data["downloads"]:
            data["downloads"][key]["kept"] = True
        return True
    return False


def _cleanup(data, t, engine, now, state_dir):
    current = (data["current"] or {}).get("key")
    for key, d in list(data["downloads"].items()):
        if key == current or d.get("kept") or d.get("outcome") in (None, "better", "baseline"):
            continue
        if now - datetime.fromisoformat(d["at"]) >= timedelta(days=t["keep_days"]):
            if _kept_now(state_dir, key, data):  # Keep was pressed just now
                continue
            engine.delete(d)  # delete then drop the record, so a Keep landing in between still wins
            if not _kept_now(state_dir, key, data):
                del data["downloads"][key]


def _outcome(cur, base, scope):
    if not base:
        return "no baseline"
    if scope == "speed-only":
        mine, theirs = (cur.get("speed") or {}).get("tokens_per_second"), base.get("tokens_per_second")
        if not mine or not theirs:
            return "no baseline"
        return "better" if mine > theirs * 1.05 else "worse" if mine < theirs * 0.95 else "same"
    q = cur.get("quality") or {}
    if base.get("passed") is None or not q.get("total"):
        return "no baseline"
    mine, theirs = q["passed"] / q["total"], base["passed"] / base["total"]
    return "better" if mine > theirs else "worse" if mine < theirs else "same"


def _finish(data, cur, result, now, engine, reason=None, state_dir=None):
    entry = {k: cur.get(k) for k in ("key", "kind", "variant", "machine", "scope", "started_at", "speed", "quality")}
    entry.update(result=result, reason=reason, finished_at=now.isoformat(), outcome=result)
    if result == "done":
        q, speed = cur.get("quality") or {}, cur.get("speed") or {}
        if cur["kind"] == "baseline":
            data["baselines"][cur["machine"]] = {"key": cur["key"], "variant": cur["variant"], "at": now.isoformat(),
                                                 "passed": q.get("passed"), "total": q.get("total"),
                                                 "tokens_per_second": speed.get("tokens_per_second")}
            entry["outcome"] = "baseline"
        else:
            base = data["baselines"].get(cur["machine"])
            base = base if base and base.get("variant") == cur["variant"] else None
            entry["versus"] = {k: base[k] for k in ("passed", "total", "tokens_per_second")} if base else None
            entry["outcome"] = _outcome(cur, base, cur["scope"])
    download = data["downloads"].get(cur["key"])
    if state_dir and download:
        download["outcome"] = entry["outcome"]
        if result == "done" and cur["scope"] == "speed-only" and not download.get("kept"):
            if not _kept_now(state_dir, cur["key"], data):  # Keep may have been pressed during the speed step
                engine.delete(download)  # delete then drop the record, so a Keep landing in between still wins
                if not _kept_now(state_dir, cur["key"], data):
                    del data["downloads"][cur["key"]]
    data["history"] = (data["history"] + [entry])[-HISTORY_MAX:]
    data["current"] = None
    if data["stop"] == "after-current":
        data["stop"] = None
    return entry


def _out(state, detail=""):
    return {"state": state, "detail": detail}


def _advance(data, cur, engine, now, state_dir, conf):
    phase = cur["phase"]
    if phase not in PHASES:
        raise EngineError(f"the test was at an unknown step ({phase!r}), so it was stopped")
    if phase == "downloading":  # network and disk only: no need to wait for the machine
        def should_stop():
            return _stop_wanted(load_state(state_dir), _settings(state_dir, conf)["testing"])
        got = engine.download(cur, should_stop=should_stop)
        if got is None:
            return _out("testing", "download interrupted")
        data["downloads"][cur["key"]] = {"path": got["path"], "files": got["files"], "bytes": got["bytes"],
                                         "at": now.isoformat(), "kept": False, "outcome": None}
        cur["phase"] = "waiting-for-idle"
        return _out("testing", f"downloaded {cur['key']} ({cur['variant']})")
    idle, why = engine.idle(cur["machine"])
    if not idle:
        if phase != "waiting-for-idle":
            engine.release(cur)  # the test yields; the serving model is never the one that waits
            cur["phase"] = "waiting-for-idle"
        cur["note"] = why
        return _out("waiting", why)
    if phase == "waiting-for-idle":
        cur["phase"] = "loading"
        return _out("testing", f"{cur['machine']} is idle")
    if phase == "loading":
        served = engine.load(cur)
        if not served:
            cur["load_waits"] += 1
            if cur["load_waits"] > LOAD_WAIT_TICKS:
                raise EngineError(f"the test server never loaded {cur['key']} ({cur['variant']})")
            return _out("waiting", f"waiting for the test server to load {cur['key']}")
        cur["served"], cur["phase"] = served, "measuring-speed"
        return _out("testing", f"loaded as {served}")
    if phase == "measuring-speed":
        cur["speed"] = engine.speed(cur)
        cur["phase"] = "done" if cur["scope"] == "speed-only" else "checking-quality"
    elif phase == "checking-quality":
        cur["quality"] = engine.quality(cur, full=cur["scope"] == "full-suite")
        cur["phase"] = "done"
    if cur["phase"] == "done":
        engine.release(cur)
        entry = _finish(data, cur, "done", now, engine, state_dir=state_dir)
        return _out("done", f"{entry['key']}: {entry['outcome']}")
    return _out("testing", cur["phase"])


def tick(state_dir, conf, engine, candidates, now=None):
    """One step of testing. Downloads that have expired are deleted first, even with testing off. The step works on
    its own copy of the record and saves it at the end through _commit (see the module note)."""
    now = now or datetime.now(timezone.utc)
    try:
        s = _settings(state_dir, conf)
    except st.SettingsError as exc:
        return _out("off", f"the settings need fixing first: {exc}"[:300])
    wrong = [p for p in st.validate(s, conf) if p["where"].startswith("testing")]
    if wrong:
        return _out("off", f"the testing settings need fixing first: {wrong[0]['where']}: {wrong[0]['message']}"[:300])
    t = s["testing"]
    before = load_state(state_dir)
    data = copy.deepcopy(before)
    try:
        _cleanup(data, t, engine, now, state_dir)
        cur = data["current"]
        if cur and _stop_wanted(load_state(state_dir), t):  # stop requests made before this tick count too
            engine.release(cur)
            _finish(data, cur, "stopped", now, engine, reason="stopped with the testing switch", state_dir=state_dir)
            data["stop"] = None
            return _out("stopped", f"stopped testing {cur['key']}")
        if cur:
            try:
                return _advance(data, cur, engine, now, state_dir, conf)
            except Exception as exc:  # one broken test never stops testing
                engine.release(cur)
                reason = str(exc) if isinstance(exc, EngineError) else f"{type(exc).__name__}: {exc}"
                _finish(data, cur, "failed", now, engine, reason=reason[:300], state_dir=state_dir)
                return _out("failed", reason[:300])
        if not t["enabled"] or data["stop"]:
            return _out("off")
        job = pick(candidates, data, s, conf, now)
        if not job:
            return _out("nothing to test")
        data["current"] = job
        return _out("testing", f"starting {job['key']} ({job['variant']})")
    finally:
        _commit(state_dir, before, data)


def status(state_dir, conf):
    try:
        t = _settings(state_dir, conf)["testing"]
    except st.SettingsError as exc:
        return {"ok": False, "problems": exc.problems}
    data = load_state(state_dir)
    return {"ok": True, "enabled": t["enabled"], "machine": t.get("machine"), "scope": t["scope"],
            "current": data["current"], "stop": data["stop"], "history": data["history"][-10:][::-1],
            "downloads": data["downloads"], "baselines": data["baselines"], "choices": CHOICES}


@contextlib.contextmanager
def run_lock(state_dir):
    """Held for a whole run, so two runs (a slow download and the next run) never overlap."""
    path = Path(state_dir) / "testing.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def run(state_dir, conf, engine, candidates, now=None, max_steps=60):
    """A testing run (`hermes model-radar testing run`; no scheduled job starts one yet): steps one test through to
    its result, or until it has to wait (busy machine, nothing to test, off). The test server is always stopped when
    the run ends, whatever happened."""
    with run_lock(state_dir) as got:
        if not got:
            return _out("busy", "another testing run is going")
        out = _out("off")
        try:
            for _ in range(max_steps):
                out = tick(state_dir, conf, engine, candidates, now=now)
                if out["state"] != "testing":
                    break
        finally:
            close = getattr(engine, "close", None)
            if close:
                close()
        return out
