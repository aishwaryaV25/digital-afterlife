"""Operator-only rebuilds. The venv runner gives NO isolation. Use it only for projects you already trust."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ._archive import ARCHIVE_ERRORS
from ._extract import extract
from ._process import run
from ._recipe import INSTALL, Recipe, recipe_for

Runner = Literal["docker", "venv"]
Outcome = Literal["reconstructed", "partial", "failed"]


@dataclass(frozen=True)
class Step:
    """One stage of a rebuild, and whether it did what it set out to do."""

    name: str
    ok: bool
    duration_ms: int
    detail: str = ""


@dataclass(frozen=True)
class RebuildResult:
    ok: bool
    runner: Runner
    stdout_sha256: str | None
    expected_sha256: str | None
    stdout: str
    log: str
    duration_ms: int
    python_version: str | None
    steps: list[Step] = field(default_factory=list)

    @property
    def outcome(self) -> Outcome:
        """Reconstructed only if the program printed what the record says. A started program is not enough."""
        if self.ok:
            return "reconstructed"
        return "partial" if any(s.name == "dependencies" and s.ok for s in self.steps) else "failed"


def plan(environment: dict) -> str:
    """Return the Containerfile to use with the rebuild declaration's directory as its context."""
    return recipe_for(environment).containerfile()


def _local_env(temp: Path) -> dict[str, str]:
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    env.update(
        PATH=os.defpath,
        TEMP=str(temp),
        TMP=str(temp),
        TMPDIR=str(temp),
        HOME=str(temp),
        PYTHONIOENCODING="utf-8",
        PYTHONUTF8="1",
        PYTHONNOUSERSITE="1",
        PIP_CONFIG_FILE=os.devnull,
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        PIP_NO_INPUT="1",
    )
    return env


class _Session:
    def __init__(
        self, timeout: int, stop: threading.Event | None = None, on_step: Callable[[Step], None] | None = None
    ) -> None:
        self.deadline = time.monotonic() + timeout
        self.stop, self.on_step = stop, on_step
        self.steps: list[Step] = []
        self.log: list[str] = []
        self.folder = ""
        self.stdout: bytes | None = None
        self.version: str | None = None

    def clean(self, text: str) -> str:
        """Leave out where on the operator's computer this ran. Readers of a report have no use for it."""
        return text.replace(self.folder, "<work>") if self.folder else text

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        started = time.monotonic()

        def finish(ok: bool, detail: str = "") -> None:
            step = Step(name, ok, int((time.monotonic() - started) * 1000), self.clean(detail))
            self.steps.append(step)
            if self.on_step:
                self.on_step(step)

        try:
            yield
        except Exception as error:
            finish(False, str(error))
            raise
        finish(True)

    @property
    def digest(self) -> str | None:
        return hashlib.sha256(self.stdout).hexdigest() if self.stdout is not None else None

    def call(self, args: list[str], cwd: Path, env: dict[str, str], *, program: bool = False) -> bytes:
        code, output, errors = run(args, cwd=cwd, env=env, deadline=self.deadline, stop=self.stop)
        if program:
            self.stdout = output
        elif output:
            self.log.append(output.decode("utf-8", "replace").rstrip())
        if errors:
            self.log.append(errors.decode("utf-8", "replace").rstrip())
        if code:
            raise ValueError(f"{Path(args[0]).name} exited with status {code}.")
        return output


def _venv(session: _Session, recipe: Recipe, project: Path, temp: Path, requirements: Path) -> None:
    env = _local_env(temp)
    venv = temp / "venv"
    scripts = venv / ("Scripts" if os.name == "nt" else "bin")
    python = scripts / ("python.exe" if os.name == "nt" else "python")
    # Installing a second pip takes most of a rebuild's time, so use the one that came with this Python.
    borrowed = importlib.util.find_spec("pip") is not None
    pip = (
        [sys.executable, "-I", "-m", "pip", "--python", str(python)]
        if borrowed
        else [str(python), "-I", "-m", "pip"]
    )
    with session.step("runtime"):
        bare = ["--without-pip"] if borrowed else []
        session.call([sys.executable, "-I", "-m", "venv", *bare, str(venv)], temp, env)
        env.update(PATH=f"{scripts}{os.pathsep}{env['PATH']}", VIRTUAL_ENV=str(venv))
        said = session.call([str(python), "-I", "--version"], temp, env)
        session.version = said.decode().strip().split()[-1]
        if session.version != recipe.version and not session.version.startswith(recipe.version + "."):
            raise ValueError(f"Python {session.version} does not match the requested {recipe.version}.")
    with session.step("dependencies"):
        session.call([*pip, *INSTALL, "-r", str(requirements)], project, env)
        session.call([*pip, "check"], project, env)
    with session.step("program"):
        program, *args = recipe.argv
        known = program in ("python", "python3")
        executable = str(python) if known else shutil.which(program, path=env["PATH"])
        if not executable:
            raise ValueError(f"Cannot find rebuild executable {program}.")
        session.call([executable, *args], project, env, program=True)
        if os.name == "nt":
            # Windows ends the lines that Python prints differently. In a container nothing is changed.
            session.stdout = (session.stdout or b"").replace(b"\r\n", b"\n")


def _remove(docker: str, image: str, folder: Path | None = None) -> list[str]:
    """Remove a rebuild's container and image. Returns what went wrong. Not finding them is fine."""
    problems = []
    for command in (["rm", "--force", image], ["image", "rm", "--force", image]):
        try:
            code, _, error = run(
                [docker, *command],
                cwd=folder or Path.cwd(),
                env=dict(os.environ),
                deadline=time.monotonic() + 10,
            )
            if code and b"no such" not in error.lower():
                problems.append(error.decode("utf-8", "replace").rstrip())
        except (OSError, ValueError) as error:
            problems.append(str(error))
    return problems


def _image(name: str) -> str:
    return "afterlife-rebuild-" + name


def clean_up(name: str) -> None:
    """End what a named Docker rebuild left running when the process that started it died."""
    if docker := shutil.which("docker"):
        _remove(docker, _image(name))


def _docker(
    session: _Session, recipe: Recipe, project: Path, temp: Path, requirements: Path, name: str
) -> None:
    # The operator's Docker client may need its normal socket, context and credentials.
    # Only the generated Containerfile and project directory go into the build.
    env = dict(os.environ)
    image = _image(name)
    base = f"python:{recipe.version}-slim"
    with session.step("runtime"):
        docker = shutil.which("docker")
        if not docker:
            raise ValueError("Cannot find the Docker client.")
        session.call([docker, "image", "inspect", "--format", "{{.Id}}", base], temp, env)
    # Pip must read exactly what was checked, and not the project's own file a second time.
    checked = f"afterlife-{uuid.uuid4().hex}.txt"
    shutil.copy(requirements, project / checked)
    file = temp / "Containerfile"
    file.write_text(recipe.containerfile(checked), encoding="utf-8")
    # Takes the place of a .dockerignore in the project, which could leave parts of the archive out.
    (temp / "Containerfile.dockerignore").write_text("# Nothing is left out.\n", encoding="utf-8")
    flags = [
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--memory=512m",
        "--pids-limit=128",
    ]
    try:
        build = ["build", "--pull=false", "--network=none", "-f", str(file), "-t", image, str(project)]
        with session.step("dependencies"):
            session.call([docker, *build], temp, env)
        version = session.call(
            [
                docker,
                "run",
                "--rm",
                "--name",
                image,
                *flags,
                "--entrypoint",
                "python",
                image,
                "-I",
                "-S",
                "--version",
            ],
            temp,
            env,
        )
        session.version = version.decode().strip().split()[-1]
        with session.step("program"):
            session.call([docker, "run", "--rm", "--name", image, *flags, image], temp, env, program=True)
    finally:
        # Killing a timed-out client does not remove a container running in the daemon.
        problems = _remove(docker, image, temp)
        session.log.extend(problems)
    if problems:
        raise ValueError("Docker rebuild cleanup failed.")


def rebuild(
    archive: Path,
    environment: dict,
    *,
    runner: Runner,
    timeout: int = 300,
    stop: threading.Event | None = None,
    on_step: Callable[[Step], None] | None = None,
    name: str | None = None,
) -> RebuildResult:
    """Run the operator's rebuild. A venv gives NO isolation. Use it only for projects you already trust.

    A caller that may die half way gives a name, and calls clean_up with it when it is back.
    """
    start = time.monotonic()
    session = _Session(timeout, stop, on_step)
    declaration = environment.get("rebuild")
    expected = declaration.get("expected_stdout_sha256") if isinstance(declaration, dict) else None
    ok = False
    try:
        with session.step("recipe"):
            recipe = recipe_for(environment)
        # A file that a virus scanner still holds open must not turn a good rebuild into a failed one.
        with tempfile.TemporaryDirectory(prefix="afterlife-rebuild-", ignore_cleanup_errors=True) as work:
            temp, session.folder = Path(work), work
            with session.step("unpack"):
                project = extract(archive, temp / "source").joinpath(*recipe.folder.parts)
                requirements = recipe.requirements_path(project, temp)
            if runner == "venv":
                _venv(session, recipe, project, temp, requirements)
            elif runner == "docker":
                _docker(session, recipe, project, temp, requirements, name or uuid.uuid4().hex)
            else:
                raise ValueError("Unknown rebuild runner.")
        with session.step("output"):
            if session.digest != expected:
                raise ValueError("The program's stdout differs from the recorded SHA-256.")
        ok = True
    except (*ARCHIVE_ERRORS, RuntimeError, TypeError, KeyError, OverflowError) as error:
        session.log.append(str(error))
    return RebuildResult(
        ok,
        runner,
        session.digest,
        expected,
        (session.stdout or b"").decode("utf-8", "replace"),
        session.clean("\n".join(session.log)),
        int((time.monotonic() - start) * 1000),
        session.version,
        session.steps,
    )
