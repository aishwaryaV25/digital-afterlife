"""Translate a captured Python rebuild declaration into a hash-checked offline install."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ._archive import safe_path
from ._model import SHA256
from ._python import NAME

# Exact requirements supply the full closure. Following wheel metadata during installation
# would allow a direct URL dependency to bypass pip's index setting.
INSTALL = [
    "install",
    "--no-index",
    "--find-links",
    "vendor",
    "--require-hashes",
    "--only-binary=:all:",
    "--no-deps",
    "--no-cache-dir",
]
RUNTIME = re.compile(r"3\.[0-9]+(?:\.[0-9]+)?")
PIN = re.compile(rf"{NAME}(?:\[[\w,.-]+\])?\s*==\s*[A-Za-z0-9][A-Za-z0-9.!+_-]*")
MARKER = re.compile(r"""[A-Za-z0-9"' ().!<>=_*,|-]+""")
HASH_OPTION = re.compile(r"(?<=\s)--hash[= ]sha256:([a-fA-F0-9]{64})")


def _requirement(line: str) -> str:
    spec, *fields = HASH_OPTION.split(line)
    pin, semicolon, marker = spec.partition(";")
    if (
        not fields
        or not PIN.fullmatch(pin.strip())
        or (semicolon and not MARKER.fullmatch(marker.strip()))
        or any(rest.strip() for rest in fields[1::2])
    ):
        raise ValueError("Requirements must pin local packages with SHA-256 hashes.")
    return " ".join([spec.strip(), *("--hash=sha256:" + h for h in fields[::2])])


@dataclass(frozen=True)
class Recipe:
    folder: PurePosixPath
    version: str
    argv: list[str]
    requirements: str | None
    locked_lines: list[str]

    def requirements_path(self, project: Path, temp: Path) -> Path:
        lines = self.locked_lines
        if self.requirements:
            text = (project / self.requirements).read_text(encoding="utf-8-sig")
            lines = []
            for raw in re.sub(r"\\\r?\n", " ", text).splitlines():
                spec = re.split(r"(?<!\S)#", raw, maxsplit=1)[0].strip()
                if spec:
                    lines.append(_requirement(spec))
        # Pip reads encoding declarations and installer options itself. Give it only the
        # validated pins and hashes so its second parse cannot introduce a remote source.
        path = temp / "locked-requirements.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def containerfile(self, checked: str | None = None) -> str:
        """Name the file that requirements_path made, if it is in the build folder, to install just that."""
        install = f"python -I -m pip {' '.join(INSTALL)} -r "
        if checked:
            install += f"{checked} && rm {checked}"
        elif self.requirements:
            install += self.requirements
        else:
            install = "printf '%s\\n' " + shlex.join(self.locked_lines) + " | " + install + "/dev/stdin"
        return (
            f"FROM python:{self.version}-slim\nWORKDIR /project\nCOPY . .\n"
            f"RUN {install} && python -I -m pip check\n"
            f"USER 65532:65532\nCMD {json.dumps(self.argv, ensure_ascii=True)}\n"
        )


def _locked(env: dict, folder: PurePosixPath) -> list[str]:
    lines = []
    for d in env.get("dependencies", []):
        if d["ecosystem"] != "python" or PurePosixPath(d["source"]).parent != folder:
            continue
        hashes = " ".join("--hash=sha256:" + h for h in d["sha256"])
        line = f"{d['name']}=={d['version']} {hashes}"
        if not d["pinned"]:
            raise ValueError("Ship hashed requirements for the vendored wheels.")
        lines.append(_requirement(line))
    if not lines:
        raise ValueError("Archive hashed Python requirements or a lockfile with wheel hashes.")
    return lines


def recipe_for(env: dict) -> Recipe:
    spec = env.get("rebuild")
    if "python" not in env.get("ecosystems", []) or not isinstance(spec, dict):
        raise ValueError("The project must declare a Python rebuild command.")
    argv = spec.get("command")
    if (
        not isinstance(argv, list)
        or not argv
        or not argv[0]
        or not all(isinstance(a, str) and "\0" not in a for a in argv)
    ):
        raise ValueError("Invalid rebuild command.")
    if not SHA256.fullmatch(spec.get("expected_stdout_sha256", "")):
        raise ValueError("The rebuild needs a SHA-256 digest for expected stdout.")
    declarations = [
        safe_path(b["source"])
        for b in env.get("build", [])
        if PurePosixPath(b["source"]).name == "afterlife.toml"
    ]
    folder = PurePosixPath()
    if declarations:
        folder = min(declarations, key=lambda p: (len(p.parts), p.as_posix())).parent
    vendor = folder / "vendor"
    artifacts = (safe_path(v["path"]) for v in env["vendored"])
    if not any(p.parent == vendor and p.suffix == ".whl" for p in artifacts):
        raise ValueError("Archive the Python wheels in the project's vendor directory.")
    versions = (r for r in env["runtimes"] if r["name"] == "python" and RUNTIME.fullmatch(r["version"]))
    runtimes = sorted(
        versions,
        key=lambda r: (
            PurePosixPath(r["source"]).parent != folder,
            PurePosixPath(r["source"]).name != ".python-version",
            r["source"],
        ),
    )
    if not runtimes:
        raise ValueError("Record a concrete Python 3 version for the rebuild.")
    files = (safe_path(p) for p in env["project_files"])
    candidates = [
        p.name
        for p in files
        if p.parent == folder and re.fullmatch(r"requirements[A-Za-z0-9_.-]*\.txt", p.name)
    ]
    requirements = min(candidates, key=lambda p: (p != "requirements.txt", p), default=None)
    locked = [] if requirements else _locked(env, folder)
    return Recipe(folder, runtimes[0]["version"], argv, requirements, locked)
