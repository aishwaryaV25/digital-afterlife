"""Extract only ordinary files into a newly created rebuild directory."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from ._archive import EXTRACT_STREAM, archive_index, project_root, safe_path

MAX_EXTRACTED = 64 * 1024 * 1024


def extract(archive: Path, destination: Path) -> Path:
    destination.mkdir()
    paths: list[PurePosixPath] = []
    seen: set[str] = set()
    remaining = MAX_EXTRACTED
    with archive_index(archive, archive.name, EXTRACT_STREAM) as index:
        if index.truncated:
            raise ValueError("Archive exceeds the rebuild limits.")
        for member in index.members:
            path = safe_path(member.name)
            target = destination.joinpath(*path.parts)
            if member.kind == "directory":
                target.mkdir(parents=True, exist_ok=True)
                continue
            if member.kind != "file" or not path.parts:
                raise ValueError("Rebuild requires regular, unencrypted archive members.")
            folded = path.as_posix().casefold()
            if folded in seen:
                raise ValueError("Duplicate archive file.")
            seen.add(folded)
            if member.size > remaining:
                raise ValueError("Archive exceeds the extraction byte limit.")
            data = index.read(member, min(member.size, remaining) + 1)
            if len(data) != member.size or len(data) > remaining:
                raise ValueError("Archive member size mismatch.")
            remaining -= len(data)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as output:
                output.write(data)
            paths.append(path)
    root = project_root(paths)
    if root is None:
        raise ValueError("Archive contains no project.")
    return destination.joinpath(*root.parts)
