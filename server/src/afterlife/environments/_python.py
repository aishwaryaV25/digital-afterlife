"""Python declarations and the resolved artifacts recorded by Python lockfiles."""

from __future__ import annotations

import re

from ._data import array, document
from ._model import Manifest, Row

NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
EXACT = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+!_-]*")


def _requirement(m: Manifest, line: str, source: str) -> None:
    line = re.split(r"(?<=\s)#", line, maxsplit=1)[0]
    hashes = re.findall(r"(?<=\s)--hash[= ]sha256:(\S+)", line)
    spec = re.split(r"(?<=\s)--hash[= ]|;", line, maxsplit=1)[0].strip()
    match = re.fullmatch(rf"({NAME})(?:\[[^\]]+\])?\s*(.*)", spec)
    if not match:
        raise ValueError("Invalid requirement.")
    name, version = match.groups()
    version = version.strip().strip("()").strip()
    if version and version[0] not in "=!<>~@":
        raise ValueError("Invalid requirement constraint.")
    exact = re.fullmatch(r"==([^*=\s,]+)", version)
    m.dep("python", name, exact[1] if exact else version or None, bool(exact), source, hashes)


def _pyproject(m: Manifest, data: Row, source: str) -> None:
    project = data.get("project", {})
    if "requires-python" in project:
        m.runtime("python", project["requires-python"], source)
    groups = [project.get("dependencies", []), data.get("build-system", {}).get("requires", [])]
    groups.extend(project.get("optional-dependencies", {}).values())
    for group in groups:
        for spec in array(group):
            _requirement(m, spec, source)
    poetry = data.get("tool", {}).get("poetry", {})
    poetry_groups = [poetry.get("dependencies", {}), poetry.get("dev-dependencies", {})]
    poetry_groups.extend(group.get("dependencies", {}) for group in poetry.get("group", {}).values())
    for packages in poetry_groups:
        for name, value in packages.items():
            version = value.get("version") if isinstance(value, dict) else value
            if name == "python" and version:
                m.runtime("python", version, source)
            else:
                m.dep("python", name, version, bool(version and EXACT.fullmatch(version)), source)
    for scripts in (project.get("scripts", {}), poetry.get("scripts", {})):
        for command, entry in scripts.items():
            if not isinstance(entry, (str, dict)):
                raise ValueError("Invalid Python script entry.")
            m.command(command, source)


def parse_python(m: Manifest, name: str, text: str, source: str) -> None:
    m.ecosystems.add("python")
    if name.startswith("requirements"):
        for raw in re.sub(r"\\\r?\n", " ", text).splitlines():
            line = raw.strip()
            if line.startswith("-"):
                m.findings.add(
                    (
                        "note",
                        "requirements-option",
                        f"Installer directives in {source} need manual review before rebuilding.",
                    )
                )
            elif line and not line.startswith("#"):
                _requirement(m, line, source)
        return
    data = document(text, toml=name != "Pipfile.lock")
    if name == "pyproject.toml":
        _pyproject(m, data, source)
    elif name == "Pipfile.lock":
        for group in ("default", "develop"):
            for package, spec in data.get(group, {}).items():
                version = spec.get("version", "")
                pinned = bool(re.fullmatch(r"==[^=* ,]+", version))
                hashes = [h[7:] for h in array(spec.get("hashes", [])) if h.startswith("sha256:")]
                m.dep(
                    "python", package, version.removeprefix("==") or None, pinned, source, hashes, locked=True
                )
    else:
        if "requires-python" in data:
            m.runtime("python", data["requires-python"], source)
        for item in array(data["package"]):
            origin = item.get("source", {})
            if name == "uv.lock" and (origin.get("editable") == "." or origin.get("virtual") == "."):
                continue
            version = item["version"]
            legacy = data.get("metadata", {}).get("files", {}).get(item["name"], [])
            artifacts = array(item.get("files", legacy)) + array(item.get("wheels", []))
            if "sdist" in item:
                artifacts.append(item["sdist"])
            hashes = [a["hash"][7:] for a in artifacts if a.get("hash", "").startswith("sha256:")]
            pinned = bool(EXACT.fullmatch(version))
            m.dep("python", item["name"], version, pinned, source, hashes, locked=True)
