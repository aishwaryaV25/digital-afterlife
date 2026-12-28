"""A storage node that keeps everything in PostgreSQL instead of in a folder.

For places where a program has no disk of its own, such as a container on Vercel. There, several copies of
this program can run at once and any of them can be stopped or frozen at any moment. So nothing that matters
is only in memory: each request takes the node's row in the database, looks at what is there, and commits
before it answers.

Several of these nodes in one database are several copies in one place. They protect against a copy that goes
bad, and not against losing that database. Whoever runs them has to say so.
"""

from __future__ import annotations

import hashlib
import threading
import uuid
from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import (
    Column,
    ColumnElement,
    Connection,
    Engine,
    ForeignKey,
    Integer,
    LargeBinary,
    MetaData,
    Table,
    Text,
    and_,
    create_engine,
    delete,
    func,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import insert

from afterlife.core.checkpoint import COSIGNATURE, BadCheckpoint, Checkpoint, Signer
from afterlife.core.merkle import Frontier, leaf_hash

from .store import DIGEST, KINDS, Audit, Changed, DigestMismatch, Kind, NoRoom, Turns
from .witness import Gap, Refused, Witness

# Kept apart from the vault's tables, which are none of a node's business.
TABLES = MetaData(schema="nodes")
NODE = Table(
    "node",
    TABLES,
    Column("name", Text, primary_key=True),
    Column("key_pem", Text, nullable=False),
    Column("vault_key", Text),
    Column("checkpoint", Text),
)
FILE = Table(
    "file",
    TABLES,
    Column("node", ForeignKey(NODE.c.name), primary_key=True),
    Column("kind", Text, primary_key=True),
    Column("sha256", Text, primary_key=True),
    Column("body", LargeBinary, nullable=False),
    Column("tag", Text, nullable=False),
)
ENTRY = Table(
    "entry",
    TABLES,
    Column("node", ForeignKey(NODE.c.name), primary_key=True),
    Column("seq", Integer, primary_key=True, autoincrement=False),
    Column("body", LargeBinary, nullable=False),
)
DIGEST_HERE = func.encode(func.sha256(FILE.c.body), "hex").label("actual")
MAKING_TABLES = int.from_bytes(b"dapnodes", "big") >> 1
NOWHERE = "absent"
"""The tag of a file that is not here. Deleting it changes nothing, so all of them can share one."""


def connect(url: str) -> Engine:
    """One pool for all nodes in this process. A frozen program keeps nobody waiting for longer than this."""
    limits = "-c idle_in_transaction_session_timeout=10s -c lock_timeout=15s"
    engine = create_engine(
        url, pool_pre_ping=True, pool_size=4, max_overflow=4, connect_args={"options": limits}
    )
    with engine.begin() as connection:
        # Two programs that start together would otherwise both try to make them.
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": MAKING_TABLES})
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS nodes"))
        TABLES.create_all(connection)
    return engine


class TableIncoming:
    """A file being received. Only small ones belong here, so it waits in memory."""

    def __init__(self, store: TableStore, kind: Kind, digest: str) -> None:
        self._store, self._kind, self._digest = store, kind, digest
        self._data = bytearray()

    def write(self, data: bytes) -> None:
        self._data += data

    def abandon(self) -> None:
        self._data = bytearray()

    def commit(self) -> bool:
        body = bytes(self._data)
        if hashlib.sha256(body).hexdigest() != self._digest:
            raise DigestMismatch("the bytes received do not match the digest in the address")
        return self._store.publish(self._kind, self._digest, body)


class TableStore:
    """Offers what BlobStore does. A copy that went bad is replaced and not kept as evidence."""

    def __init__(self, engine: Engine, node: str, room: int) -> None:
        self._engine, self._node, self._room = engine, node, room
        # Orders the requests that reach this process. Between processes, a late request is like one that the
        # network delayed: a deletion names the tag it saw, and the vault looks for files that came back.
        self.turns = Turns()

    def check(self, kind: Kind, digest: str) -> None:
        if kind not in KINDS or not DIGEST.fullmatch(digest):
            raise ValueError("not a SHA-256 digest")

    def _is(self, kind: Kind, digest: str) -> ColumnElement[bool]:
        self.check(kind, digest)
        return and_(FILE.c.node == self._node, FILE.c.kind == kind, FILE.c.sha256 == digest)

    def receive(self, kind: Kind, digest: str, turn: int) -> TableIncoming:
        self.check(kind, digest)
        return TableIncoming(self, kind, digest)

    def publish(self, kind: Kind, digest: str, body: bytes) -> bool:
        """Every storing gives a new tag, also if the same bytes were here already."""
        one = self._is(kind, digest)
        new = {"body": body, "tag": uuid.uuid4().hex}
        adding = insert(FILE).values(node=self._node, kind=kind, sha256=digest, **new)
        with self._engine.begin() as connection:
            # Only files of people are refused. The history and the kits need what is left.
            whole = select(func.pg_database_size(func.current_database()))
            if kind == "blobs" and (connection.scalar(whole) or 0) + len(body) > self._room:
                raise NoRoom("the database has no room for more files")
            before = connection.scalar(select(DIGEST_HERE).where(one).with_for_update())
            connection.execute(adding.on_conflict_do_update(index_elements=list(FILE.primary_key), set_=new))
        return before != digest

    def fetch(self, kind: Kind, digest: str) -> tuple[bytes, str] | None:
        """The bytes and their tag, which belong together because one statement reads both."""
        with self._engine.connect() as connection:
            row = connection.execute(select(FILE.c.body, FILE.c.tag).where(self._is(kind, digest))).first()
        return None if row is None else (bytes(row.body), row.tag)

    def audit(self, kind: Kind, digest: str) -> Audit:
        """The database reads the bytes and works out the digest, so that they need not travel."""
        size = func.length(FILE.c.body).label("size")
        with self._engine.connect() as connection:
            row = connection.execute(select(DIGEST_HERE, size).where(self._is(kind, digest))).first()
        if row is None:
            return Audit("missing")
        return Audit("intact" if row.actual == digest else "corrupt", row.actual, row.size)

    def tag(self, kind: Kind, digest: str) -> str:
        with self._engine.connect() as connection:
            found = connection.scalar(select(FILE.c.tag).where(self._is(kind, digest)))
        return found or NOWHERE

    def delete(self, kind: Kind, digest: str, turn: int, seen: Collection[str] | None = None) -> bool:
        one = self._is(kind, digest)
        with self._engine.begin() as connection:
            tag = connection.scalar(select(FILE.c.tag).where(one).with_for_update())
            if tag is None:
                return False
            if seen is not None and tag not in seen:
                raise Changed("this file was stored again after that tag was read")
            connection.execute(delete(FILE).where(one))
        return True

    def names(self, kind: Kind) -> list[str]:
        mine = FILE.c.node == self._node, FILE.c.kind == kind
        with self._engine.connect() as connection:
            return list(connection.scalars(select(FILE.c.sha256).where(*mine).order_by(FILE.c.sha256)))

    def usage(self) -> dict[str, int]:
        """What is used here. The room is that of the whole database, which all nodes in it share."""
        size = func.coalesce(func.sum(func.length(FILE.c.body)), 0).label("bytes")
        whole = func.pg_database_size(func.current_database()).label("database")
        blobs = select(func.count().label("files"), size, whole).select_from(FILE)
        with self._engine.connect() as connection:
            row = connection.execute(blobs.where(FILE.c.node == self._node, FILE.c.kind == "blobs")).one()
        free = max(self._room - row.database, 0)
        return {"blobs": row.files, "bytes": int(row.bytes), "disk_free": free, "disk_total": self._room}

    def damage(self, digest: str) -> None:
        """Flip one bit in the middle. Only reachable when fault injection is enabled."""
        found = self.fetch("blobs", digest)
        if found is None:
            return
        body = bytearray(found[0]) or bytearray(b"\x00")
        body[len(body) // 2] ^= 0x01
        with self._engine.begin() as connection:
            connection.execute(update(FILE).where(self._is("blobs", digest)).values(body=bytes(body)))


class TableWitness(Witness):
    """The same rules as in a folder. What the database holds is looked at again before every decision."""

    def __init__(self, engine: Engine, name: str) -> None:
        self._engine, self._name = engine, name
        self._turn = threading.RLock()
        self._lock = threading.Lock()
        self._at: Connection | None = None
        with engine.begin() as connection:
            pem = Ed25519PrivateKey.generate().private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
            made = insert(NODE).values(name=name, key_pem=pem.decode())
            connection.execute(made.on_conflict_do_nothing())
            kept = connection.scalar(select(NODE.c.key_pem).where(NODE.c.name == name))
        assert kept is not None
        self.signer = Signer.from_pem(kept.encode(), name, COSIGNATURE)
        self._forget()
        self.refresh()

    def _forget(self) -> None:
        self.checkpoint: Checkpoint | None = None
        self._entries: list[bytes] = []
        self._frontier = Frontier()
        self.damaged = False
        self._vault_key: str | None = None
        self._signed: str | None = None

    @contextmanager
    def _holding(self) -> Iterator[Connection]:
        """The node's row, which only one program at a time can have, and what is known brought up to date."""
        with self._turn:
            try:
                with self._engine.begin() as connection:
                    mine = select(NODE).where(NODE.c.name == self._name).with_for_update()
                    row = connection.execute(mine).one()
                    self._catch_up(connection, row.vault_key, row.checkpoint)
                    self._at = connection
                    yield connection
            except (Gap, Refused):
                # Decided before anything was changed, so what is known still holds.
                raise
            except BaseException:
                # What was changed here may not be in the database.
                self._forget()
                raise
            finally:
                self._at = None

    def refresh(self) -> None:
        with self._holding():
            pass

    def _catch_up(self, connection: Connection, vault_key: str | None, signed: str | None) -> None:
        if self.damaged and signed != self._signed:
            # Another program has repaired it since. Going on from here could undo what it signed.
            self._forget()
        self._vault_key, self._signed = vault_key, signed
        if self.damaged:
            return
        new = ENTRY.c.node == self._name, ENTRY.c.seq >= len(self._entries)
        rows = connection.scalars(select(ENTRY.c.body).where(*new).order_by(ENTRY.c.seq))
        for body in rows:
            self._entries.append(bytes(body))
            self._frontier.append(leaf_hash(bytes(body)))
        try:
            checkpoint = Checkpoint.parse(signed) if signed else None
        except BadCheckpoint:
            checkpoint = None
        self.checkpoint = checkpoint if checkpoint and self.signer.verifier.verify(checkpoint) else None
        if self.checkpoint and (self.checkpoint.size, self.checkpoint.root) != (
            self._frontier.size,
            self._frontier.root(),
        ):
            # Someone changed the database. As on a disk: sign nothing until a full resend leads here again.
            self._entries, self._frontier, self.damaged = [], Frontier(), True

    # --- where the rules in Witness keep things -----------------------------------------------------

    def _pinned(self) -> str | None:
        return self._vault_key

    def _set(self, column: str, value: str) -> None:
        assert self._at is not None
        self._at.execute(update(NODE).where(NODE.c.name == self._name).values({column: value}))

    def _pin(self, vault_key: str) -> None:
        self._set("vault_key", vault_key)
        self._vault_key = vault_key

    def _keep(self, fresh: Sequence[bytes]) -> None:
        assert self._at is not None
        if self.damaged:
            self._at.execute(delete(ENTRY).where(ENTRY.c.node == self._name))
            start, new = 0, [*self._entries, *fresh]
        else:
            start, new = len(self._entries), list(fresh)
        if new:
            rows = [{"node": self._name, "seq": seq, "body": body} for seq, body in enumerate(new, start)]
            self._at.execute(insert(ENTRY), rows)

    def _sign_off(self, checkpoint: Checkpoint) -> None:
        self._set("checkpoint", checkpoint.text())

    def extend(
        self, text: str, vault_key: str, start: int, entries: Sequence[bytes]
    ) -> tuple[str, bytes] | None:
        with self._holding():
            return super().extend(text, vault_key, start, entries)
