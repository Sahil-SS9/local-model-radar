import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

# The plugin declares itself with the Hermes Python plugin SDK: HERMES_SRC names a hermes-agent checkout (v1.1.0 or
# newer) when the tests run on a Python without Hermes installed.
if os.environ.get("HERMES_SRC"):
    sys.path.insert(0, os.environ["HERMES_SRC"])

# No test may ever reach the live Hermes home: settings saves edit the daily cron job through `hermes cron edit`
#, so every test run gets its own throwaway Hermes home, and `hermes` on PATH is a stub that records calls
# instead of running anything.
_HOME = tempfile.mkdtemp(prefix="model-radar-tests-hermes-")
atexit.register(shutil.rmtree, _HOME, ignore_errors=True)
_BIN = Path(_HOME) / "bin"
_BIN.mkdir()
(_BIN / "hermes").write_text('#!/bin/sh\necho "hermes $*" >> "$HERMES_HOME/hermes-calls.log"\n')
(_BIN / "hermes").chmod(0o755)
os.environ["HERMES_HOME"] = _HOME
os.environ["PATH"] = f"{_BIN}{os.pathsep}{os.environ.get('PATH', '')}"
# Found first whatever PATH a test sets: without this, a test that empties PATH would fall through to the user's own
# ~/.local/bin/hermes (schedule.hermes_cmd) and edit the live cron jobs.
os.environ["MODEL_RADAR_HERMES"] = str(_BIN / "hermes")
