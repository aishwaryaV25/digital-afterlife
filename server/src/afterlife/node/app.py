"""HTTP service for one storage node.

A node knows nothing about assets or people. It stores bytes under their own digest and witnesses the ledger.
"""

from __future__ import annotations

import hmac
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Engine
from starlette.concurrency import run_in_threadpool

from afterlife import __version__
from afterlife.core.checkpoint import BadCheckpoint
from afterlife.only_one import OnlyOne

from .store import BlobStore, Changed, DigestMismatch, Kind, NoRoom, Overtaken
from .table import TableStore, TableWitness, connect
from .witness import Gap, Refused, Witness

# What a vault may rely on here that the first release did not have.
SUPPORTS = ["conditional-delete", "ledger-ahead"]


class NodeSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AFTERLIFE_NODE_", hide_input_in_errors=True)

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,62}$")
    secret: SecretStr = Field(min_length=24)
    data: Path
    database_url: SecretStr | None = Field(
        default=None, description="Keep everything in this PostgreSQL database instead of in the data folder"
    )
    database_room: int = Field(default=1 << 30, gt=0, description="How large that database may become")
    max_blob: int = Field(default=2 << 30, gt=0)
    faults: bool = False


class LedgerBatch(BaseModel):
    checkpoint: str = Field(max_length=8192)
    vault_key: str = Field(max_length=512)
    start: int = Field(ge=0)
    entries: list[str] = Field(max_length=100_000)


class Faults(BaseModel):
    """Deliberate damage, for drills."""

    action: Literal["corrupt", "delete", "offline", "online"]
    sha256: str | None = None


async def _turn(request: Request) -> AsyncIterator[int]:
    """Numbers a request the moment it arrives, before it has to wait for a thread or for the disk."""
    with request.app.state.turns.one() as number:
        yield number


def _seen(header: Annotated[str | None, Header(alias="If-Match")] = None) -> set[str] | None:
    """The tags a caller names in If-Match, or None if they set no condition.

    A wildcard or a weak tag matches nothing here, so a caller who relies on one is refused.
    """
    if header is None:
        return None
    parts = (part.strip() for part in header.split(","))
    return {part[1:-1] for part in parts if len(part) > 2 and part[0] == part[-1] == '"'}


Digest = Annotated[str, "SHA-256 in lowercase hex"]
Turn = Annotated[int, Depends(_turn)]
Seen = Annotated[set[str] | None, Depends(_seen)]


def create_node(settings: NodeSettings, engine: Engine | None = None) -> FastAPI:
    """Nodes that share a process and a database can share the engine too."""
    only_one: OnlyOne | None = None
    store: BlobStore | TableStore
    witness: Witness
    if settings.database_url:
        # Several processes can be the same node here. The database puts what they do in one order.
        engine = engine or connect(settings.database_url.get_secret_value())
        store = TableStore(engine, settings.name, settings.database_room)
        witness = TableWitness(engine, settings.name)
    else:
        # Two processes sharing a signing key could each cosign a different history without noticing.
        only_one = OnlyOne(settings.data / "node.lock")
        store = BlobStore(settings.data)
        witness = Witness(settings.data, settings.name)
    offline = threading.Event()
    expected = f"Bearer {settings.secret.get_secret_value()}".encode()

    async def authorise(request: Request) -> None:
        offered = request.headers.get("authorization", "").encode("latin-1", "replace")
        if not hmac.compare_digest(offered, expected):
            raise HTTPException(401, "this node does not recognise the caller")

    async def available() -> None:
        if offline.is_set():
            raise HTTPException(503, "this node is offline for a drill")

    def check(kind: Kind, digest: str) -> None:
        try:
            store.check(kind, digest)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        if only_one:
            only_one.release()

    app = FastAPI(
        title=f"Storage node {settings.name}",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.only_one = only_one
    app.state.turns = store.turns
    routes = APIRouter(dependencies=[Depends(authorise), Depends(available)])

    @routes.get("/health")
    def health() -> dict[str, Any]:
        witness.refresh()
        return {
            "name": settings.name,
            "version": __version__,
            **store.usage(),
            "ledger_size": witness.size,
            "ledger_damaged": witness.damaged,
            "verifier": str(witness.signer.verifier),
            "faults": settings.faults,
            "supports": SUPPORTS,
        }

    @routes.put("/store/{kind}/{digest}")
    async def put(
        kind: Kind, digest: Digest, request: Request, response: Response, turn: Turn
    ) -> dict[str, Any]:
        check(kind, digest)
        incoming = await run_in_threadpool(store.receive, kind, digest, turn)
        received = 0
        try:
            async for chunk in request.stream():
                received += len(chunk)
                if received > settings.max_blob:
                    raise HTTPException(413, "larger than this node accepts")
                incoming.write(chunk)
            created = await run_in_threadpool(incoming.commit)
        except DigestMismatch as error:
            raise HTTPException(422, str(error)) from error
        except Overtaken as late:
            raise HTTPException(409, str(late)) from late
        except NoRoom as full:
            raise HTTPException(507, str(full)) from full
        finally:
            incoming.abandon()
        response.status_code = 201 if created else 200
        return {"sha256": digest, "size": received, "stored": created}

    @routes.get("/store/{kind}/{digest}")
    def get(kind: Kind, digest: Digest) -> Response:
        check(kind, digest)
        found = store.fetch(kind, digest)
        if found is None:
            raise HTTPException(404, "not stored here")
        content, tag = found
        how: dict[str, Any] = {"media_type": "application/octet-stream", "headers": {"etag": f'"{tag}"'}}
        return FileResponse(content, **how) if isinstance(content, Path) else Response(content, **how)

    @routes.get("/store/{kind}/{digest}/tag")
    def tag(kind: Kind, digest: Digest) -> dict[str, str]:
        check(kind, digest)
        return {"tag": store.tag(kind, digest)}

    @routes.post("/store/{kind}/{digest}/audit")
    def audit(kind: Kind, digest: Digest) -> dict[str, Any]:
        check(kind, digest)
        result = store.audit(kind, digest)
        return {"outcome": result.outcome, "sha256": result.sha256, "size": result.size}

    @routes.delete("/store/{kind}/{digest}")
    def delete(kind: Kind, digest: Digest, turn: Turn, seen: Seen) -> dict[str, bool]:
        """Unconditional without If-Match, which is how vaults of the first release ask."""
        check(kind, digest)
        try:
            return {"deleted": store.delete(kind, digest, turn, seen)}
        except Changed as change:
            raise HTTPException(412, str(change)) from change
        except Overtaken as late:
            raise HTTPException(409, str(late)) from late
        except OSError as error:
            raise HTTPException(500, "this copy could not be removed completely") from error

    @routes.get("/inventory/{kind}")
    def inventory(kind: Kind) -> dict[str, list[str]]:
        return {"sha256": store.names(kind)}

    @routes.get("/ledger")
    def ledger() -> dict[str, Any]:
        witness.refresh()
        return {
            "size": witness.size,
            "damaged": witness.damaged,
            "checkpoint": witness.checkpoint.text() if witness.checkpoint else None,
            "verifier": str(witness.signer.verifier),
        }

    @routes.get("/ledger/entries")
    def entries(
        start: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=5000)] = 1000
    ) -> dict[str, Any]:
        witness.refresh()
        return {"start": start, "entries": witness.entries(start, limit)}

    @routes.post("/ledger", response_model=None)
    def extend(batch: LedgerBatch) -> dict[str, Any] | JSONResponse:
        try:
            cosignature = witness.extend(
                batch.checkpoint, batch.vault_key, batch.start, [entry.encode() for entry in batch.entries]
            )
        except Gap as gap:
            return JSONResponse({"detail": str(gap), "size": gap.size}, status_code=409)
        except (Refused, BadCheckpoint) as refusal:
            raise HTTPException(422, str(refusal)) from refusal
        return {"size": witness.size, "cosignature": cosignature[1].hex() if cosignature else None}

    if settings.faults:

        @app.post("/faults", dependencies=[Depends(authorise)])
        def inject(fault: Faults) -> dict[str, str]:
            if fault.action == "offline":
                offline.set()
            elif fault.action == "online":
                offline.clear()
            else:
                digest = fault.sha256 or ""
                check("blobs", digest)
                if store.fetch("blobs", digest) is None:
                    raise HTTPException(404, "not stored here")
                if fault.action == "delete":
                    with store.turns.one() as number:
                        store.delete("blobs", digest, number)
                else:
                    store.damage(digest)
            return {"action": fault.action}

    app.include_router(routes)
    return app


def from_environment() -> FastAPI:
    """Entry point for `uvicorn --factory afterlife.node.app:from_environment`."""
    return create_node(NodeSettings())  # type: ignore[call-arg]
