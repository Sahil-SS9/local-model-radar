"""Model Radar's backend: routes under /api/plugins/model-radar/, mounted inside the Hermes gateway.

Hermes Desktop and the browser web app reach these only through ctx.rest, which carries the user's own session, so
the page works the same on this machine, over Tailscale and in a phone browser. Every route answers 200 with
`ready: false` and a plain message when there is nothing to show yet, so the page can say so instead of failing.
"""
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from fastapi import APIRouter, Body, Depends  # noqa: E402

from model_radar import hermes_plugin, hostenv, net, schedule, settings, surface, testing  # noqa: E402
from model_radar import x_accounts, x_collect  # noqa: E402


async def served_profile():
    """The dashboard serves any profile from one process: its Hermes home and credential lookup for this request.
    This file is the plugin's one use of those Hermes resolvers; without Hermes the routes use the environment."""
    try:
        from agent.secret_scope import get_secret
        from hermes_constants import get_hermes_home
    except ImportError:
        yield
        return
    with hostenv.served_home(get_hermes_home()), net.secrets_from(get_secret):
        yield


router = APIRouter(dependencies=[Depends(served_profile)])
TESTING_NOTE = ("Testing is switched on or off with the Testing switch, which asks first when a test is running; "
                "the rest of your changes were saved.")


def _choices(conf, s):
    """What the page offers, plus each X account's last check, where X posts come from, and the daily job."""
    state = hermes_plugin.state_dir()
    choices = settings.choices(conf, s)
    choices["x_checks"] = x_accounts.statuses(state)
    choices["x_posts"] = x_collect.status(state, conf=settings.effective(conf, s))
    choices["job"] = schedule.status()
    return choices


def _settings_reply(conf, s, **extra):
    choices = _choices(conf, s)
    if choices["job"].get("time"):  # the daily job is the truth for when the run happens
        s = dict(s, daily_time=choices["job"]["time"])
    return {"ready": True, "ok": True, "settings": s, "problems": settings.validate(s, conf),
            "choices": choices, "notes": [], **extra}


@router.post("/routine")
def routine(body: object = Body(None)):
    """{"phone": true|false}: send the daily summary to the Hermes Mobile app (cron push delivery), or stop."""
    if not isinstance(body, dict) or not isinstance(body.get("phone"), bool):
        return {"ok": False, "message": "send phone: true or false"}
    out = schedule.sync(phone=body["phone"])
    return dict(out, job=schedule.status())


@router.post("/x/check")
def check_x_account(body: object = Body(None)):
    """Ask X's public embed lookup whether an account exists, and keep the answer (the page calls this on Add)."""
    name = body.get("account") if isinstance(body, dict) else None
    result = x_accounts.check(name, hermes_plugin.x_fetch())
    x_accounts.record(hermes_plugin.state_dir(), result)
    return result


@router.get("/testing")
def testing_status():
    try:
        conf, _ = hermes_plugin.load_settings()
    except settings.SettingsError as exc:
        return {"ok": False, "problems": exc.problems}
    return testing.status(hermes_plugin.state_dir(), conf)


@router.post("/testing")
def testing_switch(body: object = Body(None)):
    """The testing switch's own door: {"on": true|false, "choice": "stop-now"|"stop-after"|"cancel"}. Turning it
    off during a test without a choice returns needs_choice and the three choices; nothing changes."""
    if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
        return {"ok": False, "problems": [{"where": "on", "message": "send on: true or false"}]}
    try:
        conf, _ = hermes_plugin.load_settings()
    except settings.SettingsError as exc:
        return {"ok": False, "problems": exc.problems}
    return testing.switch(hermes_plugin.state_dir(), conf, body["on"], body.get("choice"))


@router.post("/testing/keep")
def testing_keep(body: object = Body(None)):
    key = body.get("key") if isinstance(body, dict) else None
    return {"ok": bool(testing.keep(hermes_plugin.state_dir(), key)),
            "message": None if isinstance(key, str) and key else "send the download's key, like hf:org/model-GGUF"}


@router.get("/settings")
def get_settings():
    try:
        conf, s = hermes_plugin.load_settings()
    except Exception as exc:
        return {"ready": False, "message": f"Model Radar could not read its settings: {type(exc).__name__}: {exc}"[:300]}
    return _settings_reply(conf, s)


@router.put("/settings")
def put_settings(body: object = Body(None)):
    """Save the whole settings object, after the same checks the command line uses, under the settings lock (a save
    from the command line at the same moment is not lost). Nothing is written when any check fails. The testing switch
    keeps its stored value here: it has its own door, which asks first."""
    if not isinstance(body, dict):
        return {"ok": False, "problems": [{"where": "", "message": "send the whole settings object"}]}
    notes = []

    def replace(saved):
        s = dict(body)
        t = s.get("testing")
        if isinstance(t, dict):  # another shape is refused by the checks, with the reason
            if t.get("enabled") != saved["testing"]["enabled"]:
                notes.append(TESTING_NOTE)
            s["testing"] = dict(t, enabled=saved["testing"]["enabled"])
        return s
    try:
        conf, _ = hermes_plugin.load_settings()
        s = settings.update(hermes_plugin.settings_path(), conf, replace)
    except settings.SettingsError as exc:
        return {"ok": False, "problems": exc.problems}
    moved = schedule.sync(daily_time=s["daily_time"])
    if moved["changed"] or not moved["ok"]:
        notes.append(schedule.moved_note(moved, s["daily_time"]))
    return dict(_settings_reply(conf, s), notes=notes)


@router.get("/frame")
def frame():
    """The frame's first document: the small loader that receives the radar page by message."""
    return {"ready": True, "src": surface.frame_src()}


@router.get("/status")
def status():
    try:
        return surface.summary(hermes_plugin.page_dir())
    except Exception as exc:  # a damaged data file is reported, never raised into the gateway
        return {"ready": False, "message": f"Model Radar could not read its data: {type(exc).__name__}: {exc}"[:300]}


@router.get("/page")
def page():
    """The radar page as one self-contained document (styles, scripts, data and fonts inlined)."""
    folder = hermes_plugin.page_dir()
    try:
        html = surface.inline_page(folder)
        data_at = surface.read_data(folder).get("generated_at")
    except surface.PageMissing as exc:
        return {"ready": False, "message": str(exc)}
    except Exception as exc:
        return {"ready": False, "message": f"Model Radar could not read its page: {type(exc).__name__}: {exc}"[:300]}
    return {"ready": True, "html": html, "data_at": data_at}
