"""The daily run as a Hermes routine (E10 P5): keep the cron job "Model Radar daily" in step with the settings.

The daily time sets the job's schedule (in the job's own time zone, Europe/London on this rig, so it follows British
Summer Time); "alert my phone" sends the job's summary through cron's push delivery, which the Hermes Mobile app
connector turns into an Automations & Deliveries alert. Changes go through `hermes cron edit`, which owns the job
file; the plugin only reads it. A missing job is reported, never created here (the switch-over creates it).
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from model_radar.hostenv import child_env, hermes_home  # noqa: F401  (hermes_home: callers import it from here)
from model_radar.settings import CLOCK

JOB_NAME = "Model Radar daily"


def _find(home):
    """The Model Radar daily job, for the page and the changes: (job, message); job None is a miss with a reason.
    A broken job list, or a job record without its id, is a miss too, never a raise (a hand-edited file)."""
    try:
        data = json.loads((Path(home) / "cron" / "jobs.json").read_text())
    except (OSError, ValueError) as exc:
        return None, f"the cron job list could not be read ({type(exc).__name__})"
    jobs = data.get("jobs", []) if isinstance(data, dict) else data
    jobs = jobs if isinstance(jobs, list) else []
    found = [j for j in jobs if isinstance(j, dict) and j.get("name") == JOB_NAME]
    if len(found) > 1:
        return None, f"there are {len(found)} jobs called {JOB_NAME!r}: remove the extra ones in hermes cron"
    if not found:
        return None, f"no daily job called {JOB_NAME!r} yet: it is set up when Model Radar is switched over"
    job = found[0]
    if not isinstance(job.get("id"), str) or not job["id"]:
        return None, f"the job called {JOB_NAME!r} has no id (a hand-edited job list): fix it in hermes cron"
    return job, ""


def _deliveries(job):
    return [p.strip().lower() for p in str(job.get("deliver") or "").split(",") if p.strip()]


def status(home=None):
    """The daily job as the settings page shows it: its time (when once a day), time zone and whether it alerts the
    phone."""
    job, why = _find(home or hermes_home())
    if job is None:
        return {"found": False, "message": why}
    expr = ((job.get("schedule") or {}).get("expr") or "").strip()
    parts = expr.split()
    daily = len(parts) == 5 and parts[2:] == ["*", "*", "*"] and parts[0].isdigit() and parts[1].isdigit()
    return {"found": True, "id": job["id"], "expr": expr, "enabled": bool(job.get("enabled", True)),
            "time": f"{int(parts[1]):02d}:{int(parts[0]):02d}" if daily else None,
            "timezone": job.get("timezone") or "the scheduler's time zone", "deliver": job.get("deliver") or "local",
            "phone": "push" in _deliveries(job), "message": ""}


def cron_expr(daily_time):
    if not CLOCK.fullmatch(str(daily_time or "")):
        raise ValueError(f"not a 24-hour clock time: {daily_time!r}")
    hours, minutes = str(daily_time).split(":")
    return f"{int(minutes)} {int(hours)} * * *"


def hermes_cmd():
    """The `hermes` to run, as a full path: MODEL_RADAR_HERMES (the tests' stand-in, a rehearsal's), else the one on
    PATH, else the user's own install in ~/.local/bin. The dashboard service runs with PATH=/usr/local/bin:/usr/bin,
    which holds neither. None when there is none."""
    for found in (os.environ.get("MODEL_RADAR_HERMES"), shutil.which("hermes"), Path.home() / ".local" / "bin" / "hermes"):
        if found and Path(found).is_file() and os.access(found, os.X_OK):
            return [str(found)]
    return None


def sync(home=None, daily_time=None, phone=None, run=subprocess.run, cmd=None):
    """Bring the job in line with these settings; returns ok, changed and a plain message. Never raises for a
    missing `hermes`, a timeout or a failed start: the caller has already saved the settings and says what happened."""
    expr = cron_expr(daily_time) if daily_time is not None else None
    home = Path(home or hermes_home())
    job, why = _find(home)
    if job is None:
        return {"ok": False, "changed": False, "message": why}
    edits = []
    if expr and ((job.get("schedule") or {}).get("expr") or "").strip() != expr:
        edits.append(["--schedule", expr])
    if phone is not None:
        current = _deliveries(job)
        want = sorted(set(current) - {"local"} | {"push"}) if phone else [p for p in current if p != "push"] or ["local"]
        if sorted(current) != sorted(want):
            edits.append(["--deliver", ",".join(want)])
    if not edits:
        return {"ok": True, "changed": False, "message": ""}
    cmd = cmd or hermes_cmd()
    if not cmd:
        return {"ok": False, "changed": False,
                "message": "the hermes command was not found (not on PATH, nor in ~/.local/bin), so the daily job "
                           "was not changed"}
    for edit in edits:
        try:
            r = run([*cmd, "cron", "edit", job["id"], *edit], capture_output=True, text=True, timeout=120,
                    env=child_env({"HERMES_HOME": str(home)}))
        except (OSError, subprocess.SubprocessError) as exc:
            return {"ok": False, "changed": False,
                    "message": f"Hermes could not be asked to change the daily job ({type(exc).__name__})"}
        if r.returncode != 0:
            said = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
            return {"ok": False, "changed": False,
                    "message": "Hermes did not change the daily job: " + (said[-1] if said else f"exit {r.returncode}")}
    return {"ok": True, "changed": True, "message": ""}


def moved_note(out, daily_time):
    """What the page and the command line say after a daily-time save, from sync()'s answer."""
    if not out["ok"]:
        return f"The time is saved, but the daily job was not moved: {out['message']}."
    return f"The daily run now runs at {daily_time}." if out["changed"] else f"The daily run already runs at {daily_time}."
