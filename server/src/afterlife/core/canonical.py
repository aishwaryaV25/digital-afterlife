"""Canonical JSON: one byte sequence for one value.

A hash is only useful if everyone computes it over the same bytes. This is the subset of RFC 8785 (JCS)
that needs no floating-point rules: strings, booleans, null, integers JavaScript can represent exactly,
arrays and objects. Anything else is refused rather than guessed at.
"""

from __future__ import annotations

import json
from typing import Any

MAX_SAFE_INTEGER = 2**53 - 1


class NotCanonical(ValueError):
    """The value has no canonical form here."""


def _prepare(value: Any, path: str) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as error:
            raise NotCanonical(f"{path}: text contains an unpaired surrogate") from error
        return value
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INTEGER:
            raise NotCanonical(f"{path}: integer is outside the range JavaScript can hold exactly")
        return value
    if isinstance(value, (list, tuple)):
        return [_prepare(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, dict):
        for key in value:
            if not isinstance(key, str):
                raise NotCanonical(f"{path}: object keys must be text")
            _prepare(key, f"{path} key")
        # RFC 8785 orders keys by UTF-16 code units, which is not Python's default order.
        ordered = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return {key: _prepare(value[key], f"{path}.{key}") for key in ordered}
    raise NotCanonical(f"{path}: {type(value).__name__} has no canonical form")


def encode(value: Any) -> bytes:
    """Return the canonical UTF-8 bytes of a JSON value."""
    return json.dumps(_prepare(value, "$"), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def decode(data: bytes) -> Any:
    """Parse canonical bytes, refusing input that is valid JSON but not in canonical form."""

    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise NotCanonical("duplicate object key")
        return result

    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=no_duplicates)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise NotCanonical("not valid JSON") from error
    if encode(value) != data:
        raise NotCanonical("valid JSON, but not in canonical form")
    return value
