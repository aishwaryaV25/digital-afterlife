"""Runs a vault that a test can stop at an exact moment. Started by test_fleet.py, in a process of its own.

    python stoppable_vault.py PORT_FILE FOLDER

It listens on any free port and writes the number to PORT_FILE. A port chosen by the test
could be taken by another program before the vault opens it.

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

from afterlife import cli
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


def tell_port(file: Path) -> None:
    original = cli._Server.startup

    async def startup(self, sockets=None):
        await original(self, sockets)
        if self.started:
            port = self.servers[0].sockets[0].getsockname()[1]
            # Appears complete, because the test reads it as soon as it is there.
            unfinished = file.with_suffix(".unfinished")
            unfinished.write_text(str(port), encoding="ascii")
            unfinished.rename(file)

    cli._Server.startup = startup


if __name__ == "__main__":
    folder = Path(sys.argv[2])
    for point in POINTS:
        stop_at(point, folder)
    tell_port(Path(sys.argv[1]))
    # Not the one that started this, which on Windows is only a launcher.
    (folder / "pid").write_text(str(os.getpid()), encoding="ascii")
    cli.serve_app(Settings(), "127.0.0.1", 0)
