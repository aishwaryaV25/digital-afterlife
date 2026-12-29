"""The HTTP API, and the console it serves."""

# Annotations are evaluated here on purpose: FastAPI reads the ones defined inside create_app.

import asyncio
import hashlib
import hmac
import json
import logging
import tempfile
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from datetime import date
from functools import partial
from pathlib import Path
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from prometheus_client.exposition import choose_encoder
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, OperationalError
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from afterlife import __version__
from afterlife.core import canonical, merkle
from afterlife.environments.rebuild import plan
from afterlife.environments.sbom import cyclonedx
from afterlife.only_one import AlreadyRunning

from . import capsule, rebuilds, report
from .archive import NotFound, Rejected, Submission
from .asking import LONGEST
from .compare import compare
from .config import Settings
from .db import Asset, Rebuild, User, Version
from .handover import Outdated, Wish, Wishes
from .kinds import Kind
from .kit import KitTooLarge, key_from
from .ledger import count_unrecovered
from .logins import Busy, NotProven, TooManyTries, acceptable, address, hashed
from .members import PRIVATE
from .metrics import Metrics
from .nodes import NodeRefused, Unreachable
from .objects import ChangedOnTheWay, NotEnoughNodes, Unrecoverable
from .once import Once
from .people import VISITOR, BadName, has_key
from .requests import TooMany, code_of
from .service import Vault
from .views import Views, visible_events

log = logging.getLogger("afterlife.api")

COOKIE = "afterlife_session"
SMALL_BODY = 64 << 10
APP_POLICY = (
    "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
MAPPED = 1000
# Stored files come from anyone. Nothing in them may run with this site's privileges.
INERT = {"Content-Security-Policy": "sandbox; default-src 'none'", "Cache-Control": "private, no-store"}


class Listener:
    """One open browser. Topics that pile up while it is slow become one, so there is never a backlog.

    Used only while holding the lock of the Topics it belongs to.
    """

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.ready = asyncio.Event()
        self.topics: set[str] = set()

    def tell(self, topic: str) -> None:
        # One wake-up is enough until the topics have been taken.
        if not self.topics and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.ready.set)
        self.topics.add(topic)

    def take(self) -> list[str]:
        self.ready.clear()
        topics, self.topics = sorted(self.topics), set()
        return topics


class Topics:
    """Tells open browsers which lists are out of date.

    It carries no content and goes to everyone signed in. That something happened is not a secret here: the
    size of the ledger is open to all of them, so that they can check it. Requests for an account are not in
    the ledger, so only admins hear of those.
    """

    ADMINS_ONLY = frozenset({"requests"})

    def __init__(self) -> None:
        self._listeners: set[Listener] = set()
        self._lock = threading.Lock()
        self.also: Callable[[str], None] = lambda _topic: None
        # Where several vaults share an archive, the others have browsers of their own.
        self.beyond: Callable[[str], None] = lambda _topic: None
        self._closed = False

    def announce(self, topic: str) -> None:
        self.also(topic)
        self.deliver(topic)
        self.beyond(topic)

    def close(self) -> None:
        """End every stream. Browsers then connect again, and by that time to another vault."""
        self._closed = True
        self.deliver("bye")

    def deliver(self, topic: str) -> None:
        """Tell the browsers that are connected here."""
        if topic in PRIVATE:
            return
        with self._lock:
            for listener in self._listeners:
                listener.tell(topic)

    async def listen(self, pause: float = 20) -> AsyncIterator[list[str]]:
        """Yields the topics that changed, or an empty list after a pause with none."""
        listener = Listener()
        with self._lock:
            self._listeners.add(listener)
        try:
            yield ["hello"]
            while not self._closed:
                with suppress(TimeoutError):
                    await asyncio.wait_for(listener.ready.wait(), timeout=pause)
                with self._lock:
                    changed = listener.take()
                if self._closed:
                    return
                yield changed
        finally:
            with self._lock:
                self._listeners.discard(listener)


class Guard:
    """Wraps every request: caps its size, adds security headers, measures it, and notices changes."""

    def __init__(
        self,
        app: ASGIApp,
        max_upload: int,
        after_change: Callable[[], None],
        answered: Callable[[str, str, int, float], None] = lambda *_: None,
    ) -> None:
        self._app, self._max_upload, self._after_change = app, max_upload, after_change
        self._answered = answered

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        uploading = scope["method"] == "POST" and scope["path"].startswith("/api/assets")
        limit = self._max_upload + SMALL_BODY if uploading else SMALL_BODY
        received, started, answering = 0, time.perf_counter(), False

        def count(status: int) -> None:
            # The pattern, not the address, which would make a new series for every asset.
            route = getattr(scope.get("route"), "path", "none")
            self._answered(scope["method"], route, status, time.perf_counter() - started)

        async def limited() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(413, f"The limit is {self._max_upload >> 20} MB per file.")
            return message

        async def secured(message: Message) -> None:
            nonlocal answering
            if message["type"] == "http.response.start":
                answering = True
                present = {name.lower() for name, _ in message["headers"]}
                for name, value in (
                    (b"content-security-policy", APP_POLICY.encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"cross-origin-opener-policy", b"same-origin"),
                    (b"cross-origin-resource-policy", b"same-origin"),
                ):
                    if name not in present:
                        message["headers"].append((name, value))
                asking = scope["method"] in {"GET", "HEAD", "OPTIONS"} or scope["path"] == "/api/ask"
                if not asking and message["status"] < 400:
                    self._after_change()
                count(message["status"])
            await send(message)

        try:
            await self._app(scope, limited, secured)
        except ClientDisconnect:
            raise  # Nobody is left to see an answer.
        except Exception:
            if not answering:
                count(500)  # That is what becomes of it further out.
            raise


STALE_LINK = "This link has been used, has run out, or was replaced by a newer one. Ask an admin for another."

# --- request bodies -------------------------------------------------------------------------------------


class SignIn(BaseModel):
    key: str = Field(min_length=1, max_length=200)


class PasswordSignIn(BaseModel):
    email: str = Field(max_length=300)
    password: str = Field(max_length=300)


class LinkToken(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class LinkUse(PasswordSignIn, LinkToken):
    pass


class LoginChange(PasswordSignIn):
    proof: str = Field(max_length=300)


class LoginRemoval(BaseModel):
    key: str = Field(max_length=300)


class NewPerson(BaseModel):
    name: str = Field(max_length=200)
    role: Literal["admin", "archivist", "reader"]


class AccountRequest(BaseModel):
    name: str = Field(max_length=200)
    note: str = Field(default="", max_length=1000)
    # Optional, and only together.
    email: str | None = Field(default=None, max_length=300)
    password: str | None = Field(default=None, max_length=300)


class Approval(BaseModel):
    role: Literal["admin", "archivist", "reader"]
    name: str | None = Field(default=None, max_length=200)


class PersonChange(BaseModel):
    active: bool


class KeySaved(BaseModel):
    recipient: str = Field(max_length=100)


class NewGift(BaseModel):
    person: str = Field(max_length=19)
    asset: str | None = Field(default=None, max_length=19)
    opens_on: str | None = Field(default=None, max_length=10)


class NewPlan(BaseModel):
    revision: int | None = Field(default=None, ge=0)
    """Of the plan that this replaces. None if there was none."""
    silent_days: int
    grace_days: int
    needed: int = 0
    helpers: list[str] = Field(default_factory=list, max_length=100)
    gifts: list[NewGift] = Field(max_length=500)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=LONGEST)
    today: date = Field(ge=date(1970, 1, 1), le=date(9000, 1, 1))
    """Where the person is, which can be another day than here."""
    groq: bool = False
    """Whether they were told that their question goes to Groq. If not, it stays here."""


class Days(BaseModel):
    days: int = Field(ge=1, le=2000)


class Drill(BaseModel):
    action: Literal["corrupt", "delete", "offline", "online"]
    asset: str | None = None
    version: int | None = None

    @model_validator(mode="after")
    def _names_a_copy_or_a_node(self) -> Self:
        if self.action in {"offline", "online"}:
            if self.asset is not None or self.version is not None:
                raise ValueError("This drill affects the whole node, so leave out the asset and version.")
        elif self.asset is None or self.version is None:
            raise ValueError("Say which version's copy to damage.")
        return self


def create_app(vault: Vault, topics: Topics) -> FastAPI:
    settings: Settings = vault.settings

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        vault.start()
        yield
        await run_in_threadpool(vault.close)

    app = FastAPI(
        title="Digital Afterlife Protocol",
        version=__version__,
        lifespan=lifespan,
        openapi_url="/api/openapi.json",
        # The interactive pages load scripts from another site, which the content policy rightly refuses.
        docs_url=None,
        redoc_url=None,
    )
    app.state.vault = vault
    once = Once()
    # Anything that changed something probably added to the ledger, so have it witnessed soon.
    metrics = Metrics(vault)
    topics.also = metrics.heard
    topics.beyond = vault.members.tell
    vault.members.listeners.append(topics.deliver)
    app.add_middleware(
        Guard,
        max_upload=settings.max_upload,
        after_change=vault.monitor.nudge,
        answered=metrics.answered,
    )

    # --- who is asking --------------------------------------------------------------------------------

    def same_site(request: Request) -> None:
        """Refuse state changes that another website asked this browser to make."""
        origin = request.headers.get("origin")
        if origin is not None:
            allowed = urlsplit(origin).netloc == request.headers.get("host")
        else:
            allowed = request.headers.get("sec-fetch-site") in {"same-origin", "none"}
        if not allowed:
            raise HTTPException(403, "This request came from another site.")

    def signed_in(request: Request) -> User:
        scheme, _, key = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer":
            user = vault.people.by_key(key.strip())
        else:
            token = request.cookies.get(COOKIE)
            if settings.demo_read_only and token == VISITOR:
                user = vault.people.by_name(VISITOR)
            else:
                user = vault.people.by_session(token) if token else None
            if user and request.method not in {"GET", "HEAD"}:
                same_site(request)
        if user is None:
            raise HTTPException(401, "Sign in to continue.")
        # Every tab of a browser shares one cookie. An upload that one person began must not end up belonging
        # to whoever signed in since.
        if request.headers.get("x-afterlife-user", user.id) != user.id:
            raise HTTPException(409, "Someone else has signed in here since. Reload the page.")
        return user

    def admin(user: Annotated[User, Depends(signed_in)]) -> User:
        if user.role != "admin":
            raise HTTPException(403, "Only an admin can do this.")
        return user

    def contributor(user: Annotated[User, Depends(signed_in)]) -> User:
        if user.role == "reader":
            raise HTTPException(403, "Your account can read but not add or change anything.")
        return user

    def themselves(user: Annotated[User, Depends(signed_in)]) -> User:
        if settings.demo_read_only:
            raise HTTPException(403, "Everyone shares this account, so it cannot speak for anyone.")
        return user

    Anyone = Annotated[User, Depends(signed_in)]
    Themselves = Annotated[User, Depends(themselves)]
    Admin = Annotated[User, Depends(admin)]
    Contributor = Annotated[User, Depends(contributor)]

    for kind, status, message in (
        (NotFound, 404, "There is nothing here, or it is not shared with you."),
        (Unrecoverable, 503, None),
        (NotEnoughNodes, 503, None),
        (ChangedOnTheWay, 503, None),
        (capsule.NotWitnessedYet, 409, "The newest history is still being witnessed. Try again in a moment."),
        (Outdated, 409, "Your plan was changed in another window. Reload the page to see it."),
        (Rejected, 422, None),
        (KitTooLarge, 422, None),
        (BadName, 422, None),
        (TooMany, 429, None),
        (TooManyTries, 429, None),
        (NotProven, 403, None),
        (Busy, 503, None),
        # Both pass by themselves, and another vault may be fine.
        (AlreadyRunning, 503, "This vault has lost touch with its catalogue. Please try again."),
        (DBAPIError, 503, "The catalogue does not answer. Please try again."),
    ):

        def respond(
            _request: Request, error: Exception, status: int = status, message: Any = message
        ) -> JSONResponse:
            # Not if the question was wrong. The database also cuts off a vault that froze while it wrote.
            if isinstance(error, DBAPIError) and not (
                isinstance(error, OperationalError) or error.connection_invalidated
            ):
                raise error
            if status == 503 and message:
                log.warning("%s: %s", type(error).__name__, str(error).splitlines()[0])
            again = {"Retry-After": "2"} if status == 503 else None
            return JSONResponse({"detail": message or str(error)}, status_code=status, headers=again)

        app.add_exception_handler(kind, respond)

    api = APIRouter(prefix="/api")

    # --- sessions and people --------------------------------------------------------------------------

    def me(user: User) -> dict[str, Any]:
        return {"id": user.id, "name": user.name, "role": user.role}

    def not_in_public_demo() -> None:
        """Everyone there is the same visitor."""
        if settings.demo_read_only:
            raise HTTPException(403, "This demonstration has no accounts of its own.")

    def begin(user: User, token: str) -> JSONResponse:
        response = JSONResponse(me(user))
        response.set_cookie(
            COOKIE,
            token,
            max_age=settings.session_hours * 3600,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="strict",
        )
        return response

    @api.get("/about")
    def about() -> dict[str, Any]:
        """What anyone may know before signing in."""
        return {
            "name": settings.name,
            "version": __version__,
            "demo": settings.demo,
            "demo_read_only": settings.demo_read_only,
            "account_requests": settings.account_requests,
            "notice": settings.notice,
            "groq": settings.groq_key is not None,
        }

    @api.post("/session", dependencies=[Depends(same_site)])
    def sign_in(body: SignIn) -> JSONResponse:
        key = body.key.strip()
        # Asked first. Otherwise a key approved between the two questions would seem to be unknown.
        waiting = vault.requests.is_waiting(key)
        opened = vault.people.sign_in(key)
        if opened is None and waiting:
            raise HTTPException(403, "An admin has not approved this key yet. Try again later.")
        if opened is None:
            raise HTTPException(401, "That key is not recognised. Check that you copied all of it.")
        return begin(*opened)

    @api.post("/session/password", dependencies=[Depends(same_site)])
    def sign_in_with_password(body: PasswordSignIn) -> JSONResponse:
        if settings.demo_read_only:
            raise HTTPException(404, "This demonstration has no accounts. Look inside without one.")
        opened = vault.logins.sign_in(body.email, body.password)
        if opened is None and vault.logins.is_waiting(body.email, body.password):
            raise HTTPException(403, "An admin has not approved your request yet. Try again later.")
        if opened is None:
            raise HTTPException(401, "That email address and password do not belong together here.")
        return begin(*opened)

    @api.post("/session/link/look", dependencies=[Depends(same_site)])
    def look_at_link(body: LinkToken) -> dict[str, Any]:
        """Who a link from an admin is for. Whoever has it could set the password anyway."""
        found = vault.logins.behind_link(body.token)
        if found is None:
            raise HTTPException(404, STALE_LINK)
        return {"name": found[0].name, "email": found[1]}

    @api.post("/session/link", dependencies=[Depends(same_site)])
    def use_link(body: LinkUse) -> JSONResponse:
        """Choose an email address and a password with a link from an admin, and sign in. It works once."""
        opened = vault.logins.use_link(body.token, body.email, body.password)
        if opened is None:
            raise HTTPException(404, STALE_LINK)
        vault.ledger.publish_soon()
        topics.announce("people")
        return begin(*opened)

    @api.post("/session/demo", dependencies=[Depends(same_site)])
    def sign_in_to_demo() -> JSONResponse:
        if settings.demo_read_only:
            # The same for everyone, and nothing to remember. A hosting service may run several copies of the
            # demo, and any of them can answer the next request. Nobody gains anything by knowing it.
            visitor = vault.people.by_name(VISITOR) if settings.demo else None
            opened = (visitor, VISITOR) if visitor else None
        else:
            opened = vault.people.sign_in_as("Demo curator") if settings.demo else None
        if opened is None:
            raise HTTPException(404, "This vault is not a demo.")
        return begin(*opened)

    @api.delete("/session")
    def sign_out(request: Request, _user: Anyone) -> JSONResponse:
        if token := request.cookies.get(COOKIE):
            vault.people.close_session(token)
        response = JSONResponse({})
        response.delete_cookie(COOKIE)
        return response

    @api.get("/me")
    def who(user: Anyone) -> dict[str, Any]:
        return me(user) | {
            "faults": settings.allow_faults and user.role == "admin",
            "max_upload": settings.max_upload,
            "encrypted": settings.encrypt,
            "policies": [
                {"id": option.id, **settings.describe(option.k, option.n)} for option in settings.policies
            ],
        }

    @api.get("/me/room")
    def my_room(user: Anyone) -> dict[str, int]:
        """How much this person has stored, and how much they may. 0 means that there is no limit."""
        with vault.db.read() as session:
            return {"used": vault.archive.used(session, user.id), "room": settings.room_per_person}

    @api.get("/me/login")
    def my_login(user: Anyone) -> dict[str, str | None]:
        login = vault.logins.of(user.id)
        return {"email": login and login.email, "changed_at": login and login.changed_at}

    @api.put("/me/login", dependencies=[Depends(not_in_public_demo)])
    def change_my_login(body: LoginChange, request: Request, user: Anyone) -> dict[str, bool]:
        """Set the email address and password to sign in with. Ends every other session of this person."""
        keep = request.cookies.get(COOKIE)
        vault.logins.change(user.id, body.email, body.password, body.proof, keep=keep)
        topics.announce("people")
        return {"recorded": vault.ledger.publish_soon()}

    @api.post("/me/login/remove", dependencies=[Depends(not_in_public_demo)])
    def remove_my_login(body: LoginRemoval, user: Anyone) -> dict[str, bool]:
        """Delete the address and the password. The access key is then the only way in."""
        vault.logins.forget(user.id, body.key)
        topics.announce("people")
        return {"recorded": vault.ledger.publish_soon()}

    @api.get("/people")
    def people(user: Anyone) -> list[dict[str, Any]]:
        """Names are visible to anyone who can share something. Roles and status are for admins."""
        if user.role == "reader":
            return []
        everyone = vault.people.everyone()
        if user.role == "admin":
            emails, silent = vault.logins.emails(), vault.handover.running()
            return [
                me(p)
                | {
                    "active": p.active,
                    "created_at": p.created_at,
                    "email": emails.get(p.id),
                    "locked_out": not has_key(p.key_sha256) and p.id not in emails,
                    "passed_on_at": silent.get(p.id),
                }
                for p in everyone
            ]
        return [{"id": p.id, "name": p.name} for p in everyone if p.active]

    @api.post("/people", status_code=201)
    def add_person(body: NewPerson, user: Admin) -> dict[str, Any]:
        person, key = vault.people.add(body.name, body.role, actor=user.id)
        return me(person) | {"key": key}

    @api.post("/people/{person_id}/key")
    def replace_key(person_id: str, user: Admin) -> dict[str, Any]:
        key = vault.people.replace_key(person_id, actor=user.id)
        if key is None:
            raise NotFound
        return {"key": key, "recorded": vault.ledger.publish_soon()}

    @api.post("/people/{person_id}/link")
    def make_link(person_id: str, user: Admin) -> dict[str, str]:
        """For someone new, or who forgot their password. Returned only now, and works once."""
        made = vault.logins.new_link(person_id, actor=user.id)
        if made is None:
            raise HTTPException(404, "This person is suspended or not here. Restore them first.")
        return {"token": made[0], "expires_at": made[1]}

    @api.patch("/people/{person_id}")
    def change_person(person_id: str, body: PersonChange, user: Admin) -> dict[str, bool]:
        if person_id == user.id and not body.active:
            raise HTTPException(422, "You cannot suspend your own account.")
        if not vault.people.set_active(person_id, body.active, actor=user.id):
            raise NotFound
        # At once, because a recovery would undo what only this vault knows.
        return {"active": body.active, "recorded": vault.ledger.publish_soon()}

    # --- starting again after a disaster --------------------------------------------------------------

    @api.get("/recovery")
    def recovery(_user: Admin) -> dict[str, Any]:
        """Whether there is a recovery key, and which nodes hold the newest kit for it."""
        return vault.kits.status()

    @api.post("/recovery/key")
    def new_recovery_key(user: Admin) -> dict[str, Any]:
        """Make a new recovery key, which is returned only now. The one before it works until this one is
        confirmed."""
        key = vault.kits.new_key(actor=user.id)
        # Which key this is. Somebody else may have made another one since.
        return vault.kits.status() | {"key": key, "issued": key_from(key).recipient}

    @api.post("/recovery/key/confirm")
    def confirm_recovery_key(body: KeySaved, user: Admin) -> dict[str, Any]:
        """Say that the newest recovery key is safely kept. The one before it stops being useful."""
        if not vault.kits.confirm_key(body.recipient, actor=user.id):
            raise HTTPException(409, "Another recovery key was made after this one. Throw this one away.")
        return vault.kits.status()

    @api.get("/recovery/kit")
    def recovery_kit(_user: Admin, recipient: str | None = None) -> FileResponse:
        """The newest kit, encrypted, to keep a copy elsewhere or to try a key on before it is confirmed."""
        newest = vault.kits.newest(recipient)
        if newest is None:
            raise HTTPException(404, "There is no recovery kit yet. Make a recovery key first.")
        return FileResponse(
            newest,
            media_type="application/octet-stream",
            filename=f"{settings.name}-{newest.name}",
            headers=INERT,
        )

    # --- asking for an account ------------------------------------------------------------------------

    @api.post("/requests", status_code=201, dependencies=[Depends(same_site)])
    def ask_for_account(body: AccountRequest) -> dict[str, str]:
        """Open to anyone, if the vault allows it. The key opens nothing until an admin approves."""
        if not settings.account_requests:
            raise HTTPException(404, "This vault does not take requests. Ask whoever runs it for a key.")
        login = None
        if body.email or body.password:
            email = address(body.email or "")
            acceptable(body.password or "", email)
            login = email, hashed(body.password or "")
        key, code = vault.requests.ask(body.name, body.note, login)
        topics.announce("requests")
        return {"key": key, "code": code}

    @api.get("/requests")
    def account_requests(_user: Admin) -> list[dict[str, str | None]]:
        return [
            {
                "id": r.id,
                "name": r.name,
                "note": r.note,
                "email": r.email,
                "code": code_of(r.key_sha256),
                "created_at": r.created_at,
            }
            for r in vault.requests.waiting()
        ]

    @api.post("/requests/{request_id}/approve")
    def approve_request(request_id: str, body: Approval, user: Admin) -> dict[str, Any]:
        person = vault.requests.approve(request_id, body.role, actor=user.id, name=body.name)
        if person is None:
            raise HTTPException(404, "Nobody is waiting here any more. Someone may have answered already.")
        topics.announce("people")
        topics.announce("requests")
        return me(person)

    @api.delete("/requests/{request_id}", status_code=204)
    def decline_request(request_id: str, _user: Admin) -> None:
        if not vault.requests.decline(request_id):
            raise HTTPException(404, "Nobody is waiting here any more. Someone may have answered already.")
        topics.announce("requests")

    # --- assets ---------------------------------------------------------------------------------------

    @api.get("/assets")
    def list_assets(
        user: Anyone,
        q: Annotated[str, Query(max_length=200)] = "",
        sha256: Annotated[str | None, Query(pattern="^[0-9a-f]{64}$")] = None,
        withdrawn: bool = False,
        mine: bool = False,
        kind: Kind | None = None,
        by: Annotated[str | None, Query(max_length=80)] = None,
        added_from: AwareDatetime | None = None,
        added_before: AwareDatetime | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        found, total = vault.archive.search(
            user,
            q,
            sha256=sha256,
            withdrawn=withdrawn,
            mine=mine,
            kind=kind,
            by=by,
            added_from=added_from,
            added_before=added_before,
            limit=limit,
            offset=offset,
        )
        with vault.db.read() as session:
            views = Views(session, settings, vault.nodes)
            return {"total": total, "items": [views.listed(asset) for asset in found]}

    @api.get("/owners")
    def owners(user: Anyone) -> list[str]:
        """Everyone whose files this person can see."""
        return vault.asking.owners(user)

    @api.post("/ask")
    def ask(body: Question, user: Anyone) -> dict[str, Any]:
        """What a question seems to look for. It searches nothing yet, so that people can put it right."""
        search, reader = vault.asking.understand(user, body.question, body.today, groq=body.groq)
        return {
            "words": list(search.words),
            "kind": search.kind,
            "by": search.by,
            "since": search.since,
            "until": search.until,
            "reader": reader,
        }

    async def receive(request: Request, folder: Path) -> Submission:
        """Read a multipart upload. Called only after the sender has been authorised."""
        form = await request.form(max_files=1, max_fields=12, max_part_size=SMALL_BODY)
        try:
            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                raise Rejected("Choose a file to preserve.")

            def spool() -> tuple[str, int]:
                digest, size = hashlib.sha256(), 0
                with (folder / "upload").open("wb") as target:
                    while chunk := upload.file.read(1 << 20):
                        digest.update(chunk)
                        size += len(chunk)
                        target.write(chunk)
                return digest.hexdigest(), size

            sha256, size = await run_in_threadpool(spool)
            fields = {name: value for name, value in form.items() if isinstance(value, str)}
            try:
                related = [
                    {"asset": str(link["asset"]), "relation": str(link.get("relation", ""))}
                    for link in json.loads(fields.get("related") or "[]")
                ]
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                raise Rejected("The list of related assets could not be read.") from error
            return Submission(
                path=folder / "upload",
                filename=upload.filename or "",
                sha256=sha256,
                size=size,
                title=fields.get("title", ""),
                description=fields.get("description", ""),
                note=fields.get("note", ""),
                source=fields.get("source", ""),
                declared_sha256=fields.get("sha256", ""),
                policy_id=fields.get("policy", ""),
                related=related,
            )
        finally:
            await form.close()

    async def preserve(request: Request, user: User, asset_id: str | None) -> dict[str, Any]:
        with vault.objects.workspace() as folder:
            submission = await receive(request, folder)
            # The same attempt, sent again because its answer got lost. The catalogue remembers the ones that
            # succeeded. One that is still going on here is waited for.
            key = request.headers.get("idempotency-key")
            attempt = (user.id, key, submission.fingerprint(asset_id)) if key else None
            store = partial(vault.archive.ingest, user, submission, asset_id, key)
            try:
                receipt = await run_in_threadpool(once, attempt, store)
            except ValueError as error:
                raise Rejected(str(error)) from error
        return {
            "id": receipt.id,
            "version": receipt.number,
            "sha256": submission.sha256,
            "recorded": receipt.recorded,
        }

    upload_body = {
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {
                            "file": {"type": "string", "format": "binary"},
                            "title": {"type": "string"},
                            "description": {"type": "string"},
                            "note": {"type": "string"},
                            "source": {"type": "string", "description": "Where the file came from"},
                            "sha256": {"type": "string", "description": "Refuse the upload if it differs"},
                            "policy": {"type": "string", "description": "A policy id from /api/me"},
                            "related": {"type": "string", "description": 'JSON: [{"asset", "relation"}]'},
                        },
                    }
                }
            },
        }
    }

    @api.post("/assets", status_code=201, openapi_extra=upload_body)
    async def add_asset(request: Request, user: Contributor) -> dict[str, Any]:
        return await preserve(request, user, None)

    @api.post("/assets/{asset_id}/versions", status_code=201, openapi_extra=upload_body)
    async def add_version(asset_id: str, request: Request, user: Contributor) -> dict[str, Any]:
        return await preserve(request, user, asset_id)

    @api.get("/assets/{asset_id}")
    def get_asset(asset_id: str, user: Anyone) -> dict[str, Any]:
        with vault.db.read() as session:
            asset = vault.archive.get(session, user, asset_id)
            return Views(session, settings, vault.nodes).detail(asset, user)

    @api.get("/assets/{asset_id}/history")
    def get_history(asset_id: str, user: Anyone) -> list[dict[str, Any]]:
        with vault.db.read() as session:
            asset = vault.archive.get(session, user, asset_id)
            views = Views(session, settings, vault.nodes)
            return [views.event(event) for event in vault.archive.history(session, user, asset)]

    @api.put("/assets/{asset_id}/readers/{person_id}", status_code=204)
    def share(asset_id: str, person_id: str, user: Contributor) -> None:
        vault.archive.share(user, asset_id, person_id, allowed=True)

    @api.delete("/assets/{asset_id}/readers/{person_id}")
    def unshare(asset_id: str, person_id: str, user: Contributor) -> dict[str, bool]:
        vault.archive.share(user, asset_id, person_id, allowed=False)
        # At once, because a recovery would undo what only this vault knows.
        return {"recorded": vault.ledger.publish_soon()}

    @api.post("/assets/{asset_id}/withdraw")
    def withdraw(asset_id: str, user: Contributor) -> dict[str, bool]:
        return {"recorded": vault.archive.withdraw(user, asset_id)}

    def held_version(
        asset_id: str, number: int, user: User, *, manage: bool = False
    ) -> tuple[Asset, Version]:
        with vault.db.read() as session:
            asset = vault.archive.get(session, user, asset_id, manage=manage)
            version = vault.archive.version(asset, number)
        if asset.withdrawn_at or version.object is None:
            raise HTTPException(410, "This asset was withdrawn, so its content is gone.")
        vault.archive.check_record(version)
        if version.object.sha256 != version.sha256:
            raise Unrecoverable("the catalogue points at different content than this version recorded")
        return asset, version

    def scratch_file() -> Path:
        handle = tempfile.NamedTemporaryFile(dir=settings.data / "scratch", delete=False)  # noqa: SIM115
        handle.close()
        return Path(handle.name)

    def send_and_remove(path: Path, filename: str, headers: dict[str, str]) -> FileResponse:
        return FileResponse(
            path,
            media_type="application/octet-stream",
            filename=filename,
            headers=INERT | headers,
            background=BackgroundTask(path.unlink, missing_ok=True),
        )

    @api.get("/assets/{asset_id}/versions/{number}/content")
    def download(asset_id: str, number: int, user: Anyone) -> FileResponse:
        _, version = held_version(asset_id, number, user)
        path = scratch_file()
        try:
            sources = vault.objects.read(version.object_id or "", version.sha256, path)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return send_and_remove(
            path,
            version.filename,
            {"X-Content-SHA256": version.sha256, "X-Served-From": ", ".join(sources)},
        )

    @api.get("/assets/{asset_id}/versions/{number}/manifest")
    def manifest(asset_id: str, number: int, user: Anyone) -> Response:
        """The exact canonical bytes whose digest is in the ledger."""
        _, version = held_version(asset_id, number, user)
        return Response(version.manifest, media_type="application/json", headers=INERT)

    def environment_of(version: Version) -> dict[str, Any]:
        environment = canonical.decode(version.manifest)["environment"]
        if environment is None:
            raise HTTPException(404, "No software project was found in this file.")
        return environment

    @api.get("/assets/{asset_id}/versions/{number}/sbom")
    def sbom(asset_id: str, number: int, user: Anyone) -> JSONResponse:
        asset, version = held_version(asset_id, number, user)
        bom = cyclonedx(environment_of(version), name=asset.title, version=str(number), sha256=version.sha256)
        return JSONResponse(
            bom,
            headers=INERT | {"Content-Disposition": f'attachment; filename="{asset_id}-v{number}.cdx.json"'},
        )

    @api.get("/assets/{asset_id}/versions/{number}/containerfile")
    def containerfile(asset_id: str, number: int, user: Anyone) -> Response:
        _, version = held_version(asset_id, number, user)
        try:
            text = plan(environment_of(version))
        except ValueError as error:
            raise HTTPException(404, str(error)) from error
        headers = INERT | {"Content-Disposition": 'attachment; filename="Containerfile"'}
        return Response(text, media_type="text/plain; charset=utf-8", headers=headers)

    @api.post("/assets/{asset_id}/versions/{number}/verify")
    def verify(asset_id: str, number: int, user: Anyone) -> dict[str, Any]:
        _, version = held_version(asset_id, number, user)
        findings = vault.objects.verify(version.object_id or "")
        topics.announce("assets")
        return {"findings": [vars(finding) for finding in findings]}

    @api.post("/assets/{asset_id}/versions/{number}/repair")
    def repair(asset_id: str, number: int, user: Contributor) -> dict[str, Any]:
        _, version = held_version(asset_id, number, user, manage=True)
        outcome = vault.objects.repair(version.object_id or "")
        topics.announce("assets")
        return vars(outcome)

    @api.post("/assets/{asset_id}/versions/{number}/rebuilds", status_code=202)
    def rebuild(asset_id: str, number: int, user: Contributor) -> dict[str, str]:
        """Queue a rebuild of archived software. Follow it at /api/rebuilds/{id}."""
        return {"id": vault.rebuilds.request(user, asset_id, number)}

    @api.get("/assets/{asset_id}/versions/{number}/rebuilds")
    def rebuilds_of(asset_id: str, number: int, user: Anyone) -> list[dict[str, Any]]:
        held_version(asset_id, number, user)
        with vault.db.read() as session:
            views = Views(session, settings, vault.nodes)
            query = select(Rebuild).where(Rebuild.asset_id == asset_id, Rebuild.number == number)
            found = session.scalars(query.order_by(Rebuild.requested_at.desc(), Rebuild.id).limit(20))
            return [rebuilds.describe(job, views.person(job.requested_by)) for job in found]

    @api.get("/rebuilds/{rebuild_id}")
    def one_rebuild(rebuild_id: str, user: Anyone) -> dict[str, Any]:
        with vault.db.read() as session:
            job = session.get(Rebuild, rebuild_id)
            if job is None:
                raise NotFound
            vault.archive.get(session, user, job.asset_id)
            who = Views(session, settings, vault.nodes).person(job.requested_by)
            return rebuilds.describe(job, who)

    @api.get("/assets/{asset_id}/compare")
    def compare_versions(
        asset_id: str, old: Annotated[int, Query(ge=1)], new: Annotated[int, Query(ge=1)], user: Anyone
    ) -> dict[str, Any]:
        """What changed from one version to another."""
        before = held_version(asset_id, old, user)[1]
        after = held_version(asset_id, new, user)[1]
        with vault.objects.workspace() as folder:
            vault.objects.read(before.object_id or "", before.sha256, folder / "old")
            vault.objects.read(after.object_id or "", after.sha256, folder / "new")
            return compare(before, after, folder / "old", folder / "new")

    @api.get("/assets/{asset_id}/report", response_class=HTMLResponse)
    def preservation_report(asset_id: str, user: Anyone) -> HTMLResponse:
        with vault.db.read() as session:
            asset = vault.archive.get(session, user, asset_id)
        if asset.withdrawn_at:
            raise HTTPException(410, "This asset was withdrawn, so its content is gone.")
        policy = "sandbox allow-modals; default-src 'none'; style-src 'unsafe-inline'"
        page = report.render(vault, asset, user)
        return HTMLResponse(page, headers=INERT | {"Content-Security-Policy": policy})

    @api.get("/assets/{asset_id}/capsule")
    def export(asset_id: str, user: Anyone) -> FileResponse:
        with vault.db.read() as session:
            asset = vault.archive.get(session, user, asset_id)
        if asset.withdrawn_at:
            raise HTTPException(410, "This asset was withdrawn, so its content is gone.")
        path = scratch_file()
        try:
            vault.ledger.publish()
            with vault.objects.workspace() as folder:
                capsule.build(vault, asset, user, path, folder)
            with vault.db.write() as session:
                vault.ledger.append(session, "capsule.exported", actor=user.id, asset=asset.id)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return send_and_remove(path, f"capsule-{asset.id}.zip", {})

    # --- passing files on -----------------------------------------------------------------------------

    def plan_for(user: User) -> dict[str, Any] | None:
        with vault.db.read() as session:
            plan = vault.handover.plan_of(session, user.id)
            return Views(session, settings, vault.nodes).plan(plan) if plan else None

    @api.get("/plan")
    def my_plan(user: Anyone) -> dict[str, Any] | None:
        """What should happen to your files once you are gone, or null if you have not said."""
        return plan_for(user)

    @api.put("/plan")
    def save_plan(body: NewPlan, user: Contributor) -> dict[str, Any]:
        gifts = [Wish(gift.person, gift.asset, gift.opens_on) for gift in body.gifts]
        wishes = Wishes(body.silent_days, body.grace_days, body.needed, body.helpers, gifts)
        revision = vault.handover.save(user, wishes, body.revision)
        # At once, because only the history can bring a plan back.
        recorded = vault.ledger.publish_soon()
        # Not the plan itself, because another window may have saved a newer one while this was recorded.
        return {"revision": revision, "recorded": recorded}

    @api.delete("/plan")
    def remove_plan(revision: Annotated[int, Query(ge=0)], user: Contributor) -> dict[str, bool]:
        vault.handover.remove(user, revision)
        return {"recorded": vault.ledger.publish_soon()}

    @api.post("/plan/here")
    def still_here(user: Contributor) -> dict[str, Any] | None:
        """A sign of life. Signing in with a key counts as one too, but using a key directly does not, because
        a program may do that for years."""
        vault.handover.here(user)
        return plan_for(user)

    @api.post("/plan/told", status_code=204)
    def told(user: Contributor) -> None:
        """The message that a plan was stopped in time has been read."""
        vault.handover.told(user)

    @api.post("/plan/drill")
    def let_days_pass(body: Days, user: Contributor) -> dict[str, Any] | None:
        if not settings.allow_faults:
            raise HTTPException(404, "Drills are switched off for this vault.")
        vault.handover.pretend(user, body.days)
        return plan_for(user)

    @api.get("/trusted-by")
    def trusted_by(user: Anyone) -> list[dict[str, Any]]:
        """Those who named you as someone who may say that they are gone."""
        with vault.db.read() as session:
            views = Views(session, settings, vault.nodes)
            return [views.asked(plan, user) for plan in vault.handover.asked_of(session, user.id)]

    @api.put("/trusted-by/{owner_id}", status_code=204)
    def say_gone(owner_id: str, user: Themselves) -> None:
        vault.handover.confirm(user, owner_id, gone=True)

    @api.delete("/trusted-by/{owner_id}", status_code=204)
    def take_back(owner_id: str, user: Themselves) -> None:
        vault.handover.confirm(user, owner_id, gone=False)

    # --- the system -----------------------------------------------------------------------------------

    @api.get("/overview")
    def overview(user: Anyone) -> dict[str, Any]:
        """Totals over what this person can see, and the state of the machinery."""
        found, total = vault.archive.search(user, limit=100_000)
        with vault.db.read() as session:
            views = Views(session, settings, vault.nodes)
            states = {"safe": 0, "weakened": 0, "unreadable": 0}
            original = stored = versions = 0
            for asset in found:
                states[views.listed(asset)["health"]["state"]] += 1
                for version in asset.versions:
                    versions += 1
                    original += version.size
                    stored += sum(f.size for f in version.object.fragments) if version.object else 0
            head = vault.ledger.witnessed_head()
            return {
                "assets": total,
                "versions": versions,
                "original_bytes": original,
                "stored_bytes": stored,
                "states": states,
                "missing": count_unrecovered(session),
                "nodes_up": len(views.up),
                "nodes": len(vault.nodes),
                "ledger_size": vault.ledger.size(),
                "witnessed_size": head.size if head else 0,
                "last_round": vault.monitor.last_round(),
                "audit_every_seconds": settings.audit_every_seconds,
            }

    @api.get("/placement")
    def placement(user: Anyone) -> dict[str, Any]:
        """Which node holds what, for every version this person can see. Stops at the newest MAPPED assets."""
        found, total = vault.archive.search(user, limit=MAPPED)
        with vault.db.read() as session:
            missing = count_unrecovered(session)
        items = [
            {
                "id": asset.id,
                "title": asset.title,
                "versions": [
                    {
                        "number": version.number,
                        "k": asset.k,
                        "pieces": [
                            {
                                "node": piece.node,
                                # One that was taken out of the settings is not asked for what it has.
                                "intact": piece.state == "intact" and piece.node in vault.nodes,
                            }
                            for piece in (version.object.fragments if version.object else [])
                        ],
                    }
                    for version in reversed(asset.versions)
                ],
            }
            for asset in found
        ]
        return {"total": total, "missing": missing, "items": items}

    @api.get("/nodes")
    def nodes(_user: Anyone) -> list[dict[str, Any]]:
        with vault.db.read() as session:
            views = Views(session, settings, vault.nodes)
            return [views.node(node.name) for node in vault.nodes]

    @api.get("/vaults")
    def vaults(_user: Anyone) -> list[dict[str, Any]]:
        """The vaults that share this archive, and which of them answered this. Empty if there is only one."""
        return vault.members.listing()

    @api.post("/nodes/check")
    def check_now(_user: Admin) -> dict[str, Any]:
        return vault.monitor.tick(check_everything=True)

    @api.post("/nodes/{name}/drill", status_code=204)
    def drill(name: str, body: Drill, user: Admin) -> None:
        """Break something on purpose, and write down that it was on purpose."""
        if not settings.allow_faults:
            raise HTTPException(404, "Drills are switched off for this vault.")
        if name not in vault.nodes:
            raise NotFound
        sha256 = asset_id = None
        if body.asset is not None and body.version is not None:
            with vault.db.read() as session:
                asset = vault.archive.get(session, user, body.asset)
                held = vault.archive.version(asset, body.version).object
                sha256 = next((f.sha256 for f in held.fragments if f.node == name), None) if held else None
                asset_id = asset.id
            if sha256 is None:
                raise HTTPException(422, f"{name} does not hold a copy of this version.")
        try:
            vault.nodes[name].inject(body.action, sha256)
        except (Unreachable, NodeRefused) as error:
            raise HTTPException(503, f"The drill could not start. {error}") from error
        with vault.db.write() as session:
            vault.ledger.append(
                session, "drill.run", actor=user.id, asset=asset_id, node=name, action=body.action
            )
        if body.action in {"offline", "online"}:
            vault.monitor.poll_nodes()
        topics.announce("nodes")

    @api.get("/measurements")
    def measurements(_user: Anyone) -> Any:
        """Results of the last benchmark run, or null if none has been run."""
        path = settings.measurements
        return json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else None

    # --- the ledger -----------------------------------------------------------------------------------

    @api.get("/ledger")
    def ledger(
        user: Anyone,
        before: Annotated[int | None, Query(ge=0)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> dict[str, Any]:
        size = vault.ledger.size()
        with vault.db.read() as session:
            views = Views(session, settings, vault.nodes)
            rows = visible_events(vault.archive, session, user, size if before is None else before, limit)
            return {
                "size": size,
                "entries": [views.event(event) if seen else views.sealed(event) for event, seen in rows],
            }

    @api.get("/ledger/checkpoint")
    def checkpoint(_user: Anyone) -> dict[str, Any]:
        head = vault.ledger.witnessed_head()
        return {
            "checkpoint": head.text() if head else None,
            "quorum": settings.quorum,
            "vault_key": str(vault.ledger.signer.verifier),
            "node_keys": vault.ledger.witness_keys(),
        }

    @api.get("/ledger/{seq}/proof")
    def inclusion(seq: int, _user: Anyone, size: int | None = None) -> dict[str, Any]:
        """A path from one entry to a root. Reveals only hashes.

        The root is that of the newest witnessed checkpoint, or of the first `size` entries for someone who
        already holds a checkpoint of that size and wants to check against it.
        """
        head = vault.ledger.witnessed_head()
        if head is None or not 0 <= seq < (size or head.size) <= head.size:
            raise HTTPException(404, "This entry is not covered by a witnessed checkpoint yet.")
        leaves = vault.ledger.leaves()[: size or head.size]
        return {
            "seq": seq,
            "leaf": leaves[seq].hex(),
            "size": len(leaves),
            "proof": [item.hex() for item in merkle.inclusion_proof(leaves, seq)],
            "checkpoint": head.text() if len(leaves) == head.size else None,
        }

    @api.get("/ledger/consistency")
    def consistency(_user: Anyone, since: Annotated[int, Query(ge=0)]) -> dict[str, Any]:
        """Evidence that the history someone saw earlier is a prefix of the one shown now."""
        head = vault.ledger.witnessed_head()
        if head is None or since > head.size:
            raise HTTPException(409, "The witnessed history is now shorter than the one you saw.")
        leaves = vault.ledger.leaves()[: head.size]
        return {
            "proof": [item.hex() for item in merkle.consistency_proof(leaves, since)],
            "checkpoint": head.text(),
        }

    @api.post("/ledger/recheck")
    def recheck(_user: Admin) -> dict[str, Any]:
        return vault.ledger.recheck()

    @api.get("/stream")
    async def stream(request: Request, _user: Anyone) -> Response:
        if settings.demo_read_only:
            # Nothing will change, and an open line costs money. After a 204 the browser stops asking.
            return Response(status_code=204)

        async def lines() -> AsyncIterator[str]:
            async for changed in topics.listen():
                try:
                    # This can stay open for hours. Someone suspended or signed out stops hearing things.
                    listener = await run_in_threadpool(signed_in, request)
                except HTTPException:
                    return
                if changed and listener.role != "admin":
                    changed = [topic for topic in changed if topic not in topics.ADMINS_ONLY]
                    if not changed:
                        continue
                yield "".join(f"data: {topic}\n\n" for topic in changed) or ": still here\n\n"

        return StreamingResponse(
            lines(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @api.get("/{rest:path}", include_in_schema=False)
    def no_such_route(rest: str) -> None:
        raise HTTPException(404, "There is no such address.")

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        vault.ledger.size()
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz() -> JSONResponse:
        """Whether a balancer should send people here. /healthz only says that this process works."""
        if vault.leaving.is_set():
            return JSONResponse({"status": "stopping"}, status_code=503)
        if not vault.db.ready():
            return JSONResponse({"status": "no hold on the catalogue"}, status_code=503)
        return JSONResponse({"status": "ready"})

    app.include_router(api)

    @app.get("/metrics", include_in_schema=False)
    def measured(request: Request) -> Response:
        if settings.metrics_token is None:
            raise HTTPException(404, "Set AFTERLIFE_METRICS_TOKEN to turn metrics on.")
        expected = f"Bearer {settings.metrics_token.get_secret_value()}".encode()
        offered = request.headers.get("authorization", "").encode("latin-1", "replace")
        if not hmac.compare_digest(offered, expected):
            raise HTTPException(401, "Metrics need their own token.")
        encode, kind = choose_encoder(request.headers.get("accept", ""))
        return Response(encode(metrics.registry), media_type=kind)

    if settings.web_root:
        root = settings.web_root.resolve()

        def asked_for_each_time(path: Path) -> FileResponse:
            # Usually the tag comes from a file's date and size. Some builders give every file the same date,
            # and then browsers would keep the old website after an update.
            tag = hashlib.sha256(path.read_bytes()).hexdigest()
            return FileResponse(path, headers={"Cache-Control": "no-cache", "ETag": f'"{tag}"'})

        @app.api_route("/{rest:path}", methods=["GET", "HEAD"], include_in_schema=False)
        def console(rest: str) -> FileResponse:
            """The built console. Addresses that are not files belong to its own router."""
            # Judge the text first. On Windows even looking up "//server/share" would contact that server.
            parts = rest.split("/")
            plain = all(part not in {"", ".", ".."} and not {"\\", ":"} & set(part) for part in parts)
            wanted = (root / rest).resolve() if plain else root
            if root in wanted.parents and wanted.is_file():
                fixed = rest.startswith("assets/")
                if fixed:
                    return FileResponse(
                        wanted, headers={"Cache-Control": "public, max-age=31536000, immutable"}
                    )
                return asked_for_each_time(wanted)
            if rest.lower().endswith(".html"):
                # People would save the console in place of the page they wanted, and notice years later.
                raise HTTPException(404, "There is no such page.")
            return asked_for_each_time(root / "index.html")

    return app
