"""Rebuilding archived software on request: a durable queue, one worker, and a report for every attempt.

The queue lives in the catalogue, so a request survives a restart. An attempt that was running when the vault
stopped is recorded as interrupted and never silently repeated: it runs somebody else's program.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from sqlalchemy import ColumnElement, select

from afterlife.core import canonical
from afterlife.environments._recipe import recipe_for
from afterlife.environments.rebuild import RebuildResult, Runner, Step, clean_up
from afterlife.environments.rebuild import rebuild as run_rebuild

from .archive import Archive, Rejected
from .config import Settings
from .db import Database, Event, Rebuild, User, Version, now
from .ledger import Ledger
from .members import Alone, Members
from .objects import Objects, Unrecoverable

log = logging.getLogger("afterlife.rebuilds")

UNFINISHED = ("queued", "running")
KEEP_TEXT = 64 << 10


class CannotRebuild(Rejected):
    """The message says what stands in the way."""


def runner_for(settings: Settings, sha256: str, environment: dict[str, Any] | None) -> Runner:
    """Decide how a version may be run, or raise CannotRebuild saying why it may not.

    A container is always preferred. Without one, only archives the operator named by digest are run.
    """
    if environment is None:
        raise CannotRebuild("No software project was found in this file.")
    try:
        recipe_for(environment)
    except (ValueError, KeyError, TypeError) as error:
        raise CannotRebuild(str(error)) from error
    if settings.rebuilds == "docker":
        return "docker"
    if sha256 in settings.trusted_rebuilds:
        return "venv"
    raise CannotRebuild("This vault does not run archived software. Its operator can turn on rebuilds.")


def describe(rebuild: Rebuild, who: str) -> dict[str, Any]:
    return {
        "id": rebuild.id,
        "asset": rebuild.asset_id,
        "version": rebuild.number,
        "state": rebuild.state,
        "runner": rebuild.runner,
        "requested_by": who,
        "requested_at": rebuild.requested_at,
        "started_at": rebuild.started_at,
        "finished_at": rebuild.finished_at,
        "steps": json.loads(rebuild.steps),
        "output": rebuild.output,
        "log": rebuild.log,
        "expected_sha256": rebuild.expected_sha256,
        "stdout_sha256": rebuild.stdout_sha256,
        "python_version": rebuild.python_version,
    }


class Rebuilds:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        ledger: Ledger,
        objects: Objects,
        archive: Archive,
        changed: Callable[[str], None] = lambda _topic: None,
        members: Members | None = None,
    ) -> None:
        self._members = members or Alone()
        self._settings, self._db, self._ledger = settings, db, ledger
        self._objects, self._archive, self._changed = objects, archive, changed
        self._wake, self._stopping = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None
        self._close_interrupted("The vault stopped while this was running.")

    # --- asking -------------------------------------------------------------------------------------

    def request(self, user: User, asset_id: str, number: int) -> str:
        """Queue a rebuild. Asking again while one is waiting or running gives back the same one."""
        with self._db.write() as session:
            asset = self._archive.get(session, user, asset_id, manage=True)
            version = self._archive.version(asset, number)
            if version.object_id is None:
                raise CannotRebuild("This asset was withdrawn, so its content is gone.")
            environment = canonical.decode(version.manifest)["environment"]
            runner = runner_for(self._settings, version.sha256, environment)
            waiting = session.scalar(
                select(Rebuild.id).where(
                    Rebuild.asset_id == asset_id, Rebuild.number == number, Rebuild.state.in_(UNFINISHED)
                )
            )
            if waiting:
                return waiting
            job = Rebuild(
                asset_id=asset_id,
                number=number,
                requested_by=user.id,
                runner=runner,
                expected_sha256=environment["rebuild"]["expected_stdout_sha256"],
            )
            session.add(job)
            session.flush()
            result = job.id
        self._wake.set()
        self._changed("rebuilds")
        return result

    # --- the worker ---------------------------------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="rebuilds", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Ends the program that is running, if any, so nothing is left behind when the vault exits."""
        self._stopping.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=30)

    def nudge(self) -> None:
        """Something may be waiting, perhaps since another vault was asked for it."""
        self._wake.set()

    def _run(self) -> None:
        while not self._stopping.is_set():
            self._wake.clear()
            try:
                while not self._stopping.is_set() and self.work():
                    pass
            except Exception:
                # A catalogue that is briefly unavailable must not end the worker.
                log.exception("the rebuild queue could not be read")
            self._wake.wait(self._settings.tick_seconds)

    def work(self) -> bool:
        """Carry out the oldest waiting rebuild. False if there was none."""
        # Each vault has one worker. One that is still marked as running here could not be finished.
        self._close_interrupted("The vault could not save how this ended.")
        with self._db.write() as session:
            job = session.scalar(
                select(Rebuild)
                .where(Rebuild.state == "queued", *self._able())
                .order_by(Rebuild.requested_at, Rebuild.id)
                .limit(1)
            )
            if job is None:
                return False
            job.state, job.started_at, job.vault = "running", now(), self._members.id
        self._changed("rebuilds")
        steps: list[Step] = []
        result: RebuildResult | None = None
        problem = ""

        def note(step: Step) -> None:
            steps.append(step)
            with self._db.write() as session:
                if (current := session.get(Rebuild, job.id)) and self._ours(current):
                    current.steps = json.dumps([asdict(step) for step in steps])
            self._changed("rebuilds")

        try:
            with self._objects.workspace() as folder:
                version, environment = self._retrieve(job, folder / "project", note)
                # Settings can change while a request waits. What is allowed now is what counts.
                runner = runner_for(self._settings, version.sha256, environment)
                result = run_rebuild(
                    folder / "project",
                    environment,
                    runner=runner,
                    timeout=self._settings.rebuild_timeout,
                    stop=_Wanted(self._stopping, lambda: self._still_wanted(job.id)),
                    on_step=note,
                    name=job.id,
                )
        except (CannotRebuild, Unrecoverable, _Mismatch) as error:
            problem = str(error)
        except Exception:
            log.exception("rebuild %s ended unexpectedly", job.id)
            problem = "The vault ran into a problem of its own. Its log says more."
        self._finish(job, result, problem)
        return True

    def _able(self) -> list[ColumnElement[bool]]:
        """Leave a rebuild that this vault cannot run to one that can. A single vault says why it cannot."""
        if not self._members.shared:
            return []
        can = ["docker"] if self._settings.rebuilds == "docker" else []
        if self._settings.trusted_rebuilds:
            can.append("venv")
        return [Rebuild.runner.in_(can)]

    def _ours(self, job: Rebuild) -> bool:
        """Not if the others took this vault for gone, and closed what it was running."""
        return job.state == "running" and job.vault == self._members.id

    def _retrieve(
        self, job: Rebuild, target: Path, note: Callable[[Step], None]
    ) -> tuple[Version, dict[str, Any]]:
        """Fetch the archive and its manifest, trusting neither until it matches what the ledger recorded."""
        with _timed("content", note):
            with self._db.read() as session:
                version = session.get(Version, (job.asset_id, job.number))
                if version is None or version.object_id is None:
                    raise CannotRebuild("This asset was withdrawn, so its content is gone.")
            self._objects.read(version.object_id, version.sha256, target)
        with _timed("manifest", note):
            with self._db.read() as session:
                entries = session.scalars(
                    select(Event.entry).where(Event.asset_id == job.asset_id, Event.type == "version.added")
                )
                recorded = [canonical.decode(entry)["data"] for entry in entries]
            mine = next((data for data in recorded if data["version"] == job.number), None)
            digest = hashlib.sha256(version.manifest).hexdigest()
            if mine is None or (mine["manifest_sha256"], mine["sha256"]) != (digest, version.sha256):
                raise _Mismatch("The manifest is not the one the ledger recorded when this was preserved.")
        return version, canonical.decode(version.manifest)["environment"]

    def _still_wanted(self, job_id: str) -> bool:
        with self._db.read() as session:
            job = session.get(Rebuild, job_id)
            return job is not None and self._ours(job)

    def _finish(self, job: Rebuild, result: RebuildResult | None, problem: str) -> None:
        outcome = result.outcome if result else "failed"
        if outcome != "reconstructed" and self._stopping.is_set():
            outcome = "interrupted"
        with self._db.write() as session:
            current = session.get(Rebuild, job.id)
            if current is None or not self._ours(current):
                # Withdrawn while it ran, or given up on. Nothing it printed may be kept.
                return
            current.state, current.finished_at = outcome, now()
            current.log = _storable(problem)
            if result:
                current.runner = result.runner
                current.output = _storable(result.stdout[:KEEP_TEXT])
                current.log = _storable(result.log[-KEEP_TEXT:])
                current.stdout_sha256 = result.stdout_sha256
                current.python_version = result.python_version
            self._record(session, current)
        self._changed("rebuilds")

    def _record(self, session: Any, job: Rebuild) -> None:
        self._ledger.append(
            session,
            "rebuild.finished",
            actor=job.requested_by,
            asset=job.asset_id,
            version=job.number,
            runner=job.runner,
            outcome=job.state,
            expected_sha256=job.expected_sha256,
            stdout_sha256=job.stdout_sha256,
        )

    def _close_interrupted(self, reason: str) -> None:
        with self._db.read() as session:
            stranded = session.scalars(select(Rebuild).where(Rebuild.state == "running")).all()
            living = self._members.living(session) if stranded else None
        if living is not None:
            others = living - {self._members.id}
            stranded = [job for job in stranded if job.vault not in others]
        for job in stranded:
            if job.runner == "docker":
                # Its container belongs to the Docker service, and does not stop with the vault.
                clean_up(job.id)
            with self._db.write() as session:
                current = session.get(Rebuild, job.id)
                if current is not None and current.state == "running":
                    current.state, current.finished_at, current.log = "interrupted", now(), reason
                    self._record(session, current)


def _storable(text: str) -> str:
    """PostgreSQL refuses NUL in text. The digest recorded beside this is of the original bytes."""
    return text.replace("\0", "\N{REPLACEMENT CHARACTER}")


class _Wanted(threading.Event):
    """Set when the vault stops, and also when the asset being rebuilt is withdrawn."""

    def __init__(self, stopping: threading.Event, wanted: Callable[[], bool]) -> None:
        super().__init__()
        self._stopping, self._wanted, self._asked = stopping, wanted, time.monotonic()

    def is_set(self) -> bool:
        if self._stopping.is_set() or super().is_set():
            return True
        # The runner asks ten times a second. The catalogue need not be.
        if time.monotonic() - self._asked > 0.5:
            self._asked = time.monotonic()
            if not self._wanted():
                self.set()
        return super().is_set()


class _Mismatch(Exception):
    """Stored evidence contradicts itself."""


@contextmanager
def _timed(name: str, note: Callable[[Step], None]) -> Iterator[None]:
    started = time.monotonic()
    try:
        yield
    except Exception as error:
        note(Step(name, False, int((time.monotonic() - started) * 1000), str(error)))
        raise
    note(Step(name, True, int((time.monotonic() - started) * 1000)))
