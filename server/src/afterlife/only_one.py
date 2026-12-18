"""Making sure that one folder has one process in charge of it."""

from __future__ import annotations

import os
from contextlib import suppress
from pathlib import Path
from typing import IO, Any


class AlreadyRunning(RuntimeError):
    """Two processes in one place would each believe they were the only writer."""


class OnlyOne:
    """Holds a lock file open for as long as its owner runs. The system releases it if the owner dies."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._stream: IO[Any] = path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt

                self._stream.seek(0)
                msvcrt.locking(self._stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            self._stream.close()
            raise AlreadyRunning(f"another process is already using {path.parent}") from error

    def release(self) -> None:
        with suppress(OSError):
            self._stream.close()
