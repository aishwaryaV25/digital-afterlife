"""Manifest assembly and resolution of declarations against local lockfiles."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote

from ._archive import Limit

MAX_DEPENDENCIES = 2048
MAX_STEPS = 4096
SHA256 = re.compile(r"[a-fA-F0-9]{64}")
PURL_TYPE = {"python": "pypi", "node": "npm", "go": "golang", "rust": "cargo"}
Row = dict[str, Any]


class Manifest:
    def __init__(self) -> None:
        self.ecosystems: set[str] = set()
        self.runtimes: list[Row] = []
        self.build: list[Row] = []
        self.containers: list[Row] = []
        self.vendored: list[Row] = []
        self.files: list[str] = []
        self.rebuild: Row | None = None
        self.findings: set[tuple[str, str, str]] = set()
        self.truncated = False
        self._groups: dict[tuple[str, str, str], dict[str | None, Row]] = {}
        self._rank: dict[tuple[str, str, str], int] = {}
        self._count = 0

    def risk(self, code: str, message: str) -> None:
        self.findings.add(("risk", code, message))

    def limit(self) -> None:
        self.truncated = True
        self.risk("capture-limit", "Capture limits hid part of the project. Split it into smaller archives.")

    def runtime(self, name: str, version: str, source: str) -> None:
        if not isinstance(version, str) or not version.strip():
            raise ValueError("Missing runtime version.")
        if len(self.runtimes) >= MAX_STEPS:
            raise Limit("Runtime limit.")
        self.runtimes.append({"name": name, "version": version.strip(), "source": source})

    def command(self, command: str, source: str) -> None:
        if not isinstance(command, str) or not command.strip():
            raise ValueError("Missing build command.")
        if len(self.build) >= MAX_STEPS:
            raise Limit("Build step limit.")
        self.build.append({"command": command, "source": source})

    def dep(
        self,
        eco: str,
        name: str,
        version: str | None,
        pinned: bool,
        source: str,
        hashes: list[str] | None = None,
        *,
        locked: bool = False,
    ) -> None:
        if not isinstance(name, str) or not name or (version is not None and not isinstance(version, str)):
            raise ValueError("Invalid dependency.")
        if eco == "python":
            name = re.sub(r"[-_.]+", "-", name).lower()
        hashes = hashes or []
        if any(not SHA256.fullmatch(h) for h in hashes):
            raise ValueError("Invalid dependency hash.")
        group = (str(PurePosixPath(source).parent), eco, name)
        rank = 2 * int(locked) + int(pinned)
        previous = self._rank.get(group, -1)
        rows = self._groups.get(group, {})
        retained = rows.get(version)
        digests = retained["sha256"] if retained else set()
        digests.update(h.lower() for h in hashes)
        if rank < previous:
            return
        if rank > previous:
            self._count -= len(rows)
            rows = {}
        if version not in rows and self._count >= MAX_DEPENDENCIES:
            raise Limit("Dependency limit.")
        purl = f"pkg:{PURL_TYPE[eco]}/{quote(name, safe='/')}"
        if pinned and version:
            purl += "@" + quote(version, safe="")
        if version in rows:
            source = min(source, rows[version]["source"])
        else:
            self._count += 1
        rows[version] = {
            "ecosystem": eco,
            "name": name,
            "version": version,
            "pinned": pinned,
            "sha256": digests,
            "purl": purl,
            "source": source,
        }
        self._groups[group], self._rank[group] = rows, rank

    def result(self) -> Row:
        deps = sorted(
            (d | {"sha256": sorted(d["sha256"])} for rows in self._groups.values() for d in rows.values()),
            key=lambda d: (d["ecosystem"], d["name"], d["version"] or "", d["source"]),
        )
        for source in sorted({d["source"] for d in deps if not d["pinned"]}):
            self.risk("unpinned-dependency", f"Versions in {source} may drift. Pin them or ship a lockfile.")
        locks = {
            "python": {"poetry.lock", "uv.lock", "Pipfile.lock"},
            "rust": {"Cargo.lock"},
            "node": {"package-lock.json", "yarn.lock", "pnpm-lock.yaml"},
        }
        names = {PurePosixPath(p).name for p in self.files}
        for eco in sorted(self.ecosystems & locks.keys()):
            if not locks[eco] & names and any(d["ecosystem"] == eco and not d["pinned"] for d in deps):
                self.risk("missing-lockfile", f"The {eco} resolution may change. Archive its lockfile.")
        for eco in sorted(self.ecosystems & PURL_TYPE.keys()):
            if not any(r["name"] == eco for r in self.runtimes):
                self.risk("missing-runtime", f"The {eco} runtime is unspecified. Record its version.")
        return {
            "schema": 1,
            "ecosystems": sorted(self.ecosystems),
            "runtimes": sorted(self.runtimes, key=lambda r: (r["name"], r["source"], r["version"])),
            "dependencies": deps,
            "build": sorted(self.build, key=lambda r: (r["source"], r["command"])),
            "containers": sorted(self.containers, key=lambda r: r["path"]),
            "vendored": sorted(self.vendored, key=lambda r: r["path"]),
            "project_files": sorted(self.files),
            "rebuild": self.rebuild,
            "findings": [{"level": lvl, "code": c, "message": m} for lvl, c, m in sorted(self.findings)],
            "truncated": self.truncated,
        }
