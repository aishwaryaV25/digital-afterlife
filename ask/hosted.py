"""Asks a model that a company runs, to compare it with our own.

Only for made-up questions. With the real thing, the question and the names in it would go to that company.
Keys are read from keys.env beside this file, which Git ignores. Each is sent only to the service it is for.

    python hosted.py groq                                    lists the models it has
    python measure.py practice groq/NAME --examples
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SERVICES = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
}
KEYS = Path(__file__).with_name("keys.env")
TRIES = 6
LONGEST_WAIT = 90  # Seconds. If a service asks for more, the day's free share is used up.


def key_of(service: str) -> str:
    name = SERVICES[service][1]
    lines = KEYS.read_text(encoding="utf-8-sig").splitlines() if KEYS.exists() else []
    for line in lines:
        at, _, value = line.partition("=")
        if at.strip() == name and value.strip(" \"'"):
            return value.strip(" \"'")
    raise SystemExit(f"{name} is missing in {KEYS}")


def _call(service: str, path: str, body: dict[str, Any] | None = None) -> Any:
    request = urllib.request.Request(  # noqa: S310
        SERVICES[service][0] + path,
        json.dumps(body).encode() if body else None,
        # Without a name of its own, Python's is refused by some services.
        {
            "Authorization": f"Bearer {key_of(service)}",
            "Content-Type": "application/json",
            "User-Agent": "ask-test/1",
        },
    )
    for left in reversed(range(TRIES)):
        try:
            with urllib.request.urlopen(request, timeout=120) as answer:  # noqa: S310
                return json.load(answer)
        except urllib.error.HTTPError as error:
            wait = error.headers.get("Retry-After") or ""
            seconds = float(wait) if wait.replace(".", "", 1).isdigit() else 15.0
            if error.code not in (429, 500, 502, 503) or not left or seconds > LONGEST_WAIT:
                said = error.read().decode(errors="replace")[:400]
                raise SystemExit(f"{service} answered {error.code}: {said}") from None
            time.sleep(seconds + 1)
    raise AssertionError


def ask(name: str, messages: list[dict[str, str]]) -> tuple[Any, float]:
    """The form, and how long that took, with any waiting for a free place. None if it is not a form."""
    service, _, model = name.partition("/")
    began = time.perf_counter()
    said = _call(service, "/chat/completions", {"model": model, "messages": messages, "temperature": 0})
    seconds = time.perf_counter() - began
    text = said["choices"][0]["message"].get("content") or ""
    try:
        return json.loads(text[text.index("{") : text.rindex("}") + 1]), seconds
    except ValueError:
        return None, seconds


if __name__ == "__main__":
    print("\n".join(sorted(one["id"] for one in _call(sys.argv[1], "/models")["data"])))
