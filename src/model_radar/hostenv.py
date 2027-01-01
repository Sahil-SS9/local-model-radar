"""Where Model Radar meets its host: the active Hermes home, and the environment handed to child processes.

Catalog review 20/12 (hermes-agent#173612):
- The Hermes home is the served profile's at call time: inside Hermes the caller sets it with `served_home` (the
  dashboard routes from Hermes's own resolver, the chat tools and command from the plugin SDK), so one process serving
  several profiles reads each one's cron jobs and X scout. A run outside Hermes uses HERMES_HOME, then ~/.hermes.
- A child process gets a short allowlist of harmless settings (path, home, locale, temp folder, the GPU selection a
  test server needs, Model Radar's own non-secret settings) plus what the caller names. Keys, tokens, passwords and
  Hermes's run settings (HERMES_YOLO_MODE and the rest) never reach it.
"""
import contextlib
import os
import re
from contextvars import ContextVar
from pathlib import Path

SAFE_NAMES = frozenset({"PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TZ", "TMPDIR", "TEMP", "TMP",
                        "TERM", "LD_LIBRARY_PATH", "SYSTEMROOT", "COMSPEC", "PATHEXT"})
SAFE_PREFIXES = ("LC_", "XDG_", "MODEL_RADAR_", "CUDA_", "NVIDIA_", "HIP_", "ROCR_", "GGML_", "OMP_")
SECRETISH = re.compile(r"KEY|TOKEN|SECRET|PASSW|PWD|CREDENTIAL|AUTH|COOKIE|BEARER|SESSION|PRIVATE|DSN", re.IGNORECASE)


_served_home = ContextVar("model_radar_served_home", default=None)


@contextlib.contextmanager
def served_home(home):
    """Use this Hermes home for the calls inside: the profile Hermes is serving."""
    token = _served_home.set(Path(home))
    try:
        yield
    finally:
        _served_home.reset(token)


def hermes_home():
    """The active profile's Hermes home, resolved when asked (never cached: the served profile can change)."""
    return _served_home.get() or Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")


def child_env(extra=None, base=None):
    """The environment for a child process: the allowlist above from `base` (default: this process's), with any
    name that looks secret dropped even inside an allowed prefix, then `extra` (the caller's own, e.g. HERMES_HOME)."""
    source = os.environ if base is None else base
    env = {k: v for k, v in source.items()
           if (k in SAFE_NAMES or k.startswith(SAFE_PREFIXES)) and not SECRETISH.search(k)}
    env.update({k: str(v) for k, v in (extra or {}).items()})
    return env
