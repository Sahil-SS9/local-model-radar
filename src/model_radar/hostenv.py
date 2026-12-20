"""Where Model Radar meets its host: the active Hermes home, and the environment handed to child processes.

Catalog review 20/12 (hermes-agent#173612):
- The Hermes home is Hermes's own `get_hermes_home()` at call time, so a profile served in-process (the dashboard and
  gateway switch profiles with an override, not with HERMES_HOME) reads its own cron jobs and X scout. A run outside
  Hermes (plain python, no `hermes_constants`) uses HERMES_HOME, then ~/.hermes.
- A child process gets a short allowlist of harmless settings (path, home, locale, temp folder, the GPU selection a
  test server needs, Model Radar's own non-secret settings) plus what the caller names. Keys, tokens, passwords and
  Hermes's run settings (HERMES_YOLO_MODE and the rest) never reach it.
"""
import os
import re
from pathlib import Path

SAFE_NAMES = frozenset({"PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TZ", "TMPDIR", "TEMP", "TMP",
                        "TERM", "LD_LIBRARY_PATH", "SYSTEMROOT", "COMSPEC", "PATHEXT"})
SAFE_PREFIXES = ("LC_", "XDG_", "MODEL_RADAR_", "CUDA_", "NVIDIA_", "HIP_", "ROCR_", "GGML_", "OMP_")
SECRETISH = re.compile(r"KEY|TOKEN|SECRET|PASSW|PWD|CREDENTIAL|AUTH|COOKIE|BEARER|SESSION|PRIVATE|DSN", re.IGNORECASE)


def hermes_home():
    """The active profile's Hermes home, resolved when asked (never cached: the served profile can change)."""
    try:
        from hermes_constants import get_hermes_home
    except ImportError:
        get_hermes_home = None
    if get_hermes_home is not None:
        return Path(get_hermes_home())
    return Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")


def child_env(extra=None, base=None):
    """The environment for a child process: the allowlist above from `base` (default: this process's), with any
    name that looks secret dropped even inside an allowed prefix, then `extra` (the caller's own, e.g. HERMES_HOME)."""
    source = os.environ if base is None else base
    env = {k: v for k, v in source.items()
           if (k in SAFE_NAMES or k.startswith(SAFE_PREFIXES)) and not SECRETISH.search(k)}
    env.update({k: str(v) for k, v in (extra or {}).items()})
    return env
