"""Objects and their fragments: placing, reading, checking, repairing and deleting copies.

Copies and erasure coding share every line of this. A policy (k, n) keeps n fragments, any k of which rebuild
the object; plain copies are k = 1.
"""

from __future__ import annotations

import hashlib
import math
import shutil
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from afterlife.core import erasure
from afterlife.core.erasure import Policy

from .db import Asset, Check, Database, Deletion, Fragment, NodeState, Object, Version, now, stamp
from .ledger import Ledger, unrecovered
from .nodes import NodeRefused, Nodes, Unreachable

ABANDONED_AFTER = timedelta(hours=1)
DELETIONS_AT_ONCE = 100

Verdict = Literal["delete", "keep", "wait"]


class NotEnoughNodes(Exception):
    """Too few nodes took a copy for the write to be worth acknowledging."""


class Unrecoverable(Exception):
    """Fewer than k good fragments can be reached right now."""


@dataclass(frozen=True)
class Copy:
    """One fragment as the catalogue saw it at a moment in time."""

    id: int
    position: int
    node: str
    sha256: str
    size: int
    generation: int
    state: str


@dataclass(frozen=True)
class Finding:
    position: int
    node: str
    outcome: str
    expected: str
    actual: str | None


@dataclass(frozen=True)
class Repair:
    restored: list[dict[str, Any]]
    waiting: list[int]
    duration_ms: int


class Gate:
    """Many writers of copies, or one deleter, never both.

    A deletion checks that nothing refers to a copy and then removes it. A copy must not appear in between.
    """

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._storing = 0

    @contextmanager
    def storing(self) -> Iterator[None]:
        with self._condition:
            self._storing += 1
        try:
            yield
        finally:
            with self._condition:
                self._storing -= 1
                self._condition.notify_all()

    @contextmanager
    def deleting(self) -> Iterator[None]:
        with self._condition:
            self._condition.wait_for(lambda: self._storing == 0)
            yield


class Objects:
    def __init__(
        self, db: Database, nodes: Nodes, ledger: Ledger, scratch: Path, relocate_after: float
    ) -> None:
        self._db, self._nodes, self._ledger = db, nodes, ledger
        self._relocate_after = timedelta(seconds=relocate_after)
        self._scratch = scratch
        shutil.rmtree(scratch, ignore_errors=True)
        scratch.mkdir(parents=True, exist_ok=True)
        self._gate = Gate()
        self._locks: dict[str, tuple[threading.RLock, int]] = {}
        self._locks_guard = threading.Lock()
        self._draining = threading.Lock()

    @contextmanager
    def workspace(self) -> Iterator[Path]:
        with tempfile.TemporaryDirectory(dir=self._scratch, ignore_cleanup_errors=True) as folder:
            yield Path(folder)

    def storing(self) -> AbstractContextManager[None]:
        """Hold off deletions while something is being written to nodes."""
        return self._gate.storing()

    @contextmanager
    def locked(self, sha256: str) -> Iterator[None]:
        """Serialise everything that changes where one piece of content lives.

        Archive also locks asset IDs here. Take an asset before any content, and content in sorted order.
        """
        with self._locks_guard:
            lock, users = self._locks.get(sha256, (threading.RLock(), 0))
            self._locks[sha256] = (lock, users + 1)
        try:
            with lock:
                yield
        finally:
            with self._locks_guard:
                lock, users = self._locks[sha256]
                if users == 1:
                    del self._locks[sha256]
                else:
                    self._locks[sha256] = (lock, users - 1)

    # --- placement ----------------------------------------------------------------------------------

    def _up(self) -> set[str]:
        with self._db.read() as session:
            up = session.scalars(select(NodeState.name).where(NodeState.up))
            return {name for name in up if name in self._nodes}

    def place(self, sha256: str, count: int, up: set[str], used: Iterable[str] = ()) -> list[str]:
        """Choose nodes for an object: reachable first, then spread across zones, then by rendezvous hash.

        The hash gives every object its own stable order of nodes, so load spreads evenly and adding a node
        moves only the objects that belong on it.
        """
        taken = set(used)
        zones = Counter(node.zone for node in self._nodes if node.name in taken & up)
        remaining = [node for node in self._nodes if node.name not in taken]
        chosen = []
        while remaining and len(chosen) < count:
            best = min(
                remaining,
                key=lambda node: (
                    node.name not in up,
                    zones[node.zone],
                    hashlib.sha256(f"{sha256}/{node.name}".encode()).digest(),
                ),
            )
            remaining.remove(best)
            zones[best.zone] += 1
            chosen.append(best.name)
        return chosen

    # --- writing ------------------------------------------------------------------------------------

    def store(self, source: Path, sha256: str, size: int, policy: Policy) -> tuple[str, list[str]]:
        """Put an object on its nodes. Returns its ID and the nodes that confirmed a copy just now.

        The caller must hold locked(sha256) and then commit.

        The plan is saved before any bytes move. If the vault dies half way, the plan says what to clean up.
        """
        with self.workspace() as folder, self._gate.storing():
            fragments = erasure.encode(source, policy, folder)
            up = self._up()
            with self._db.write() as session:
                known = session.scalar(select(Object).filter_by(sha256=sha256, k=policy.k, n=policy.n))
                if known is None:
                    homes = self.place(sha256, policy.n, up)
                    known = Object(sha256=sha256, size=size, k=policy.k, n=policy.n)
                    known.fragments = [
                        Fragment(position=f.index, sha256=f.sha256, size=f.size, node=home)
                        for f, home in zip(fragments, homes, strict=True)
                    ]
                    session.add(known)
                    session.flush()
                object_id = known.id
                copies = [_copy(fragment) for fragment in known.fragments]

            # Content that is already here may have homes that are away. New content would not be sent there,
            # and nor is this, or a refusal would tell the uploader that someone else has the file.
            targets = {copy: copy.node for copy in copies}
            for copy in copies:
                if copy.node not in up:
                    spare = self.place(sha256, 1, up, targets.values())
                    if spare and spare[0] in up:
                        targets[copy] = spare[0]

            # Always offer every fragment, even if we believe it is there. A node that has it intact says so,
            # one that lost it is healed, and the uploader cannot tell from timing that the content was known.
            def send(copy: Copy) -> None:
                if targets[copy] not in up:
                    raise Unreachable(targets[copy])
                self._nodes[targets[copy]].put("blobs", copy.sha256, fragments[copy.position].path)

            results = self._nodes.each(send, copies)
            landed = [c for c, result in zip(copies, results, strict=True) if result is None]
            with self._db.write() as session:
                for copy in landed:
                    self._written(session, object_id, copy, targets[copy], ["upload"])
                for copy in copies:
                    if copy not in landed and copy.state == "pending":
                        self._settle(session, copy, "missing")
            needed = min(policy.n, policy.k + 1)
            if len(landed) < needed:
                raise NotEnoughNodes(f"{len(landed)} of the {needed} nodes needed could store this")
            return object_id, [targets[copy] for copy in landed]

    def _written(
        self, session: Session, object_id: str, copy: Copy, node: str, sources: list[str], **more: Any
    ) -> bool:
        """Record that a fragment has just been written to a node, which may not be where it was before.

        It gets a new generation, so that a check begun earlier cannot condemn what was just written. False if
        the catalogue has moved on since we looked.
        """
        if not self._settle(session, copy, "intact", node=node, generation=copy.generation + 1):
            return False
        about = {
            "object_id": object_id,
            "position": copy.position,
            "node": node,
            "sha256": copy.sha256,
            "sources": sources,
        }
        if node != copy.node:
            if session.get(NodeState, copy.node):
                session.add(Deletion(node=copy.node, kind="blobs", sha256=copy.sha256))
            self._ledger.append(session, "fragment.moved", previous_node=copy.node, **about, **more)
        elif copy.state in {"missing", "corrupt"}:
            self._ledger.append(session, "fragment.repaired", was=copy.state, **about, **more)
        return True

    @staticmethod
    def _settle(session: Session, copy: Copy, state: str, **values: Any) -> bool:
        """Record what is true of a fragment, unless it has been rewritten or moved since we looked."""
        result = session.execute(
            update(Fragment)
            .where(Fragment.id == copy.id, Fragment.generation == copy.generation)
            .values(state=state, checked_at=now(), **values)
        )
        return result.rowcount == 1

    # --- reading ------------------------------------------------------------------------------------

    def _copies(self, object_id: str) -> tuple[Object, list[Copy]]:
        with self._db.read() as session:
            found = session.get(Object, object_id)
            if found is None:
                raise Unrecoverable("this object is no longer held")
            return found, [_copy(fragment) for fragment in found.fragments]

    def read(self, object_id: str, expected: str, target: Path) -> list[str]:
        """Rebuild an object from whichever nodes can supply it. Returns the nodes used.

        Nothing is released until the whole object matches the digest its version was recorded with. The
        caller states that digest, so a catalogue that points at the wrong object is caught here too.
        """
        found, copies = self._copies(object_id)
        if found.sha256 != expected:
            raise Unrecoverable("the catalogue points at different content than this version recorded")
        with self.workspace() as folder:
            return self._assemble(found, copies, folder, target)

    def _assemble(self, found: Object, copies: list[Copy], folder: Path, target: Path) -> list[str]:
        policy = Policy(found.k, found.n)
        good = self._gather(found, copies, policy.k, folder)
        if len(good) < policy.k:
            raise Unrecoverable(f"{len(good)} of the {policy.k} fragments needed can be reached")
        pieces = {position: path for position, (_, path) in good.items()}
        if erasure.decode(pieces, policy, found.size, target) != found.sha256:
            raise Unrecoverable("the fragments match their digests but not the original")
        return sorted({copy.node for copy, _ in good.values()})

    def _gather(
        self, found: Object, copies: list[Copy], needed: int, folder: Path
    ) -> dict[int, tuple[Copy, Path]]:
        """Fetch fragments until enough positions match their digests, noting any that do not.

        The homes in the catalogue come first. If they fall short, try homes that did not answer the last
        poll, and then ask every node for every fragment: a copy left behind by a move, or put somewhere the
        catalogue never heard about, is as good as any other if its digest is right.
        """
        up = self._up()
        known = sorted(
            (copy for copy in copies if copy.node in self._nodes),
            key=lambda copy: (copy.state != "intact", copy.position),
        )
        tried = {(copy.sha256, copy.node) for copy in known}
        strays = {
            (copy.sha256, node.name): replace(copy, id=0, node=node.name)
            for copy in copies
            for node in self._nodes
            if (copy.sha256, node.name) not in tried
        }.values()
        good: dict[int, tuple[Copy, Path]] = {}

        def fetch(copy: Copy) -> tuple[str | None, Path]:
            path = folder / f"got-{copy.position}-{copy.node}"
            return self._nodes[copy.node].fetch("blobs", copy.sha256, copy.size, path), path

        def attempt(batch: list[Copy]) -> None:
            for copy, result in zip(batch, self._nodes.each(fetch, batch), strict=True):
                if isinstance(result, (Unreachable, NodeRefused)):
                    continue
                digest, path = result
                if digest == copy.sha256:
                    # Pieces of a repetitive file can be the same. One of them then stands for all.
                    for twin in copies:
                        if twin.sha256 == digest:
                            good.setdefault(twin.position, (copy, path))
                elif copy.id:
                    self._note(found.id, copy, "missing" if digest is None else "corrupt", digest, "vault")

        likely = [copy for copy in known if copy.node in up]
        while likely and len(good) < needed:
            batch, likely = likely[: needed - len(good)], likely[needed - len(good) :]
            attempt(batch)
        for last_resort in (
            [copy for copy in known if copy.node not in up],
            [copy for copy in strays if copy.node in up],
            [copy for copy in strays if copy.node not in up],
        ):
            if len(good) < needed:
                attempt(last_resort)
        return dict(list(good.items())[:needed])

    # --- checking -----------------------------------------------------------------------------------

    def verify(self, object_id: str) -> list[Finding]:
        """Fetch every fragment and hash it here, taking no node's word for anything."""
        found, copies = self._copies(object_id)

        def fetch(copy: Copy) -> str | None:
            if copy.node not in self._nodes:
                raise Unreachable(copy.node)
            return self._nodes[copy.node].fetch("blobs", copy.sha256, copy.size)

        results = self._nodes.each(fetch, copies)
        findings = []
        for copy, result in zip(copies, results, strict=True):
            if isinstance(result, (Unreachable, NodeRefused)):
                outcome, actual = "unreachable", None
            else:
                actual = result
                outcome = "missing" if result is None else "intact" if result == copy.sha256 else "corrupt"
            self._note(found.id, copy, outcome, actual, "vault")
            findings.append(Finding(copy.position, copy.node, outcome, copy.sha256, actual))
        return findings

    def audit(self, limit: int, older_than: str, node: str | None = None) -> Counter[str]:
        """Ask nodes to re-read the fragments that have gone longest without a check."""
        with self._db.read() as session:
            query = (
                select(Fragment)
                .join(NodeState, NodeState.name == Fragment.node)
                .join(Object)
                .where(NodeState.up, Object.committed, Fragment.state != "pending")
                .where((Fragment.checked_at < older_than) | Fragment.checked_at.is_(None))
                .order_by(Fragment.checked_at)
                .limit(limit)
            )
            if node:
                query = query.where(Fragment.node == node)
            due = [(fragment.object_id, _copy(fragment)) for fragment in session.scalars(query)]
        results = self._nodes.each(lambda item: self._nodes[item[1].node].audit("blobs", item[1].sha256), due)
        tally: Counter[str] = Counter()
        for (object_id, copy), result in zip(due, results, strict=True):
            if isinstance(result, (Unreachable, NodeRefused)):
                tally["unreachable"] += 1
                continue
            self._note(object_id, copy, result.outcome, result.sha256, "node")
            tally[result.outcome] += 1
        return tally

    def _note(self, object_id: str, copy: Copy, outcome: str, actual: str | None, method: str) -> None:
        """Keep the result of a check. Only a change for the worse goes in the ledger."""
        with self._db.write() as session:
            if session.get(Object, object_id) is None:
                return
            session.add(
                Check(
                    object_id=object_id,
                    position=copy.position,
                    node=copy.node,
                    method=method,
                    outcome=outcome,
                    sha256=actual,
                )
            )
            if outcome == "unreachable":
                return
            before = session.scalar(select(Fragment.state).where(Fragment.id == copy.id))
            if self._settle(session, copy, outcome) and outcome != "intact" and before == "intact":
                self._ledger.append(
                    session,
                    "fragment.damaged",
                    object_id=object_id,
                    position=copy.position,
                    node=copy.node,
                    found=outcome,
                    expected=copy.sha256,
                    actual=actual,
                )

    # --- repairing ----------------------------------------------------------------------------------

    def damaged(self) -> list[str]:
        """Objects that can be improved right now, those closest to being lost first."""
        with self._db.read() as session:
            states = {state.name: state for state in session.scalars(select(NodeState))}
            up = {name for name, state in states.items() if state.up and name in self._nodes}
            homes = session.scalars(select(Fragment.node).distinct())
            gone = {name for name in homes if self._gone_too_long(name, states)}
            suspects = session.scalars(
                select(Object)
                .where(Object.committed)
                .where(
                    Object.id.in_(
                        select(Fragment.object_id).where(
                            or_(
                                and_(Fragment.state != "intact", Fragment.node.in_(up)),
                                Fragment.node.in_(gone),
                            )
                        )
                    )
                )
                .options(selectinload(Object.fragments))
            )
            margin = {}
            for found in suspects:
                homes = {fragment.node for fragment in found.fragments}
                fixable = any(f.node in up and f.state != "intact" for f in found.fragments)
                # A fragment on a lost node can only be rebuilt if some other node is free to take it.
                if fixable or (homes & gone and up - homes):
                    good = sum(f.node in up and f.state == "intact" for f in found.fragments)
                    margin[found.id] = good - found.k
        return sorted(margin, key=lambda object_id: margin[object_id])

    def unreadable(self) -> int:
        """How many objects could not be read now, going by the last look at each fragment."""
        up = self._up()
        good = (
            select(Fragment.object_id, func.count().label("good"))
            .where(Fragment.state == "intact", Fragment.node.in_(up))
            .group_by(Fragment.object_id)
            .subquery()
        )
        with self._db.read() as session:
            query = (
                select(func.count())
                .select_from(Object)
                .outerjoin(good, good.c.object_id == Object.id)
                .where(Object.committed, func.coalesce(good.c.good, 0) < Object.k)
            )
            return session.scalar(query) or 0

    def _gone_too_long(self, name: str, states: dict[str, NodeState]) -> bool:
        """True for a node removed from the configuration, or silent for longer than the grace period."""
        state = states.get(name)
        return (
            name not in self._nodes
            or state is None
            or (not state.up and state.since <= stamp(datetime.now(UTC) - self._relocate_after))
        )

    def repair(self, object_id: str) -> Repair:
        """Restore missing and corrupt fragments from good ones, moving them if their node is gone."""
        started = time.perf_counter()
        with self._db.read() as session:
            sha256 = session.scalar(select(Object.sha256).where(Object.id == object_id))
        if sha256 is None:
            return Repair([], [], 0)
        with self.locked(sha256), self._gate.storing(), self.workspace() as folder:
            found, copies = self._copies(object_id)
            policy = Policy(found.k, found.n)
            rebuilt = folder / "rebuilt"
            sources = self._assemble(found, copies, folder, rebuilt)

            # Gathering may have found more damage, so look at the catalogue again.
            found, copies = self._copies(object_id)
            with self._db.read() as session:
                states = {state.name: state for state in session.scalars(select(NodeState))}
            up = {name for name, state in states.items() if state.up and name in self._nodes}
            occupied = {copy.node for copy in copies}
            plan: dict[Copy, str] = {}
            waiting = []
            for copy in copies:
                if copy.node in up:
                    if copy.state != "intact":
                        plan[copy] = copy.node
                    continue
                spare = self.place(found.sha256, 1, up, occupied)
                if self._gone_too_long(copy.node, states) and spare and spare[0] in up:
                    plan[copy] = spare[0]
                    occupied.add(spare[0])
                else:
                    waiting.append(copy.position)

            made = erasure.encode(rebuilt, policy, folder, only={copy.position for copy in plan})
            pieces = {fragment.index: fragment for fragment in made}

            def send(item: tuple[Copy, str]) -> None:
                copy, target = item
                piece = pieces[copy.position]
                if piece.sha256 != copy.sha256:
                    raise NodeRefused(0, "re-encoding did not reproduce the fragment", {})
                self._nodes[target].put("blobs", piece.sha256, piece.path)

            restored = []
            for (copy, target), result in zip(
                plan.items(), self._nodes.each(send, plan.items()), strict=True
            ):
                if result is not None:
                    waiting.append(copy.position)
                    continue
                elapsed = round((time.perf_counter() - started) * 1000)
                with self._db.write() as session:
                    if not self._written(session, object_id, copy, target, sources, duration_ms=elapsed):
                        continue
                moved_from = copy.node if target != copy.node else None
                restored.append({"position": copy.position, "node": target, "moved_from": moved_from})
        return Repair(restored, sorted(waiting), round((time.perf_counter() - started) * 1000))

    # --- deleting -----------------------------------------------------------------------------------

    def release(self, session: Session, object_id: str, asset_id: str | None = None) -> bool:
        """Forget an object if no version needs it any more, and queue its copies for deletion."""
        session.flush()
        if session.scalar(select(exists().where(Version.object_id == object_id))):
            return False
        doomed = session.get_one(Object, object_id)
        self.forget(session, "blobs", {fragment.sha256 for fragment in doomed.fragments}, asset_id)
        session.delete(doomed)
        return True

    def forget(self, session: Session, kind: str, digests: Iterable[str], asset_id: str | None) -> None:
        """Queue these files for deletion on every node that may ever have held one.

        That includes nodes the catalogue does not list as homes. A move or a crash can leave a copy where no
        record points, and a node that has been retired may come back.
        """
        nodes = {node.name for node in self._nodes} | set(session.scalars(select(NodeState.name)))
        for digest in sorted(digests):
            for node in sorted(nodes):
                session.add(Deletion(node=node, kind=kind, sha256=digest, asset_id=asset_id))

    def discard_abandoned(self) -> int:
        """Clean up after uploads that never finished."""
        cutoff = stamp(datetime.now(UTC) - ABANDONED_AFTER)
        with self._db.read() as session:
            stale = session.execute(
                select(Object.id, Object.sha256).where(~Object.committed, Object.created_at < cutoff)
            ).all()
        for object_id, sha256 in stale:
            with self.locked(sha256), self._db.write() as session:
                current = session.get(Object, object_id)
                if current is not None and not current.committed:
                    self.release(session, object_id)
        return len(stale)

    def process_deletions(self, seconds: float = math.inf) -> int:
        """Carry out queued deletions on every node that can be reached. Returns how many remain.

        Only one caller works at a time, because a finished request is removed by its ID and SQLite may give
        that ID out again. Someone who is waiting for an answer can say for how long to wait for a turn and to
        start new batches.
        """
        until = time.monotonic() + seconds
        if self._draining.acquire(timeout=seconds if seconds < threading.TIMEOUT_MAX else -1):
            try:
                up = self._up()
                with self._db.read() as session:
                    queue = [
                        item
                        for item in session.scalars(select(Deletion).order_by(Deletion.id))
                        if item.node in up and item.node in self._nodes
                    ]
                for start in range(0, len(queue), DELETIONS_AT_ONCE):
                    if time.monotonic() >= until:
                        break
                    self._delete_batch(queue[start : start + DELETIONS_AT_ONCE])
            finally:
                self._draining.release()
        with self._db.read() as session:
            return session.scalar(select(func.count()).select_from(Deletion)) or 0

    def _delete_batch(self, batch: list[Deletion]) -> None:
        with self._db.write():
            pass  # Fails if another vault has taken over. What to delete is then no longer ours to decide.
        with self._gate.deleting():
            verdicts = self._verdicts(batch)
            doomed = [item for item, verdict in verdicts if verdict == "delete"]
            results = self._nodes.each(lambda i: self._nodes[i.node].delete(i.kind, i.sha256), doomed)
        done = [item.id for item, verdict in verdicts if verdict == "keep"]
        for item, result in zip(doomed, results, strict=True):
            if not isinstance(result, (Unreachable, NodeRefused)):
                done.append(item.id)
        with self._db.write() as session:
            session.execute(delete(Deletion).where(Deletion.id.in_(done)))

    def _verdicts(self, batch: list[Deletion]) -> list[tuple[Deletion, Verdict]]:
        """Decide about each copy while nothing new can be stored."""
        manifests = {item.sha256 for item in batch if item.kind == "manifests"}
        with self._db.read() as session:
            used = Version.manifest_sha256.in_(manifests), Version.object_id.is_not(None)
            needed = set(session.scalars(select(Version.manifest_sha256).where(*used)))
            # A recovery may still be looking for the manifest of a live version. The catalogue does not list
            # that one as a user of its content, so nothing it needs may go until it is back.
            awaited: set[str] = set()
            if missing := unrecovered(session):
                withdrawn = set(session.scalars(select(Asset.id).where(Asset.withdrawn_at.is_not(None))))
                live = [entry["data"] for entry in missing if entry["asset"] not in withdrawn]
                awaited = {digest for data in live for digest in data["fragments"]}
        return [
            (item, "wait" if item.sha256 in awaited else self._may_delete(item))
            if item.kind == "blobs"
            else (item, "keep" if item.sha256 in needed else "delete")
            for item in batch
        ]

    def _may_delete(self, item: Deletion) -> Verdict:
        """Decide about one fragment.

        "keep" means the copy is in use where it is. "wait" means live content has the same bytes elsewhere
        but is not whole, so this copy might be the one that saves it.
        """
        with self._db.read() as session:
            users = session.scalars(
                select(Object)
                .where(Object.id.in_(select(Fragment.object_id).where(Fragment.sha256 == item.sha256)))
                .options(selectinload(Object.fragments))
            ).all()
        if any((f.node, f.sha256) == (item.node, item.sha256) for used in users for f in used.fragments):
            return "keep"
        up = self._up()
        if any(f.state != "intact" or f.node not in up for used in users for f in used.fragments):
            return "wait"
        # The catalogue may be behind, and a node may be wrong about itself. So fetch the copies that would
        # remain, and judge them here.
        remaining = [(used.id, _copy(f)) for used in users for f in used.fragments if f.sha256 == item.sha256]
        results = self._nodes.each(
            lambda one: self._nodes[one[1].node].fetch("blobs", item.sha256, one[1].size), remaining
        )
        whole = True
        for (object_id, copy), result in zip(remaining, results, strict=True):
            if isinstance(result, (Unreachable, NodeRefused)):
                whole = False
            elif result != item.sha256:
                whole = False
                self._note(object_id, copy, "missing" if result is None else "corrupt", result, "vault")
        return "delete" if whole else "wait"


def _copy(fragment: Fragment) -> Copy:
    return Copy(
        fragment.id,
        fragment.position,
        fragment.node,
        fragment.sha256,
        fragment.size,
        fragment.generation,
        fragment.state,
    )
