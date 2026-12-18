"""Explicit runtime selectors, build entry points and rebuild declarations."""

from __future__ import annotations

import re
import shlex

from ._data import array, document
from ._model import SHA256, Manifest


def _container(m: Manifest, text: str, source: str) -> None:
    images: list[str] = []
    stages: set[str] = set()
    has_from = False
    for raw in re.sub(r"\\\r?\n", " ", text).splitlines():
        fields = raw.strip().split(None, 1)
        if not fields:
            continue
        directive = fields[0].upper()
        if directive == "FROM":
            has_from = True
            words = fields[1].split()
            if words and words[0].startswith("--platform="):
                words = words[1:]
            image = words[0]
            if image.lower() != "scratch" and image.lower() not in stages:
                images.append(image)
            if len(words) == 3 and words[1].upper() == "AS":
                stages.add(words[2].lower())
            elif len(words) != 1:
                raise ValueError("Invalid container stage.")
        elif directive in ("CMD", "ENTRYPOINT"):
            m.command(f"{directive} {fields[1]}", source)
    if not has_from:
        raise ValueError("Missing container stage.")
    pinned = all(re.search(r"@sha256:[0-9a-fA-F]{64}$", image) for image in images)
    m.containers.append({"path": source, "base_images": images, "pinned": pinned})
    if not pinned:
        m.risk("unpinned-base-image", f"A base image in {source} may change. Record its SHA-256 digest.")


def parse_project(m: Manifest, name: str, text: str, source: str) -> None:
    if name in ("Dockerfile", "Containerfile"):
        m.ecosystems.add("docker")
        _container(m, text, source)
    elif name == "afterlife.toml":
        spec = document(text, toml=True)["rebuild"]
        argv = array(spec["command"])
        digest = spec["expected_stdout_sha256"]
        if (
            not argv
            or not all(isinstance(a, str) and "\0" not in a for a in argv)
            or not argv[0]
            or not SHA256.fullmatch(digest)
        ):
            raise ValueError("Invalid rebuild declaration.")
        m.command(shlex.join(argv), source)
        if m.rebuild is None:
            m.rebuild = {"command": argv, "expected_stdout_sha256": digest.lower()}
    elif name == "Makefile":
        for raw in re.sub(r"\\\r?\n", " ", text).splitlines():
            if raw.startswith(("\t", "#")):
                continue
            targets, colon, prerequisites = raw.partition(":")
            if colon and not prerequisites.startswith("=") and re.fullmatch(r"[\w./ -]+", targets):
                for target in targets.split():
                    if not target.startswith((".", "-")):
                        m.command("make " + target, source)
    elif name == ".tool-versions":
        aliases = {"nodejs": "node", "golang": "go", "rustlang": "rust"}
        for line in text.splitlines():
            words = line.partition("#")[0].split()
            if not words:
                continue
            if len(words) < 2:
                raise ValueError("Missing tool version.")
            tool = aliases.get(words[0], words[0])
            m.ecosystems.add(tool)
            for version in words[1:]:
                m.runtime(tool, version, source)
    else:
        runtime = "node" if name in (".nvmrc", ".node-version") else "python"
        m.ecosystems.add(runtime)
        for line in text.splitlines():
            version = line.partition("#")[0].strip()
            if version:
                m.runtime(
                    runtime, version.removeprefix("python-") if name == "runtime.txt" else version, source
                )
        if not any(r["source"] == source for r in m.runtimes):
            raise ValueError("Missing runtime version.")
