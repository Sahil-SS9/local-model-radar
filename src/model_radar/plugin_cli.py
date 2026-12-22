"""`hermes model-radar ...`: Model Radar's status and settings from the command line, through the same checks as the
plugin's settings page (Sahil: CLI and TUI parity). Hermes calls setup() to build the command and handle() to run it;
run() is the same thing for tests and rehearsals.
"""
import argparse
import sys
from pathlib import Path
from datetime import datetime

from model_radar import settings as st
from model_radar import surface
from model_radar.config import load_config

FIELDS = {"label": ("label",), "server": ("live", "url"), "key": ("live", "key_env"), "served-name": ("live", "id"),
          "model": ("incumbent",), "budget": ("budget_gb",), "box": ("box",), "type": ("modality",)}


HARDWARE_FIELDS = {"label": "label", "usable": "usable_gb", "weights": "weights_gb", "kind": "kind", "match": "match"}


# The preset is memory headroom, not hardware detection; untyped purchases are Other.
HARDWARE_PRESETS = {8: 6, 16: 12, 24: 20, 32: 26, 48: 40, 64: 54, 128: 108}


def setup(parser):
    subs = parser.add_subparsers(dest="radar_cmd")
    subs.add_parser("status", help="what is worth testing, how fresh the data is, what each machine serves")
    subs.add_parser("settings", help="show every setting")
    p = subs.add_parser("set", help=f"change one setting: {', '.join(st.SIMPLE)}")
    p.add_argument("key")
    p.add_argument("value")
    x = subs.add_parser("x", help="the X accounts to track")
    xs = x.add_subparsers(dest="x_cmd")
    xs.add_parser("list", help="list the accounts and whether each was found on X")
    xs.add_parser("check", help="ask X about every account now (X's public embed lookup; nothing on your account)")
    xs.add_parser("collect", help="copy the X scout's newest saved posts into the radar now")
    for name in ("add", "remove"):
        a = xs.add_parser(name, help=f"{name} accounts (with or without @)" +
                          ("; each is checked on X first" if name == "add" else ""))
        a.add_argument("accounts", nargs="+")
    m = subs.add_parser("machines", help="your machines and their model servers")
    ms = m.add_subparsers(dest="m_cmd")
    ms.add_parser("list", help="list the machines")
    s = ms.add_parser("set", help=f"change a machine: field=value with fields {', '.join(FIELDS)}")
    s.add_argument("machine")
    s.add_argument("fields", nargs="+")
    a = ms.add_parser("add", help="add a machine: label=, box=, type=, purposes=coding:0.6,overall:0.4, optional "
                                  "model=, server=, key=, budget=")
    a.add_argument("machine")
    a.add_argument("fields", nargs="+")
    for name in ("remove", "restore"):
        r = ms.add_parser(name, help=f"{name} a machine")
        r.add_argument("machine")
    hw = subs.add_parser("hardware", help="your hardware sizes: how much memory each kind of machine has")
    hs = hw.add_subparsers(dest="h_cmd")
    hs.add_parser("list", help="list the hardware sizes and which machines use each")
    hs.add_parser("presets", help="list ready-made memory sizes")
    hadd = hs.add_parser("add", help="add a preset size: add 16 kind=apple (default: other)")
    hadd.add_argument("preset")
    hadd.add_argument("kind", nargs="?", default="kind=other", metavar="kind=KIND")
    hset = hs.add_parser("set", help=f"set or add a hardware size: {', '.join(HARDWARE_FIELDS)} (sizes in GB; weights "
                                     "is the room left for model files)")
    hset.add_argument("size")
    hset.add_argument("fields", nargs="+")
    hreset = hs.add_parser("reset", help="drop your change and go back to the shipped size")
    hreset.add_argument("size")
    tp = subs.add_parser("testing", help="the testing switch, and running a test (off by default)")
    ts = tp.add_subparsers(dest="t_cmd")
    ts.add_parser("status", help="whether testing is on, the running test, recent results, downloads")
    ts.add_parser("on", help="switch testing on (needs the test machine, server, downloads folder, launch command)")
    off = ts.add_parser("off", help="switch testing off; during a test, say what happens to it")
    choice = off.add_mutually_exclusive_group()
    choice.add_argument("--now", action="store_true", help="stop the running test at once")
    choice.add_argument("--after", action="store_true", help="let the running test finish, then stop")
    choice.add_argument("--cancel", action="store_true", help="change nothing; testing stays on")
    ts.add_parser("run", help="run one test now (tests start only this way; no scheduled job starts one yet)")
    kp = ts.add_parser("keep", help="keep a download so it is never deleted automatically")
    kp.add_argument("key")
    ph = subs.add_parser("phone", help="send the daily summary to the Hermes Mobile app as an alert (or stop)")
    ph.add_argument("state", choices=("on", "off"))


def handle(args):
    """Hermes's entry point: the plugin's own data folder."""
    from model_radar import hermes_plugin
    return dispatch(args, hermes_plugin.data_dir())


def run(argv, data_dir):
    parser = argparse.ArgumentParser(prog="hermes model-radar")
    setup(parser)
    return dispatch(parser.parse_args(argv), data_dir)


def _problems(problems):
    for p in problems:
        print(f"  {p['where'] or 'settings'}: {p['message']}")
    return 2


def _save(path, conf, change, done):
    """Apply one change to the saved settings under the settings lock (read fresh, change, check, write), so a save
    from the page at the same moment is not lost. Returns (exit code, the saved settings or None)."""
    try:
        s = st.update(path, conf, change)
    except st.SettingsError as exc:
        print("Not saved:")
        return _problems(exc.problems), None
    print(done(s) if callable(done) else done)
    return 0, s


def _on(value):
    return "on" if value else "off"


def _x_posts_line(state, conf):
    """Where X posts come from and how many the radar holds, in one line."""
    from model_radar import x_collect
    s = x_collect.status(state, conf=conf)
    if not s["source_found"]:
        return f"posts: {s['posts']} saved; the X scout's posts were not found ({s['message']})"
    age = s["source_age_hours"]
    return (f"posts: {s['posts']} saved, copied from the X scout about every 4 hours (its last run "
            f"{'under an hour' if age < 1 else f'{int(age)} hours'} ago)")


def _show_settings(s, conf, path):
    from model_radar import schedule
    t = s["testing"]
    x = s["sources"]["x"]
    job = schedule.status()
    print(f"Model Radar settings ({path})")
    if job["found"]:
        print(f"  Daily run: {job['time'] or job['expr']} ({job['timezone']})"
              + (", alerts your phone" if job["phone"] else ", output kept on this machine")
              + ("" if job["enabled"] else ", PAUSED"))
    else:
        print(f"  Daily run: {s['daily_time']} (not scheduled: {job['message']})")
    print(f"  X: {_on(x['enabled'])} (accounts: {', '.join('@' + a for a in x['accounts']) or 'none'})")
    print("     " + _x_posts_line(Path(path).parent, st.effective(conf, s)))
    community = (conf.get("watch") or {}).get("community") or {}
    set_up = bool(community.get("command")) and community.get("enabled") is not False
    print(f"  Community lookup: {_on(s['sources']['discord']['enabled']) if set_up else 'not set up'}")
    print(f"  Testing: {_on(t['enabled'])} (a test does: {t['scope']}; test machine: {t['machine'] or 'none'}; "
          f"downloads not kept are deleted after {t['keep_days']} days)")
    _show_machines(s, conf)
    problems = st.validate(s, conf)
    print("Problems: none" if not problems else "Problems:")
    _problems(problems)


def _show_machines(s, conf):
    print("Machines:")
    for m in st.choices(conf, s)["machines"]:
        server = f"server {m['server']}" + (f" (key: {m['key_env']})" if m["key_env"] else "") if m["server"] else \
            "no server set"
        flag = " [removed]" if m["removed"] else (" [added]" if m["added"] else (" [example]" if m["example"] else ""))
        print(f"  {m['id']:<11} {m['label']:<24} {m['modality'] or '':<9} {m['incumbent'][:34]:<34} {server}{flag}")
    _example_note(s, conf)


def _example_note(s, conf):
    note = st.example_setup(st.effective(conf, s))
    if note:
        print(note["message"])


def _show_hardware(s, conf):
    eff = st.effective(conf, s)
    print("Hardware sizes (GB: total memory / room for model files):")
    for bid, b in eff["radar"]["boxes"].items():
        users = ", ".join(m["id"] for m in eff["slots"] if m.get("box") == bid) or "no machine"
        flag = " [example]" if b.get("example") is True else (" [yours]" if bid in (s.get("boxes") or {}) else "")
        terms = ", ".join(b.get("match") or [])
        print(f"  {bid:<12} {b.get('label') or bid:<40} {b.get('usable_gb'):g} / {b.get('weights_gb'):g}  "
              f"{b['kind']}  used by: {users}{flag}" + (f"  matches: {terms}" if terms else ""))
    _example_note(s, conf)


def _hardware_change(pairs, current):
    """A whole hardware size from field=value text, starting from the size as it is now (so one field can change)."""
    size = {v: current[v] for v in HARDWARE_FIELDS.values() if current.get(v) is not None}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise st.SettingsError([{"where": pair, "message": "write each change as field=value"}])
        if key not in HARDWARE_FIELDS:
            raise st.SettingsError([{"where": key, "message": f"hardware fields: {', '.join(HARDWARE_FIELDS)}"}])
        if key in ("usable", "weights"):
            try:
                value = float(value)
            except ValueError:
                raise st.SettingsError([{"where": key, "message": "must be a number of GB"}]) from None
        elif key == "match":
            value = [term.strip() for term in value.split(",")] if value.strip() else []
        size[HARDWARE_FIELDS[key]] = value
    return size


def _machine_change(pairs):
    change: dict = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise st.SettingsError([{"where": pair, "message": "write each change as field=value"}])
        if key == "purposes":
            try:
                change["purposes"] = {p: float(w) for p, w in (item.split(":") for item in value.split(","))}
            except ValueError:
                raise st.SettingsError([{"where": "purposes", "message": "write purposes as coding:0.6,overall:0.4"}]) \
                    from None
            continue
        if key not in FIELDS:
            raise st.SettingsError([{"where": key, "message": f"machine fields: {', '.join(FIELDS)}, purposes"}])
        if key == "budget":
            try:
                value = float(value)
            except ValueError:
                raise st.SettingsError([{"where": key, "message": "must be a number of GB"}]) from None
        path = FIELDS[key]
        node = change
        for part in path[:-1]:
            node = node.setdefault(part, {})
        node[path[-1]] = value
    return change


def _status(data_dir):
    s = surface.summary(data_dir / "page")
    if not s.get("ready"):
        print(s["message"])
        return 0
    at = datetime.fromisoformat(s["data_at"]).strftime("%d %b %Y %H:%M UTC")
    print(f"Model Radar: data from {at}{' (more than 30 hours old)' if s['stale'] else ''}")
    print(f"{s['counts']['worth_testing']} worth testing, {s['counts']['watching']} watching")
    b = s.get("budget") or {}
    if b:
        print(f"Recommendations: {b.get('issued_this_run', 0)} issued now, {b.get('queued_this_run', 0)} queued, "
              f"{b.get('other_builds_this_run', 0)} other builds, {b.get('suggestions_7d', 0)} in the last 7 days "
              f"(cap {b.get('cap')})")
        if b.get("over_ceiling"):
            print(f"Weekly limit of {b.get('cap')} exceeded by {b['over_ceiling']}: proven upgrades are never "
                  f"held back by the weekly limit.")
    for row in s["worth_testing"]:
        print(f"  - {row['title']} ({', '.join(row['machines']) or 'no machine'}): {row['why'] or ''}")
    for m in s["machines"]:
        print(f"  machine {m['machine']}: {m['status']}" + (f", serving {m['serving']}" if m["serving"] else ""))
    for p in s["source_problems"]:
        print(f"  source {p['source']}: {p['status']} ({p['detail']})")
    if s.get("example_setup"):
        print(s["example_setup"]["message"])
    return 0


def _x(args, s, conf, path, state):
    from model_radar import hermes_plugin, x_accounts
    x = s["sources"]["x"]
    if args.x_cmd in (None, "list"):
        checks = x_accounts.statuses(state)
        print(f"X is {_on(x['enabled'])}; {len(x['accounts'])} accounts:")
        for a in x["accounts"]:
            print(f"  @{a:<16} {x_accounts.label(checks.get(a.lower()))}")
        return 0
    if args.x_cmd == "collect":
        from model_radar import x_collect
        out = x_collect.collect(state, st.effective(conf, s))
        if out.get("off"):
            print("X is switched off: nothing collected. Switch it on with: hermes model-radar set x on")
            return 0
        if not out["ok"]:
            print(f"Not collected: {out['message']}.")
            return 2
        print("The X scout has not run again since the last copy." if out["skipped"] else
              f"Collected {out['read']} posts from the X scout: {out['new']} new, {out['kept']} kept.")
        return 0
    if args.x_cmd == "check":
        checks = x_accounts.recheck(state, x["accounts"], hermes_plugin.x_fetch(), force=True, limit=200)
        mine = [checks.get(a.lower()) or {} for a in x["accounts"]]
        counts = {k: sum(1 for c in mine if c.get("status") == k) for k in ("found", "not_found", "unchecked")}
        print(f"{counts['found']} found on X, {counts['not_found']} not found, {counts['unchecked']} not checked yet")
        for c in mine:
            if c.get("status") != "found" and c.get("message"):
                print(f"  {c['message']}")
        return 0
    if args.x_cmd == "remove":
        return _save(path, conf, lambda fresh: st.remove_accounts(fresh, args.accounts),
                     lambda saved: f"Saved: {len(saved['sources']['x']['accounts'])} X accounts")[0]
    for name in args.accounts:  # add: the format first (no request), then X's public embed lookup
        if st.normalise_account(name) is None:
            raise st.SettingsError([{"where": "sources.x.accounts", "message": f"{name!r} cannot be an X account"}])
    refused, added = 0, []
    fetch = hermes_plugin.x_fetch()
    for name in args.accounts:
        result = x_accounts.check(name, fetch)
        x_accounts.record(state, result)
        if result["status"] == "not_found":
            print(f"Not added: {result['message']}")
            refused += 1
            continue
        added.append(result["handle"])
        print(f"Added @{result['handle']}: " + ("found on X" if result["status"] == "found" else
                                                 f"not checked yet ({result['message']})"))
    code = _save(path, conf, lambda fresh: st.add_accounts(fresh, added),
                 lambda saved: f"Saved: {len(saved['sources']['x']['accounts'])} X accounts")[0]
    return 2 if refused or code else 0


def _testing(args, data_dir, conf):
    from model_radar import testing
    state = data_dir / "state"
    sub = args.t_cmd or "status"
    if sub == "status":
        s = testing.status(state, conf)
        if not s["ok"]:
            print("Testing status cannot be read:")
            return _problems(s["problems"])
        print(f"Testing: {_on(s['enabled'])} (test machine: {s['machine'] or 'none'}; a test does: {s['scope']})")
        cur = s["current"]
        if cur:
            print(f"  running: {cur['key']} ({cur.get('variant') or '?'}), {cur['phase']}"
                  + (f": {cur['note']}" if cur.get("note") else ""))
        if s["stop"]:
            print("  stopping: " + ("at once" if s["stop"] == "now" else "when this test finishes"))
        for h in s["history"][:5]:
            speed = (h.get("speed") or {}).get("tokens_per_second")
            q = h.get("quality") or {}
            print(f"  {h['finished_at'][:16]}  {h['key']} ({h.get('variant')}): {h['outcome']}"
                  + (f", {speed} tok/s" if speed else "") + (f", quality {q['passed']}/{q['total']}" if q else "")
                  + (f" ({h['reason']})" if h.get("reason") else ""))
        for key, d in s["downloads"].items():
            print(f"  download {key}: {d['bytes'] / 1e9:.1f} GB" + (", kept" if d.get("kept") else ""))
        return 0
    if sub == "on":
        out = testing.switch(state, conf, True)
        if not out["ok"]:
            print("Testing stays off:")
            return _problems(out["problems"])
        print("Testing: on. Tests run only while the test machine is idle, when a testing run is started: "
              "hermes model-radar testing run (no scheduled job starts one yet).")
        return 0
    if sub == "off":
        choice = "stop-now" if args.now else "stop-after" if args.after else "cancel" if args.cancel else None
        out = testing.switch(state, conf, False, choice)
        if out.get("needs_choice"):
            print(f"A test is running: {out['running']['key']} ({out['running'].get('phase')}). Say what happens to it:")
            for flag, c in zip(("--now", "--after", "--cancel"), out["choices"]):
                print(f"  hermes model-radar testing off {flag:<9} {c['label']}: {c['detail']}")
            return 3
        if not out["ok"]:
            return _problems(out["problems"])
        if out.get("unchanged"):
            print("Nothing changed: testing stays on.")
            return 0
        print("Testing: off" + {"now": ". The running test stops at once.",
                                "after-current": ". The running test finishes first."}.get(out["stop"], "."))
        return 0
    if sub == "keep":
        if testing.keep(state, args.key):
            print(f"Kept: {args.key} is never deleted automatically.")
            return 0
        print(f"No download for {args.key}.")
        return 2
    s = st.load(state / "settings.json", conf)  # run
    t = s["testing"]
    data = testing.load_state(state)
    if testing.setup_problems(t):
        print("Testing is off and not set up: nothing to run.")
        return 0
    if not t["enabled"] and not data["current"] and not data["downloads"]:
        print("Testing is off: nothing to run.")
        return 0
    from model_radar import tester
    try:
        page = surface.read_data(data_dir / "page")
    except (OSError, ValueError):  # no page built yet: no candidates, but expired downloads still go
        page = {}
    out = testing.run(state, conf, tester.from_settings(conf, s), page.get("tests") or [])
    print(f"Testing: {out['state']}" + (f" ({out['detail']})" if out.get("detail") else ""))
    return 0


def dispatch(args, data_dir):
    data_dir = Path(data_dir)
    cmd = getattr(args, "radar_cmd", None)
    if cmd in (None, "status"):
        return _status(data_dir)
    conf = load_config()
    path = data_dir / "state" / "settings.json"
    try:
        s = st.load(path, conf)
        if cmd == "settings":
            _show_settings(s, conf, path)
            return 0
        if cmd == "set":
            if args.key == "testing":
                print("Testing has its own switch, which asks first when a test is running: "
                      "hermes model-radar testing on|off")
                return 2
            code, saved = _save(path, conf, lambda fresh: st.apply(fresh, args.key, args.value),
                                f"Saved: {args.key} = {args.value}")
            if code == 0 and args.key == "daily-time":
                from model_radar import schedule
                moved = schedule.sync(daily_time=saved["daily_time"])
                print(schedule.moved_note(moved, saved["daily_time"]))
                return 0 if moved["ok"] else 2
            return code
        if cmd == "phone":
            from model_radar import schedule
            out = schedule.sync(phone=args.state == "on")
            if not out["ok"]:
                print(f"Not changed: {out['message']}.")
                return 2
            job = schedule.status()
            print(("The daily summary now alerts your phone (Hermes Mobile app)." if job.get("phone") else
                   "The daily summary no longer alerts your phone.") if out["changed"] else
                  "No change: " + ("it already alerts your phone." if args.state == "on" else
                                   "it already does not alert your phone."))
            return 0
        if cmd == "x":
            return _x(args, s, conf, path, data_dir / "state")
        if cmd == "testing":
            return _testing(args, data_dir, conf)
        if cmd == "hardware":
            sub = args.h_cmd or "list"
            if sub == "presets":
                print("Usable GB | weights GB | default kind")
                for usable, weights in HARDWARE_PRESETS.items():
                    print(f"  {usable} GB | {weights} GB | other")
                return 0
            if sub == "add":
                presets = {str(size): size for size in HARDWARE_PRESETS}
                usable = presets.get(args.preset.casefold().removesuffix("gb"))
                if usable is None:
                    print("Unknown hardware preset. Run: hermes model-radar hardware presets")
                    return 2
                size_id = f"{usable}gb"
                if not args.kind.startswith("kind="):
                    print("Use kind= followed by nvidia, apple, cpu or other.")
                    return 2

                def add_preset(fresh):
                    if size_id in st.effective(conf, fresh)["radar"]["boxes"]:
                        raise st.SettingsError([{"where": "hardware", "message": f"{size_id} already exists"}])
                    fresh["boxes"][size_id] = {"label": f"{usable} GB", "usable_gb": usable,
                                               "weights_gb": HARDWARE_PRESETS[usable], "kind": args.kind[5:]}

                return _save(path, conf, add_preset, f"Added hardware size {size_id}; no machines were changed.")[0]
            if sub == "list":
                _show_hardware(s, conf)
                return 0
            if sub == "reset":
                if args.size not in s["boxes"]:
                    print(f"No change of yours to reset for {args.size!r}; see: hermes model-radar hardware list")
                    return 2

                def reset(fresh):
                    fresh["boxes"].pop(args.size, None)
                done = "is back to the shipped one" if args.size in conf["radar"]["boxes"] else "is removed"
                return _save(path, conf, reset, f"Saved: hardware size {args.size} {done}")[0]
            def set_size(fresh):
                current = fresh["boxes"].get(args.size, conf["radar"]["boxes"].get(args.size, {}))
                fresh["boxes"][args.size] = _hardware_change(args.fields, current)

            return _save(path, conf, set_size, f"Saved: hardware size {args.size}")[0]
        if cmd == "machines":
            sub = args.m_cmd or "list"
            if sub == "list":
                _show_machines(s, conf)
                return 0
            known = {m["id"] for m in conf["slots"]} | set(s["machines"])
            if sub in ("set", "remove", "restore") and args.machine not in known:
                print(f"No machine called {args.machine!r}. Add one with: hermes model-radar machines add ...")
                return 2
            if sub == "add" and args.machine in known:
                print(f"There is already a machine called {args.machine!r}; change it with machines set.")
                return 2
            fields = _machine_change(args.fields) if sub in ("set", "add") else None

            def change(fresh):
                current = fresh["machines"].get(args.machine) or {}
                if sub == "remove":
                    fresh["machines"][args.machine] = dict(current, removed=True)
                elif sub == "restore":
                    fresh["machines"][args.machine] = {k: v for k, v in current.items() if k != "removed"}
                else:
                    fresh["machines"][args.machine] = st._merge(current, fields)
            return _save(path, conf, change, f"Saved: machine {args.machine}")[0]
    except st.SettingsError as exc:
        print("Model Radar settings problem:")
        return _problems(exc.problems)
    print("Unknown command; see: hermes model-radar --help", file=sys.stderr)
    return 2
