"""The catalogue: tables, the engine, and the one-writer rule."""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.util import CommandError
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
    select,
    text,
)
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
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
    # What they want to sign in with. Not everyone gives an address.
    email: Mapped[str | None] = mapped_column(String(254))
    password: Mapped[str | None] = mapped_column(String(200))


class Login(Base):
    """An email address and a password, for those who chose one. The password is only here as a slow hash."""

    __tablename__ = "logins"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password: Mapped[str] = mapped_column(String(200))
    changed_at: Mapped[str] = mapped_column(Time, default=now)


class SignInLink(Base):
    """Lets one person choose a password, once."""

    __tablename__ = "sign_in_links"

    token_sha256: Mapped[str] = mapped_column(Digest, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[str] = mapped_column(Time)


class SignInTry(Base):
    """A password that was tried. Holds the hash of the address, which may be a stranger's."""

    __tablename__ = "sign_in_tries"

    id: Mapped[str] = mapped_column(Id, primary_key=True, default=new_id)
    bucket: Mapped[str] = mapped_column(Digest, index=True)
    at: Mapped[str] = mapped_column(Time, default=now, index=True)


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
    """One sequence of bytes under one policy. Versions with identical content share it.

    Encrypted content is shared only between the files of one person. Each has a key of its own, so nobody can
    tell from what they are shown that someone else has the same file.
    """

    __tablename__ = "objects"

    id: Mapped[str] = mapped_column(Id, primary_key=True, default=new_id)
    sha256: Mapped[str] = mapped_column(Digest, index=True)
    size: Mapped[int] = mapped_column(BigInteger)
    k: Mapped[int]
    n: Mapped[int]
    # Who may share it: a person, or for changes the asset, or nobody else if it is the object's own ID. Empty
    # if it is not encrypted.
    scope: Mapped[str] = mapped_column(String(19), default="")
    # What the pieces make up, if that is not the content itself but its encrypted form. See core/sealed.py.
    sealed_sha256: Mapped[str | None] = mapped_column(Digest)
    sealed_size: Mapped[int | None] = mapped_column(BigInteger)
    locked_key: Mapped[str | None] = mapped_column(String(100))
    # Set if this is not a whole file but what changed since another one, which always is. Both belong to
    # versions of the same asset. See core/changes.py.
    base_id: Mapped[str | None] = mapped_column(ForeignKey("objects.id", name="base_of_changes"), index=True)
    changes_size: Mapped[int | None] = mapped_column(BigInteger)
    # False until a version refers to it, so an upload that crashed can be found and cleaned up.
    committed: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[str] = mapped_column(Time, default=now)

    fragments: Mapped[list[Fragment]] = relationship(
        order_by="Fragment.position", cascade="all, delete-orphan", back_populates="object"
    )
    base: Mapped[Object | None] = relationship(remote_side=[id])

    __table_args__ = (UniqueConstraint("sha256", "k", "n", "scope", name="one_object_per_policy"),)

    @property
    def stored(self) -> tuple[str, int]:
        """Digest and size of what the pieces make up."""
        if self.locked_key is None:
            return self.sha256, self.size
        assert self.sealed_sha256 is not None and self.sealed_size is not None
        return self.sealed_sha256, self.sealed_size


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
    # The vault that runs the job. Once that is gone, so is the job.
    vault: Mapped[str | None] = mapped_column(Id)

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
    # The vault that runs it.
    vault: Mapped[str | None] = mapped_column(Id)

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

    __table_args__ = (Index("ix_events_type_asset_seq", "type", "asset_id", "seq"),)


class Head(Base):
    """A signed tree head and the cosignatures collected for it."""

    __tablename__ = "heads"

    size: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    text: Mapped[str] = mapped_column(Text)
    witnesses: Mapped[int] = mapped_column(default=0)
    at: Mapped[str] = mapped_column(Time, default=now)


class Attempt(Base):
    """What became of an upload, for a client that never got the answer and sends it again."""

    __tablename__ = "attempts"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    key_sha256: Mapped[str] = mapped_column(Digest, primary_key=True)
    # Covers the file and everything that was said about it. The same key for something else is a mistake.
    fingerprint: Mapped[str] = mapped_column(Digest)
    asset_id: Mapped[str] = mapped_column(Id)
    number: Mapped[int]
    at: Mapped[str] = mapped_column(Time, default=now, index=True)


class Plan(Base):
    """What someone wants to happen to their files once they are gone. See handover.py."""

    __tablename__ = "plans"

    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    silent_days: Mapped[int]
    grace_days: Mapped[int]
    # How many helpers have to agree that the owner is gone. Zero if only silence counts.
    needed: Mapped[int]
    state: Mapped[str] = mapped_column(String(8), default="resting")
    # Moved along by the time in which the owner could not have signed in, so not always a real moment.
    seen_at: Mapped[str] = mapped_column(Time, default=now)
    # Up to when the time that passed was taken into account.
    counted_at: Mapped[str] = mapped_column(Time, default=now)
    reason: Mapped[str | None] = mapped_column(String(8))
    started_at: Mapped[str | None] = mapped_column(Time)
    opens_at: Mapped[str | None] = mapped_column(Time)
    # When the owner last came back in time, until they have been told.
    stopped_at: Mapped[str | None] = mapped_column(Time)
    done_at: Mapped[str | None] = mapped_column(Time)
    # Whether some files have been passed on since the waiting time was over, but not yet all.
    partly: Mapped[bool] = mapped_column(default=False)
    # The ledger entry that says all this, or that it was carried out.
    written: Mapped[int]
    # Grows whenever the owner would see something else. With an older one, nothing can be changed.
    revision: Mapped[int] = mapped_column(BigInteger)
    # The ledger entry that began the waiting time. What was given is on record after it.
    run: Mapped[int | None]
    # Gifts for files that are missing since a recovery, as they are in the ledger.
    missing: Mapped[str] = mapped_column(Text, default="[]")

    owner: Mapped[User] = relationship()
    helpers: Mapped[list[Helper]] = relationship(cascade="all, delete-orphan", order_by="Helper.user_id")
    gifts: Mapped[list[Gift]] = relationship(cascade="all, delete-orphan", order_by="Gift.id")

    __table_args__ = (
        CheckConstraint("state IN ('resting', 'started', 'done')", name="known_plan_state"),
        CheckConstraint("reason IN ('silence', 'helpers')", name="known_plan_reason"),
    )


class Helper(Base):
    """Someone who is trusted to say that the owner of a plan is gone."""

    __tablename__ = "helpers"

    owner_id: Mapped[str] = mapped_column(ForeignKey("plans.owner_id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    confirmed_at: Mapped[str | None] = mapped_column(Time)

    user: Mapped[User] = relationship()


class Gift(Base):
    """One file, or everything, that one person is to receive: on a date, or once the owner is gone."""

    __tablename__ = "gifts"

    id: Mapped[str] = mapped_column(Id, primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("plans.owner_id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # Nothing here stands for everything the owner has at that moment.
    asset_id: Mapped[str | None] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"))
    # A date in UTC. Nothing here stands for the day the owner is gone.
    opens_on: Mapped[str | None] = mapped_column(String(10))
    given_at: Mapped[str | None] = mapped_column(Time)
    # How far it got, while it is given in parts: every file up to this one, by id.
    reached: Mapped[str | None] = mapped_column(Id)

    user: Mapped[User] = relationship()
    asset: Mapped[Asset | None] = relationship()


class Member(Base):
    """A vault that runs on this catalogue, while there can be several. See members.py."""

    __tablename__ = "vaults"

    id: Mapped[str] = mapped_column(Id, primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    started_at: Mapped[str] = mapped_column(Time)
    seen_at: Mapped[str] = mapped_column(Time)
    leads: Mapped[bool]


class Fact(Base):
    """Something that several vaults have to agree on, and a single one keeps in its folder or in memory."""

    __tablename__ = "facts"

    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    body: Mapped[str] = mapped_column(Text)


class KitFile(Base):
    """A recovery kit, sealed. Several vaults keep them here, so that all of them know which is the newest."""

    __tablename__ = "kits"

    name: Mapped[str] = mapped_column(String(120), primary_key=True)
    body: Mapped[bytes] = mapped_column(LargeBinary)


def fact(session: Session, name: str) -> str | None:
    return session.scalar(select(Fact.body).where(Fact.name == name))


def state_fact(session: Session, name: str, body: str) -> None:
    session.merge(Fact(name=name, body=body))


# Identify this program among the users of a PostgreSQL server's advisory locks. The vault that owns the
# catalogue holds CLAIM, and several that share it all hold it in shared mode, so neither kind can join the
# other. Every transaction that writes holds WRITING while it runs: in shared mode where there is one vault,
# and alone where there are several, which puts all their writes in one order. Whoever has LEADER does the
# background work, and whoever has FILLING puts the sample content in.
CLAIM = int.from_bytes(b"dapvault", "big") >> 1
WRITING, LEADER, FILLING = CLAIM + 1, CLAIM + 2, CLAIM + 3

# Of a vault that shares the catalogue. A process that froze keeps its connections, because the operating
# system goes on answering for it, so it takes these to free what it holds.
SILENT_HOLDER = "10s"
SILENT_WRITER = "10s"
LONGEST_QUEUE = "15s"
LOST = "this vault lost its hold on the catalogue and has stopped writing"
PATIENCE = 6.0
"""Seconds a write waits for this vault to get its hold back, as after a pause. The thread that keeps in touch
with the others usually needs less than one."""


class Unavailable(RuntimeError):
    """The catalogue cannot be used in the way that was asked for."""


class Database:
    """Puts everything that writes in one order, which all the code here relies on.

    While one vault process owns the catalogue, a lock inside it is enough. Several that share it also take a
    lock in the database.

    Nothing slow happens inside a write: network calls are made before or after, never during.
    """

    def __init__(self, url: str, *, shared: bool = False) -> None:
        sqlite = url.startswith("sqlite")
        if shared and sqlite:
            raise Unavailable("only PostgreSQL can be shared by several vaults")
        self.shared = shared
        options: dict[str, Any] = {"connect_args": {"timeout": 15}} if sqlite else {"pool_pre_ping": True}
        if shared:
            # READ COMMITTED on purpose. With a stricter level a writer would look at the catalogue as it was
            # before it waited for its turn.
            options["isolation_level"] = "READ COMMITTED"
            limits = f"-c idle_in_transaction_session_timeout={SILENT_WRITER} -c lock_timeout={LONGEST_QUEUE}"
            options["connect_args"] = {"options": limits}
        self.engine = create_engine(url, **options)
        if sqlite:
            event.listen(self.engine, "connect", _prepare_sqlite)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)
        self._writer = threading.RLock()
        self._file: OnlyOne | None = None
        self._claim: Connection | None = None
        self._holder: int | None = None
        self._disowned = False
        self._alone = not shared

    @contextmanager
    def read(self) -> Iterator[Session]:
        with self._sessions() as session:
            yield session

    @contextmanager
    def write(self) -> Iterator[Session]:
        with self._writer:
            deadline = time.monotonic() + (PATIENCE if self.shared else 0)
            while True:
                try:
                    if self._disowned:
                        raise AlreadyRunning(LOST)
                    session = self._sessions()
                    try:
                        if self._holder is not None:
                            self._fence(session)
                    except BaseException:
                        session.close()
                        raise
                    break
                except AlreadyRunning:
                    # Nothing has been written yet, so it is safe to start over.
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
            with session:
                yield session
                session.commit()

    def _fence(self, session: Session) -> None:
        """Make sure that this vault still owns the catalogue, and will until this transaction ends.

        The connection that holds the claim can drop without anyone noticing at first. Another vault can then
        take it, but waits for WRITING before it starts, and so for every transaction that got past this.

        Where several share the catalogue, this is also where each waits for its turn to write.
        """
        wait = "pg_advisory_xact_lock" if self.shared else "pg_advisory_xact_lock_shared"
        session.execute(text(f"SELECT {wait}(:key)"), {"key": WRITING})
        if not self._holds(session):
            raise AlreadyRunning(LOST)

    def _holds(self, session: Session) -> bool:
        return bool(
            session.scalar(
                text(
                    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted "
                    "AND pid = :pid AND (classid::bigint << 32) | objid::bigint = :key)"
                ),
                {"pid": self._holder, "key": CLAIM},
            )
        )

    def ready(self) -> bool:
        """Whether a write could work now. Does not wait for a turn, so one slow writer stops nobody."""
        if self._disowned:
            return False
        with self._sessions() as session:
            if self._holder is None:
                return session.scalar(text("SELECT 1")) == 1
            # A server that only follows another would let this vault in, and then refuse what it writes.
            return self._holds(session) and not session.scalar(text("SELECT pg_is_in_recovery()"))

    def claim(self, *, alone: bool = False) -> None:
        """Refuse to share a catalogue with another vault, wherever that one keeps its other files.

        SQLite gets a lock file beside the database. PostgreSQL gets an advisory lock, which lasts as long as
        the connection that took it. Vaults that are meant to share it only refuse those that are not. One
        of them can still ask for it `alone`, if it has to be the only one for a while.
        """
        if self.engine.dialect.name == "sqlite":
            if self.engine.url.database:
                self._file = OnlyOne(Path(self.engine.url.database).with_suffix(".lock"))
            return
        connection = self.engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        self._alone = alone or not self.shared
        if self.shared:
            connection.execute(text(f"SET idle_session_timeout = '{SILENT_HOLDER}'"))
        attempt = "pg_try_advisory_lock" if self._alone else "pg_try_advisory_lock_shared"
        if not connection.scalar(text(f"SELECT {attempt}(:key)"), {"key": CLAIM}):
            connection.invalidate()
            connection.close()
            raise AlreadyRunning(
                "another vault is already using this database"
                if self._alone
                else "a vault that does not share this database is already using it"
            )
        # Whatever the previous owner was still writing has to be finished first.
        if not self.shared:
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
        self.claim(alone=self._alone)
        self._disowned = False

    @property
    def held(self) -> Connection:
        """The connection that holds the claim. For the thread that calls renew_claim, and nobody else."""
        if self._claim is None:
            raise AlreadyRunning("this vault has no hold on the catalogue")
        return self._claim

    def notify(self, channel: str, message: str) -> None:
        with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(
                text("SELECT pg_notify(:channel, :message)"), {"channel": channel, "message": message}
            )

    @contextmanager
    def one_at_a_time(self, key: int) -> Iterator[None]:
        """For something that takes longer than a write may, and that only one vault should do."""
        if not self.shared:
            yield
            return
        with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(text("SET lock_timeout = 0"))
            connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": key})
            try:
                yield
            finally:
                connection.invalidate()  # Gives up the lock, and the setting with it.

    def migrate(self) -> None:
        """Create the catalogue, or bring an older one up to date.

        Vaults that start together do this one after the other, and all but the first find it done.
        """
        with self._upgrading() as connection:
            if self.shared:
                connection.execute(text("SET LOCAL lock_timeout = 0"))
                connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": WRITING})
            try:
                command.upgrade(self.migrations(connection), "head")
            except CommandError as error:
                raise Unavailable(f"a newer version has changed this database ({error})") from error

    @contextmanager
    def _upgrading(self) -> Iterator[Connection]:
        """One transaction for all of it.

        SQLite changes a table by dropping it and putting a copy in its place. With foreign keys on, that
        would also delete whatever refers to it. They can only be turned off outside of a transaction.
        """
        if self.engine.dialect.name != "sqlite":
            with self.engine.begin() as connection:
                yield connection
            return
        with self.engine.connect() as connection:
            raw = connection.connection.driver_connection
            assert raw is not None
            raw.execute("PRAGMA foreign_keys=OFF")
            try:
                # Python would otherwise begin one only before the first change to a row.
                raw.execute("BEGIN IMMEDIATE")
                yield connection
                if raw.execute("PRAGMA foreign_key_check").fetchone():
                    raise Unavailable("the catalogue could not be brought up to date without losing records")
                connection.commit()
            finally:
                raw.rollback()
                raw.execute("PRAGMA foreign_keys=ON")

    @staticmethod
    def migrations(connection: Connection) -> Config:
        config = Config()
        config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
        config.attributes["connection"] = connection
        return config

    def close(self) -> None:
        if self._claim is not None:
            # Not a reason to hide why this is closing. The lock goes with the connection in any case.
            with suppress(SQLAlchemyError):
                self._claim.execute(text("SELECT pg_advisory_unlock_all()"))
            self._claim.close()
        self.engine.dispose()
        if self._file:
            self._file.release()


def _prepare_sqlite(connection: Any, _record: Any) -> None:
    cursor = connection.cursor()
    for pragma in ("journal_mode=WAL", "synchronous=FULL", "foreign_keys=ON"):
        cursor.execute(f"PRAGMA {pragma}")
    cursor.close()
