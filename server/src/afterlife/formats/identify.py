"""Work out what a file really is, from its bytes, and how exposed that format is to obsolescence.

Identification uses the PRONOM signatures that DROID uses, through FIDO. Risk levels and migration plans are
the U.S. National Archives' published assessments, looked up by PRONOM identifier.
"""

from __future__ import annotations

import json
import mimetypes
import threading
import zipfile
from dataclasses import asdict, dataclass
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from fido.fido import CONFIG_DIR, Fido

# FIDO loads the archive members it inspects whole. These keep a hostile archive from using up memory.
MAX_MEMBER = 8 << 20
MAX_OLE = 64 << 20


@dataclass(frozen=True)
class Risk:
    level: str
    action: str
    plan: str
    source: str


@dataclass(frozen=True)
class Format:
    puid: str | None
    name: str
    version: str | None
    media_type: str
    basis: str
    registry: str
    risk: Risk | None

    def as_manifest(self) -> dict[str, Any]:
        return asdict(self)


@cache
def _risk_table() -> dict[str, Any]:
    text = resources.files("afterlife.formats").joinpath("nara_risk.json").read_text(encoding="utf-8")
    return json.loads(text)


def risk_for(puid: str | None) -> Risk | None:
    table = _risk_table()
    entry = table["formats"].get(puid)
    if entry is None:
        return None
    return Risk(
        entry["level"], entry["action"], entry["plan"], f"NARA {table['release']}, {entry['nara_id']}"
    )


class Identifier:
    """FIDO keeps per-file state on the instance, so calls are serialised."""

    def __init__(self) -> None:
        config = Path(CONFIG_DIR)
        versions = ElementTree.parse(config / "versions.xml").getroot()  # noqa: S314 - ships with FIDO
        self.registry = f"PRONOM v{versions.findtext('pronomVersion')}"
        container_signatures = versions.findtext("pronomContainerSignature")
        self._matches: list[tuple[Any, str]] = []
        self._basis = ""
        self._lock = threading.Lock()
        self._fido = Fido(
            quiet=True,
            format_files=[
                versions.findtext("pronomSignature"),
                versions.findtext("fidoExtensionSignature"),
            ],
            containersignature_file=container_signatures,
            handle_matches=self._collect,
        )
        tree = ElementTree.parse(config / container_signatures)  # noqa: S314 - ships with FIDO
        self._inspected = {element.text for element in tree.iter("Path") if element.text}

    def _collect(self, _name: str, matches: list[tuple[Any, str]], _seconds: float, basis: str = "") -> None:
        self._matches, self._basis = matches, basis

    def _safe_to_open(self, path: Path) -> bool:
        with path.open("rb") as stream:
            magic = stream.read(8)
        if magic.startswith(b"\xd0\xcf\x11\xe0"):
            return path.stat().st_size <= MAX_OLE
        if not magic.startswith(b"PK"):
            return True
        try:
            with zipfile.ZipFile(path) as archive:
                return all(
                    member.file_size <= MAX_MEMBER
                    for member in archive.infolist()
                    if member.filename in self._inspected
                )
        except (zipfile.BadZipFile, NotImplementedError, OSError, ValueError):
            return False

    def identify(self, path: Path, filename: str) -> Format:
        with self._lock:
            self._matches, self._basis = [], ""
            self._fido.nocontainer = not self._safe_to_open(path)
            self._fido.identify_file(str(path), extension=False)
            matches, basis = self._matches, self._basis
            if not matches:
                matches, basis = self._fido.match_extensions(filename), "extension"
        guessed = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        if not matches:
            return Format(None, "Unrecognised format", None, guessed, "none", self.registry, None)
        # Several equally good matches happen for loose signatures. Prefer one that agrees with the extension.
        extension = Path(filename).suffix.lower().lstrip(".")
        element = next(
            (m[0] for m in matches if extension in {e.text for e in m[0].findall("extension")}), matches[0][0]
        )
        puid = element.findtext("puid")
        return Format(
            puid=puid,
            name=element.findtext("name") or "Unnamed format",
            version=element.findtext("version") or None,
            media_type=(element.findtext("mime") or guessed).split(",")[0].strip(),
            basis=basis,
            registry=self.registry,
            risk=risk_for(puid),
        )


@cache
def identifier() -> Identifier:
    return Identifier()
