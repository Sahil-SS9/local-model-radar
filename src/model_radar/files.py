"""File helpers every part that keeps state shares: whole-file writes and short locks.

write_atomic writes the whole file at once (a crash never leaves half a file), readable by the owner only unless told
otherwise. locked() holds an exclusive lock beside a file for one read-change-write, so two changes made at the same
moment (the settings page and the command line, a test step and the testing switch) both land. Hold it only for the
read-change-write itself, never across slow work, and never take the same lock twice in one call chain.
"""
import contextlib
import fcntl
import json
import os
import tempfile
from pathlib import Path


def write_atomic(path, text, mode=0o600):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_json(path, data, indent=1):
    write_atomic(path, json.dumps(data, indent=indent, sort_keys=True))


@contextlib.contextmanager
def locked(path):
    """An exclusive lock on <path>.lock for one read-change-write; waits for any other holder."""
    lock = Path(str(path) + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
