"""Model Radar settings: one validated store the plugin page, the command line, the daily run and the chat tools share.

Stored as settings.json in the plugin's own data folder (never in Hermes's config.yaml), written whole and atomically,
holding no secrets: a server's key is named by its environment variable and resolved through Hermes at run time.
Settings sit on top of the shipped config files: anything not changed here comes from config/*.json unchanged.
"""
import copy
import json
import re
import shlex
import urllib.parse
from pathlib import Path

from model_radar import files
from model_radar.net import server_url_problem
from model_radar.recipes import box_of
from model_radar.scores import PURPOSE_UNITS

VERSION = 1
HARDWARE_KINDS = ("nvidia", "apple", "cpu", "other")
HARDWARE_MATCH_TERM = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .+-]{0,63}")
SCOPES = ("speed-and-quality", "speed-only", "full-suite")
MODALITIES = ("llm", "embedding", "stt", "tts", "image", "video")
TOP_KEYS = {"version", "daily_time", "sources", "boxes", "machines", "testing"}
MACHINE_FIELDS = {"label", "box", "modality", "incumbent", "purposes", "budget_gb", "serves", "base_repo",
                  "benchmark_family", "engine", "live", "removed"}
LIVE_FIELDS = {"url", "key_env", "id"}
HANDLE = re.compile(r"[A-Za-z0-9_]{1,15}")
ENV_NAME = re.compile(r"[A-Z_][A-Z0-9_]{0,63}")
MACHINE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
HF_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")


class SettingsError(Exception):
    def __init__(self, problems):
        super().__init__("; ".join(f"{p['where']}: {p['message']}" for p in problems))
        self.problems = problems


def community_on(watch):
    """Whether the community lookup starts on: only when a command is set up and the shipped entry is not off."""
    community = watch.get("community") or {}
    return bool(community.get("command")) and community.get("enabled", True) is not False


def defaults(conf):
    watch = conf["watch"]
    return {
        "version": VERSION,
        "daily_time": "06:00",
        "sources": {"x": {"enabled": False, "accounts": list(watch.get("x_handles") or [])},
                    "discord": {"enabled": community_on(watch)}},
        "boxes": {},
        "machines": {},
        "testing": {"enabled": False, "scope": SCOPES[0], "machine": None, "keep_days": 2, "server": None,
                    "downloads": None, "baseline_repo": None, "launch": None},
    }


def _merge(base, extra):
    out = copy.deepcopy(base)
    for key, value in (extra or {}).items():
        out[key] = _merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def load(path, conf):
    """The saved settings over the defaults (keys added in later versions fill in), or the defaults alone. A damaged
    file, or one with a section of the wrong shape, is a SettingsError: it is never silently replaced."""
    try:
        saved = json.loads(Path(path).read_text())
    except FileNotFoundError:
        saved = {}
    except (OSError, ValueError) as exc:
        raise SettingsError([{"where": str(path), "message": f"the settings file could not be read "
                              f"({type(exc).__name__}): fix it, or delete it to start again from the shipped "
                              "settings"}]) from None
    if not isinstance(saved, dict):
        raise SettingsError([{"where": str(path), "message": "the settings file does not hold settings: fix it, or "
                              "delete it to start again from the shipped settings"}])
    wrong = _shape_problems(saved)
    if wrong:
        raise SettingsError([{"where": f"{path} {where}", "message": message} for where, message in wrong])
    return _merge(defaults(conf), saved)


def _shape_problems(s):
    """Sections that are not sets of settings (a hand edit); everything else assumes these shapes."""
    out = [(key, "must be a set of settings") for key in ("sources", "boxes", "machines", "testing")
           if key in s and not isinstance(s[key], dict)]
    sources = s.get("sources") if isinstance(s.get("sources"), dict) else {}
    out += [(f"sources.{key}", "must be a set of settings") for key in ("x", "discord")
            if key in sources and not isinstance(sources[key], dict)]
    for bid, box in (s["boxes"] if isinstance(s.get("boxes"), dict) else {}).items():
        if not isinstance(box, dict):
            out.append((f"boxes.{bid}", "a hardware class needs a label, usable_gb and weights_gb above 0"))
        elif "match" in box and not (isinstance(box["match"], list) and all(isinstance(t, str) for t in box["match"])):
            out.append((f"boxes.{bid}.match", "use up to 8 chip names or aliases, as a list like [\"RTX 4090\", \"4090\"]"))
    return out


def _key_name(value):
    """An environment variable's name, never a key: it must contain an underscore (EXAMPLE_SERVER_API_KEY, HF_TOKEN). A
    pasted key is capitals and digits with no separator."""
    text = str(value)
    return bool(ENV_NAME.fullmatch(text)) and "_" in text


def normalise_account(name):
    """An X account as typed (with or without @ and spaces) to its handle, or None when it cannot be one."""
    name = str(name or "").strip().lstrip("@")
    return name if HANDLE.fullmatch(name) else None


def _boxes(conf, s):
    return {**(conf["radar"].get("boxes") or {}), **(s.get("boxes") or {})}


def _purposes(conf):
    return set(PURPOSE_UNITS) | {p for m in conf["slots"] for p in (m.get("purposes") or {})}


def _check_live(live, where, add):
    if not isinstance(live, dict):
        return add(where, "must describe the machine's model server")
    for key in set(live) - LIVE_FIELDS:
        add(f"{where}.{key}", "is not a server setting")
    url = live.get("url")
    if url is not None:
        problem = server_url_problem(url)
        if problem:
            add(f"{where}.url", problem)
        elif not urllib.parse.urlsplit(str(url)).path.endswith("/v1/models"):
            add(f"{where}.url", "must be an http(s) address that ends in /v1/models (the list of models it serves)")
    key_env = live.get("key_env")
    if key_env not in (None, "") and not _key_name(key_env):
        add(f"{where}.key_env", "must be the name of the environment variable that holds the key (like "
                                "SPARK_KEY), never the key itself")
    if live.get("id") is not None and (not isinstance(live["id"], str) or len(live["id"]) > 120):
        add(f"{where}.id", "must be the served model's name, up to 120 characters")


def _check_machine(mid, m, conf, boxes, known, add):
    where = f"machines.{mid}"
    if not MACHINE_ID.fullmatch(mid):
        add(where, "machine names use lower-case letters, digits and dashes, up to 32 characters")
    if not isinstance(m, dict):
        return add(where, "must be a set of machine settings")
    for key in set(m) - MACHINE_FIELDS:
        add(f"{where}.{key}", "is not a machine setting")
    if m.get("removed"):
        return
    new = mid not in known
    for key in ("label", "box", "modality", "purposes") if new else ():
        if key not in m:
            add(f"{where}.{key}", "a new machine needs this")
    if "label" in m and not (isinstance(m["label"], str) and 0 < len(m["label"].strip()) <= 60):
        add(f"{where}.label", "must be a name of 1 to 60 characters")
    if "box" in m and m["box"] not in boxes:
        add(f"{where}.box", f"must be one of the hardware classes: {', '.join(sorted(boxes))}")
    if "modality" in m and m["modality"] not in MODALITIES:
        add(f"{where}.modality", f"must be one of {', '.join(MODALITIES)}")
    if "purposes" in m:
        if not isinstance(m["purposes"], dict) or not m["purposes"]:
            add(f"{where}.purposes", "must give at least one purpose and its weight")
        else:
            for p, w in m["purposes"].items():
                if p not in _purposes(conf):
                    add(f"{where}.purposes.{p}", "is not a purpose the radar scores")
                elif not isinstance(w, (int, float)) or isinstance(w, bool) or not 0 < w <= 1:
                    add(f"{where}.purposes.{p}", "the weight must be above 0 and at most 1")
    if "budget_gb" in m and (not isinstance(m["budget_gb"], (int, float)) or isinstance(m["budget_gb"], bool)
                             or not 0 < m["budget_gb"] <= 2048):
        add(f"{where}.budget_gb", "must be the memory in GB the model may use, above 0")
    for key in ("incumbent", "serves", "base_repo", "benchmark_family", "engine"):
        if key in m and m[key] is not None and (not isinstance(m[key], str) or len(m[key]) > 200):
            add(f"{where}.{key}", "must be text up to 200 characters")
    if "live" in m:
        _check_live(m["live"], f"{where}.live", add)


def validate(s, conf):
    """Every problem with these settings, as {where, message}; an empty list means they can be saved."""
    problems = []

    def add(where, message):
        problems.append({"where": where, "message": message})

    for key in set(s) - TOP_KEYS:
        add(key, "is not a Model Radar setting")
    shapes = _shape_problems(s)
    for where, message in shapes:
        add(where, message)
    if shapes:
        return problems  # everything below reads inside these sections
    if not CLOCK.fullmatch(str(s.get("daily_time") or "")):
        add("daily_time", "must be a 24-hour clock time like 06:00")
    x = (s.get("sources") or {}).get("x") or {}
    if not isinstance(x.get("enabled"), bool):
        add("sources.x.enabled", "must be on or off")
    seen = {}
    accounts = x.get("accounts")
    if not isinstance(accounts, list) or len(accounts) > 200:
        add("sources.x.accounts", "must be a list of up to 200 X accounts")
        accounts = []
    for i, name in enumerate(accounts):
        handle = normalise_account(name)
        if handle is None:
            add(f"sources.x.accounts[{i}]", "an X account is 1 to 15 letters, digits or underscores, like @MiaAI_lab")
        elif handle.lower() in seen:
            add(f"sources.x.accounts[{i}]", f"already listed as @{seen[handle.lower()]}")
        else:
            seen[handle.lower()] = handle
    if not isinstance(((s.get("sources") or {}).get("discord") or {}).get("enabled"), bool):
        add("sources.discord.enabled", "must be on or off")
    boxes = _boxes(conf, s)
    for bid, b in (s.get("boxes") or {}).items():
        ok = (isinstance(b, dict) and isinstance(b.get("label"), str) and b["label"].strip()
              and all(isinstance(b.get(k), (int, float)) and not isinstance(b.get(k), bool) and b[k] > 0
                      for k in ("usable_gb", "weights_gb")))
        if not ok or not MACHINE_ID.fullmatch(bid.replace("_", "-")):
            add(f"boxes.{bid}", "a hardware class needs a label, usable_gb and weights_gb above 0")
        elif b["weights_gb"] > b["usable_gb"]:
            add(f"boxes.{bid}", "weights_gb cannot be more than usable_gb")
        if isinstance(b, dict) and "kind" in b and b["kind"] not in HARDWARE_KINDS:
            add(f"boxes.{bid}.kind", f"must be one of {', '.join(HARDWARE_KINDS)}")
        if isinstance(b, dict) and "match" in b:
            terms = b["match"]
            if (not isinstance(terms, list) or len(terms) > 8 or
                    any(not isinstance(t, str) or not HARDWARE_MATCH_TERM.fullmatch(t.strip()) for t in terms)):
                add(f"boxes.{bid}.match", "use up to 8 chip names or aliases (letters, digits, spaces, . + -)")
    known = {m["id"] for m in conf["slots"]}
    machines = s.get("machines") or {}
    for mid, m in machines.items():
        _check_machine(mid, m, conf, boxes, known, add)
    t = s.get("testing") or {}
    if not isinstance(t.get("enabled"), bool):
        add("testing.enabled", "must be on or off")
    if t.get("scope") not in SCOPES:
        add("testing.scope", f"must be one of {', '.join(SCOPES)}")
    live_ids = (known | {k for k in machines}) - {k for k, m in machines.items() if isinstance(m, dict) and m.get("removed")}
    if t.get("machine") is not None and t.get("machine") not in live_ids:
        add("testing.machine", "must be one of your machines, or none")
    keep = t.get("keep_days")
    if not isinstance(keep, int) or isinstance(keep, bool) or not 1 <= keep <= 30:
        add("testing.keep_days", "must be a whole number of days from 1 to 30")
    server = t.get("server")
    if server is not None:
        _check_live(server, "testing.server", add)
        if isinstance(server, dict) and server.get("url"):
            machine = next((m for m in effective(conf, s)["slots"] if m["id"] == t.get("machine")), None) \
                if not any(p["where"].startswith(("machines.", "boxes.")) for p in problems) else None
            live = ((machine or {}).get("live") or {}).get("url")
            if live and live.rstrip("/") == str(server["url"]).rstrip("/"):
                add("testing.server.url", "is the machine's serving server: loading test models there would "
                                          "interrupt it. Use a separate test server (for example llama-server "
                                          "--models-dir on spare hardware)")
    downloads = t.get("downloads")
    if downloads is not None and not (isinstance(downloads, str) and downloads.startswith(("/", "~"))
                                      and 1 < len(downloads) <= 400 and "\x00" not in downloads):
        add("testing.downloads", "must be a full path (starting with / or ~) to the folder the test server loads "
                                 "models from")
    repo = t.get("baseline_repo")
    if repo is not None and not (isinstance(repo, str) and HF_REPO.fullmatch(repo)):
        add("testing.baseline_repo", "must be a Hugging Face repo like org/Model-GGUF holding the current model's "
                                     "GGUF files, or none")
    launch = t.get("launch")
    if launch is not None:
        try:
            words = shlex.split(launch) if isinstance(launch, str) and len(launch) <= 600 else None
        except ValueError:
            words = None
        if not words or not any("{model}" in w for w in words):
            add("testing.launch", "must be the command that starts a test server for one model, with {model} where "
                                  "the model file goes and {port} for the port (run without a shell), for example: "
                                  "llama-server -m {model} --port {port} -ngl 99")
        elif any("{port}" in w for w in words) and isinstance(server, dict) and server.get("url"):
            try:
                port = urllib.parse.urlsplit(str(server["url"])).port
            except ValueError:
                port = None
            if port is None:
                add("testing.server.url", "must include the port the test server listens on, like "
                                          "http://127.0.0.1:18890/v1/models: {port} in the launch command is "
                                          "filled in from it")
    return problems


def write(path, s):
    """Write the whole file at once, owner-only, without checking: save() checks first. Used unchecked only to turn
    testing off, which must work even when other settings need fixing."""
    files.write_atomic(path, json.dumps(s, indent=2, sort_keys=True))


def save(path, s, conf):
    """Validate, then write the whole file at once (a crash never leaves half a file); readable by the owner only."""
    problems = validate(s, conf)
    if problems:
        raise SettingsError(problems)
    write(path, s)
    return s


def update(path, conf, change):
    """Read, change and save under one lock, so two changes made at the same moment both land. `change` edits the
    settings in place or returns new ones; when it or the checks raise SettingsError, nothing is written."""
    with files.locked(path):
        s = load(path, conf)
        new = change(s)
        return save(path, s if new is None else new, conf)


def _other_hardware(key, box, shipped):
    """Whether an edited shipped size now describes different hardware: other memory, another kind, or a name that is
    neither the shipped one nor one that names the same card."""
    return (box.get("usable_gb") != shipped.get("usable_gb") or box["kind"] != shipped.get("kind", "nvidia")
            or (box.get("label") != shipped.get("label") and key not in box_of(box.get("label"))))


def effective(conf, s):
    """The config the radar runs on: the shipped config with these settings on top. The input is not changed."""
    eff = copy.deepcopy(conf)
    shipped_boxes = conf["radar"].get("boxes") or {}
    eff["radar"]["boxes"] = {
        key: dict({"kind": "nvidia" if key in shipped_boxes else "other"}, **box)
        for key, box in _boxes(conf, s).items()
    }
    for key, box in (s.get("boxes") or {}).items():
        if key not in shipped_boxes or any(box.get(k) != v for k, v in shipped_boxes[key].items() if k != "example") \
                or box.get("match") or box.get("kind", "nvidia") != "nvidia":
            eff["radar"]["boxes"][key]["custom"] = True  # an added or changed size: opts in to routing by hardware
    for key, box in eff["radar"]["boxes"].items():
        if key in shipped_boxes and _other_hardware(key, box, shipped_boxes[key]):
            box["repurposed"] = True  # recipes for the shipped card are no proof for it (recipes.recipe_hardware_boxes)
    machines = s.get("machines") or {}
    slots = []
    for m in conf["slots"]:
        change = machines.get(m["id"])
        if change and change.get("removed"):
            continue
        if change:  # a machine the user has changed is theirs, not the shipped example
            merged = _merge(m, {k: v for k, v in change.items() if k != "removed"})
            merged.pop("example", None)
            slots.append(merged)
        else:
            slots.append(copy.deepcopy(m))
    known = {m["id"] for m in conf["slots"]}
    for mid, m in machines.items():
        if mid not in known and not m.get("removed"):
            slots.append(dict({k: v for k, v in m.items() if k != "removed"}, id=mid))
    eff["slots"] = slots
    x = s["sources"]["x"]
    eff["watch"]["x_handles"] = [h for h in (normalise_account(a) for a in x["accounts"]) if h]
    eff["watch"]["x_enabled"] = x["enabled"]
    if eff["watch"].get("community"):
        eff["watch"]["community"]["enabled"] = s["sources"]["discord"]["enabled"]
    return eff


def for_state(conf, state_dir):
    """The config a state folder runs on: the shipped config with that folder's settings.json on top. Settings that
    cannot be read fall back to the shipped config, so the page still builds (the run itself reports the problem)."""
    try:
        return effective(conf, load(Path(state_dir) / "settings.json", conf))
    except SettingsError:
        return conf


def _count(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def example_setup(eff):
    """The shipped example machines and hardware sizes still in use in an effective config, with the notice every
    surface shows; None once none are left. A machine or hardware size the user has changed no longer counts."""
    machines = [{"id": m["id"], "label": m.get("label") or m["id"]} for m in eff["slots"] if m.get("example") is True]
    boxes = [{"id": k, "label": b.get("label") or k} for k, b in eff["radar"]["boxes"].items()
             if isinstance(b, dict) and b.get("example") is True]
    if not machines and not boxes:
        return None
    parts = [p for p in (_count(len(machines), "machine") if machines else "",
                         _count(len(boxes), "hardware size") if boxes else "") if p]
    one = len(machines) + len(boxes) == 1
    message = (f"Example setup: {' and '.join(parts)} {'is' if one else 'are'} still the shipped "
               f"example{'' if one else 's'}, so models are judged against example hardware, not yours. Set yours in "
               "Settings, Machines, or with: hermes model-radar machines and hermes model-radar hardware.")
    return {"machines": machines, "boxes": boxes, "message": message}


def server_hosts(slots):
    """The hosts of the machines' model servers: the only places the radar's server check may call."""
    return {urllib.parse.urlsplit(m["live"]["url"]).hostname for m in slots
            if (m.get("live") or {}).get("url") and not server_url_problem(m["live"]["url"])}


def choices(conf, s):
    """What the settings page and the command line offer: every machine (with its server and key name), the
    hardware classes, types, purposes and test scopes, and whether a community lookup is set up."""
    eff = effective(conf, s)
    shipped = {m["id"] for m in conf["slots"]}
    removed = {k for k, m in (s.get("machines") or {}).items() if isinstance(m, dict) and m.get("removed")}

    def row(m, gone=False):
        live = m.get("live") or {}
        return {"id": m["id"], "label": m.get("label") or m["id"], "modality": m.get("modality"), "box": m.get("box"),
                "incumbent": m.get("incumbent") or "", "server": live.get("url") or "", "key_env": live.get("key_env")
                or "", "served_id": live.get("id") or "", "budget_gb": m.get("budget_gb"), "removed": gone,
                "added": m["id"] not in shipped, "purposes": m.get("purposes") or {},
                "example": m.get("example") is True and not gone}
    machines = [row(m) for m in eff["slots"]] + [row(m, gone=True) for m in conf["slots"] if m["id"] in removed]
    community = conf["watch"].get("community") or {}

    def editable(box):
        return {k: box[k] for k in ("label", "usable_gb", "weights_gb", "kind", "match") if k in box}

    boxes = eff["radar"]["boxes"]
    return {"machines": machines, "example_setup": example_setup(eff),
            "boxes": {k: b.get("label") or k for k, b in boxes.items()},
            "hardware_kinds": list(HARDWARE_KINDS),
            "hardware_sizes": {key: editable(box) for key, box in boxes.items()},
            "hardware_defaults": {key: editable({"kind": "nvidia", **box})
                                  for key, box in conf["radar"]["boxes"].items()},
            "modalities": list(MODALITIES), "purposes": sorted(_purposes(conf)), "scopes": list(SCOPES),
            "discord_available": bool(community), "discord_label": community.get("name") or ""}


# ---- one-line changes, as the command line makes them (same rules as the page) ----

SIMPLE = {
    "daily-time": ("daily_time",),
    "x": ("sources", "x", "enabled"),
    "discord": ("sources", "discord", "enabled"),
    "test-scope": ("testing", "scope"),
    "test-machine": ("testing", "machine"),
    "keep-days": ("testing", "keep_days"),
    "test-server": ("testing", "server", "url"),
    "test-server-key": ("testing", "server", "key_env"),
    "test-downloads": ("testing", "downloads"),
    "baseline-repo": ("testing", "baseline_repo"),
    "test-launch": ("testing", "launch"),
}
ON_OFF = {"on": True, "off": False, "yes": True, "no": False, "true": True, "false": False}


def apply(s, key, value):
    """Change one simple setting from command-line text; raises SettingsError on a key or value it cannot take."""
    if key not in SIMPLE:
        raise SettingsError([{"where": key, "message": f"settable keys: {', '.join(SIMPLE)}"}])
    path = SIMPLE[key]
    if path[-1] == "enabled":
        if str(value).lower() not in ON_OFF:
            raise SettingsError([{"where": key, "message": "must be on or off"}])
        value = ON_OFF[str(value).lower()]
    elif key == "keep-days":
        try:
            value = int(value)
        except ValueError:
            raise SettingsError([{"where": key, "message": "must be a whole number of days"}]) from None
    elif key in ("test-machine", "test-downloads", "baseline-repo", "test-launch") and \
            str(value).lower() in ("none", ""):
        value = None
    if key in ("test-server", "test-server-key"):
        server = s["testing"].get("server") or {}
        if key == "test-server-key" and not server.get("url"):
            raise SettingsError([{"where": key, "message": "set the test server's address first (test-server)"}])
        if str(value).lower() in ("none", ""):
            server.pop(path[-1], None)
        else:
            server[path[-1]] = value
        s["testing"]["server"] = server if server.get("url") else None
        return s
    node = s
    for part in path[:-1]:
        node = node[part]
    node[path[-1]] = value
    return s


def add_accounts(s, names):
    accounts = s["sources"]["x"]["accounts"]
    have = {(normalise_account(a) or a).lower() for a in accounts}
    for name in names:
        handle = normalise_account(name)
        if handle is None:
            raise SettingsError([{"where": "sources.x.accounts", "message": f"{name!r} cannot be an X account"}])
        if handle.lower() not in have:
            accounts.append(handle)
            have.add(handle.lower())
    return s


def remove_accounts(s, names):
    drop = {(normalise_account(n) or str(n)).lower() for n in names}
    s["sources"]["x"]["accounts"] = [a for a in s["sources"]["x"]["accounts"]
                                     if (normalise_account(a) or a).lower() not in drop]
    return s
