"""The catalogue: tables, the engine, and the one-writer rule."""

from __future__ import annotations

import secrets
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Connection,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    text,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from afterlife.only_one import AlreadyRunning, OnlyOne

_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"


def stamp(moment: datetime) -> str:
    """UTC, to the millisecond, in a form that sorts correctly as text."""
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def now() -> str:
    return stamp(datetime.now(UTC))


def new_id() -> str:
    """80 random bits, written so a person can read it aloud: 7k3f-q9xw-m2ta-p4re."""
    letters = [secrets.choice(_ALPHABET) for _ in range(16)]
    return "-".join("".join(letters[i : i + 4]) for i in range(0, 16, 4))


class Base(DeclarativeBase):
    pass


Digest = String(64)
Id = String(19)
Time = String(24)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(Id, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    role: Mapped[str] = mapped_column(String(16))
    key_sha256: Mapped[str] = mapped_column(Digest, unique=True)
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[str] = mapped_column(Time, default=now)

    __table_args__ = (CheckConstraint("role IN ('admin', 'archivist', 'reader')", name="known_role"),)


class AccountRequest(Base):
    """Someone who asked for an account. Deleted once an admin answers, or after waiting too long."""

    __tablename__ = "account_requests"

    id: Mapped[str] = mapped_column(Id, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(80))
    note: Mapped[str] = mapped_column(String(500), default="")
    key_sha256: Mapped[str] = mapped_column(Digest, unique=True)
    created_at: Mapped[str] = mapped_column(Time, default=now, index=True)


class LoginSession(Base):
    __tablename__ = "sessions"

    token_sha256: Mapped[str] = mapped_column(Digest, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[str] = mapped_column(Time)


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[str] = mapped_column(Id, primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    k: Mapped[int]
    n: Mapped[int]
    created_at: Mapped[str] = mapped_column(Time, default=now, index=True)
    withdrawn_at: Mapped[str | None] = mapped_column(Time)

    owner: Mapped[User] = relationship()
    versions: Mapped[list[Version]] = relationship(order_by="Version.number", back_populates="asset")
    grants: Mapped[list[Grant]] = relationship(cascade="all, delete-orphan")


class Grant(Base):
    """Permission for one person to read one asset. Nothing is shared without one."""

    __tablename__ = "grants"

    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)

    user: Mapped[User] = relationship()


class Object(Base):
    """One sequence of bytes under one policy. Versions with identical content share it."""

    __tablename__ = "objects"

    id: Mapped[str] = mapped_column(Id, primary_key=True, default=new_id)
    sha256: Mapped[str] = mapped_column(Digest, index=True)
    size: Mapped[int] = mapped_column(BigInteger)
    k: Mapped[int]
    n: Mapped[int]
    # False until a version refers to it, so an upload that crashed can be found and cleaned up.
    committed: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[str] = mapped_column(Time, default=now)

    fragments: Mapped[list[Fragment]] = relationship(
        order_by="Fragment.position", cascade="all, delete-orphan", back_populates="object"
    )

    __table_args__ = (UniqueConstraint("sha256", "k", "n", name="one_object_per_policy"),)


class Version(Base):
    __tablename__ = "versions"

    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    object_id: Mapped[str | None] = mapped_column(ForeignKey("objects.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(Digest, index=True)
    media_type: Mapped[str] = mapped_column(String(200))
    format_name: Mapped[str] = mapped_column(String(200))
    puid: Mapped[str | None] = mapped_column(String(32))
    risk: Mapped[str | None] = mapped_column(String(16))
    manifest: Mapped[bytes] = mapped_column(LargeBinary)
    manifest_sha256: Mapped[str] = mapped_column(Digest, unique=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(19))
    created_at: Mapped[str] = mapped_column(Time, default=now)

    asset: Mapped[Asset] = relationship(back_populates="versions")
    object: Mapped[Object | None] = relationship()


class Fragment(Base):
    """Where one fragment should be, and what was last known about it."""

    __tablename__ = "fragments"

    id: Mapped[int] = mapped_column(primary_key=True)
    object_id: Mapped[str] = mapped_column(ForeignKey("objects.id", ondelete="CASCADE"))
    position: Mapped[int]
    sha256: Mapped[str] = mapped_column(Digest)
    size: Mapped[int] = mapped_column(BigInteger)
    node: Mapped[str] = mapped_column(String(63))
    state: Mapped[str] = mapped_column(String(8), default="pending")
    # Rises whenever the fragment is rewritten or moved, so a slow check cannot report on its successor.
    generation: Mapped[int] = mapped_column(default=0)
    checked_at: Mapped[str | None] = mapped_column(Time, index=True)

    object: Mapped[Object] = relationship(back_populates="fragments")

    __table_args__ = (
        UniqueConstraint("object_id", "position", name="one_fragment_per_position"),
        UniqueConstraint("object_id", "node", name="one_fragment_per_node"),
        Index("fragments_by_copy", "node", "sha256"),
        CheckConstraint("state IN ('pending', 'intact', 'corrupt', 'missing')", name="known_state"),
    )


class Check(Base):
    """One look at one fragment."""

    __tablename__ = "checks"

    id: Mapped[int] = mapped_column(primary_key=True)
    object_id: Mapped[str] = mapped_column(ForeignKey("objects.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]
    node: Mapped[str] = mapped_column(String(63))
    at: Mapped[str] = mapped_column(Time, default=now, index=True)
    # "node": the node re-read its own disk. "vault": the vault fetched the bytes and hashed them itself.
    method: Mapped[str] = mapped_column(String(8))
    outcome: Mapped[str] = mapped_column(String(12))
    sha256: Mapped[str | None] = mapped_column(Digest)


class Reservation(Base):
    """A copy that an upload or a repair is about to write, or has written and not yet recorded.

    Saved before any bytes move, so that nobody deletes the copy in between. A job gives up its reservations
    in the transaction that records its result.
    """

    __tablename__ = "reservations"

    job: Mapped[str] = mapped_column(Id, primary_key=True)
    node: Mapped[str] = mapped_column(String(63), primary_key=True)
    sha256: Mapped[str] = mapped_column(Digest, primary_key=True)
    object_id: Mapped[str] = mapped_column(Id, index=True)

    __table_args__ = (Index("reservations_by_copy", "node", "sha256"),)


class Deletion(Base):
    """A copy that should not exist.

    Kept after its node has confirmed. A request that was delayed, or a node restored from a backup, can bring
    the file back, and this is what says that it has to go again.
    """

    __tablename__ = "deletions"

    id: Mapped[int] = mapped_column(primary_key=True)
    node: Mapped[str] = mapped_column(String(63), index=True)
    kind: Mapped[str] = mapped_column(String(12))
    sha256: Mapped[str] = mapped_column(Digest)
    asset_id: Mapped[str | None] = mapped_column(Id, index=True)
    requested_at: Mapped[str] = mapped_column(Time, default=now)
    done_at: Mapped[str | None] = mapped_column(Time, index=True)


class Rebuild(Base):
    """One attempt to bring archived software back to life. Withdrawing the asset deletes these."""

    __tablename__ = "rebuilds"

    id: Mapped[str] = mapped_column(Id, primary_key=True, default=new_id)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), index=True)
    number: Mapped[int]
    requested_by: Mapped[str] = mapped_column(Id)
    requested_at: Mapped[str] = mapped_column(Time, default=now, index=True)
    runner: Mapped[str] = mapped_column(String(8))
    state: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    started_at: Mapped[str | None] = mapped_column(Time)
    finished_at: Mapped[str | None] = mapped_column(Time)
    steps: Mapped[str] = mapped_column(Text, default="[]")
    output: Mapped[str] = mapped_column(Text, default="")
    log: Mapped[str] = mapped_column(Text, default="")
    expected_sha256: Mapped[str | None] = mapped_column(Digest)
    stdout_sha256: Mapped[str | None] = mapped_column(Digest)
    python_version: Mapped[str | None] = mapped_column(String(32))

    __table_args__ = (
        CheckConstraint(
            "state IN ('queued', 'running', 'reconstructed', 'partial', 'failed', 'interrupted')",
            name="known_rebuild_state",
        ),
    )


class NodeState(Base):
    __tablename__ = "node_state"

    name: Mapped[str] = mapped_column(String(63), primary_key=True)
    up: Mapped[bool] = mapped_column(default=False)
    since: Mapped[str] = mapped_column(Time, default=now)
    last_seen: Mapped[str | None] = mapped_column(Time)
    verifier: Mapped[str | None] = mapped_column(String(200))
    witnessed: Mapped[int] = mapped_column(default=0)
    complaint: Mapped[str | None] = mapped_column(Text)
    blobs: Mapped[int] = mapped_column(default=0)
    bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    disk_free: Mapped[int] = mapped_column(BigInteger, default=0)
    disk_total: Mapped[int] = mapped_column(BigInteger, default=0)


class Event(Base):
    """The ledger. `entry` is the exact canonical JSON that was hashed; the rest is for lookups."""

    __tablename__ = "events"

    seq: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    entry: Mapped[bytes] = mapped_column(LargeBinary)
    leaf: Mapped[str] = mapped_column(Digest)
    type: Mapped[str] = mapped_column(String(32), index=True)
    at: Mapped[str] = mapped_column(Time)
    asset_id: Mapped[str | None] = mapped_column(Id, index=True)
    object_id: Mapped[str | None] = mapped_column(Id, index=True)


class Head(Base):
    """A signed tree head and the cosignatures collected for it."""

    __tablename__ = "heads"

    size: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    text: Mapped[str] = mapped_column(Text)
    witnesses: Mapped[int] = mapped_column(default=0)
    at: Mapped[str] = mapped_column(Time, default=now)


# Identify this program among the users of a PostgreSQL server's advisory locks. The vault that owns the
# catalogue holds CLAIM. Every transaction that writes shares WRITING while it runs.
CLAIM = int.from_bytes(b"dapvault", "big") >> 1
WRITING = CLAIM + 1


class Database:
    """One vault process owns the catalogue, so a lock is enough to order writers.

    Nothing slow happens inside a write: network calls are made before or after, never during.
    """

    def __init__(self, url: str) -> None:
        sqlite = url.startswith("sqlite")
        options: dict[str, Any] = {"connect_args": {"timeout": 15}} if sqlite else {"pool_pre_ping": True}
        self.engine = create_engine(url, **options)
        if sqlite:
            event.listen(self.engine, "connect", _prepare_sqlite)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)
        self._writer = threading.RLock()
        self._file: OnlyOne | None = None
        self._claim: Connection | None = None
        self._holder: int | None = None
        self._disowned = False

    @contextmanager
    def read(self) -> Iterator[Session]:
        with self._sessions() as session:
            yield session

    @contextmanager
    def write(self) -> Iterator[Session]:
        with self._writer:
            if self._disowned:
                raise AlreadyRunning("this vault lost its hold on the catalogue and has stopped writing")
            with self._sessions.begin() as session:
                if self._holder is not None:
                    self._fence(session)
                yield session

    def _fence(self, session: Session) -> None:
        """Make sure that this vault still owns the catalogue, and will until this transaction ends.

        The connection that holds the claim can drop without anyone noticing at first. Another vault can then
        take it, but waits for WRITING before it starts, and so for every transaction that got past this.
        """
        session.execute(text("SELECT pg_advisory_xact_lock_shared(:key)"), {"key": WRITING})
        held = session.scalar(
            text(
                "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted "
                "AND pid = :pid AND (classid::bigint << 32) | objid::bigint = :key)"
            ),
            {"pid": self._holder, "key": CLAIM},
        )
        if not held:
            raise AlreadyRunning("this vault lost its hold on the catalogue and has stopped writing")

    def claim(self) -> None:
        """Refuse to share a catalogue with another vault, wherever that one keeps its other files.

        SQLite gets a lock file beside the database. PostgreSQL gets an advisory lock, which lasts as long as
        the connection that took it.
        """
        if self.engine.dialect.name == "sqlite":
            if self.engine.url.database:
                self._file = OnlyOne(Path(self.engine.url.database).with_suffix(".lock"))
            return
        connection = self.engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        if not connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": CLAIM}):
            connection.close()
            raise AlreadyRunning("another vault is already using this database")
        # Whatever the previous owner was still writing has to be finished first.
        connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": WRITING})
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": WRITING})
        self._holder = connection.scalar(text("SELECT pg_backend_pid()"))
        self._claim = connection

    def renew_claim(self) -> None:
        """Notice a dropped connection, which silently gives up the lock, and take the lock again."""
        if self.engine.dialect.name == "sqlite":
            return
        if self._claim is not None:
            try:
                self._claim.scalar(text("SELECT 1"))
                return
            except DBAPIError:
                self._disowned = True
                self._claim.invalidate()
                self._claim.close()
                self._claim = None
        # If the server is still away this raises, and the next round tries again.
        self.claim()
        self._disowned = False

    def migrate(self) -> None:
        """Create the catalogue, or bring an older one up to date."""
        with self.engine.begin() as connection:
            command.upgrade(self.migrations(connection), "head")

    @staticmethod
    def migrations(connection: Connection) -> Config:
        config = Config()
        config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
        config.attributes["connection"] = connection
        return config

    def close(self) -> None:
        if self._claim is not None:
            with suppress(DBAPIError):
                self._claim.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": CLAIM})
            self._claim.close()
        self.engine.dispose()
        if self._file:
            self._file.release()


def _prepare_sqlite(connection: Any, _record: Any) -> None:
    cursor = connection.cursor()
    for pragma in ("journal_mode=WAL", "synchronous=FULL", "foreign_keys=ON"):
        cursor.execute(f"PRAGMA {pragma}")
    cursor.close()
