"""X posts for the radar, from the X scout's own output.

The X scraper is a pinned build of Hermes's repo, checked daily for drift, so the radar never changes it. The scout
already saves the posts it read on every run (content_engine/data/x_scout_candidates.json, rewritten each time); this
copies them into the radar's own posts file after each run, keeping the newest. The scout is found through its
scheduled job, so a rebuilt scraper in a new folder is followed. When the scout has not run again since the last copy,
the posts file is left alone, so its age says when the scout last ran (the daily run warns past a day).
"""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from model_radar import files
from model_radar.schedule import hermes_home

SCOUT_JOB = "x-manager-quote-scout"
OUTPUT = Path("content_engine") / "data" / "x_scout_candidates.json"
# x.com/<handle>/status/<id>, or the handle-less x.com/i/web/status/<id> the scout saves (author in its own field)
STATUS_URL = re.compile(r"^https://(?:www\.)?(?:x|twitter)\.com/(?:i/web|([A-Za-z0-9_]{1,15}))/status/(\d+)$")
HANDLE = re.compile(r"[A-Za-z0-9_]{1,15}")
KEEP = 2000
STATE_FILE = "x_collect.json"


def scout_output(home=None):
    """(path of the scout's saved posts, "") or (None, why not), found through the scout's scheduled job."""
    home = Path(home or hermes_home())
    try:
        data = json.loads((home / "cron" / "jobs.json").read_text())
    except FileNotFoundError:
        data = {"jobs": []}  # no scheduled jobs at all: so no X scout either
    except (OSError, ValueError):
        return None, "the scheduled job list could not be read"
    jobs = data.get("jobs", []) if isinstance(data, dict) else data
    job = next((j for j in jobs if isinstance(j, dict) and (j.get("name") == SCOUT_JOB or
                                                              str(j.get("script") or "").endswith("x_quote_scout.py"))),
               None)
    if not job or not job.get("script"):
        return None, f"there is no X scout job ({SCOUT_JOB}) to read posts from"
    path = (home / "scripts" / job["script"]).parent / OUTPUT
    if not path.is_file():
        return None, "the X scout has not saved any posts yet"
    return path, ""


def _clean(row):
    if not isinstance(row, dict):
        return None
    url, tid = row.get("url"), str(row.get("id") or "")
    match = STATUS_URL.match(url) if isinstance(url, str) else None
    if not match or match.group(2) != tid:
        return None
    named = str(row.get("author") or "").lstrip("@")
    author = match.group(1) or (named if HANDLE.fullmatch(named) else None)
    return {"id": tid, "url": url, "created_at": row.get("created_at"), "origin": row.get("origin") or row.get("source"),
            "author": author, "text": str(row.get("text") or "")[:4000]}


def posts_path(state, conf):
    """The radar's own X posts file: RADAR_X_ROWS for a rehearsal, else the config's x_rows_path, else x_rows.jsonl
    in the state folder, beside the ledger."""
    chosen = os.environ.get("RADAR_X_ROWS") or (conf.get("watch") or {}).get("x_rows_path")
    return Path(chosen).expanduser() if chosen else Path(state) / "x_rows.jsonl"


def posts_info(path):
    """Whether the posts file is there, how many posts it holds and how old it is (for the settings page)."""
    path = Path(path)
    try:
        st = path.stat()
        with path.open("rb") as f:
            posts = sum(1 for line in f if line.strip())
    except OSError:
        return {"path": str(path), "exists": False, "posts": 0, "age_hours": None}
    age = max(0.0, (datetime.now(timezone.utc).timestamp() - st.st_mtime) / 3600)
    return {"path": str(path), "exists": True, "posts": posts, "age_hours": round(age, 2)}


def collect(state, conf, home=None, keep=KEEP, now=None):
    """Copy the scout's newest saved posts into the radar's posts file. Returns ok, read, new, kept, skipped."""
    if not conf["watch"].get("x_enabled"):
        return {"ok": True, "off": True, "message": "X is switched off in settings"}
    src, why = scout_output(home)
    if src is None:
        return {"ok": False, "message": why}
    state = Path(state)
    mtime = src.stat().st_mtime
    record = _record(state)
    if record.get("source") == str(src) and mtime <= float(record.get("source_mtime") or 0):
        return {"ok": True, "read": 0, "new": 0, "skipped": True, "source": str(src)}
    try:
        rows = json.loads(src.read_text())
    except (OSError, ValueError) as exc:
        return {"ok": False, "message": f"the X scout's saved posts could not be read: {type(exc).__name__}"}
    if not isinstance(rows, list):
        return {"ok": False, "message": "the X scout's saved posts are not a list"}
    posts = posts_path(state, conf)
    with files.locked(posts):  # the scheduled copy and `hermes model-radar x collect` never interleave
        try:
            lines = posts.read_text().splitlines()
        except FileNotFoundError:
            lines = []  # no posts yet
        except OSError as exc:  # anything else: leave the posts the radar has alone
            return {"ok": False, "message": f"the radar's X posts file could not be read ({type(exc).__name__}), so "
                                            "nothing was copied"}
        merged = {}
        for line in lines:
            try:
                old = json.loads(line)
            except ValueError:
                continue
            if isinstance(old, dict) and str(old.get("id") or "").isdigit():
                merged[str(old["id"])] = old
        new = 0
        for row in rows:
            clean = _clean(row)
            if clean:
                new += clean["id"] not in merged
                merged[clean["id"]] = clean
        newest = sorted(merged.values(), key=lambda r: int(r["id"]), reverse=True)[:keep]  # X ids are time-ordered
        files.write_atomic(posts, "".join(json.dumps(r) + "\n" for r in newest))
        now = now or datetime.now(timezone.utc)
        files.write_atomic(state / STATE_FILE, json.dumps({"source": str(src), "source_mtime": mtime,
                                                           "collected_at": now.isoformat(), "read": len(rows),
                                                           "new": new}))
    return {"ok": True, "read": len(rows), "new": new, "kept": len(newest), "skipped": False, "source": str(src)}


def _record(state):
    """What the last copy saw (x_collect.json in the state folder); {} before the first copy."""
    try:
        return json.loads((Path(state) / STATE_FILE).read_text())
    except (OSError, ValueError):
        return {}


def status(state, home=None, conf=None):
    """For the settings page and the command line: the scout's output, its age, and what has been collected."""
    src, why = scout_output(home)
    age = (datetime.now(timezone.utc).timestamp() - src.stat().st_mtime) / 3600 if src else None
    return {"source_found": src is not None, "source": str(src) if src else None, "message": why,
            "source_age_hours": round(age, 2) if age is not None else None,
            "posts": posts_info(posts_path(state, conf or {"watch": {}}))["posts"],
            "collected_at": _record(state).get("collected_at")}
