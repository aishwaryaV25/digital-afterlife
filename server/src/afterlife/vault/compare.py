"""What changed between two versions: the file, what it needs to run, the files inside it, and its text.

Everything is worked out from preserved bytes and manifests, so the answer is the same whenever it is asked.
"""

from __future__ import annotations

import difflib
import hashlib
from pathlib import Path, PurePosixPath
from typing import Any

from afterlife.core import canonical
from afterlife.environments._archive import ARCHIVE_ERRORS, EXTRACT_STREAM, archive_index, safe_path
from afterlife.environments._extract import MAX_EXTRACTED

from .db import Version

# Finding a smallest difference gets slow on long, repetitive text. These keep one request cheap.
MAX_TEXT = 256 << 10
MAX_LINES = 4000
MAX_SHOWN = 2000
MAX_LISTED = 500


def compare(old: Version, new: Version, old_path: Path, new_path: Path) -> dict[str, Any]:
    before, after = canonical.decode(old.manifest), canonical.decode(new.manifest)
    identical = old.sha256 == new.sha256
    inside = None if identical else _inside(old_path, new_path, old.filename, new.filename)
    return {
        "old": old.number,
        "new": new.number,
        "identical": identical,
        "file": {
            key: [before["file"][key], after["file"][key]]
            for key in ("name", "size", "sha256")
            if before["file"][key] != after["file"][key]
        },
        "format": _format(before["format"], after["format"]),
        "environment": _environment(before["environment"], after["environment"]),
        "files": inside,
        # An archive's own bytes say nothing a person can read. Its listing does.
        "text": None if inside or identical else _text(old_path, new_path),
    }


def _format(before: dict[str, Any], after: dict[str, Any]) -> list[str] | None:
    names = [" ".join(filter(None, [item["name"], item["version"]])) for item in (before, after)]
    return names if (before["puid"], names[0]) != (after["puid"], names[1]) else None


def _environment(before: dict[str, Any] | None, after: dict[str, Any] | None) -> dict[str, Any] | None:
    if before is None and after is None:
        return None
    empty: dict[str, list[Any]] = {"dependencies": [], "runtimes": [], "findings": []}
    before, after = before or empty, after or empty
    return {
        "runtimes": _moved(_by(before["runtimes"], "name"), _by(after["runtimes"], "name")),
        "dependencies": _moved(
            _by(before["dependencies"], "ecosystem", "name"), _by(after["dependencies"], "ecosystem", "name")
        ),
        "findings": {
            "new": [item for item in after["findings"] if item not in before["findings"]],
            "gone": [item for item in before["findings"] if item not in after["findings"]],
        },
    }


def _by(rows: list[dict[str, Any]], *keys: str) -> dict[str, str]:
    """Group versions under one name. A project can ask for two versions of the same thing."""
    found: dict[str, set[str]] = {}
    for row in rows:
        found.setdefault(":".join(row[key] for key in keys), set()).add(row["version"] or "any version")
    return {name: ", ".join(sorted(versions)) for name, versions in found.items()}


def _moved(before: dict[str, str], after: dict[str, str]) -> list[dict[str, str | None]]:
    return [
        {"name": name, "old": before.get(name), "new": after.get(name)}
        for name in sorted(before.keys() | after.keys())
        if before.get(name) != after.get(name)
    ]


def _inside(old: Path, new: Path, old_name: str, new_name: str) -> dict[str, Any] | None:
    before, after = _listing(old, old_name), _listing(new, new_name)
    if before is None or after is None:
        return None
    groups = {
        "added": sorted(after.keys() - before.keys()),
        "removed": sorted(before.keys() - after.keys()),
        "changed": sorted(name for name in before.keys() & after.keys() if before[name] != after[name]),
    }
    return {
        **{kind: names[:MAX_LISTED] for kind, names in groups.items()},
        "unchanged": sum(before[name] == after.get(name) for name in before),
        "not_listed": sum(max(0, len(names) - MAX_LISTED) for names in groups.values()),
    }


def _listing(path: Path, filename: str) -> dict[str, str] | None:
    """The digest of every file in an archive, or None if it is not one that can be read completely."""
    found: dict[PurePosixPath, str] = {}
    remaining = MAX_EXTRACTED
    try:
        with archive_index(path, filename, EXTRACT_STREAM) as index:
            if index.truncated:
                return None
            for member in index.members:
                if member.kind == "directory":
                    continue
                name = safe_path(member.name)
                if member.kind != "file" or member.size > remaining or name in found:
                    return None
                data = index.read(member, member.size + 1)
                if len(data) != member.size:
                    return None
                remaining -= len(data)
                found[name] = hashlib.sha256(data).hexdigest()
    except (*ARCHIVE_ERRORS, RuntimeError, OverflowError):
        return None
    # Releases often differ only in the name of the folder that holds everything.
    tops = {name.parts[0] for name in found}
    shared = len(tops) == 1 and all(len(name.parts) > 1 for name in found)
    return {
        (name.relative_to(name.parts[0]) if shared else name).as_posix(): digest
        for name, digest in found.items()
    }


def _text(old: Path, new: Path) -> dict[str, Any] | None:
    """A line-by-line difference, or None if either side is not text short enough to compare."""
    sides = []
    for path in (old, new):
        if path.stat().st_size > MAX_TEXT:
            return None
        data = path.read_bytes()
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return None
        lines = text.splitlines()
        if "\0" in text or len(lines) > MAX_LINES:
            return None
        sides.append(lines)
    shown: list[dict[str, str]] = []
    total = 0
    for position, line in enumerate(difflib.unified_diff(*sides, n=3, lineterm="")):
        if position < 2:  # The two header lines name files, and these have no names worth showing.
            continue
        total += 1
        if len(shown) < MAX_SHOWN:
            shown.append({"kind": line[0], "text": line if line[0] == "@" else line[1:]})
    return {"lines": shown, "not_shown": total - len(shown)}
