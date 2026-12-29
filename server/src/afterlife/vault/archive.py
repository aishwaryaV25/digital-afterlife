"""Assets and versions: taking things in, finding them, sharing them and withdrawing them."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from sqlalchemy import Select, delete, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from afterlife import __version__
from afterlife.core import canonical, changes, sealed
from afterlife.core.erasure import Policy
from afterlife.environments.capture import capture
from afterlife.formats.identify import identifier

from .config import Settings
from .db import (
    Asset,
    Attempt,
    Database,
    Deletion,
    Event,
    Fragment,
    Grant,
    NodeState,
    Object,
    Rebuild,
    User,
    Version,
    new_id,
    now,
)
from .ledger import Ledger
from .nodes import Nodes
from .objects import Earlier, Objects, Superseded, Unrecoverable

SCHEMA = "digital-afterlife/manifest/1"

# These entries name people who were given an asset. Other readers have no need to know who they are.
ABOUT_READERS = {"access.granted", "access.removed", "capsule.exported"}


_HELD = selectinload(Asset.versions).selectinload(Version.object)
WITH_PIECES = (
    _HELD.selectinload(Object.fragments),
    _HELD.selectinload(Object.base).selectinload(Object.fragments),
)


class Rejected(ValueError):
    """What was submitted cannot be accepted. The message is written for the person who submitted it."""


class OtherAttempt(Rejected):
    """The same key was used for a different upload."""


class _Done(Exception):
    """Another try of the same upload got there first."""


class NotFound(Exception):
    """Missing, or not theirs to know about. Callers must not say which."""


@dataclass(frozen=True)
class Submission:
    """Everything that arrives with a file."""

    path: Path
    filename: str
    sha256: str
    size: int
    title: str = ""
    description: str = ""
    note: str = ""
    source: str = ""
    declared_sha256: str = ""
    policy_id: str = ""
    related: list[dict[str, str]] = field(default_factory=list)

    def fingerprint(self, asset_id: str | None) -> str:
        """The same for another try of the same upload, and for nothing else."""
        said = [self.title, self.description, self.note, self.source, self.declared_sha256, self.policy_id]
        links = [[link["asset"], link.get("relation", "")] for link in self.related]
        whole = [asset_id, self.filename, self.sha256, self.size, said, links]
        return hashlib.sha256(json.dumps(whole).encode()).hexdigest()


class Receipt(NamedTuple):
    id: str
    number: int
    # True once enough nodes hold the record of this to bring it back if the catalogue is lost.
    recorded: bool


def clean_text(text: str, limit: int) -> str:
    """Drop characters that no one typed on purpose and that a database may refuse."""
    kept = (c for c in text if c in "\n\t" or unicodedata.category(c) not in {"Cc", "Cs"})
    return "".join(kept).strip()[:limit]


def clean_filename(name: str) -> str:
    """Keep the name people know the file by, without anything that could act as a path or a control code."""
    name = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if unicodedata.category(c) not in {"Cc", "Cf", "Cs", "Zl", "Zp"}).strip()
    if name in {"", ".", ".."}:
        raise Rejected("The file needs a name.")
    if len(name) > 255:
        stem, dot, extension = name.rpartition(".")
        keep = 254 - len(extension)
        name = f"{stem[:keep]}{dot}{extension}" if dot and len(extension) < 20 else name[:255]
    return name


class Archive:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        nodes: Nodes,
        ledger: Ledger,
        objects: Objects,
        changed: Callable[[str], None] = lambda _topic: None,
    ) -> None:
        self._settings, self._db, self._nodes = settings, db, nodes
        self._ledger, self._objects, self._changed = ledger, objects, changed
        self._turn = 0

    # --- access -------------------------------------------------------------------------------------

    @staticmethod
    def visible_to(user: User, query: Select[Any]) -> Select[Any]:
        """Narrow a query over assets to those this person may read."""
        if user.role == "admin":
            return query
        granted = select(Grant.asset_id).where(Grant.user_id == user.id)
        return query.where(or_(Asset.owner_id == user.id, Asset.id.in_(granted)))

    def get(self, session: Session, user: User, asset_id: str, *, manage: bool = False) -> Asset:
        """Load an asset, or raise NotFound whether it is absent or merely private."""
        query = select(Asset).where(Asset.id == asset_id)
        asset = session.scalar(
            self.visible_to(user, query).options(
                *WITH_PIECES,
                selectinload(Asset.grants).selectinload(Grant.user),
                selectinload(Asset.owner),
            )
        )
        if asset is None or (manage and user.role != "admin" and asset.owner_id != user.id):
            raise NotFound
        return asset

    @staticmethod
    def version(asset: Asset, number: int) -> Version:
        found = next((version for version in asset.versions if version.number == number), None)
        if found is None:
            raise NotFound
        return found

    @staticmethod
    def check_record(version: Version) -> None:
        """Refuse to act on a row that contradicts the manifest the ledger has the digest of."""
        if hashlib.sha256(version.manifest).hexdigest() != version.manifest_sha256:
            raise Unrecoverable("the manifest in the catalogue does not match its recorded digest")
        if canonical.decode(version.manifest)["file"]["sha256"] != version.sha256:
            raise Unrecoverable("the catalogue and the manifest name different content")

    # --- taking in ----------------------------------------------------------------------------------

    def ingest(
        self, user: User, submission: Submission, asset_id: str | None = None, attempt: str | None = None
    ) -> Receipt:
        """Preserve a file as a new asset, or as the next version of an existing one.

        A client that may have to send it again gives the same `attempt` each time. Once one of them has been
        recorded, the others only get its result. It does not matter which vault they reach, or whether the
        first one was still there to answer.
        """
        key = hashlib.sha256(attempt.encode()).hexdigest() if attempt else None
        again = False
        while True:
            if key and (done := self._earlier(user, key, submission, asset_id)):
                return done
            try:
                return self._ingest(user, submission, asset_id, key)
            except _Done:
                continue
            except Superseded:
                # Nothing was recorded, so this cannot add the file twice.
                if again:
                    raise
                again = True

    def _earlier(self, user: User, key: str, submission: Submission, asset_id: str | None) -> Receipt | None:
        with self._db.read() as session:
            found = session.get(Attempt, (user.id, key))
            if found is None:
                return None
            if found.fingerprint != submission.fingerprint(asset_id):
                raise OtherAttempt("This Idempotency-Key was already used for a different upload.")
            version = session.get(Version, (found.asset_id, found.number))
            manifest = version.manifest if version and version.object_id else b""
        # Whoever recorded it may not have got as far as this.
        return self._hand_out(found.asset_id, found.number, manifest)

    def _hand_out(self, asset_id: str, number: int, manifest: bytes) -> Receipt:
        """Give the nodes what they need to bring a version back without the catalogue."""
        holders = self._send_manifest(hashlib.sha256(manifest).hexdigest(), manifest) if manifest else 0
        witnessed = self._ledger.publish()
        self._changed("assets")
        return Receipt(asset_id, number, witnessed and holders >= self._settings.quorum)

    def _ingest(
        self, user: User, submission: Submission, asset_id: str | None, key: str | None = None
    ) -> Receipt:
        filename = clean_filename(submission.filename)
        if submission.size == 0:
            raise Rejected("This file is empty, so there is nothing to preserve.")
        if submission.size > self._settings.max_upload:
            raise Rejected(f"The limit is {self._settings.max_upload >> 20} MB per file.")
        declared = submission.declared_sha256.strip().lower()
        if declared and not re.fullmatch(r"[0-9a-f]{64}", declared):
            raise Rejected("The checksum supplied is not a SHA-256 checksum.")
        if declared and declared != submission.sha256:
            raise Rejected("The file changed on its way here: its checksum does not match the one supplied.")

        earlier = None
        with self._db.read() as session:
            if asset_id:
                asset = self.get(session, user, asset_id, manage=True)
                earlier = _earlier(asset)
                if asset.withdrawn_at:
                    raise Rejected("This asset has been withdrawn, so it cannot take new versions.")
                policy = Policy(asset.k, asset.n)
            else:
                policy = self._settings.option(submission.policy_id).policy
            related = self._related(session, user, submission.related)

            self._make_sure_there_is_room(session, user, submission.size)

        found_format = identifier().identify(submission.path, filename)
        environment = capture(submission.path, filename)

        with ExitStack() as locks:
            if asset_id:
                locks.enter_context(self._objects.locked(asset_id))
            locks.enter_context(self._objects.locked(submission.sha256))
            stored = locks.enter_context(
                self._objects.store(
                    submission.path, submission.sha256, submission.size, policy, user.id, earlier
                )
            )
            with self._db.write() as session:
                held = self._objects.commit(session, stored)
                if key and session.get(Attempt, (user.id, key)):
                    raise _Done
                if asset_id:
                    asset = self.get(session, user, asset_id, manage=True)
                    if asset.withdrawn_at:
                        raise Rejected("This asset was withdrawn while the file was uploading.")
                else:
                    asset = Asset(
                        id=new_id(),
                        title=clean_text(" ".join(submission.title.split()), 200) or filename[:200],
                        description=clean_text(submission.description, 4000),
                        owner_id=user.id,
                        k=policy.k,
                        n=policy.n,
                    )
                    session.add(asset)
                    self._ledger.append(
                        session, "asset.created", actor=user.id, asset=asset.id, k=policy.k, n=policy.n
                    )
                number, previous = self._next_version(session, asset.id)
                if previous.get("sha256") == submission.sha256:
                    raise Rejected("This file is identical to the current version, so nothing was added.")
                # Again, because others of theirs may have arrived meanwhile. Here they come one by one.
                self._make_sure_there_is_room(session, user, submission.size)
                note = clean_text(submission.note, 2000)
                created_at = now()
                manifest = canonical.encode(
                    {
                        "schema": SCHEMA,
                        "asset": {
                            "id": asset.id,
                            "title": asset.title,
                            "description": asset.description,
                            "owner": asset.owner_id,
                            "created_at": asset.created_at or created_at,
                        },
                        "version": {
                            "number": number,
                            "note": note,
                            "created_at": created_at,
                            "previous_manifest_sha256": previous.get("manifest_sha256"),
                        },
                        "file": {"name": filename, "size": submission.size, "sha256": submission.sha256},
                        "format": found_format.as_manifest(),
                        "provenance": {
                            "submitted_by": user.id,
                            "source": clean_text(submission.source, 1000),
                            "checksum_supplied": bool(declared),
                            "software": f"afterlife/{__version__}",
                        },
                        "related": related,
                        "storage": _storage(held),
                        "environment": environment,
                    }
                )
                manifest_sha256 = hashlib.sha256(manifest).hexdigest()
                session.add(
                    Version(
                        asset_id=asset.id,
                        number=number,
                        object_id=held.id,
                        filename=filename,
                        size=submission.size,
                        sha256=submission.sha256,
                        media_type=found_format.media_type[:200],
                        format_name=found_format.name[:200],
                        puid=found_format.puid,
                        risk=found_format.risk.level if found_format.risk else None,
                        manifest=manifest,
                        manifest_sha256=manifest_sha256,
                        note=note,
                        created_by=user.id,
                        created_at=created_at,
                    )
                )
                self._ledger.append(
                    session,
                    "version.added",
                    actor=user.id,
                    asset=asset.id,
                    object_id=held.id,
                    version=number,
                    sha256=submission.sha256,
                    manifest_sha256=manifest_sha256,
                    # What to delete from a node that was away, even if no manifest is left to say so.
                    fragments=sorted({fragment.sha256 for fragment in held.fragments}),
                    # Only what this upload confirmed. Anything more would show the content was here before.
                    nodes=stored.nodes,
                )
                if key:
                    fingerprint = submission.fingerprint(asset_id)
                    session.add(
                        Attempt(
                            user_id=user.id,
                            key_sha256=key,
                            fingerprint=fingerprint,
                            asset_id=asset.id,
                            number=number,
                        )
                    )
                created = asset.id
        return self._hand_out(created, number, manifest)

    @staticmethod
    def used(session: Session, user_id: str) -> int:
        """How many bytes the files of one person have, every version counted in full.

        What they take up on the nodes is something else. That would tell people what others have stored.
        """
        sizes = select(func.coalesce(func.sum(Version.size), 0)).join(Asset, Asset.id == Version.asset_id)
        theirs = Asset.owner_id == user_id, Asset.withdrawn_at.is_(None)
        return int(session.scalar(sizes.where(*theirs)) or 0)

    def _make_sure_there_is_room(self, session: Session, user: User, size: int) -> None:
        room = self._settings.room_per_person
        if room and (used := self.used(session, user.id)) + size > room:
            raise Rejected(
                f"There is no room for this file. It has {_mb(size)}, and {_mb(max(0, room - used))} of your "
                f"{_mb(room)} is left. Withdraw something you no longer need, or ask an admin for more."
            )

    @staticmethod
    def _next_version(session: Session, asset_id: str) -> tuple[int, dict[str, Any]]:
        """The next version number and what is on record about the one before it, if there is one.

        Not according to the catalogue: after a recovery it may still be missing a version.
        """
        added = session.scalars(
            select(Event.entry).where(Event.asset_id == asset_id, Event.type == "version.added")
        )
        known = {data["version"]: data for entry in added if (data := canonical.decode(entry)["data"])}
        latest = max(known, default=0)
        return latest + 1, known.get(latest, {})

    def _related(self, session: Session, user: User, links: list[dict[str, str]]) -> list[dict[str, str]]:
        result = []
        for link in links[:50]:
            try:
                self.get(session, user, link["asset"])
            except NotFound:
                raise Rejected(f"There is no asset {link['asset']} that you can link to.") from None
            result.append({"asset": link["asset"], "relation": clean_text(link.get("relation", ""), 200)})
        return result

    def _reachable(self) -> list[str]:
        with self._db.read() as session:
            up = session.scalars(select(NodeState.name).where(NodeState.up))
            return [name for name in up if name in self._nodes]

    def _send_manifest(self, digest: str, manifest: bytes) -> int:
        """Give one new manifest to every reachable node. Returns how many have it.

        Manifests are not reserved. No two versions share one, so a withdrawal can make this one unwanted, and
        nothing can make an unwanted one wanted again. If it is withdrawn meanwhile, spread_manifests clears
        it out.
        """

        def send(name: str) -> None:
            self._nodes[name].put("manifests", digest, manifest)

        with self._db.read() as session:
            current = Version.manifest_sha256 == digest, Version.object_id.is_not(None)
            if not session.scalar(select(exists().where(*current))):
                return 0  # Withdrawn already.
        return sum(result is None for result in self._nodes.each(send, self._reachable()))

    def spread_manifests(self, per_round: Callable[[int], int] | None = None) -> None:
        """Keep every manifest on every reachable node, so the catalogue can be rebuilt from any of them.

        Missing ones are sent. Some of the others are offered again each round, or all of them without
        per_round, because a node reads back what it has before it turns an offer down. Manifests of
        withdrawn assets, on a node that was away or restored from a backup, are cleared out.
        """
        with self._db.read() as session:
            live = session.scalars(
                select(Version.manifest_sha256)
                .where(Version.object_id.is_not(None))
                .order_by(Version.manifest_sha256)
            ).all()
        share = per_round(len(live)) if per_round else len(live)
        start = self._turn % len(live) if live else 0
        recheck = {*live[start : start + share], *live[: max(0, start + share - len(live))]}
        self._turn = start + share
        healed: list[tuple[str, str]] = []

        def tend(name: str) -> None:
            node = self._nodes[name]
            held = node.inventory("manifests")
            self._clear_withdrawn(name, held - set(live))
            for digest in live:
                if digest in held and digest not in recheck:
                    continue
                # Look again, because this can take a while and the asset may have been withdrawn.
                with self._db.read() as session:
                    manifest = session.scalar(
                        select(Version.manifest).where(
                            Version.manifest_sha256 == digest, Version.object_id.is_not(None)
                        )
                    )
                if manifest and node.put("manifests", digest, manifest) and digest in held:
                    healed.append((name, digest))

        self._nodes.each(tend, self._reachable())
        if healed:
            with self._db.write() as session:
                for name, digest in healed:
                    self._ledger.append(session, "manifest.repaired", node=name, manifest_sha256=digest)

    def _clear_withdrawn(self, name: str, strangers: set[str]) -> None:
        """Queue deletion of manifests whose asset was withdrawn, and of the fragments they describe.

        Only on that evidence. A file the catalogue merely does not recognise may be the last trace of
        something it has lost, so it is left alone.
        """
        if not strangers:
            return
        with self._db.read() as session:
            withdrawn = session.execute(
                select(Version.manifest_sha256, Version.asset_id)
                .join(Asset)
                .where(Asset.withdrawn_at.is_not(None))
            ).all()
            waiting = Deletion.node == name, Deletion.done_at.is_(None)
            queued = set(session.scalars(select(Deletion.sha256).where(*waiting)))
        doomed = {digest: asset_id for digest, asset_id in withdrawn if digest in strangers - queued}
        for asset_id in sorted(set(doomed.values())):
            with self._db.write() as session:
                added = session.scalars(
                    select(Event.entry).where(Event.asset_id == asset_id, Event.type == "version.added")
                )
                for data in [canonical.decode(entry)["data"] for entry in added]:
                    if (manifest := data["manifest_sha256"]) not in doomed:
                        continue
                    for digest in data["fragments"]:
                        session.add(Deletion(node=name, kind="blobs", sha256=digest, asset_id=asset_id))
                    session.add(Deletion(node=name, kind="manifests", sha256=manifest, asset_id=asset_id))

    # --- finding ------------------------------------------------------------------------------------

    def search(
        self,
        user: User,
        text: str = "",
        *,
        sha256: str | None = None,
        withdrawn: bool = False,
        mine: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Asset], int]:
        """Assets with all of these words somewhere, or with a version of exactly this content."""
        with self._db.read() as session:
            query = self.visible_to(user, select(Asset))
            if mine:
                query = query.where(Asset.owner_id == user.id)
            if sha256:
                query = query.where(Asset.id.in_(select(Version.asset_id).where(Version.sha256 == sha256)))
            query = query.where(
                Asset.withdrawn_at.is_not(None) if withdrawn else Asset.withdrawn_at.is_(None)
            )
            for word in text.split()[:8]:
                pattern = "%" + re.sub(r"([%_\\])", r"\\\1", word.lower()) + "%"
                in_version = select(Version.asset_id).where(
                    or_(
                        func.lower(Version.filename).like(pattern, escape="\\"),
                        func.lower(Version.format_name).like(pattern, escape="\\"),
                        Version.sha256.like(pattern[1:], escape="\\"),
                        Version.puid == word.lower(),
                    )
                )
                query = query.where(
                    or_(
                        func.lower(Asset.title).like(pattern, escape="\\"),
                        func.lower(Asset.description).like(pattern, escape="\\"),
                        Asset.id.like(pattern[1:], escape="\\"),
                        Asset.id.in_(in_version),
                    )
                )
            total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
            page = session.scalars(
                query.order_by(Asset.created_at.desc(), Asset.id)
                .limit(limit)
                .offset(offset)
                .options(
                    *WITH_PIECES,
                    selectinload(Asset.owner),
                )
            )
            return list(page), total

    def history(self, session: Session, user: User, asset: Asset) -> list[Event]:
        """Ledger entries about an asset, and about the stored bytes of its versions since it took them in."""
        own = session.scalars(select(Event).where(Event.asset_id == asset.id)).all()
        own = [event for event in own if may_see(user, asset.owner_id, event)]
        # Content can be shared with someone else's asset. Show only what happened after this one arrived.
        since = {event.object_id: event.seq for event in reversed(own) if event.object_id}
        about_bytes = session.scalars(
            select(Event).where(Event.object_id.in_(since), Event.asset_id.is_(None))
        )
        shared = [event for event in about_bytes if event.seq > since[event.object_id]]
        return sorted([*own, *shared], key=lambda event: event.seq, reverse=True)

    # --- sharing and withdrawing --------------------------------------------------------------------

    def share(self, user: User, asset_id: str, reader_id: str, *, allowed: bool) -> None:
        with self._db.write() as session:
            asset = self.get(session, user, asset_id, manage=True)
            reader = session.get(User, reader_id)
            if reader is None or not reader.active or reader.id == asset.owner_id:
                raise NotFound
            grant = next((grant for grant in asset.grants if grant.user_id == reader_id), None)
            if allowed == (grant is not None):
                return
            if allowed:
                asset.grants.append(Grant(asset_id=asset.id, user_id=reader_id))
            elif grant:
                asset.grants.remove(grant)
            self._ledger.append(
                session,
                "access.granted" if allowed else "access.removed",
                actor=user.id,
                asset=asset.id,
                reader=reader_id,
            )
        self._changed("assets")

    def withdraw(self, user: User, asset_id: str) -> bool:
        """Delete an asset's content everywhere it can be reached, and keep asking where it cannot.

        Reading stops the moment this commits. The ledger keeps the fact of the withdrawal. Returns True once
        enough nodes have witnessed it that recovering the catalogue from them cannot bring the asset back.
        """
        with ExitStack() as locks:
            # Holding the asset keeps its list of versions still. Content is then locked in a fixed order, so
            # that two withdrawals cannot each wait for the other.
            locks.enter_context(self._objects.locked(asset_id))
            with self._db.read() as session:
                asset = self.get(session, user, asset_id, manage=True)
                digests = sorted({version.sha256 for version in asset.versions})
            for digest in digests:
                locks.enter_context(self._objects.locked(digest))
            self._withdraw(user, asset_id)
        recorded = self._ledger.publish()
        # Usually all of it. Whatever is left is the monitor's next job, so nobody waits for a long history.
        self._objects.process_deletions(seconds=5)
        self._changed("assets")
        return recorded

    def _withdraw(self, user: User, asset_id: str) -> None:
        with self._db.write() as session:
            asset = self.get(session, user, asset_id, manage=True)
            if asset.withdrawn_at:
                return
            asset.withdrawn_at = now()
            released = {version.object_id for version in asset.versions if version.object_id}
            for version in asset.versions:
                version.object = None
                version.object_id = None
                # The manifest holds the filename and description. The ledger still has its digest.
                version.manifest = b""
                version.filename, version.note = "withdrawn", ""
            asset.title, asset.description = "Withdrawn", ""
            # What the software printed is content too. A rebuild that is running notices and stops.
            session.execute(delete(Rebuild).where(Rebuild.asset_id == asset.id))
            for object_id in released:
                self._objects.release(session, object_id, asset.id)
            session.flush()
            manifests = {version.manifest_sha256 for version in asset.versions}
            self._objects.forget(session, "manifests", manifests, asset.id)
            self._ledger.append(session, "asset.withdrawn", actor=user.id, asset=asset.id)


def _mb(size: int) -> str:
    return f"{size / (1 << 20):.1f} MB".replace(".0 MB", " MB")


def _earlier(asset: Asset) -> Earlier | None:
    """The newest version that is stored whole. Changes never build on changes, so no chain can break."""
    for version in reversed(asset.versions):
        held = version.object
        if held is not None and held.base_id is None:
            return Earlier(asset.id, held.id, held.sha256)
    return None


def _storage(held: Object) -> dict[str, Any]:
    """How an object can be put together again, for the manifest."""
    policy = Policy(held.k, held.n)
    sha256, size = held.stored
    about: dict[str, Any] = {
        "k": policy.k,
        "n": policy.n,
        "code": "copies" if policy.k == 1 else "reed-solomon/gf256-11d/cauchy",
        "fragment_size": policy.fragment_size(size),
        "fragments": [fragment.sha256 for fragment in held.fragments],
    }
    if held.locked_key is not None:
        # What it takes to open the content, next to this vault's key. Without that it is of no use to anyone.
        about["sealed"] = {"form": sealed.FORM, "sha256": sha256, "size": size, "key": held.locked_key}
    if held.base is not None:
        # Described in full, so that this version can be recovered even if the other's manifest is lost.
        about["changes"] = {
            "form": changes.FORM,
            "size": held.changes_size,
            "since": {
                "object": held.base.id,
                "sha256": held.base.sha256,
                "size": held.base.size,
                "scope": held.base.scope,
                "storage": _storage(held.base),
            },
        }
    return about


def may_see(user: User, owner_id: str, event: Event) -> bool:
    """Whether someone who can read an asset may also read this entry about it."""
    if event.type not in ABOUT_READERS or user.role == "admin" or user.id == owner_id:
        return True
    return bool(canonical.decode(event.entry)["actor"] == user.id)


def health(version: Version, up: set[str]) -> dict[str, Any]:
    """How safe a version is right now, counting only copies that are intact and reachable."""
    if version.object is None:
        return {"state": "withdrawn", "good": 0, "k": 0, "n": 0}
    parts = [part for part in (version.object, version.object.base) if part is not None]
    # What changed is of no use without the version it builds on, so the worse of the two counts.
    held = min(parts, key=lambda part: _intact(part, up))
    good = _intact(held, up)
    state = "safe" if good == held.n else "weakened" if good >= held.k else "unreadable"
    return {"state": state, "good": good, "k": held.k, "n": held.n}


def _intact(held: Object, up: set[str]) -> int:
    return sum(_good(fragment, up) for fragment in held.fragments)


def _good(fragment: Fragment, up: set[str]) -> bool:
    return fragment.state == "intact" and fragment.node in up
