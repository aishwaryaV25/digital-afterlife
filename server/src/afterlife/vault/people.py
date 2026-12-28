"""Who is asking, and how they prove it.

People hold a random 256-bit access key. Only its SHA-256 is stored, which is enough for a secret nobody could
guess. Browsers swap the key for a short session cookie so that scripts on the page never see it.
"""

from __future__ import annotations

import hashlib
import secrets
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, delete, select
from sqlalchemy.orm import Session

from .db import Database, LoginSession, SignInLink, User, now, stamp
from .ledger import Ledger

ROLES = ("admin", "archivist", "reader")
KEY_PREFIX = "dap_"
VISITOR = "Visitor"
"""Whoever opens a demo that is on the internet. Can read the samples and change nothing."""


class BadName(ValueError):
    """The message is written for the person adding someone."""


def fingerprint(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def same_spelling(name: str) -> str:
    """One spelling for names that look the same. An accented letter can be written in two ways."""
    return unicodedata.normalize("NFC", name)


def new_access_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def no_key() -> str:
    """What is stored for someone who cannot sign in until they get a new key. No key has this fingerprint."""
    return f"none-{secrets.token_hex(16)}"


def has_key(stored: str) -> bool:
    return not stored.startswith("none-")


def _shut_out(session: Session, user_id: str) -> None:
    """End what is open for this person, and what could still be opened with a link."""
    session.execute(delete(LoginSession).where(LoginSession.user_id == user_id))
    session.execute(delete(SignInLink).where(SignInLink.user_id == user_id))


class People:
    def __init__(
        self,
        db: Database,
        ledger: Ledger,
        session_hours: int,
        changed: Callable[[], None] = lambda: None,
    ) -> None:
        self._db, self._ledger, self._changed = db, ledger, changed
        self._lifetime = timedelta(hours=session_hours)
        # Told whenever someone signs in, within the same transaction, and again after it if that mattered.
        self.arrived: Callable[[Session, str], bool] = lambda _session, _person: False
        self.after_arrival: Callable[[], None] = lambda: None
        # Told before it changes whether someone can sign in.
        self.changing: Callable[[Session, str], None] = lambda _session, _person: None

    def add(self, name: str, role: str, actor: str = "vault") -> tuple[User, str]:
        """Create a person and return their key, which is shown this once and never again."""
        with self._db.write() as session:
            added = self.add_in(session, name, role, actor)
        self._changed()
        return added

    def add_in(self, session: Session, name: str, role: str, actor: str = "vault") -> tuple[User, str]:
        """The same, inside a transaction that does more."""
        name = same_spelling(" ".join("".join(c if c.isprintable() else " " for c in name).split()))
        if not 1 <= len(name) <= 80:
            raise BadName("Use a name between 1 and 80 characters.")
        if role not in ROLES:
            raise BadName("Choose admin, archivist or reader.")
        if name in {same_spelling(taken) for taken in session.scalars(select(User.name))}:
            raise BadName("Someone here already has that name.")
        key = new_access_key()
        user = User(name=name, role=role, key_sha256=fingerprint(key))
        session.add(user)
        session.flush()
        self._ledger.append(session, "person.added", actor=actor, person=user.id, role=role)
        return user, key

    def replace_key(self, user_id: str, actor: str) -> str | None:
        """Issue a new key. The old one and every open session stop working immediately."""
        key = new_access_key()
        with self._db.write() as session:
            user = session.get(User, user_id)
            if user is None:
                return None
            self.changing(session, user_id)
            user.key_sha256 = fingerprint(key)
            _shut_out(session, user_id)
            self._ledger.append(session, "person.key_replaced", actor=actor, person=user_id)
        self._changed()
        return key

    def set_active(self, user_id: str, active: bool, actor: str) -> bool:
        with self._db.write() as session:
            user = session.get(User, user_id)
            if user is None:
                return False
            if user.active != active:
                self.changing(session, user_id)
                user.active = active
                _shut_out(session, user_id)
                kind = "person.restored" if active else "person.suspended"
                self._ledger.append(session, kind, actor=actor, person=user_id)
        self._changed()
        return True

    def everyone(self) -> list[User]:
        with self._db.read() as session:
            return list(session.scalars(select(User).order_by(User.name)))

    def by_key(self, key: str) -> User | None:
        with self._db.read() as session:
            return session.scalar(select(User).where(User.key_sha256 == fingerprint(key), User.active))

    def by_name(self, name: str) -> User | None:
        with self._db.read() as session:
            either = User.name.in_({name, same_spelling(name)})
            return session.scalar(select(User).where(either, User.active))

    def sign_in(self, key: str) -> tuple[User, str] | None:
        """Swap an access key for a session token.

        Checked and opened in one transaction, so a key replaced meanwhile cannot leave a session behind.
        """
        return self.open_session(User.key_sha256 == fingerprint(key))

    def sign_in_as(self, name: str) -> tuple[User, str] | None:
        """Open a session without a key. Only for the demonstration account."""
        return self.open_session(User.name == name)

    def open_session(self, who: ColumnElement[bool]) -> tuple[User, str] | None:
        """For the one active person this describes. Whoever calls this has checked that it is them."""
        token = secrets.token_urlsafe(32)
        with self._db.write() as session:
            user = session.scalar(select(User).where(who, User.active))
            if user is None:
                return None
            session.execute(delete(LoginSession).where(LoginSession.expires_at < now()))
            session.add(
                LoginSession(
                    token_sha256=fingerprint(token),
                    user_id=user.id,
                    expires_at=stamp(datetime.now(UTC) + self._lifetime),
                )
            )
            mattered = self.arrived(session, user.id)
        if mattered:
            self.after_arrival()
        return user, token

    def by_session(self, token: str) -> User | None:
        with self._db.read() as session:
            return session.scalar(
                select(User)
                .join(LoginSession, LoginSession.user_id == User.id)
                .where(LoginSession.token_sha256 == fingerprint(token), LoginSession.expires_at > now())
                .where(User.active)
            )

    def close_session(self, token: str) -> None:
        with self._db.write() as session:
            session.execute(delete(LoginSession).where(LoginSession.token_sha256 == fingerprint(token)))
