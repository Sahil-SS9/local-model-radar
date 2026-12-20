"""X accounts: checked through X's public embed lookup (publish.x.com/oembed), the public service Sahil's X tools
already use. No login, no browser, nothing on the user's X account, no paid or official API.

A made-up account is refused when it is added; when X cannot be reached the account is kept as "not checked yet" and
the daily run checks it again. Results are kept beside the settings (x_accounts.json), so the settings page, the
command line and the daily run share them.
"""
import json
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from model_radar import files
from model_radar.net import FetchError
from model_radar.settings import normalise_account

ENDPOINT = "https://publish.x.com/oembed"
FILE = "x_accounts.json"
RECHECK_FOUND_DAYS = 30
PER_RUN = 20


def lookup_url(handle):
    return f"{ENDPOINT}?url={urllib.parse.quote('https://x.com/' + handle, safe='')}&omit_script=true"


def check(name, fetch):
    """found | not_found | unchecked (X not reachable or an odd answer) | invalid (cannot be an account; X not asked)."""
    handle = normalise_account(name)
    if handle is None:
        return {"handle": str(name or "").strip(), "status": "invalid",
                "message": "an X account is 1 to 15 letters, digits or underscores, like @MiaAI_lab"}
    try:
        answer = fetch.get_json(lookup_url(handle))
    except FetchError as exc:
        if exc.status == 404:
            return {"handle": handle, "status": "not_found",
                    "message": f"X has no public account called @{handle}: check the spelling (a private account "
                               "cannot be checked)"}
        return {"handle": handle, "status": "unchecked",
                "message": f"X could not be reached to check @{handle}, so it is kept as not checked yet; the daily "
                           "run checks it again"}
    html = answer.get("html") if isinstance(answer, dict) else None
    if isinstance(html, str) and "twitter-timeline" in html and re.search(
            rf"(?:x|twitter)\.com/{re.escape(handle)}(?:[?/\"#]|$)", html, re.IGNORECASE):
        return {"handle": handle, "status": "found", "message": f"@{handle} is on X"}
    return {"handle": handle, "status": "unchecked",
            "message": f"X gave an unexpected answer about @{handle}, so it is kept as not checked yet; the daily run "
                       "checks it again"}


def statuses(state):
    """Every recorded check, keyed by the account in lower case."""
    try:
        data = json.loads((Path(state) / FILE).read_text())
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def record(state, result, now=None):
    """Keep one check's answer, under a lock: two checks made at the same moment (the page's Add and the daily run)
    both land."""
    if result.get("status") not in ("found", "not_found", "unchecked"):
        return statuses(state)
    now = now or datetime.now(timezone.utc)
    path = Path(state) / FILE
    with files.locked(path):
        data = statuses(state)
        data[result["handle"].lower()] = {"handle": result["handle"], "status": result["status"],
                                          "message": result.get("message", ""), "checked_at": now.isoformat()}
        files.write_json(path, data)
    return data


def _due(entry, now):
    if not entry or entry.get("status") != "found":
        return True
    try:
        return now - datetime.fromisoformat(entry["checked_at"]) >= timedelta(days=RECHECK_FOUND_DAYS)
    except (KeyError, TypeError, ValueError):
        return True


def recheck(state, accounts, fetch, now=None, force=False, limit=PER_RUN):
    """Check the accounts not yet found, and finds older than 30 days (all of them with force), at most `limit`."""
    now = now or datetime.now(timezone.utc)
    data = statuses(state)
    asked = 0
    for name in accounts:
        handle = normalise_account(name)
        if handle is None or not (force or _due(data.get(handle.lower()), now)):
            continue
        if asked >= limit:
            break
        asked += 1
        data = record(state, check(handle, fetch), now=now)
    return data


def label(entry):
    """How an account's check reads on the page and the command line (a record without a readable time still reads)."""
    if not isinstance(entry, dict):
        return "not checked yet"
    try:
        when = f" (checked {datetime.fromisoformat(entry['checked_at']).strftime('%d %b')})"
    except (KeyError, TypeError, ValueError):
        when = ""
    return {"found": f"found on X{when}", "not_found": f"not found on X{when}"}.get(entry.get("status"),
                                                                                  "not checked yet")
