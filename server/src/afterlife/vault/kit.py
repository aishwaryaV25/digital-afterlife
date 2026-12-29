"""The recovery kit: what the nodes could not give back by themselves, sealed for one person to open.

Nodes keep every file and the whole history, which says who added and shared what. They do not know who those
people are, and cannot sign for the vault. A kit holds just that: the list of people and the vault's signing
key. It is encrypted with age (https://age-encryption.org) to a recovery key that the vault shows once and
does not keep, and a copy lies on every node. With that key and enough nodes, everything comes back.

Someone may copy a kit today and wait for a computer that can break its encryption. So a new recovery key
is one that quantum computers are not expected to break. See core/age.py. Older keys work until replaced.

A node that has been taken over could offer a kit of its own making. So a kit ends in a code that takes the
recovery key to compute. The vault keeps what it needs to compute it, next to the signing key.

What to do with a kit when the day comes is in recover.py.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from contextlib import nullcontext, suppress
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyrage
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pyrage import x25519
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from afterlife.core import age, canonical

from .db import Database, Event, KitFile, Login, NodeState, User, fact, now, stamp, state_fact
from .ledger import Ledger
from .members import KITS, Alone, Members
from .nodes import NodeClient, NodeRefused, Nodes

log = logging.getLogger("afterlife.kit")

FORMAT = "digital-afterlife-recovery-kit/1"
KEY_MADE = "recovery.key_made"
KEY_CONFIRMED = "recovery.key_confirmed"
KIND = "kits"
LIMIT = 16 << 20
"""A recovery reads no more than this from a node that it does not trust yet."""
KEEP = 10
"""Only the newest is needed. The others are for a mistake that is noticed late."""
EVERY_SECONDS = 3600.0
"""How often to make sure that the nodes still have it. A change to the people makes a new one at once."""
AGAIN_SECONDS = 60.0
"""How soon to try again when a node that answers did not take it, or too few have it."""
LOOK_SECONDS = 5.0
"""How often to see whether a node that could not have it before now can."""

ABOUT = (
    "Made by a Digital Afterlife vault for the day it is lost. On a new computer, give the vault the same "
    "AFTERLIFE_NAME and AFTERLIFE_NODES as before and an empty data folder and database, then run "
    "`afterlife recover` and enter the recovery key. By hand: `age --decrypt`, version 1.3 or later, "
    "opens this with the recovery key in a file, and vault_key is the content of vault-key.pem."
)


class CannotRecover(Exception):
    """The message is written for the person at the keyboard."""


class KitTooLarge(Exception):
    """A vault must not rely on a kit that its own recovery would refuse to read."""


# --- the key and the seal -------------------------------------------------------------------------------


def read_key(secret: str) -> age.Identity | x25519.Identity:
    """Read a key the way someone types it from paper, with any spacing and case."""
    typed = "".join(secret.split()).upper()
    try:
        if typed.startswith("AGE-SECRET-KEY-PQ-"):
            return age.Identity.from_str(typed)
        return x25519.Identity.from_str(typed)
    except (age.NotAKey, pyrage.IdentityError) as error:
        raise CannotRecover(
            "That is not a recovery key. It starts with AGE-SECRET-KEY-. Check each group"
        ) from error


def withstands_quantum(recipient: str) -> bool:
    return recipient.startswith(age.PUBLIC + "1")


def code_key_of(identity: age.Identity | x25519.Identity) -> bytes:
    return hmac.digest(str(identity).encode(), FORMAT.encode(), "sha256")


def _seal(body: dict[str, Any], recipient: str, code_key: bytes) -> bytes:
    text = json.dumps(body, indent=1, ensure_ascii=False).encode() + b"\n"
    code = hmac.digest(code_key, text, "sha256").hex().encode()
    whole = text + code + b"\n"
    if withstands_quantum(recipient):
        return age.encrypt(whole, recipient)
    return pyrage.encrypt(whole, [x25519.Recipient.from_str(recipient)])


def open_kit(sealed: bytes, secret: str) -> dict[str, Any] | None:
    """What is in a kit, or None if it was not made by a vault for this recovery key."""
    identity = read_key(secret)
    try:
        if isinstance(identity, age.Identity):
            plain = age.decrypt(sealed, identity)
        else:
            plain = pyrage.decrypt(sealed, [identity])
    except (age.CannotOpen, pyrage.DecryptError):
        return None
    text, newline, code = plain.rstrip(b"\n").rpartition(b"\n")
    expected = hmac.digest(code_key_of(identity), text + newline, "sha256").hex().encode()
    if not hmac.compare_digest(code, expected):
        return None
    body = json.loads(text)
    return body if body["format"] == FORMAT else None


def write_secret(path: Path, content: bytes) -> None:
    """Replace a file that only this account may read. A crash leaves the old one or the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    unfinished = path.with_suffix(".new")
    unfinished.unlink(missing_ok=True)
    unfinished.touch(mode=0o600)
    with unfinished.open("wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    unfinished.replace(path)


# --- while all is well ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Key:
    """What the vault keeps of a recovery key: enough to seal a kit for it, and nothing to open one with."""

    recipient: str
    code_key: bytes


@dataclass(frozen=True)
class _Kept:
    """Which nodes were seen to hold one particular kit, and when they last were enough."""

    kit: str = ""
    holders: list[str] = field(default_factory=list)
    confirmed_at: str | None = None


class Kits:
    """Keeps the newest kit on every node.

    A new recovery key replaces the old one in two steps. Until somebody confirms that they have it, there are
    kits for both. Otherwise an answer lost on its way would leave everyone with a useless piece of paper.

    A vault on its own keeps all this in its folder. Where several share a catalogue it is in there, because
    each may be asked for a new key, and whichever leads hands out the kits. The folder is then only a copy.
    """

    def __init__(
        self,
        data: Path,
        name: str,
        db: Database,
        nodes: Nodes,
        ledger: Ledger,
        changed: Callable[[str], None],
        key_path: Path | None = None,
        members: Members | None = None,
    ) -> None:
        self._data, self._folder, self._name = data, data / "kits", name
        self._key_path, self._members = key_path or data / "vault-key.pem", members or Alone()
        self._db, self._nodes, self._ledger, self._changed = db, nodes, ledger, changed
        self._working, self._copying = threading.Lock(), threading.Lock()
        self._wake = threading.Event()
        self._stopping = False
        self._thread: threading.Thread | None = None
        self._kept: dict[str, _Kept] = {}
        self._settle()

    def _settle(self) -> None:
        """Finish what a crash may have cut in two: the history says that a key counts, the file not yet."""
        if self._members.shared:
            # There both are in one transaction. But this may be a vault that was alone until now.
            file = self._data / "recovery.json"
            with self._db.write() as session:
                if fact(session, "recovery") is None and file.exists():
                    self._remember(session, *self._read_keys(file.read_bytes()))
            return
        _, waiting = self._keys()
        if waiting is None:
            return
        confirmations = select(Event.entry).where(Event.type == KEY_CONFIRMED)
        with self._db.read() as session:
            last = session.scalar(confirmations.order_by(Event.seq.desc()).limit(1))
        if last and canonical.decode(last)["data"]["recipient"] == waiting.recipient:
            remember(self._data, waiting, None)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="kits", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Returns once nothing here uses the nodes or the catalogue any more."""
        self._stopping = True
        self._wake.set()
        if self._thread:
            self._thread.join()
        with self._working:
            pass

    def nudge(self) -> None:
        """The people have changed, so the newest kit is out of date."""
        if self._members.leads:
            self._wake.set()
        else:
            self._members.tell(KITS)

    def _run(self) -> None:
        while True:
            # In this order. A stop between the two would otherwise be slept through.
            self._wake.clear()
            if self._stopping:
                return
            enough = False
            if not self._members.leads:
                self._wake.wait(AGAIN_SECONDS)
                continue
            try:
                enough = self.keep()["enough"]
            except Exception:
                log.exception("the recovery kit could not be renewed")
            self._rest(EVERY_SECONDS if enough else AGAIN_SECONDS)

    def _rest(self, seconds: float) -> None:
        """Until the kits have to be looked after again.

        Enough nodes can have the kit while one was away, or had not signed the history yet. It should not go
        without for as long as the others need no attention, because the next to fail may be one of those.
        """
        began, tried = time.monotonic(), self._without()
        while (passed := time.monotonic() - began) < seconds:
            if self._wake.wait(min(LOOK_SECONDS, seconds - passed)):
                return
            without = self._without()
            if without - tried or (without and passed >= AGAIN_SECONDS):
                return

    def _without(self) -> set[str]:
        """The nodes that could have the kit a recovery would use, and are not known to."""
        try:
            newest = self.newest()
            if newest is None:
                return set()
            with self._db.read() as session:
                up = set(session.scalars(select(NodeState.name).where(NodeState.up)))
            return (up & self._vouching(_entries(newest)).keys()) - set(self.status()["nodes"])
        except Exception:
            # The catalogue may be away for a moment. This thread has to outlive that.
            log.exception("could not see which nodes have the recovery kit")
            return set()

    def _refuse_when_closing(self) -> None:
        if self._stopping:
            raise RuntimeError("the vault is closing")

    # --- keys ---------------------------------------------------------------------------------------

    def _keys(self, session: Session | None = None) -> tuple[_Key | None, _Key | None]:
        """The key in use, and one that nobody has confirmed yet."""
        if not self._members.shared:
            path = self._data / "recovery.json"
            return self._read_keys(path.read_bytes() if path.exists() else b"{}")
        if session is None:
            with self._db.read() as fresh:
                return self._keys(fresh)
        sealed = fact(session, "recovery")
        return self._read_keys(self._unseal(sealed) if sealed else b"{}")

    def _read_keys(self, content: bytes | None) -> tuple[_Key | None, _Key | None]:
        def read(which: str) -> _Key | None:
            found = kept.get(which)
            return _Key(found["recipient"], bytes.fromhex(found["code_key"])) if found else None

        try:
            kept = json.loads(content or b"?")
            return read("key"), read("next")
        except (ValueError, KeyError, TypeError, AttributeError):
            # Everything else still works without it, and the vault says that it needs a new recovery key.
            log.error("what is known of the recovery key is damaged. Make a new one")
            return None, None

    def _seal_key(self) -> AESGCM:
        """Whoever only has the database must not be able to make kits that a recovery would believe."""
        return AESGCM(self._ledger.signer.secret_for(b"afterlife recovery key, kept in the catalogue"))

    def _unseal(self, sealed: str) -> bytes | None:
        """None if it was changed."""
        try:
            raw = base64.b64decode(sealed)
            return self._seal_key().decrypt(raw[:12], raw[12:], self._name.encode())
        except (ValueError, InvalidTag):
            return None

    def _remember(self, session: Session, key: _Key | None, waiting: _Key | None) -> None:
        """In the transaction that puts it in the history, so that one cannot happen without the other."""
        nonce, kept = os.urandom(12), _written_down(key, waiting)
        sealed = nonce + self._seal_key().encrypt(nonce, kept, self._name.encode())
        state_fact(session, "recovery", base64.b64encode(sealed).decode())

    def adopt(self, key: _Key | None) -> None:
        """After a recovery: go on with the key that opened the kit, or with none."""
        if key is not None:
            remember(self._data, key)
        else:
            (self._data / "recovery.json").unlink(missing_ok=True)
        if self._members.shared:
            with self._db.write() as session:
                self._remember(session, key, None)

    def new_key(self, actor: str = "vault") -> str:
        """Make a recovery key and return it. The one before it works until confirm_key is called."""
        identity = age.Identity.generate()
        key = _Key(str(identity.to_public()), code_key_of(identity))
        with self._working:
            self._refuse_when_closing()
            # First, because this is what can fail.
            self._current(key)
            with self._db.write() as session:
                self._ledger.append(session, KEY_MADE, actor=actor, recipient=key.recipient)
                if self._members.shared:
                    self._remember(session, self._keys(session)[0], key)
            if not self._members.shared:
                remember(self._data, self._keys()[0], key)
        self._keep_or_log()
        return str(identity)

    def confirm_key(self, recipient: str, actor: str = "vault") -> bool:
        """Somebody has the new key, so the old one may go. False if this is not the newest key."""
        with self._working:
            self._refuse_when_closing()
            with self._db.write() as session:
                # In here, because another vault may be making a newer one.
                key, waiting = self._keys(session)
                if waiting is None or waiting.recipient != recipient:
                    return waiting is None and key is not None and key.recipient == recipient
                self._ledger.append(session, KEY_CONFIRMED, actor=actor, recipient=recipient)
                if self._members.shared:
                    self._remember(session, waiting, None)
            if not self._members.shared:
                remember(self._data, waiting, None)
        self._keep_or_log()
        return True

    def _keep_or_log(self) -> None:
        """What was done is done, even if handing out the kits has to wait for the next round."""
        try:
            self.keep()
        except Exception:
            log.exception("the recovery kit could not be renewed")
            self._wake.set()

    # --- kits ---------------------------------------------------------------------------------------

    def keep(self) -> dict[str, Any]:
        """Make new kits if the last ones are out of date, and see to it that every node has them."""
        with self._working:
            if self._stopping:
                return self.status()
            self._catch_up()
            self._kept = self._known_holders()
            key, waiting = self._keys()
            for one in (key, waiting):
                if one is not None:
                    self._hand_out(one)
            # Older kits go once the nodes have the new one, and know that it counts.
            if key is not None and self._enough(self._kept[key.recipient]) and self._ledger.publish():
                self._tidy({one.recipient for one in (key, waiting) if one is not None})
            if self._members.shared:
                with self._db.write() as session:
                    state_fact(
                        session, "kits_kept", json.dumps({to: asdict(one) for to, one in self._kept.items()})
                    )
        self._changed("recovery")
        return self.status()

    def _catch_up(self, session: Session | None = None) -> None:
        """Bring the folder up to date with the kits in the catalogue, where several vaults keep them."""
        if not self._members.shared:
            return
        with self._copying, nullcontext(session) if session else self._db.read() as session:
            names = set(session.scalars(select(KitFile.name)))
            here = {path.name for path in self._folder.glob("*.age")}
            for name in here - names:
                (self._folder / name).unlink(missing_ok=True)
            for name in names - here:
                if body := session.scalar(select(KitFile.body).where(KitFile.name == name)):
                    write_secret(self._folder / name, body)

    def _known_holders(self) -> dict[str, _Kept]:
        """By key. Whichever vault handed the kits out last has written it down for the others."""
        if not self._members.shared:
            return self._kept
        with self._db.read() as session:
            kept = fact(session, "kits_kept")
        return {to: _Kept(**one) for to, one in json.loads(kept).items()} if kept else {}

    def _hand_out(self, key: _Key) -> None:
        kit = self._current(key)
        before = self._kept.get(key.recipient)
        if before is None or before.kit != kit.name:
            # What is known about the last kit says nothing about this one.
            before = self._kept[key.recipient] = _Kept(kit.name)
        self._ledger.publish()
        sealed = kit.read_bytes()
        digest = hashlib.sha256(sealed).hexdigest()

        def store(node: NodeClient) -> bool:
            node.put(KIND, digest, sealed)
            # Older kits are deleted on the strength of this, so a node's word for it is not enough.
            return fetch(node, digest) == sealed

        # A recovery needs the history up to this kit as well. Without it, this kit would only stand in the
        # way of an older one that still has what it needs.
        stored = self._ask(store, self._vouching(_entries(kit)))
        holders = [name for name in stored if name in self._vouching(_entries(kit))]
        after = _Kept(kit.name, holders, before.confirmed_at)
        self._kept[key.recipient] = replace(after, confirmed_at=now()) if self._enough(after) else after

    def _vouching(self, entries: int, *, even_if_distrusted: bool = False) -> dict[str, str | None]:
        """The nodes that signed this vault's history at least this far, and the keys they did it with."""
        signed = NodeState.witnessed >= max(entries, 1)
        with self._db.read() as session:
            return {
                state.name: state.verifier
                for state in session.scalars(select(NodeState).where(signed))
                if even_if_distrusted or not state.complaint
            }

    def _enough(self, kept: _Kept | None) -> bool:
        """The same majority that a recovery needs for the history."""
        return kept is not None and len(kept.holders) > len(self._nodes) // 2

    def _current(self, key: _Key) -> Path:
        # Reads what is new in the history, which can take a while the first time.
        self._ledger.head()
        # Inside a write, so that the people and the size of the history belong together.
        with self._db.write() as session:
            return self._current_in(session, key)

    def _current_in(self, session: Session, key: _Key) -> Path:
        self._catch_up(session)
        people = [
            {
                "id": person.id,
                "name": person.name,
                "role": person.role,
                "active": person.active,
                "created_at": person.created_at,
                "key_sha256": person.key_sha256,
            }
            for person in session.scalars(select(User).order_by(User.created_at, User.id))
        ]
        logins = {
            login.user_id: {"email": login.email, "password": login.password, "changed_at": login.changed_at}
            for login in session.scalars(select(Login))
        }
        last = session.scalar(select(func.max(Event.seq)))
        content = {
            "format": FORMAT,
            "about": ABOUT,
            "vault": self._name,
            "recipient": key.recipient,
            "vault_key": self._key_path.read_text(encoding="ascii"),
            "people": people,
        }
        if logins:
            content["logins"] = logins
        entries = 0 if last is None else last + 1
        content |= {"made_at": now(), "entries": entries, "root": self._ledger.head(entries).root.hex()}
        name = _name(content)
        newest = self._newest(key.recipient)
        if newest and newest.name.split("-")[2:4] == name.split("-")[2:] and _intact(newest):
            return newest
        sealed = _seal(content, key.recipient, key.code_key)
        if len(sealed) > LIMIT:
            raise KitTooLarge(f"The recovery kit would be larger than {LIMIT >> 20} MB.")
        path = self._folder / f"{name}-{_short(sealed)}.age"
        write_secret(path, sealed)
        if self._members.shared:
            session.add(KitFile(name=path.name, body=sealed))
        return path

    def _ask(self, action: Callable[[NodeClient], bool], vouching: dict[str, str | None]) -> list[str]:
        """The names of those among these nodes that did it."""

        def ask(node: NodeClient) -> bool:
            # By now something else may answer under this name.
            return node.health().verifier == vouching[node.name] and action(node)

        nodes = [node for node in self._nodes if node.name in vouching]
        results = self._nodes.each(ask, nodes)
        for node, result in zip(nodes, results, strict=True):
            if isinstance(result, NodeRefused):
                log.warning("%s refused the recovery kit: %s", node.name, result)
        return [node.name for node, result in zip(nodes, results, strict=True) if result is True]

    def _tidy(self, recipients: set[str]) -> None:
        """Delete every kit but the newest few for these keys, here and on the nodes.

        Going by what each node has, and not by a list of what should go, also finds what a node kept while it
        was away, and what this vault left behind before it was recovered. That is why a node has to have
        signed something of this vault's history. On others it might be all that is left of another vault.
        """
        if self._members.shared:
            with self._db.write() as session:
                # Not `recipients`, because another vault may have made a new key since.
                current = [one.recipient for one in self._keys(session) if one is not None]
                names = session.scalars(select(KitFile.name).order_by(KitFile.name)).all()
                keep = {name for to in current for name in _for(to, names)[-KEEP:]}
                session.execute(delete(KitFile).where(KitFile.name.not_in(keep)))
            self._catch_up()
        else:
            files = {path for recipient in recipients for path in self._files(recipient)[-KEEP:]}
            for path in self._folder.glob("*.age"):
                if path not in files:
                    path.unlink()

        def clear(node: NodeClient) -> bool:
            tags = {digest: node.tag(KIND, digest) for digest in node.inventory(KIND)}
            # Only now. Every vault writes a kit down before any node gets it, so one that was listed above
            # and is not among these is really of no use.
            for digest in self._wanted():
                tags.pop(digest, None)
            for digest, tag in sorted(tags.items()):
                if self._stopping:
                    return False
                node.delete(KIND, digest, tag)
            return True

        # Also the distrusted ones. A key that was replaced should open nothing anywhere.
        self._ask(clear, self._vouching(1, even_if_distrusted=True))

    def _wanted(self) -> set[str]:
        with self._db.write() as session:  # Fails if another vault has taken over.
            if self._members.shared:
                kits = session.scalars(select(KitFile.body)).all()
            else:
                kits = [path.read_bytes() for path in self._folder.glob("*.age")]
        return {hashlib.sha256(kit).hexdigest() for kit in kits}

    def _files(self, recipient: str) -> list[Path]:
        return sorted(self._folder.glob(f"*-{recipient[-8:]}-*.age"))

    def _newest(self, recipient: str) -> Path | None:
        kits = self._files(recipient)
        return kits[-1] if kits else None

    def newest(self, recipient: str | None = None) -> Path | None:
        """The newest kit for the key in use, or for the first key while nobody has confirmed it.

        Or for one of the two, if the caller says which.
        """
        self._catch_up()
        key, waiting = self._keys()
        if recipient is None:
            chosen = key or waiting
        else:
            chosen = next((one for one in (key, waiting) if one and one.recipient == recipient), None)
        return self._newest(chosen.recipient) if chosen else None

    def status(self) -> dict[str, Any]:
        key, waiting = self._keys()
        relied_on, newest = key or waiting, self.newest()
        size = 0
        if newest:
            with suppress(FileNotFoundError):  # A newer one may just have taken its place.
                size = newest.stat().st_size
        kept = self._known_holders().get(relied_on.recipient) if relied_on else None
        if kept is None or newest is None or kept.kit != newest.name:
            kept = _Kept()
        return {
            "recipient": key.recipient if key else None,
            "waiting": waiting.recipient if waiting else None,
            "withstands_quantum": relied_on is not None and withstands_quantum(relied_on.recipient),
            "made_at": _made_at(newest) if newest else None,
            "size": size,
            "confirmed_at": kept.confirmed_at,
            "nodes": kept.holders,
            "enough": self._enough(kept),
        }


def fetch(node: NodeClient, digest: str) -> bytes | None:
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "kit"
        return target.read_bytes() if node.fetch(KIND, digest, LIMIT, target) == digest else None


def remember(data: Path, key: _Key | None, waiting: _Key | None = None) -> None:
    write_secret(data / "recovery.json", _written_down(key, waiting))


def _written_down(key: _Key | None, waiting: _Key | None) -> bytes:
    kept = {
        which: {"recipient": one.recipient, "code_key": one.code_key.hex()}
        for which, one in (("key", key), ("next", waiting))
        if one is not None
    }
    return json.dumps(kept).encode()


def key_from(secret: str) -> _Key:
    identity = read_key(secret)
    return _Key(str(identity.to_public()), code_key_of(identity))


def _name(kit: dict[str, Any]) -> str:
    """When it was made, how long the history was, which key opens it, and what it says. Names sort by age.

    The file name ends in what the sealed bytes look like, so that a damaged kit is not handed out again.
    """
    said = {name: value for name, value in kit.items() if name not in {"made_at", "entries", "root"}}
    made = datetime.fromisoformat(kit["made_at"])
    version = hashlib.sha256(canonical.encode(said)).hexdigest()[:16]
    return f"{made:%Y%m%dT%H%M%S%fZ}-{kit['entries']}-{kit['recipient'][-8:]}-{version}"


def _for(recipient: str, names: Iterable[str]) -> list[str]:
    return sorted(name for name in names if name.split("-")[2] == recipient[-8:])


def _short(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()[:16]


def _intact(path: Path) -> bool:
    return path.stem.split("-")[4] == _short(path.read_bytes())


def _entries(path: Path) -> int:
    return int(path.name.split("-")[1])


def _made_at(path: Path) -> str:
    return stamp(datetime.strptime(path.name.split("-")[0], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC))
