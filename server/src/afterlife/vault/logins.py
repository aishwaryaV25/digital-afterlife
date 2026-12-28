"""Signing in with an email address and a password.

This is a second way in, next to the access key, which goes on working and is the spare for a password that
was forgotten. The address is only a name to sign in with. The vault sends no messages, so nobody has shown
that it is theirs, and nothing here may rely on it.

People choose passwords that can be guessed, which a random key cannot. So they are stored with scrypt, which
makes every guess slow, and only a few wrong ones are allowed for an address in a while. The count is in the
catalogue, because several vaults may share it.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, exists, func, select
from sqlalchemy.orm import Session

from .db import AccountRequest, Database, Login, LoginSession, SignInLink, SignInTry, User, now, stamp
from .ledger import Ledger
from .people import BadName, People, fingerprint
from .requests import oldest

SHORTEST, LONGEST = 12, 200
MOST_TRIES, TRIES_COUNT_FOR = 10, timedelta(minutes=15)
LINK_WORKS_FOR = timedelta(hours=24)

# 32 MB and roughly a tenth of a second for each. OWASP lists these numbers as enough.
COST, BLOCK, LANES = 2**15, 8, 3
# So that many at once can neither fill the memory nor keep every thread from other work.
AT_ONCE, PATIENCE = threading.BoundedSemaphore(4), 5.0

EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s]+\.[^@\s.]+")


class TooManyTries(Exception):
    """Someone may be guessing."""


class Busy(Exception):
    """More people are signing in than this computer can check at once."""


class NotProven(Exception):
    """Whoever is signed in here could not show that the account is theirs."""


def address(email: str) -> str:
    """One spelling for each address. Raises BadName for what cannot be one."""
    email = unicodedata.normalize("NFC", email).strip().lower()
    if len(email) > 254 or not email.isprintable() or not EMAIL.fullmatch(email):
        raise BadName("Enter a whole email address, such as priya@example.org.")
    return email


def acceptable(password: str, email: str) -> None:
    """Length is what counts. Rules about capitals and digits mostly make passwords hard to remember."""
    if len(password) < SHORTEST:
        raise BadName(f"Use at least {SHORTEST} characters. Four unrelated words are easy to remember.")
    if len(password) > LONGEST:
        raise BadName(f"Keep the password under {LONGEST} characters.")
    if len(set(password)) < 5:
        raise BadName("That repeats the same few characters. Four unrelated words are easy to remember.")
    if email.partition("@")[0] == password.lower() or email == password.lower():
        raise BadName("Your email address is the first thing anyone would try. Choose something else.")


def _scrypt(password: str, salt: bytes, cost: int, block: int, lanes: int) -> bytes:
    # The same text can reach us in several encodings, depending on the keyboard.
    text = unicodedata.normalize("NFKC", password).encode()
    if not AT_ONCE.acquire(timeout=PATIENCE):
        raise Busy("Many people are signing in right now. Please try again in a moment.")
    try:
        room = 2 * 128 * cost * block
        return hashlib.scrypt(text, salt=salt, n=cost, r=block, p=lanes, maxmem=room, dklen=32)
    finally:
        AT_ONCE.release()


def hashed(password: str) -> str:
    """What is stored. It says how it was made, so that the numbers can be raised later."""
    salt = secrets.token_bytes(16)
    made = _scrypt(password, salt, COST, BLOCK, LANES)
    return f"scrypt${COST}${BLOCK}${LANES}${salt.hex()}${made.hex()}"


def matches(password: str, stored: str) -> bool:
    _, cost, block, lanes, salt, expected = stored.split("$")
    made = _scrypt(password, bytes.fromhex(salt), int(cost), int(block), int(lanes))
    return hmac.compare_digest(made.hex(), expected)


# Checked when nobody has the address, so that the answer takes as long as for someone who does.
NOBODY = f"scrypt${COST}${BLOCK}${LANES}${'00' * 16}${'00' * 32}"


class Logins:
    def __init__(
        self, db: Database, ledger: Ledger, people: People, changed: Callable[[], None] = lambda: None
    ) -> None:
        self._db, self._ledger, self._people, self._changed = db, ledger, people, changed

    # --- signing in ---------------------------------------------------------------------------------

    def sign_in(self, email: str, password: str) -> tuple[User, str] | None:
        """Open a session. None for a wrong password, an unknown address and a suspended person alike."""
        email = address(email)
        with self._counted(email):
            with self._db.read() as session:
                stored = session.scalar(select(Login.password).where(Login.email == email))
            if not matches(password, stored or NOBODY):
                return None
            # The password may have been changed while this one was checked.
            still = exists().where(Login.user_id == User.id, Login.email == email, Login.password == stored)
            opened = self._people.open_session(still)
        if opened:
            self._forgive(email)
        return opened

    def is_waiting(self, email: str, password: str) -> bool:
        """Whether this belongs to somebody whose request has not been answered. Ask only after sign_in."""
        with self._db.read() as session:
            asked = AccountRequest.email == address(email), AccountRequest.created_at > oldest()
            newest = select(AccountRequest.password).where(*asked).order_by(AccountRequest.created_at.desc())
            stored = session.scalar(newest.limit(1))
        return matches(password, stored or NOBODY)

    @contextmanager
    def _counted(self, who: str) -> Iterator[None]:
        """Count a try before it is made. Whoever turns out to be right has to be forgiven.

        Counting afterwards would let any number of guesses through that are made at the same moment.
        """
        bucket = fingerprint(who)
        since = stamp(datetime.now(UTC) - TRIES_COUNT_FOR)
        with self._db.write() as session:
            session.execute(delete(SignInTry).where(SignInTry.at <= since))
            made = select(func.count()).select_from(SignInTry).where(SignInTry.bucket == bucket)
            if (session.scalar(made) or 0) >= MOST_TRIES:
                raise TooManyTries(
                    "Too many wrong tries. Wait 15 minutes, or use your access key, which always works."
                )
            session.add(SignInTry(bucket=bucket))
        yield

    def _forgive(self, who: str) -> None:
        with self._db.write() as session:
            session.execute(delete(SignInTry).where(SignInTry.bucket == fingerprint(who)))

    # --- a person's own email and password ----------------------------------------------------------

    def of(self, user_id: str) -> Login | None:
        with self._db.read() as session:
            return session.get(Login, user_id)

    def emails(self) -> dict[str, str]:
        with self._db.read() as session:
            return {login.user_id: login.email for login in session.scalars(select(Login))}

    def change(self, user_id: str, email: str, password: str, proof: str, keep: str | None = None) -> None:
        """Set both. The proof is the password or access key they have now, because a browser that someone
        left open must not be enough. Every session but the one to keep ends."""
        email = address(email)
        acceptable(password, email)
        self._prove(user_id, proof)
        made = hashed(password)
        with self._db.write() as session:
            self.set_in(session, user_id, email, made)
            others = LoginSession.user_id == user_id, LoginSession.token_sha256 != fingerprint(keep or "")
            session.execute(delete(LoginSession).where(*others))
            self._ledger.append(session, "person.password_set", actor=user_id, person=user_id)
        self._changed()

    def forget(self, user_id: str, key: str) -> None:
        """Delete the address and the password. It takes the key, which is the only way in afterwards."""
        with self._db.write() as session:
            user = session.get(User, user_id)
            if user is None or not hmac.compare_digest(user.key_sha256, fingerprint(key.strip())):
                raise NotProven("That is not your access key. You need it once the password is gone.")
            self._people.changing(session, user_id)
            if session.execute(delete(Login).where(Login.user_id == user_id)).rowcount:
                self._ledger.append(session, "person.password_removed", actor=user_id, person=user_id)
        self._changed()

    def _prove(self, user_id: str, proof: str) -> None:
        with self._db.read() as session:
            key = session.scalar(select(User.key_sha256).where(User.id == user_id)) or ""
            stored = session.scalar(select(Login.password).where(Login.user_id == user_id))
        if hmac.compare_digest(key, fingerprint(proof.strip())):
            return
        if stored is None:
            raise NotProven("That is not your access key.")
        with self._counted(user_id):
            if not matches(proof, stored):
                raise NotProven("That is neither your password nor your access key.")
        self._forgive(user_id)

    def set_in(self, session: Session, user_id: str, email: str, made: str) -> None:
        """Inside a transaction that does more."""
        if session.scalar(select(Login.user_id).where(Login.email == email, Login.user_id != user_id)):
            raise BadName("Another account here uses that email address.")
        login = session.get(Login, user_id)
        if login is None:
            self._people.changing(session, user_id)
            session.add(Login(user_id=user_id, email=email, password=made))
        else:
            login.email, login.password, login.changed_at = email, made, now()
        # Whoever still has a link from before must not be able to undo this.
        session.execute(delete(SignInLink).where(SignInLink.user_id == user_id))
        session.flush()

    # --- links from an admin ------------------------------------------------------------------------

    def new_link(self, user_id: str, actor: str) -> tuple[str, str] | None:
        """A secret that lets one person choose a new password, once. Also returns when it runs out.

        The password they have goes on working until then, so a link made by mistake locks nobody out.
        """
        token, until = secrets.token_urlsafe(32), stamp(datetime.now(UTC) + LINK_WORKS_FOR)
        with self._db.write() as session:
            user = session.get(User, user_id)
            if user is None or not user.active:
                return None
            stale = (SignInLink.user_id == user_id) | (SignInLink.expires_at <= now())
            session.execute(delete(SignInLink).where(stale))
            session.add(SignInLink(token_sha256=fingerprint(token), user_id=user_id, expires_at=until))
            self._ledger.append(session, "person.link_made", actor=actor, person=user_id)
        return token, until

    def behind_link(self, token: str) -> tuple[User, str | None] | None:
        """Whose link this is, and the address they sign in with."""
        with self._db.read() as session:
            user = self._linked(session, token)
            if user is None:
                return None
            return user, session.scalar(select(Login.email).where(Login.user_id == user.id))

    def use_link(self, token: str, email: str, password: str) -> tuple[User, str] | None:
        """Set the password and sign in. Everyone who was signed in as this person is signed out."""
        email = address(email)
        acceptable(password, email)
        if self.behind_link(token) is None:
            return None
        made = hashed(password)
        with self._db.write() as session:
            user = self._linked(session, token)
            if user is None:
                return None
            self.set_in(session, user.id, email, made)
            session.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
            session.execute(delete(SignInTry).where(SignInTry.bucket == fingerprint(email)))
            self._ledger.append(session, "person.password_set", actor=user.id, person=user.id)
        self._changed()
        return self._people.open_session(User.id == user.id)

    @staticmethod
    def _linked(session: Session, token: str) -> User | None:
        mine = SignInLink.token_sha256 == fingerprint(token), SignInLink.expires_at > now()
        return session.scalar(select(User).join(SignInLink).where(*mine, User.active))
