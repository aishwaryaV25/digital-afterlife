"""The background work that keeps copies alive: watch nodes, audit copies, repair damage, witness history."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update

from .archive import Archive
from .config import Settings
from .db import (
    AccountRequest,
    Attempt,
    Check,
    Database,
    Fragment,
    NodeState,
    fact,
    now,
    stamp,
    state_fact,
)
from .ledger import Ledger
from .members import NUDGE, Alone, Members
from .nodes import Health, NodeRefused, Nodes, Unreachable
from .objects import Objects, Superseded, Unrecoverable
from .requests import oldest

log = logging.getLogger("afterlife.monitor")

KEEP_CHECKS = timedelta(days=30)
# Longer than any client goes on trying.
KEEP_ATTEMPTS = timedelta(days=7)
EPOCH = "0000"


class Monitor:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        nodes: Nodes,
        ledger: Ledger,
        objects: Objects,
        archive: Archive,
        changed: Callable[[str], None] = lambda _topic: None,
        on_return: Callable[[], None] = lambda: None,
        members: Members | None = None,
        also: Callable[[], None] = lambda: None,
    ) -> None:
        self._settings, self._db, self._nodes = settings, db, nodes
        self._ledger, self._objects, self._archive, self._changed = ledger, objects, archive, changed
        self._on_return, self._also = on_return, also
        self._members = members or Alone()
        self._wake = threading.Event()
        self._stopping = False
        self._working = threading.Lock()
        self._thread: threading.Thread | None = None
        self._next_sweep = 0.0
        self.last_run: dict[str, Any] | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=30)

    def nudge(self) -> None:
        """Ask for a round soon, for example after a read came across a bad copy."""
        if self._members.leads:
            self._wake.set()
        else:
            self._members.tell(NUDGE)

    def _run(self) -> None:
        while not self._stopping:
            self._wake.clear()
            try:
                if self._members.leads:
                    self.tick()
            except Exception:
                # One bad round must not end monitoring.
                log.exception("monitoring round failed")
            self._wake.wait(self._settings.tick_seconds)

    def tick(self, *, check_everything: bool = False) -> dict[str, Any]:
        """One full round. Also what the Check now button runs."""
        with self._working:
            started = time.perf_counter()
            if self._members.shared:
                self._members.bury()
            else:
                self._db.renew_claim()
            self.poll_nodes()
            try:
                self._also()
            except Exception:
                # Whatever is wrong there, damaged copies still have to be found and repaired.
                log.exception("passing files on failed")
            checked = self._objects.audit(*self._due(check_everything))
            repaired = self._repair_all()
            self._objects.discard_abandoned()
            self._archive.spread_manifests(None if check_everything else self._per_round)
            if check_everything or time.monotonic() >= self._next_sweep:
                # Not only when a node returns, because the first try may have failed, and because an asset
                # can be withdrawn while some of its versions are still missing.
                self._on_return()
                self._objects.reopen_returned()
                self._next_sweep = time.monotonic() + self._settings.audit_every_seconds
            remaining = self._objects.process_deletions()
            self._forget()
            self._ledger.publish()
            result = {
                "at": now(),
                "checked": checked["intact"] + checked["corrupt"] + checked["missing"],
                "unanswered": checked["unreachable"],
                "damaged": checked["corrupt"] + checked["missing"],
                "repaired": repaired,
                "unrecoverable": self._objects.unreadable(),
                "deletions_waiting": remaining,
                "duration_ms": round((time.perf_counter() - started) * 1000),
            }
            self.last_run = result
            if self._members.shared:
                with self._db.write() as session:
                    state_fact(session, "last_round", json.dumps(result))
        self._changed("monitor")
        return result

    def last_round(self) -> dict[str, Any] | None:
        """The newest round of any vault."""
        if not self._members.shared:
            return self.last_run
        with self._db.read() as session:
            kept = fact(session, "last_round")
        return json.loads(kept) if kept else None

    def _due(self, everything: bool) -> tuple[int, str]:
        """How many fragments to check this round, and how old a check has to be to count as due."""
        if everything:
            return 1_000_000, "9999"
        with self._db.read() as session:
            total = session.scalar(select(func.count()).select_from(Fragment)) or 0
        interval = timedelta(seconds=self._settings.audit_every_seconds)
        return self._per_round(total), stamp(datetime.now(UTC) - interval)

    def _per_round(self, total: int) -> int:
        """Spread work over the audit interval, with room to catch up after a pause."""
        return max(20, round(2 * total * self._settings.tick_seconds / self._settings.audit_every_seconds))

    def _repair_all(self) -> int:
        repaired = 0
        for object_id in self._objects.damaged():
            try:
                repaired += len(self._objects.repair(object_id).restored)
            except (Unrecoverable, Superseded) as reason:
                log.warning("object %s cannot be repaired yet: %s", object_id, reason)
        return repaired

    def _forget(self) -> None:
        """Damage stays on record in the ledger. Routine good results do not need to be kept for ever, and
        what a visitor wrote goes when their request has run out."""
        with self._db.write() as session:
            session.execute(delete(Check).where(Check.at < stamp(datetime.now(UTC) - KEEP_CHECKS)))
            session.execute(delete(Attempt).where(Attempt.at < stamp(datetime.now(UTC) - KEEP_ATTEMPTS)))
            session.execute(delete(AccountRequest).where(AccountRequest.created_at <= oldest()))

    # --- nodes --------------------------------------------------------------------------------------

    def poll_nodes(self) -> None:
        """Find out which nodes answer. One that comes back has everything checked before it is trusted."""
        names = [node.name for node in self._nodes]
        with self._db.write() as session:
            self._ledger.note_witnesses(session)
            # A node taken out of the configuration cannot answer, whatever was last known about it.
            session.execute(
                update(NodeState)
                .where(NodeState.name.not_in(names), NodeState.up)
                .values(up=False, since=now())
            )
        with self._db.read() as session:
            before = {state.name: state.witnessed for state in session.scalars(select(NodeState))}
        results = self._nodes.each(lambda name: self._nodes[name].health(), names)
        returned = [
            name
            for name, result in zip(names, results, strict=True)
            if self._record(
                name, None if isinstance(result, (Unreachable, NodeRefused)) else result, before.get(name)
            )
        ]
        for name in returned:
            self._objects.audit(1_000_000, "9999", node=name)
        if returned:
            self._on_return()

    def _record(self, name: str, health: Health | None, witnessed: int | None = None) -> bool:
        """Store what a node said. True if it has just come back.

        `witnessed` is how far it was known to have come before it was asked. If it has signed more since,
        what it said about its history is out of date.
        """
        with self._db.write() as session:
            state = session.get(NodeState, name)
            first_contact = state is None or state.verifier is None
            if state is None:
                state = NodeState(name=name, up=False, since=now())
                session.add(state)
                session.flush()
            if health is not None and state.verifier and health.verifier != state.verifier:
                # Same address, different key: a replaced disk or an impostor. Either way, not the same node.
                state.complaint = "this node's signing key changed since it joined"
                health = None
            was_up = state.up
            if health is None:
                if was_up:
                    state.up, state.since = False, now()
                    self._ledger.append(session, "node.lost", node=name)
                    self._changed("nodes")
                return False
            state.last_seen = now()
            state.blobs, state.bytes = health.blobs, health.bytes
            state.disk_free, state.disk_total = health.disk_free, health.disk_total
            moved_on = witnessed is not None and state.witnessed != witnessed
            if health.ledger_size < state.witnessed and not moved_on:
                # It lost part of its ledger. Offer it again from where it really is.
                state.witnessed = health.ledger_size
            if first_contact:
                state.verifier = health.verifier
                self._ledger.append(
                    session, "node.joined", node=name, zone=self._nodes[name].zone, key=health.verifier
                )
            if not was_up:
                state.up, state.since = True, now()
                if not first_contact:
                    self._ledger.append(session, "node.returned", node=name)
                self._changed("nodes")
            return not was_up and not first_contact
