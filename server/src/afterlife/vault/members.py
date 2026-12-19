"""Who else is running this archive, and whose turn it is to look after it.

Several vaults can share one PostgreSQL catalogue. Each of them serves people, and one leads: it does the
background work. Leadership only avoids doing things twice. Nothing is safe because of it, because a vault can
freeze just after it has checked that it leads, and carry on after another has taken over. See
docs/design/multi-vault.md.

Each vault keeps one connection open for all of this. If that breaks, the vault stops writing until it has a
new one, so whatever the others concluded from its silence holds.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol

from sqlalchemy import delete, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from afterlife.only_one import AlreadyRunning

from .db import LEADER, Database, Member, new_id

log = logging.getLogger("afterlife.members")

CHANNEL = "afterlife"
BEAT = 1.0
"""How often a vault shows that it is alive, and tries to lead if nobody does."""
SEEN_EVERY = 5.0
"""How often it writes that down. The connection itself is what counts in between."""

# What vaults tell only each other. Everything else is for browsers as well.
NUDGE, KITS = "nudge", "kits"
PRIVATE = frozenset({NUDGE, KITS})


class Members(Protocol):
    id: str
    shared: bool
    listeners: list[Callable[[str], None]]

    @property
    def leads(self) -> bool: ...
    def living(self, session: Session) -> set[str] | None: ...
    def stand(self) -> None: ...
    def bury(self) -> None: ...
    def tell(self, topic: str) -> None: ...
    def listing(self) -> list[dict[str, Any]]: ...
    def stop(self) -> None: ...


class Alone:
    """The only vault there is, which therefore leads."""

    shared = False
    leads = True

    def __init__(self) -> None:
        self.id = new_id()
        self.listeners: list[Callable[[str], None]] = []

    def living(self, session: Session) -> set[str] | None:
        """None: whatever this process does not know about belongs to nobody."""
        return None

    def stand(self) -> None: ...

    def bury(self) -> None: ...

    def tell(self, topic: str) -> None: ...

    def listing(self) -> list[dict[str, Any]]:
        return []

    def stop(self) -> None: ...


class Shared:
    """One of several vaults on the same catalogue."""

    shared = True

    def __init__(self, db: Database, name: str, silent_after: float) -> None:
        self.id, self._name = new_id(), name
        self._db, self._silent_after = db, silent_after
        self.listeners: list[Callable[[str], None]] = []
        self._leads = self._stands = False
        self._connection: Any = None
        self._seen = 0.0
        self._stopping = threading.Event()
        # Before anything else can happen. Work of a vault that is not on the list counts as abandoned.
        self._enter()
        self._thread = threading.Thread(target=self._run, name="members", daemon=True)
        self._thread.start()

    @property
    def leads(self) -> bool:
        return self._leads

    def stand(self) -> None:
        """Be ready to lead from now on. A command that only looks something up never is."""
        self._stands = True
        self.tell("vaults")

    def stop(self) -> None:
        """Leave at once, so that nobody has to wait for this vault to seem dead."""
        self._stopping.set()
        self._thread.join(timeout=30)
        self._leads = False
        try:
            with self._db.write() as session:
                session.execute(delete(Member).where(Member.id == self.id))
            if self._stands:
                self.tell("vaults")
        except (SQLAlchemyError, AlreadyRunning):
            log.warning("could not sign off. The others will notice")

    # --- the one connection -------------------------------------------------------------------------

    def _run(self) -> None:
        while not self._stopping.is_set():
            try:
                self._beat()
            except (SQLAlchemyError, AlreadyRunning, OSError) as error:
                self._leads = False
                log.warning("no contact with the catalogue: %s", type(error).__name__)
                self._stopping.wait(BEAT)
            except Exception:
                self._leads = False
                log.exception("keeping in touch with the other vaults failed")
                self._stopping.wait(BEAT)

    def _beat(self) -> None:
        self._db.renew_claim()
        if self._db.held is not self._connection:
            self._leads = False
            self._enter()
            # Whatever the others said in the meantime was missed. This makes browsers look at everything.
            self._hear("hello")
        if time.monotonic() - self._seen >= SEEN_EVERY:
            self._sign()
        if self._stands and not self._leads:
            self._try_to_lead()
        self._listen()

    def _enter(self) -> None:
        connection = self._db.held
        connection.execute(text(f"LISTEN {CHANNEL}"))
        self._sign()
        self._connection = connection

    def _sign(self) -> None:
        """Say that this vault is alive, by the database's clock, so that theirs do not have to agree.

        Not through Database.write, where a writer that hangs would make every vault look dead.
        """
        self._db.held.execute(text(SIGN), {"id": self.id, "name": self._name})
        self._seen = time.monotonic()

    def _try_to_lead(self) -> None:
        held = self._db.held
        if not held.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": LEADER}):
            return
        held.execute(text("UPDATE vaults SET leads = (id = :id)"), {"id": self.id})
        self._leads = True
        log.info("%s leads now", self._name)
        self._hear(NUDGE)
        self._hear(KITS)
        self._db.notify(CHANNEL, json.dumps({"from": self.id, "topic": "vaults"}))
        self._hear("vaults")

    def _listen(self) -> None:
        # Returns after a beat, or sooner if the connection breaks.
        for note in self._db.held.connection.driver_connection.notifies(timeout=BEAT):
            try:
                said = json.loads(note.payload)
                sender, topic = said["from"], str(said["topic"])
            except (ValueError, KeyError, TypeError):
                continue
            if sender != self.id:
                self._hear(topic)
            if self._stopping.is_set():
                return

    def _hear(self, topic: str) -> None:
        for listener in list(self.listeners):
            try:
                listener(topic)
            except Exception:
                log.exception("what another vault said could not be passed on")

    # --- the others ---------------------------------------------------------------------------------

    def tell(self, topic: str) -> None:
        """Pass on that something changed. If it gets lost, others find out when they next look."""
        try:
            self._db.notify(CHANNEL, json.dumps({"from": self.id, "topic": topic}))
        except SQLAlchemyError:
            log.warning("the other vaults could not be told about %s", topic)

    def living(self, session: Session) -> set[str] | None:
        return set(session.scalars(select(Member.id)))

    def bury(self) -> None:
        """Take vaults that have been silent for too long off the list.

        One that was only slow puts itself back. What it was storing in the meantime is cleaned up, and it
        notices that before it records anything.
        """
        too_long = text(f"seen_at < {_ago()}").bindparams(seconds=self._silent_after)
        with self._db.write() as session:
            gone = session.execute(
                delete(Member).where(Member.id != self.id, too_long).returning(Member.name)
            ).all()
        for (name,) in gone:
            log.warning("%s has been silent for too long and counts as gone", name)
        if gone:
            self._hear("vaults")
            self.tell("vaults")

    def listing(self) -> list[dict[str, Any]]:
        with self._db.read() as session:
            members = session.scalars(select(Member).order_by(Member.name, Member.started_at)).all()
            silent = set(
                session.scalars(select(Member.id).where(text(f"seen_at < {_ago()}").bindparams(seconds=15)))
            )
        return [
            {
                "name": member.name,
                "started_at": member.started_at,
                "seen_at": member.seen_at,
                "leads": member.leads,
                "answering": member.id not in silent,
                "here": member.id == self.id,
            }
            for member in members
        ]


def _clock(moment: str) -> str:
    """The same form as db.stamp, so that both sort together."""
    return f"to_char(({moment}) AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24\\:MI\\:SS.MS\"Z\"')"


CLOCK = _clock("clock_timestamp()")
SIGN = f"""
    INSERT INTO vaults (id, name, started_at, seen_at, leads) VALUES (:id, :name, {CLOCK}, {CLOCK}, false)
    ON CONFLICT (id) DO UPDATE SET seen_at = {CLOCK}
"""  # noqa: S608


def _ago() -> str:
    return _clock("clock_timestamp() - make_interval(secs => :seconds)")
