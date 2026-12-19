"""Asking for an account from outside.

A visitor gets a key at once, and it opens nothing until an admin has approved the request. So nobody has to
pass a key on, and the vault needs no way to send messages. Like any key, only its SHA-256 is stored.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select

from .db import AccountRequest, Database, User, stamp
from .people import KEY_PREFIX, BadName, People, fingerprint

KEPT_FOR = timedelta(days=14)
# Anyone can ask, so there has to be an end to what they can fill.
MOST_WAITING = 100


class TooMany(Exception):
    """So many people are waiting that nobody else can ask for now."""


def _one_line(text: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _oldest() -> str:
    return stamp(datetime.now(UTC) - KEPT_FOR)


class Requests:
    def __init__(self, db: Database, people: People) -> None:
        self._db, self._people = db, people

    def ask(self, name: str, note: str = "") -> str:
        """Keep a request and return the key that will work once it is approved.

        A name that is taken is not refused here. That would tell a stranger who has an account.
        """
        name, note = _one_line(name), _one_line(note)
        if not 1 <= len(name) <= 80:
            raise BadName("Use a name between 1 and 80 characters.")
        if len(note) > 500:
            raise BadName("Keep the message under 500 characters.")
        key = KEY_PREFIX + secrets.token_urlsafe(32)
        with self._db.write() as session:
            session.execute(delete(AccountRequest).where(AccountRequest.created_at <= _oldest()))
            if (session.scalar(select(func.count()).select_from(AccountRequest)) or 0) >= MOST_WAITING:
                raise TooMany("Too many people are waiting for an answer. Please try again in a few days.")
            session.add(AccountRequest(name=name, note=note, key_sha256=fingerprint(key)))
        return key

    def waiting(self) -> list[AccountRequest]:
        """Those that nobody has answered, oldest first."""
        with self._db.read() as session:
            current = AccountRequest.created_at > _oldest()
            order = AccountRequest.created_at, AccountRequest.id
            return list(session.scalars(select(AccountRequest).where(current).order_by(*order)))

    def is_waiting(self, key: str) -> bool:
        with self._db.read() as session:
            mine = AccountRequest.key_sha256 == fingerprint(key), AccountRequest.created_at > _oldest()
            return session.scalar(select(AccountRequest.id).where(*mine)) is not None

    def approve(self, request_id: str, role: str, actor: str, name: str | None = None) -> User | None:
        """Make an account that opens with the key the visitor already has. None if they no longer wait."""
        with self._db.write() as session:
            request = session.get(AccountRequest, request_id)
            if request is None or request.created_at <= _oldest():
                return None
            user, _ = self._people.add_in(session, request.name if name is None else name, role, actor)
            user.key_sha256 = request.key_sha256
            session.delete(request)
            return user

    def decline(self, request_id: str) -> bool:
        """Forget the request, and with it everything the visitor wrote."""
        with self._db.write() as session:
            found = session.execute(delete(AccountRequest).where(AccountRequest.id == request_id))
            return found.rowcount == 1
