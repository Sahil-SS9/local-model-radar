"""Command line: run, daily, forward, mark, status, x-collect. Reporting only."""
import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from model_radar.config import ROOT, load_config
from model_radar.ledger import Ledger


def _state_dir(arg):
    return Path(arg or os.environ.get("RADAR_STATE_DIR") or (ROOT / "state"))


def _read_x_rows(path):
    if not path or not Path(path).exists():
        return None
    rows = []
    for line in Path(path).read_text().splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def discord_fetch_for(conf):
    """The community lookup for a run (a local lookup you set up), or None when none is set or it is off."""
    community = conf["watch"].get("community")
    if not community or community.get("enabled") is False:
        return None
    from model_radar import collectors
    days = conf["radar"]["lookback_days"]
    return lambda: collectors.community_rows(community, days=days)


def settings_path(state):
    """Where a run's settings live: in its own state folder, beside the ledger."""
    return Path(state) / "settings.json"


def config_for(state):
    """The config a run in `state` uses: the shipped config with that folder's settings on top (none: unchanged). A
    settings file that cannot be read is printed as a plain Model Radar settings problem and returned, so `main`
    exits 2 (SystemExit here killed the whole process when imported and run from a caller)."""
    from model_radar import settings
    conf = load_config()
    path = settings_path(state)
    try:
        return settings.effective(conf, settings.load(path, conf))
    except settings.SettingsError as exc:
        print("Model Radar settings problem:")
        for problem in exc.problems:
            print(f"  - {problem['where']}: {problem['message']}")
        return exc  # main() detects it (never a config), prints already done here, and exits 2


def run_radar(state, size_lookups=None, fetch=None, now=None):
    """One radar run into `state`; returns the summary text plus the request counts.

    `fetch` may be injected (the daily path runs offline in a test with a fake fetcher); `now` may be fixed for
    the same reason."""
    from model_radar import settings, x_accounts, x_collect
    from model_radar.net import Fetcher, github_token_from_env, secret_from_env
    from model_radar.pipeline import run_once
    conf = config_for(state)
    if fetch is None:
        aa_key = secret_from_env(conf["radar"].get("benchmarks", {}).get("aa_key_env")
                                 or "ARTIFICIAL_ANALYSIS_API_KEY")
        fetch = Fetcher(pause_s=conf["radar"].get("request_pause_s", 0.2), github_token=github_token_from_env(),
                        aa_key=aa_key, local_hosts=settings.server_hosts(conf["slots"]))
    x_rows = x_info = None
    if conf["watch"].get("x_enabled"):
        try:  # the X scout's newest saved posts first; a failed copy never stops the run
            x_collect.collect(state, conf)
        except Exception:
            pass
        x_path = x_collect.posts_path(state, conf)
        x_rows = _read_x_rows(x_path)
        handles = conf["watch"]["x_handles"]
        try:  # an account check that fails never stops the run
            checks = x_accounts.recheck(state, handles, fetch)
        except Exception:
            checks = x_accounts.statuses(state)
        wanted = {h.lower() for h in handles}
        x_info = {"path": str(x_path), "age_hours": x_collect.posts_info(x_path)["age_hours"],
                  "not_found": [v["handle"] for k, v in checks.items() if k in wanted and v["status"] == "not_found"]}
    ledger = Ledger(state / "ledger.db")
    try:
        run_once(conf, ledger, fetch, now or datetime.now(timezone.utc), state / "reports",
                 x_rows=x_rows, inbox_path=state / "forwards-inbox.jsonl", size_lookups=size_lookups,
                 discord_fetch=discord_fetch_for(conf), x_info=x_info)
    finally:
        ledger.close()
    summary = (state / "reports" / "latest" / "summary.txt").read_text().rstrip()
    return f"{summary}\nHTTP calls: {getattr(fetch, 'calls', 0)}, failures: {getattr(fetch, 'failures', 0)}"


def main(argv=None):
    p = argparse.ArgumentParser(prog="radar", description="Model Radar (reporting only)")
    p.add_argument("--state", help="state directory (default: $RADAR_STATE_DIR, else the state folder in this repo; "
                                   "the live runs pass the plugin's own, ~/.hermes/plugin-data/model-radar/state)")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="collect, sort and write a report")
    r.add_argument("--size-lookups", type=int, default=None)
    d = sub.add_parser("daily", help="the scheduled run: run, build the review page, check it, publish it")
    d.add_argument("--publish", help="review folder to refresh (must already exist); omit to only run and check")
    f = sub.add_parser("forward", help="hand the radar a link you spotted")
    f.add_argument("url")
    f.add_argument("--note", default="")
    m = sub.add_parser("mark", help="say whether a suggestion was worth it")
    m.add_argument("key")
    m.add_argument("verdict", choices=["yes", "no"])
    sub.add_parser("status", help="last run and trial numbers")
    sub.add_parser("x-collect", help="copy the X scout's newest saved posts into the radar (every 4 hours)")
    a = p.parse_args(argv)
    state = _state_dir(a.state)
    state.mkdir(parents=True, exist_ok=True)
    got = config_for(state)
    if isinstance(got, Exception):  # a settings file that cannot be read: said plainly above, exit 2
        return 2

    if a.cmd == "x-collect":
        from model_radar import x_collect
        out = x_collect.collect(state, config_for(state))
        if out.get("off"):
            print("Model Radar X collect: X is switched off in settings, nothing to do.")
        elif not out["ok"]:
            print(f"Model Radar X collect FAILED: {out['message']}.")
            return 1
        elif out["skipped"]:
            print("Model Radar X collect: the X scout has not run again since the last copy.")
        else:
            print(f"Model Radar X collect: {out['read']} posts from the X scout, {out['new']} new, {out['kept']} kept.")
        return 0
    if a.cmd == "run":
        print(run_radar(state, a.size_lookups))
        return 0
    if a.cmd == "daily":
        from model_radar import daily
        status, code = daily.daily(state, Path(a.publish) if a.publish else None, run_radar)
        print(daily.one_line(status))
        return code
    if a.cmd == "forward":
        with open(state / "forwards-inbox.jsonl", "a") as fh:
            fh.write(json.dumps({"url": a.url, "note": a.note, "at": time.time()}) + "\n")
        print(f"queued for the next run: {a.url}")
        return 0
    ledger = Ledger(state / "ledger.db")
    try:
        if a.cmd == "mark":
            ledger.mark(a.key, a.verdict, time.time())
            print(f"marked {a.key}: {a.verdict}")
            return 0
        fw = ledger.forwards()  # status
        print(json.dumps({"last_run": ledger.meta_get("last_run"), "forwards": len(fw),
                          "forwards_caught": sum(1 for x in fw if x["caught"]), "marks": len(ledger.marks())}, indent=2))
        return 0
    finally:
        ledger.close()
