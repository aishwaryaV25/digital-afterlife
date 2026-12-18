"""Node, Go and Rust manifests."""

from __future__ import annotations

import base64
import re

from ._data import array, document
from ._model import Manifest, Row

SEMVER = re.compile(r"v?\d+\.\d+\.\d+(?:-[\w.-]+)?(?:\+[\w.-]+)?", re.ASCII)


def _npm_lock(m: Manifest, package: str, spec: Row, source: str) -> None:
    version = spec.get("version")
    if not version and spec.get("link"):
        return
    hashes = [
        base64.b64decode(h[7:], validate=True).hex()
        for h in spec.get("integrity", "").split()
        if h.startswith("sha256-")
    ]
    m.dep("node", package, version, bool(version and SEMVER.fullmatch(version)), source, hashes, locked=True)


def parse_node(m: Manifest, name: str, text: str, source: str) -> None:
    m.ecosystems.add("node")
    if name in ("pnpm-lock.yaml", "yarn.lock"):
        m.findings.add(("note", "lockfile-recorded", f"Resolve {source} with its package manager."))
        return
    data = document(text, toml=False)
    if name == "package.json":
        for group in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
            for package, version in data.get(group, {}).items():
                m.dep("node", package, version, bool(SEMVER.fullmatch(version)), source)
        for command in data.get("scripts", {}).values():
            m.command(command, source)
        if "node" in data.get("engines", {}):
            m.runtime("node", data["engines"]["node"], source)
    elif "packages" in data:
        for path, spec in data["packages"].items():
            if path and "node_modules/" in path:
                _npm_lock(m, spec.get("name", path.rsplit("node_modules/", 1)[-1]), spec, source)
    else:
        pending = [data["dependencies"]]
        while pending:
            for package, spec in pending.pop().items():
                _npm_lock(m, package, spec, source)
                pending.append(spec.get("dependencies", {}))


def parse_go(m: Manifest, text: str, source: str) -> None:
    m.ecosystems.add("go")
    block = False
    module = False
    for line in text.splitlines():
        words = line.partition("//")[0].split()
        if not words:
            continue
        if words == ["require", "("]:
            block = True
        elif words == [")"]:
            block = False
        elif words[0] == "require" or block:
            package, version = words if block else words[1:]
            m.dep("go", package, version, bool(SEMVER.fullmatch(version)), source)
        elif words[0] in ("go", "toolchain"):
            m.runtime("go", words[1].removeprefix("go"), source)
        elif words[0] == "module":
            module = len(words) == 2
    if block or not module:
        raise ValueError("Incomplete Go module.")


def parse_rust(m: Manifest, name: str, text: str, source: str) -> None:
    m.ecosystems.add("rust")
    data = document(text, toml=True)
    if name == "Cargo.lock":
        for item in array(data["package"]):
            hashes = [item["checksum"]] if "checksum" in item else []
            m.dep("rust", item["name"], item["version"], True, source, hashes, locked=True)
        return
    if version := data.get("package", {}).get("rust-version"):
        m.runtime("rust", version, source)
    for section in (data, data.get("workspace", {}), *data.get("target", {}).values()):
        for group in ("dependencies", "dev-dependencies", "build-dependencies"):
            for package, spec in section.get(group, {}).items():
                if isinstance(spec, dict):
                    package = spec.get("package", package)
                    spec = spec.get("version")
                # Cargo treats even a bare three-part version as a caret requirement.
                pinned = bool(spec and spec.startswith("=") and SEMVER.fullmatch(spec[1:]))
                m.dep("rust", package, spec[1:] if pinned else spec, pinned, source)
