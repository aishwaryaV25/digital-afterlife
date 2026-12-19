"""Talking to storage nodes. Every failure to get a usable answer becomes one exception: Unreachable.

A node can be broken in ways that still produce valid JSON, so answers are checked here, where the blame
falls on one node instead of on whatever was looping over all of them.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar

import httpx2
from pydantic import AfterValidator, BaseModel, Field

from afterlife.core.checkpoint import COSIGNATURE, BadCheckpoint, Verifier
from afterlife.node.store import CHUNK

from .config import NodeAddress

T = TypeVar("T")
R = TypeVar("R")
Answer = TypeVar("Answer", bound=BaseModel)

MANIFEST_LIMIT = 64 << 20
ANSWER_LIMIT = 256 << 20
ANSWER_SECONDS = 60.0
# Bytes a second. A node slower than this is of no use, and may be stalling on purpose.
SLOWEST = 1 << 20


def _witness_key(text: str) -> str:
    """Accept only the kind of key a witness signs with."""
    try:
        if Verifier.parse(text).kind == COSIGNATURE:
            return text
    except BadCheckpoint as error:
        raise ValueError(str(error)) from error
    raise ValueError("not a witness key")


Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Count = Annotated[int, Field(ge=0, lt=1 << 62)]


class Health(BaseModel):
    blobs: Count
    bytes: Count
    disk_free: Count
    disk_total: Count
    ledger_size: Count
    verifier: Annotated[str, Field(max_length=200), AfterValidator(_witness_key)]


class AuditResult(BaseModel):
    """What a node says it found when it read a file back."""

    outcome: Literal["intact", "corrupt", "missing"]
    sha256: Digest | None

    def agrees_with(self, sha256: str) -> bool:
        """Whether the verdict follows from the digest given as its reason."""
        found = "missing" if self.sha256 is None else "intact" if self.sha256 == sha256 else "corrupt"
        return self.outcome == found


class Testimony(BaseModel):
    """What a node says about the history it has witnessed."""

    size: Count
    damaged: bool
    checkpoint: str | None
    verifier: Annotated[str, Field(max_length=200), AfterValidator(_witness_key)]


class Cosigned(BaseModel):
    size: Count
    cosignature: Annotated[str, Field(pattern=r"^([0-9a-f]{2})+$", max_length=400)] | None


class _Stored(BaseModel):
    stored: bool


class _Tag(BaseModel):
    tag: Annotated[str, Field(pattern=r"^[0-9a-f-]+$", max_length=100)]


class _Inventory(BaseModel):
    sha256: set[Digest]


class _Entries(BaseModel):
    entries: list[str]


class _Anything(BaseModel):
    pass


class Unreachable(Exception):
    """The node did not give a usable answer. Says nothing about what it holds."""


class NodeRefused(Exception):
    """The node answered, and said no."""

    def __init__(self, status: int, detail: str, body: dict[str, Any]) -> None:
        super().__init__(detail)
        self.status, self.body = status, body


def _chunks(path: Path) -> Iterator[bytes]:
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK):
            yield chunk


class NodeClient:
    def __init__(self, name: str, zone: str, client: httpx2.Client) -> None:
        self.name, self.zone = name, zone
        self._client = client

    def _call(self, method: str, path: str, shape: type[Answer], **options: Any) -> Answer:
        answer = bytearray()
        try:
            with self._client.stream(method, path, **options) as response:
                # A node can take as long as the timeout to begin. After that it may not go on for ever.
                until = time.monotonic() + ANSWER_SECONDS
                for chunk in response.iter_bytes():
                    answer += chunk
                    if len(answer) > ANSWER_LIMIT or time.monotonic() > until:
                        raise ValueError("the answer does not end")
            body = json.loads(answer)
            if not isinstance(body, dict):
                raise ValueError("not an object")
            if response.status_code < 400:
                return shape.model_validate(body)
        except (httpx2.HTTPError, ValueError) as error:
            raise Unreachable(f"{self.name}: {type(error).__name__}") from error
        if response.status_code >= 500 or response.status_code == 401:
            raise Unreachable(f"{self.name}: {body.get('detail', response.status_code)}")
        raise NodeRefused(response.status_code, str(body.get("detail")), body)

    def health(self) -> Health:
        return self._call("GET", "/health", Health, timeout=3.0)

    def put(self, kind: str, sha256: str, source: Path | bytes) -> bool:
        """Store a file. Returns False if the node read back what it had and found it intact."""
        content = source if isinstance(source, bytes) else _chunks(source)
        return self._call("PUT", f"/store/{kind}/{sha256}", _Stored, content=content).stored

    def fetch(self, kind: str, sha256: str, limit: int, target: Path | None = None) -> str | None:
        """Download a file and return the SHA-256 of what arrived, or None if the node does not have it.

        Reading stops past the limit. What arrived by then cannot match the digest of something shorter.
        """
        result, received = hashlib.sha256(), 0
        until = time.monotonic() + ANSWER_SECONDS + limit / SLOWEST
        try:
            with self._client.stream("GET", f"/store/{kind}/{sha256}") as response:
                if response.status_code == 404:
                    return None
                if response.status_code != 200:
                    raise Unreachable(f"{self.name}: status {response.status_code}")
                with target.open("wb") if target else nullcontext() as stream:
                    for chunk in response.iter_bytes():
                        result.update(chunk)
                        received += len(chunk)
                        if received > limit:
                            break
                        if time.monotonic() > until:
                            raise Unreachable(f"{self.name}: sends too slowly")
                        if stream:
                            stream.write(chunk)
        except httpx2.HTTPError as error:
            raise Unreachable(f"{self.name}: {type(error).__name__}") from error
        return result.hexdigest()

    def manifest(self, sha256: str) -> bytes | None:
        """The manifest with this digest, or None if the node does not have an intact one."""
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "manifest"
            if self.fetch("manifests", sha256, MANIFEST_LIMIT, target) != sha256:
                return None
            return target.read_bytes()

    def audit(self, kind: str, sha256: str) -> AuditResult:
        result = self._call("POST", f"/store/{kind}/{sha256}/audit", AuditResult)
        if not result.agrees_with(sha256):
            raise Unreachable(f"{self.name}: contradicts itself")
        return result

    def tag(self, kind: str, sha256: str) -> str:
        """Changes whenever this file is stored there, even if its bytes are the same."""
        return self._call("GET", f"/store/{kind}/{sha256}/tag", _Tag).tag

    def delete(self, kind: str, sha256: str, tag: str) -> None:
        """Remove a file. Raises NodeRefused if somebody has stored it since the tag was read."""
        self._call("DELETE", f"/store/{kind}/{sha256}", _Anything, headers={"If-Match": f'"{tag}"'})

    def inventory(self, kind: str) -> set[str]:
        return self._call("GET", f"/inventory/{kind}", _Inventory).sha256

    def ledger(self) -> Testimony:
        return self._call("GET", "/ledger", Testimony)

    def ledger_entries(self, start: int) -> list[str]:
        return self._call("GET", "/ledger/entries", _Entries, params={"start": start}).entries

    def extend_ledger(self, batch: dict[str, Any]) -> Cosigned:
        return self._call("POST", "/ledger", Cosigned, json=batch)

    def inject(self, action: str, sha256: str | None = None) -> None:
        self._call("POST", "/faults", _Anything, json={"action": action, "sha256": sha256})

    def close(self) -> None:
        self._client.close()


class Nodes:
    """All the nodes, with a pool for asking several at once."""

    def __init__(self, clients: Iterable[NodeClient]) -> None:
        self._clients = {client.name: client for client in clients}
        # The monitor keeps one worker per node, and those may wait for deletions that need workers too.
        workers = 16 + len(self._clients)
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="nodes")

    @classmethod
    def connect(cls, addresses: Iterable[NodeAddress], timeout: float) -> Nodes:
        return cls(
            NodeClient(
                address.name,
                address.zone,
                httpx2.Client(
                    base_url=address.url,
                    headers={"authorization": f"Bearer {address.secret.get_secret_value()}"},
                    timeout=httpx2.Timeout(timeout, connect=3.0),
                ),
            )
            for address in addresses
        )

    def __getitem__(self, name: str) -> NodeClient:
        return self._clients[name]

    def __iter__(self) -> Iterator[NodeClient]:
        return iter(self._clients.values())

    def __contains__(self, name: object) -> bool:
        return name in self._clients

    def __len__(self) -> int:
        return len(self._clients)

    def each(self, action: Callable[[T], R], items: Iterable[T]) -> list[R | Unreachable | NodeRefused]:
        """Run an action over items in parallel. A node that fails yields its exception as its result."""

        def attempt(item: T) -> R | Unreachable | NodeRefused:
            try:
                return action(item)
            except (Unreachable, NodeRefused) as error:
                return error

        return list(self._pool.map(attempt, items))

    def close(self) -> None:
        self._pool.shutdown()
        for client in self:
            client.close()
