"""Bounded, read-only indexes for the archive formats accepted by the vault."""

from __future__ import annotations

import gzip
import io
import lzma
import re
import stat
import struct
import tarfile
import zipfile
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from ._zip import read_zip

MAX_MEMBERS = 4096
MAX_DIRECTORY = 2 * 1024 * 1024
CAPTURE_STREAM = 32 * 1024 * 1024
EXTRACT_STREAM = 128 * 1024 * 1024
ARCHIVE_ERRORS = (
    OSError,
    ValueError,
    EOFError,
    IndexError,
    tarfile.TarError,
    zipfile.BadZipFile,
    struct.error,
    zlib.error,
    lzma.LZMAError,
)
SKIP = {".git", ".venv", "venv", ".env", "env", "virtualenv", "node_modules", "__pycache__"}
FILES = {
    "pyproject.toml",
    "poetry.lock",
    "uv.lock",
    "Pipfile.lock",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "go.mod",
    "Cargo.toml",
    "Cargo.lock",
    "Dockerfile",
    "Containerfile",
    ".python-version",
    "runtime.txt",
    ".nvmrc",
    ".node-version",
    ".tool-versions",
    "Makefile",
    "afterlife.toml",
}
DEVICE = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³])", re.I)


class Limit(ValueError):
    """An inspection budget was exhausted."""


class _ZipInput:
    """Count compressed input and metadata reads, including rereads after seeks."""

    def __init__(self, stream: BinaryIO, budget: int) -> None:
        self.read_from = stream
        self.remaining = budget
        self.seek = stream.seek
        self.tell = stream.tell
        self.seekable = stream.seekable
        self.size = stream.seek(0, io.SEEK_END)

    def read(self, size: int = -1) -> bytes:
        limit = self.remaining + 1
        if size < 0:
            size = max(0, self.size - self.tell())
        chunk = self.read_from.read(min(limit, size))
        if len(chunk) > self.remaining:
            self.remaining = 0
            raise Limit("ZIP input exceeds the read budget.")
        self.remaining -= len(chunk)
        return chunk


def safe_path(name: str) -> PurePosixPath:
    name.encode("utf-8")
    path = PurePosixPath(name)
    if (
        path.is_absolute()
        or len(name) > 4096
        or len(path.parts) > 128
        or re.search(r'[\x00-\x1f<>:"\\|?*]', name)
        or any(p.endswith((" ", ".")) or DEVICE.fullmatch(p.split(".")[0].rstrip()) for p in path.parts)
    ):
        raise ValueError("Unsafe archive path.")
    return path


def recognized(path: PurePosixPath) -> bool:
    return path.name in FILES or (path.name.startswith("requirements") and path.name.endswith(".txt"))


def project_root(paths: list[PurePosixPath]) -> PurePosixPath | None:
    return min(
        (p.parent for p in paths if recognized(p) and not SKIP.intersection(p.parts[:-1])),
        key=lambda p: (len(p.parts), p.as_posix()),
        default=None,
    )


@dataclass
class Member:
    name: str
    size: int
    kind: str
    entry: zipfile.ZipInfo | int


@dataclass
class Index:
    source: zipfile.ZipFile | io.BytesIO
    members: list[Member]
    truncated: bool = False

    def read(self, member: Member, limit: int) -> bytes:
        if isinstance(self.source, zipfile.ZipFile) and isinstance(member.entry, zipfile.ZipInfo):
            return read_zip(self.source, member.entry, limit)
        assert isinstance(self.source, io.BytesIO) and isinstance(member.entry, int)
        self.source.seek(member.entry)
        return self.source.read(min(limit, member.size))


def _zip_index(source: zipfile.ZipFile) -> Index:
    entries = source.infolist()
    index = Index(source, [], len(entries) > MAX_MEMBERS)
    for info in entries[:MAX_MEMBERS]:
        mode = stat.S_IFMT(info.external_attr >> 16)
        if mode not in (0, stat.S_IFREG, stat.S_IFDIR) or info.external_attr & (0x400 | 0x40 | 0x08):
            kind = "special"
        elif info.flag_bits & 1:
            kind = "encrypted"
        elif info.filename.endswith("/") or mode == stat.S_IFDIR:
            kind = "directory"
        elif info.compress_type not in (
            zipfile.ZIP_STORED,
            zipfile.ZIP_DEFLATED,
            zipfile.ZIP_BZIP2,
            zipfile.ZIP_LZMA,
        ):
            kind = "unsupported"
        else:
            kind = "file"
        index.members.append(Member(info.orig_filename, info.file_size, kind, info))
    return index


def _pax(data: bytes) -> dict[str, str]:
    result = {}
    start = 0
    while start < len(data):
        space = data.find(b" ", start, start + 12)
        if space < 0 or not data[start:space].isdigit():
            raise ValueError("Invalid PAX length.")
        end = start + int(data[start:space])
        if not space + 2 < end <= len(data) or data[end - 1] != 10:
            raise ValueError("Invalid PAX record.")
        key, sep, value = data[space + 1 : end - 1].partition(b"=")
        if not sep or key.startswith((b"GNU.sparse", b"SCHILY.filetype")):
            raise ValueError("Unsupported PAX record.")
        if key in (b"path", b"size"):
            result[key.decode()] = value.decode("utf-8")
        start = end
    return result


def _tar_index(data: bytes, budget: int) -> Index:
    # Inspect extension headers individually: tarfile otherwise consumes nested or large
    # metadata headers internally before returning the first countable member.
    index = Index(io.BytesIO(data), [])
    pos = 0
    persistent: dict[str, str] = {}
    pending: dict[str, str] = {}
    for _ in range(MAX_MEMBERS):
        header = data[pos : pos + 512]
        if header == bytes(512):
            return index
        if pos + 512 > budget:
            break
        info = tarfile.TarInfo.frombuf(header, "utf-8", "surrogateescape")
        pos += 512
        extension = info.type in (
            tarfile.XHDTYPE,
            tarfile.XGLTYPE,
            tarfile.GNUTYPE_LONGNAME,
            tarfile.GNUTYPE_LONGLINK,
        )
        attrs = persistent | pending
        size = info.size if extension else int(attrs.get("size", info.size))
        if size < 0:
            raise ValueError("Negative TAR member size.")
        if pos + size > budget:
            if not extension and info.type in (tarfile.REGTYPE, tarfile.AREGTYPE):
                index.members.append(Member(attrs.get("path", info.name), size, "limited", pos))
            break
        if pos + size > len(data):
            raise ValueError("Incomplete TAR member.")
        if extension:
            if size > 65536:
                break
            body = data[pos : pos + size]
            if info.type == tarfile.XGLTYPE:
                persistent.update(_pax(body))
            elif info.type == tarfile.XHDTYPE:
                pending.update(_pax(body))
            elif info.type == tarfile.GNUTYPE_LONGNAME:
                pending["path"] = body.rstrip(b"\0").decode("utf-8")
        else:
            kind = "special"
            if info.type in (tarfile.REGTYPE, tarfile.AREGTYPE):
                kind = "file"
            elif info.isdir():
                kind = "directory"
            index.members.append(Member(attrs.get("path", info.name), size, kind, pos))
            pending.clear()
            if info.type == tarfile.GNUTYPE_SPARSE:
                break  # GNU sparse tables can occupy additional header blocks.
        pos += (size + 511) // 512 * 512
    index.truncated = True
    return index


@contextmanager
def archive_index(path: Path, filename: str, budget: int) -> Iterator[Index]:
    with path.open("rb") as file:
        signature = file.peek(4)[:4]
        if filename.lower().endswith(".zip") or signature in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
            # ZipFile allocates the entire central directory before yielding a member.
            bounded = _ZipInput(file, budget)
            end = zipfile._EndRecData(bounded)
            if not end or end[zipfile._ECD_SIZE] > MAX_DIRECTORY:
                raise ValueError("Invalid or oversized ZIP directory.")
            with zipfile.ZipFile(bounded) as archive:
                yield _zip_index(archive)
        else:
            stream: BinaryIO
            if file.peek(2)[:2] == b"\x1f\x8b":
                if path.stat().st_size > budget * 2:
                    raise Limit("Compressed TAR exceeds the inspection budget.")
                with gzip.GzipFile(fileobj=file) as stream:
                    data = stream.read(budget + 1)
            else:
                tarfile.TarInfo.frombuf(file.peek(512)[:512], "utf-8", "surrogateescape")
                data = file.read(budget + 1)
            yield _tar_index(data, budget)
