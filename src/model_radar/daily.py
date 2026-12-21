"""Once-a-day run for the scheduler (Sahil 18/12/2026: once per day, reporting only, nothing posted anywhere).

One named operation: run the radar into its state folder, build the review page from that run, check the page,
then copy it into the review folder Sahil opens. Nothing is sent, posted, downloaded or switched. If any step
fails, the review folder keeps the last good page, daily-status.json records the failed step, and the exit code
is non-zero so the scheduler records the failure too.
"""
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from model_radar.hostenv import child_env
from model_radar import surface
from model_radar.config import ROOT

BUILDER = ROOT / "prototypes" / "console" / "build_console.py"
REQUIRED = ("index.html", "app.js", "app.css", "data.js")
ERROR_LINE = re.compile(r"(?:\w+\.)*\w*(?:Error|Exception)\b")


class StepFailed(Exception):
    def __init__(self, step, detail):
        super().__init__(f"{step}: {detail}")
        self.step, self.detail = step, detail


def first_error(text):
    """The first error a failed build printed (its helper's, ahead of the wrapper's "non-zero exit status"), else
    its last line: a builder that stops with a message prints just that."""
    lines = [line for line in text.splitlines() if line.strip()]
    return next((line for line in lines if ERROR_LINE.match(line)), lines[-1] if lines else "")


def build_page(state, out):
    """Build the review page from the state folder's latest run."""
    r = subprocess.run([sys.executable, str(BUILDER), str(state), str(out)], capture_output=True, text=True,
                       timeout=600, env=child_env())
    if r.returncode != 0:
        raise StepFailed("build", first_error(r.stderr or r.stdout)[:300] or f"builder exited {r.returncode}")


def check_page(out, run_json):
    """The page must be complete, have models and machines, and come from the run that just finished. Returns that
    run and the page's data."""
    missing = [n for n in REQUIRED if not (out / n).is_file()]
    if missing:
        raise StepFailed("check", "the page is missing " + ", ".join(missing))
    data = surface.read_data(out)
    run = json.loads(Path(run_json).read_text())
    run_at = run["generated_at"]
    if data.get("generated_at") != run_at:
        raise StepFailed("check", f"the page was built from the {data.get('generated_at')} run, not {run_at}")
    if not data.get("families") or not data.get("slots"):
        raise StepFailed("check", "the page has no models or machines")
    return run, data


def publish(src, dest):
    """Copy the checked page into the review folder. Files get 0644 and folders 0755, so the folder's access list
    keeps giving the desktop user read access; each file is swapped in whole, index.html last, and files the build
    no longer makes are removed. The review folder itself must already exist."""
    if not dest.is_dir():
        raise StepFailed("publish", f"the review folder {dest} does not exist")
    files = sorted((p.relative_to(src) for p in src.rglob("*") if p.is_file()), key=lambda p: (p.name == "index.html", str(p)))
    for rel in files:
        target = dest / rel
        for folder in reversed(target.relative_to(dest).parents[:-1]):
            (dest / folder).mkdir(exist_ok=True)
            os.chmod(dest / folder, 0o755)
        part = target.with_name(f".{target.name}.part")
        shutil.copyfile(src / rel, part)
        os.chmod(part, 0o644)
        os.replace(part, target)
    keep = set(files)
    for p in sorted(dest.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        rel = p.relative_to(dest)
        if p.is_file() and rel not in keep:
            p.unlink()
        elif p.is_dir() and not any(p.iterdir()):
            p.rmdir()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_status(state, status):
    tmp = state / ".daily-status.json.part"
    tmp.write_text(json.dumps(status, indent=1) + "\n")
    os.replace(tmp, state / "daily-status.json")


def daily(state, dest, run, build=build_page, fetch=None):
    """Run, build, check and publish once. Returns (status, exit code); a run already in progress is not a failure."""
    state = Path(state)
    state.mkdir(parents=True, exist_ok=True)
    with open(state / ".daily.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"ok": False, "step": "already running", "detail": "the previous daily run is still going"}, 0
        status = {"started": _now(), "ok": False, "step": "run"}
        out = Path(tempfile.mkdtemp(prefix=".page-", dir=state))
        code = 1
        try:
            run(state) if fetch is None else run(state, fetch=fetch)
            status["step"] = "build"
            build(state, out / "page")
            status["step"] = "check"
            run_info, page = check_page(out / "page", state / "reports" / "latest" / "run.json")
            if dest is not None:
                status["step"] = "publish"
                publish(out / "page", Path(dest))
            status.update(ok=True, step="done", generated_at=run_info["generated_at"], counts=run_info.get("counts", {}),
                          watchlist={"test": len(page.get("tests") or []), "watch": len(page.get("watch") or [])})
            code = 0
        except StepFailed as exc:
            status["detail"] = exc.detail
        except Exception as exc:  # any other failure: record it against the step it happened in
            status["detail"] = f"{type(exc).__name__}: {exc}"[:300]
        finally:
            status["finished"] = _now()
            _write_status(state, status)
            shutil.rmtree(out, ignore_errors=True)
        return status, code


def one_line(status):
    """The scheduler keeps this line in its local run history; nothing is posted anywhere."""
    if status.get("step") == "already running":
        return "Model Radar daily run skipped: the previous run is still going."
    if not status.get("ok"):
        return (f"Model Radar daily run FAILED at the {status.get('step')} step: {status.get('detail', 'no detail')}."
                " The review page still shows the last good run.")
    at = datetime.fromisoformat(status["generated_at"]).strftime("%d %b %Y %H:%M UTC")
    c, w = status.get("counts", {}), status.get("watchlist", {})  # the run's own changes; what the page lists
    return (f"Model Radar daily run done: data from {at}; watchlist {w.get('test', 0)} worth testing,"
            f" {w.get('watch', 0)} watching; since the last run {c.get('new', 0)} new,"
            f" {c.get('promoted', 0)} promoted on a re-check; review page updated.")
