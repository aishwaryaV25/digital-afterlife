"""Inspect project metadata in an archive without unpacking or running the project."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from afterlife.core.canonical import MAX_SAFE_INTEGER

from ._archive import (
    ARCHIVE_ERRORS,
    CAPTURE_STREAM,
    SKIP,
    Index,
    Limit,
    Member,
    archive_index,
    project_root,
    recognized,
    safe_path,
)
from ._languages import parse_go, parse_node, parse_rust
from ._model import Manifest, Row
from ._project import parse_project
from ._python import parse_python

MAX_FILE = 256 * 1024
MAX_TOTAL = 2 * 1024 * 1024
VENDORED = (".whl", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz", ".zip")
PYTHON_FILES = {"pyproject.toml", "poetry.lock", "uv.lock", "Pipfile.lock"}


def _parse(m: Manifest, path: PurePosixPath, data: bytes) -> None:
    name = path.name
    source = path.as_posix()
    text = data.decode("utf-8-sig")
    if "\0" in text:
        raise ValueError("Binary project file.")
    if name.startswith("requirements") or name in PYTHON_FILES:
        parse_python(m, name, text, source)
    elif name in ("package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock"):
        parse_node(m, name, text, source)
    elif name in ("Cargo.toml", "Cargo.lock"):
        parse_rust(m, name, text, source)
    elif name == "go.mod":
        parse_go(m, text, source)
    else:
        parse_project(m, name, text, source)


def _inspect(index: Index) -> Row | None:
    m = Manifest()
    if index.truncated:
        m.limit()
    files: dict[PurePosixPath, Member] = {}
    duplicates = set()
    for member in index.members:
        try:
            path = safe_path(member.name)
        except ValueError:
            m.risk("unsafe-member", "An unsafe archive path was skipped. Repackage using relative paths.")
            continue
        if member.kind == "special":
            m.risk("unsafe-member", "A link or special file was skipped. Archive regular files instead.")
            continue
        if member.kind == "encrypted":
            m.risk("encrypted-member", "Encrypted content could not be read. Supply a decrypted archive.")
        if member.kind == "directory" or SKIP.intersection(path.parts[:-1]):
            continue
        if path in files:
            duplicates.add(path)
        files[path] = member
    root = project_root(list(files))
    if root is None:
        return None
    remaining = MAX_TOTAL
    for path in sorted(files, key=lambda p: (len(p.parts), p.as_posix())):
        if not path.is_relative_to(root):
            continue
        relative = path.relative_to(root)
        if len(relative.parts) > 2:
            continue
        source = relative.as_posix()
        member = files[path]
        if path in duplicates:
            m.risk("duplicate-path", f"Multiple entries use {source}. Give each file a unique path.")
            continue
        if not recognized(path):
            if path.name.lower().endswith(VENDORED) and member.kind == "file":
                if 0 <= member.size <= MAX_SAFE_INTEGER:
                    m.vendored.append({"path": source, "size": member.size})
                else:
                    m.limit()
            continue
        m.files.append(source)
        if member.kind in ("encrypted", "limited"):
            continue
        if member.kind == "unsupported":
            m.risk("unsupported-compression", f"Repack {source} using stored or deflated ZIP compression.")
            continue
        allowance = min(MAX_FILE, remaining)
        if member.size > allowance or remaining == 0:
            m.limit()
            continue
        try:
            data = index.read(member, allowance + 1)
        except Limit:
            m.limit()
            break
        except (*ARCHIVE_ERRORS, RuntimeError):
            remaining -= allowance
            m.risk("unreadable-member", f"Reading {source} failed. Check its archive header and checksum.")
            continue
        remaining -= min(len(data), remaining)
        if len(data) > allowance:
            m.limit()
            continue
        if len(data) != member.size:
            m.risk("unreadable-member", f"The size of {source} is inconsistent. Recreate the archive.")
            continue
        try:
            _parse(m, relative, data)
        except Limit:
            m.limit()
        except (ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError, OverflowError):
            m.risk("malformed-file", f"Cannot interpret {source}. Check its syntax and field types.")
    return m.result()


def capture(path: Path, filename: str) -> dict | None:
    """Capture the shallowest project, breaking same-depth ties by directory name."""
    try:
        with archive_index(path, filename, CAPTURE_STREAM) as index:
            return _inspect(index)
    except (*ARCHIVE_ERRORS, RuntimeError, OverflowError):
        return None
