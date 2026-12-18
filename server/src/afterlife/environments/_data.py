"""Bound nesting before handing untrusted documents to recursive parsers."""

from __future__ import annotations

import json
import re
import tomllib
from typing import Any

from ._archive import Limit

MAX_DEPTH = 48
# Skip quoted strings, including TOML multiline strings, when counting syntax.
QUOTED = r'"(?:\\.|[^"\\])*(?:"|\Z)'
JSON_TOKENS = re.compile(QUOTED + r"|[][{}]", re.S)
TOML_TOKENS = re.compile(
    r'"""(?:\\.|"(?!"")|[^"\\])*(?:"""|\Z)|'
    + r"'''.*?(?:'''|\Z)|"
    + QUOTED
    + r"|'[^']*(?:'|\Z)|\#[^\n]*|[][{}.=\n,]",
    re.S,
)


def document(text: str, *, toml: bool) -> dict[str, Any]:
    depth = dots = 0
    for match in (TOML_TOKENS if toml else JSON_TOKENS).finditer(text):
        token = match.group()
        if token in ("{", "["):
            depth += 1
        elif token in ("}", "]"):
            depth -= 1
        elif token == ".":  # noqa: S105 - a TOML token, not a secret  # noqa: S105
            dots += 1
        elif token in ("=", "\n", ","):
            dots = 0
        if depth > MAX_DEPTH or dots > MAX_DEPTH:
            raise Limit("Document nesting limit.")
    data = tomllib.loads(text) if toml else json.loads(text)
    pending = [(data, 0)]
    while pending:
        value, level = pending.pop()
        if level > MAX_DEPTH:
            raise Limit("Document nesting limit.")
        if isinstance(value, dict):
            for key, child in value.items():
                key.encode("utf-8")
                pending.append((child, level + 1))
        elif isinstance(value, list):
            pending.extend((child, level + 1) for child in value)
        elif isinstance(value, str):
            value.encode("utf-8")
    if not isinstance(data, dict):
        raise ValueError("Expected a project file object.")
    return data


def array(value: Any) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError("Expected an array.")
    return value
