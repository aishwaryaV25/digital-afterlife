"""Doing something once, however often it is asked for."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable
from concurrent.futures import Future
from typing import Any


class Once:
    """Gives whoever asks again under the same name the first answer, and lets them wait for it if need be.

    A connection can break after a file has arrived and before its answer has. The browser then sends it
    again, possibly while the vault is still storing the first one. This only saves storing it twice. Another
    vault, or this one after a restart, finds in the catalogue what was finished (see Archive.ingest).
    """

    def __init__(self, remembered: int = 1000) -> None:
        self._answers: OrderedDict[Hashable, Future[Any]] = OrderedDict()
        self._remembered, self._lock = remembered, threading.Lock()

    def __call__(self, name: Hashable | None, action: Callable[[], Any]) -> Any:
        """Without a name, just do it."""
        if name is None:
            return action()
        with self._lock:
            first = self._answers.get(name)
            if first is None:
                mine = self._answers[name] = Future[Any]()
                if len(self._answers) > self._remembered:
                    oldest = next((known for known, answer in self._answers.items() if answer.done()), None)
                    self._answers.pop(oldest, None)
        if first is not None:
            return first.result()
        try:
            answer = action()
        except BaseException as error:
            # It did not happen, so the next one to ask may try.
            with self._lock:
                del self._answers[name]
            mine.set_exception(error)
            raise
        mine.set_result(answer)
        return answer
