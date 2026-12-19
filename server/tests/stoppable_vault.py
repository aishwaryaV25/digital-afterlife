"""Runs a vault that a test can stop at an exact moment. Started by test_fleet.py, in a process of its own.

    python stoppable_vault.py PORT FOLDER

While FOLDER has a file called "after objects.Objects._store", the next thread that returns from there renames
it to "... reached" and waits until that is gone. The test can then kill or freeze the whole process.
"""

from __future__ import annotations

import functools
import importlib
import os
import sys
import time
from pathlib import Path

from afterlife.cli import serve_app
from afterlife.vault.config import Settings

POINTS = [
    "after objects.Objects._store",
    "before archive.Archive._hand_out",
    "after archive.Archive._hand_out",
    "after ledger.Ledger.append",
    "before nodes.NodeClient.delete",
]


def stop_at(point: str, folder: Path) -> None:
    moment, place = point.split()
    module, owner, name = place.split(".")
    cls = getattr(importlib.import_module(f"afterlife.vault.{module}"), owner)
    original = getattr(cls, name)

    def wait() -> None:
        reached = folder / f"{point} reached"
        try:
            (folder / point).rename(reached)
        except OSError:
            return
        while reached.exists():
            time.sleep(0.02)

    @functools.wraps(original)
    def stoppable(*args, **kwargs):
        if moment == "before":
            wait()
        result = original(*args, **kwargs)
        if moment == "after":
            wait()
        return result

    setattr(cls, name, stoppable)


if __name__ == "__main__":
    folder = Path(sys.argv[2])
    for point in POINTS:
        stop_at(point, folder)
    # Not the one that started this, which on Windows is only a launcher.
    (folder / "pid").write_text(str(os.getpid()), encoding="ascii")
    serve_app(Settings(), "127.0.0.1", int(sys.argv[1]))
