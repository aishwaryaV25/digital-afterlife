"""Asking for an account from outside.

A visitor gets a key at once, and it opens nothing until an admin has approved the request. So nobody has to
pass a key on, and the vault needs no way to send messages. Like any key, only its SHA-256 is stored.

Two visitors can give the same name. Each is shown a short code as well, so that an admin can tell whose
request it is without asking for the key.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select

from .db import AccountRequest, Database, Login, User, stamp
from .people import KEY_PREFIX, BadName, People, fingerprint

KEPT_FOR = timedelta(days=14)
# Anyone can ask, so there has to be an end to what they can fill.
MOST_WAITING = 100


class TooMany(Exception):
    """So many people are waiting that nobody else can ask for now."""


def _one_line(text: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def oldest() -> str:
    """Requests from before this have run out."""
    return stamp(datetime.now(UTC) - KEPT_FOR)


def code_of(key_sha256: str) -> str:
    return f"{key_sha256[:4]}-{key_sha256[4:8]}".upper()


class Requests:
    def __init__(self, db: Database, people: People, changed: Callable[[], None] = lambda: None) -> None:
        self._db, self._people, self._changed = db, people, changed

    def ask(self, name: str, note: str = "", login: tuple[str, str] | None = None) -> tuple[str, str]:
        """Keep a request. Returns the key that will work once it is approved, and the code to tell it by.

        A name or an address that is taken is not refused here. That would tell a stranger who has an account.
        The login is an address and the hash of a password.
        """
        name, note = _one_line(name), _one_line(note)
        if not 1 <= len(name) <= 80:
            raise BadName("Use a name between 1 and 80 characters.")
        if len(note) > 500:
            raise BadName("Keep the message under 500 characters.")
        key = KEY_PREFIX + secrets.token_urlsafe(32)
        with self._db.write() as session:
            session.execute(delete(AccountRequest).where(AccountRequest.created_at <= oldest()))
            if (session.scalar(select(func.count()).select_from(AccountRequest)) or 0) >= MOST_WAITING:
                raise TooMany("Too many people are waiting for an answer. Please try again in a few days.")
            email, password = login or (None, None)
            session.add(
                AccountRequest(
                    name=name, note=note, key_sha256=fingerprint(key), email=email, password=password
                )
            )
        return key, code_of(fingerprint(key))

    def waiting(self) -> list[AccountRequest]:
        """Those that nobody has answered, oldest first."""
        with self._db.read() as session:
            current = AccountRequest.created_at > oldest()
            order = AccountRequest.created_at, AccountRequest.id
            return list(session.scalars(select(AccountRequest).where(current).order_by(*order)))

    def is_waiting(self, key: str) -> bool:
        with self._db.read() as session:
            mine = AccountRequest.key_sha256 == fingerprint(key), AccountRequest.created_at > oldest()
            return session.scalar(select(AccountRequest.id).where(*mine)) is not None

    def approve(self, request_id: str, role: str, actor: str, name: str | None = None) -> User | None:
        """Make an account that opens with the key the visitor already has. None if they no longer wait."""
        with self._db.write() as session:
            request = session.get(AccountRequest, request_id)
            if request is None or request.created_at <= oldest():
                return None
            user, _ = self._people.add_in(session, request.name if name is None else name, role, actor)
            user.key_sha256 = request.key_sha256
            if request.email and request.password:
                taken = session.scalar(select(Login.user_id).where(Login.email == request.email))
                if taken:
                    raise BadName(
                        "Another account here uses the email address in this request. Decline it, and ask "
                        "them to use the account they have or another address."
                    )
                session.add(Login(user_id=user.id, email=request.email, password=request.password))
            session.delete(request)
        self._changed()  # Only now. The recovery kits should have this person, and this key.
        return user

    def decline(self, request_id: str) -> bool:
        """Forget the request, and with it everything the visitor wrote."""
        with self._db.write() as session:
            found = session.execute(delete(AccountRequest).where(AccountRequest.id == request_id))
            return found.rowcount == 1
