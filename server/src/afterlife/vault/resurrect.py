"""Rebuild a destroyed catalogue from the nodes, with the vault's signing key.

Nodes hold the fragments, every manifest and their own copy of the ledger. The ledger decides what is
restored: a manifest counts only if a `version.added` entry names its digest, and an asset whose withdrawal is
on record comes back only as that record.

An upload or withdrawal is reported as recorded once a quorum of nodes has cosigned it. Reading histories from
enough nodes to overlap every quorum therefore finds all of those. With fewer nodes the newest entries may be
missing, so an asset withdrawn in one of them would return; that has to be asked for. The ledger itself says
which nodes were witnesses, because the vault that recovers may have been given a different list.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from afterlife.core import canonical, merkle
from afterlife.core.checkpoint import Checkpoint, Verifier

from .db import Asset, Event, Fragment, Grant, Head, NodeState, Object, User, Version, now
from .handover import bring_back
from .ledger import WITNESSES, unrecovered
from .nodes import NodeClient, NodeRefused, Unreachable
from .service import Vault

log = logging.getLogger("afterlife.resurrect")

RESTORED = "catalogue.resurrected"


class CannotResurrect(Exception):
    """The nodes do not hold enough, or do not agree."""


@dataclass
class Report:
    entries: int = 0
    ledger_from: str = ""
    agreeing_nodes: list[str] = field(default_factory=list)
    ignored_nodes: list[str] = field(default_factory=list)
    assets: int = 0
    versions: int = 0
    withdrawn: int = 0
    unreadable: list[str] = field(default_factory=list)
    missing_manifests: list[str] = field(default_factory=list)
    unfinished: str = ""


@dataclass
class History:
    node: str
    checkpoint: Checkpoint
    entries: list[bytes]

    @cached_property
    def decoded(self) -> list[dict[str, Any]]:
        return [canonical.decode(entry) for entry in self.entries]


def _collect_histories(vault: Vault) -> tuple[list[History], list[str]]:
    """Every history this vault really signed, and the nodes that offered something else.

    Anything else is set aside before histories are compared. Otherwise one faulty node could veto recovery
    by the others, or win by claiming to have seen more.
    """
    histories, ignored = [], []
    nodes = list(vault.nodes)
    for node, found in zip(nodes, vault.nodes.each(lambda node: _history(vault, node), nodes), strict=True):
        if isinstance(found, History):
            histories.append(found)
        elif found is None:
            ignored.append(node.name)
    return histories, ignored


def _history(vault: Vault, node: NodeClient) -> History | None:
    testimony = node.ledger()
    if testimony.damaged or not testimony.checkpoint:
        return None
    try:
        checkpoint = Checkpoint.parse(testimony.checkpoint)
        ours = vault.ledger.signer.verifier.verify(checkpoint)
        if checkpoint.origin != vault.ledger.origin or not ours:
            return None
        entries: list[bytes] = []
        while len(entries) < checkpoint.size:
            page = node.ledger_entries(len(entries))
            if not page:
                return None
            entries.extend(entry.encode() for entry in page)
    except ValueError:
        return None
    entries = entries[: checkpoint.size]
    if merkle.root([merkle.leaf_hash(entry) for entry in entries]) != checkpoint.root:
        return None
    return History(node.name, checkpoint, entries)


def _choose(vault: Vault, histories: list[History], ignored: list[str], accept_fewer: bool) -> History:
    """Take the longest history, provided every shorter one is a prefix of it."""
    if not histories:
        raise CannotResurrect(
            f"{', '.join(ignored)} answered, but with no history signed by this vault's key. If you have a "
            "backup of vault-key.pem, put it in the data folder first"
            if ignored
            else "no node that answers holds a usable copy of the ledger"
        )
    longest = max(histories, key=lambda history: history.checkpoint.size)
    for history in histories:
        if longest.entries[: len(history.entries)] != history.entries:
            raise CannotResurrect(
                f"{history.node} and {longest.node} hold conflicting histories, both signed by this vault. "
                "One of them was lied to"
            )
    # The nodes configured now may not be the ones that witnessed the newest entries. Satisfy both groups.
    groups = [({node.name for node in vault.nodes}, vault.settings.quorum)]
    recorded = [entry for entry in longest.decoded if entry["type"] == WITNESSES]
    if recorded:
        groups.append((set(recorded[-1]["data"]["nodes"]), recorded[-1]["data"]["quorum"]))
    shown = {history.node for history in histories}
    for names, quorum in groups:
        needed = len(names) - quorum + 1
        if len(names & shown) < needed and not accept_fewer:
            raise CannotResurrect(
                f"only {len(names & shown)} of {len(names)} nodes showed their history, and {needed} of "
                f"{', '.join(sorted(names))} are needed to be sure the newest entries are among them. Bring "
                "more nodes back, or add --accept-fewer to go ahead knowing that recent uploads and "
                "withdrawals may be missing"
            )
    return longest


def resurrect(
    vault: Vault,
    owner_name: str,
    *,
    accept_fewer: bool = False,
    tell: Callable[[str], None] = lambda _key: None,
) -> tuple[Report, str]:
    """Fill an empty catalogue. Returns what was found and the new owner's access key, which is told at once.

    Accounts are not stored on nodes, so everything comes back belonging to one new admin, shared with nobody.
    It all happens in one transaction: a recovery that fails leaves the catalogue empty and can be repeated.
    """
    report = Report()
    history = read_history(vault, report, accept_fewer)
    findings = Findings.about(vault, history)
    with vault.db.write() as session:
        _, key = rebuild(vault, session, history, findings, owner_name, report, reset=True)
    tell(key)
    first_check(vault, report)
    return report, key


def read_history(vault: Vault, report: Report, accept_fewer: bool) -> History:
    """What the nodes agree has happened, for a catalogue that is still empty. Changes nothing."""
    with vault.db.read() as session:
        if session.scalar(select(Event.seq).limit(1)) is not None:
            raise CannotResurrect("this catalogue already has a history. Start from an empty one")
    histories, ignored = _collect_histories(vault)
    history = _choose(vault, histories, ignored, accept_fewer)
    report.entries, report.ledger_from = len(history.entries), history.node
    report.agreeing_nodes, report.ignored_nodes = sorted(found.node for found in histories), ignored
    return history


def rebuild(
    vault: Vault,
    session: Session,
    history: History,
    findings: Findings,
    owner_name: str,
    report: Report,
    *,
    reset: bool,
) -> tuple[User, str]:
    """Fill the catalogue. Everything belongs to one new admin, who is returned with their access key.

    With a reset that is how it stays, and what was owned and shared before no longer counts.
    """
    _restore_events(session, history)
    # After the old entries, so that this continues the old history and does not begin a new one.
    owner, key = vault.people.add_in(session, owner_name, "admin")
    _restore_assets(vault, session, findings, owner.id, report)
    vault.ledger.append(
        session,
        RESTORED,
        actor=owner.id,
        resumed_at=len(history.entries),
        assets=report.assets,
        versions=report.versions,
        nodes=report.agreeing_nodes,
        reset=reset,
    )
    return owner, key


def first_check(vault: Vault, report: Report) -> None:
    try:
        # Presence was read from directory listings. Now read the bytes.
        vault.monitor.tick(check_everything=True)
    except Exception as error:
        # The catalogue is back and its owner needs the key, whatever happened to this first check.
        log.exception("the first check after the recovery failed")
        report.unfinished = f"the first check of every copy stopped early ({error}). It is repeated later"
    if not vault.ledger.publish_soon() and not report.unfinished:
        report.unfinished = (
            "too few nodes have this recovery on record. Start the vault and bring more of them back. If it "
            "were lost before that, the next recovery would not know of this one"
        )


def finish(vault: Vault) -> Report | None:
    """Bring back versions whose manifests were on nodes that were away during the recovery.

    Returns None if nothing is missing, which is the usual case.
    """
    with vault.db.read() as session:
        missing = unrecovered(session)
        recovery = session.scalar(
            select(Event.entry).where(Event.type == RESTORED).order_by(Event.seq.desc()).limit(1)
        )
    if not missing or recovery is None:
        return None
    findings, report = Findings(vault, missing), Report()
    with vault.db.write() as session:
        # Asking the nodes took a while, and this looks at the ledger again. Someone may have withdrawn one of
        # these in the meantime, and it must not come back.
        _restore_assets(vault, session, findings, canonical.decode(recovery)["actor"], report)
        if report.versions:
            hand_back(session)
    return report


def hand_back(session: Session) -> None:
    """Give what a recovery took over to whoever the history says it belongs to, and share it again.

    As far as they are known here. A recovery without a kit knows nobody, so there it changes nothing.
    """

    def entries(*kinds: str) -> list[dict[str, Any]]:
        query = select(Event.entry).where(Event.type.in_(kinds)).order_by(Event.seq)
        return [canonical.decode(entry) for entry in session.scalars(query)]

    recoveries = entries(RESTORED)
    stand_in = recoveries[-1]["actor"]
    orphans = {asset.id: asset for asset in session.scalars(select(Asset).where(Asset.owner_id == stand_in))}
    known = set(session.scalars(select(User.id)))
    # The last time everything went to one person. Older entries have no such mark, and were all of that kind.
    start = max((entry["seq"] for entry in recoveries if entry["data"].get("reset", True)), default=-1)
    for entry in entries("asset.created"):
        if asset := orphans.get(entry["asset"]):
            # Without its owner, an asset goes to whoever ran the first recovery that did not know them.
            heirs = [one["actor"] for one in recoveries if one["seq"] > entry["seq"] and one["seq"] >= start]
            owners = [entry["actor"], *heirs] if entry["seq"] > start else heirs
            asset.owner_id = next(one for one in owners if one in known)
    readers: dict[str, set[str]] = {}
    for entry in entries("access.granted", "access.removed"):
        if entry["asset"] in orphans and entry["seq"] > start:
            held = readers.setdefault(entry["asset"], set())
            (held.add if entry["type"] == "access.granted" else held.discard)(entry["data"]["reader"])
    for asset_id, names in readers.items():
        for reader in sorted((names & known) - {orphans[asset_id].owner_id}):
            session.merge(Grant(asset_id=asset_id, user_id=reader))
    session.flush()
    bring_back(session, start, recoveries[-1]["seq"], now(), set(orphans))


class Findings:
    """What the nodes that answer can contribute towards some versions."""

    @classmethod
    def about(cls, vault: Vault, history: History) -> Findings:
        return cls(vault, [entry for entry in history.decoded if entry["type"] == "version.added"])

    def __init__(self, vault: Vault, added: list[dict[str, Any]]) -> None:
        self.manifests: dict[str, bytes] = {}
        self.inventories: dict[str, set[str]] = {}
        wanted = {entry["data"]["manifest_sha256"] for entry in added}
        for node in vault.nodes:
            try:
                self.inventories[node.name] = node.inventory("blobs")
                for digest in (wanted - self.manifests.keys()) & node.inventory("manifests"):
                    if raw := node.manifest(digest):
                        self.manifests[digest] = raw
            except (Unreachable, NodeRefused):
                continue


def _restore_events(session: Session, history: History) -> None:
    joined = {}
    for sequence, (raw, body) in enumerate(zip(history.entries, history.decoded, strict=True)):
        if body["type"] == "node.joined":
            joined[body["data"]["node"]] = body["data"]["key"]
        session.add(
            Event(
                seq=sequence,
                entry=raw,
                leaf=merkle.leaf_hash(raw).hex(),
                type=body["type"],
                at=body["at"],
                asset_id=body["asset"],
                object_id=body["object"],
            )
        )
    for name, key in joined.items():
        session.merge(NodeState(name=name, up=False, since=now(), verifier=key, witnessed=0))
    checkpoint = history.checkpoint
    witnesses = {key for key in joined.values() if Verifier.parse(key).verify(checkpoint)}
    session.add(Head(size=checkpoint.size, text=checkpoint.text(), witnesses=len(witnesses)))
    session.flush()


def _restore_assets(
    vault: Vault, session: Session, findings: Findings, owner_id: str, report: Report
) -> None:
    """Fill in every version that is on record and not in the catalogue, as far as the findings allow."""
    withdrawn = {
        row.asset_id: row.at
        for row in session.execute(select(Event.asset_id, Event.at).where(Event.type == "asset.withdrawn"))
    }
    brought_back: set[str] = set()
    for entry in unrecovered(session):
        asset_id, data = entry["asset"], entry["data"]
        if asset_id in withdrawn:
            _restore_withdrawal(vault, session, entry, withdrawn[asset_id], owner_id)
            continue
        raw = findings.manifests.get(data["manifest_sha256"])
        if raw is None:
            report.missing_manifests.append(f"{asset_id} version {data['version']}")
            continue
        manifest = canonical.decode(raw)
        if session.get(Asset, asset_id) is None:
            session.add(_asset(manifest, owner_id))
            session.flush()
        storage = manifest["storage"]
        scope = asset_id if "changes" in storage else manifest["provenance"]["submitted_by"]
        held = _object(session, entry["object"], manifest["file"], storage, scope, findings.inventories)
        session.add(_version(manifest, raw, data["manifest_sha256"], held))
        needed = [part for part in (held, held.base) if part is not None]
        if any(sum(f.state == "intact" for f in part.fragments) < part.k for part in needed):
            report.unreadable.append(f"{asset_id} version {data['version']}")
        brought_back.add(asset_id)
        report.versions += 1
    report.assets, report.withdrawn = len(brought_back), len(withdrawn)
    session.flush()


def _restore_withdrawal(
    vault: Vault, session: Session, added: dict[str, Any], withdrawn_at: str, owner_id: str
) -> None:
    """Restore the record that this existed, and the duty to delete it from nodes that were away.

    The content is asked for again on every node. Most have nothing left to delete, which costs nothing.
    """
    asset_id, data = added["asset"], added["data"]
    if session.get(Asset, asset_id) is None:
        created = canonical.decode(
            session.scalars(
                select(Event.entry).where(Event.asset_id == asset_id, Event.type == "asset.created")
            ).one()
        )
        session.add(
            Asset(
                id=asset_id,
                title="Withdrawn",
                owner_id=owner_id,
                k=created["data"]["k"],
                n=created["data"]["n"],
                created_at=created["at"],
                withdrawn_at=withdrawn_at,
            )
        )
        session.flush()
    session.add(
        Version(
            asset_id=asset_id,
            number=data["version"],
            filename="withdrawn",
            size=0,
            sha256=data["sha256"],
            media_type="",
            format_name="",
            manifest=b"",
            manifest_sha256=data["manifest_sha256"],
            created_by=added["actor"],
            created_at=added["at"],
        )
    )
    vault.objects.forget(session, "blobs", data["fragments"], asset_id)
    vault.objects.forget(session, "manifests", [data["manifest_sha256"]], asset_id)


def _asset(manifest: dict[str, Any], owner_id: str) -> Asset:
    about, storage = manifest["asset"], manifest["storage"]
    return Asset(
        id=about["id"],
        title=about["title"],
        description=about["description"],
        owner_id=owner_id,
        k=storage["k"],
        n=storage["n"],
        created_at=about["created_at"],
    )


def _object(
    session: Session,
    object_id: str,
    file: dict[str, Any],
    storage: dict[str, Any],
    scope: str,
    inventories: dict[str, set[str]],
) -> Object:
    same = {"sha256": file["sha256"], "k": storage["k"], "n": storage["n"]}
    closed, since = storage.get("sealed"), storage.get("changes")
    if closed is None:
        scope = ""
        known = session.scalar(select(Object).filter_by(**same, scope=scope))
    else:
        # Only pieces made with the same key fit together. The same person may have stored it anew since.
        known = session.get(Object, object_id)
        if session.scalar(select(Object.id).filter_by(**same, scope=scope)):
            scope = object_id
    if known is not None:
        # An upload may have put it here and then failed. A version needs it now.
        known.committed = True
        return known
    base = None
    if since:
        # Its own version may be missing still, or for ever. This one can be read without that.
        about = since["since"]
        base = _object(session, about["object"], about, about["storage"], about["scope"], inventories)
    held = Object(
        id=object_id,
        sha256=file["sha256"],
        size=file["size"],
        k=storage["k"],
        n=storage["n"],
        scope=scope,
        sealed_sha256=closed and closed["sha256"],
        sealed_size=closed and closed["size"],
        locked_key=closed and closed["key"],
        base=base,
        changes_size=since and since["size"],
        committed=True,
    )
    used: set[str] = set()
    for position, digest in enumerate(storage["fragments"]):
        home = next((n for n, names in inventories.items() if n not in used and digest in names), None)
        if home:
            used.add(home)
        held.fragments.append(
            Fragment(
                position=position,
                sha256=digest,
                size=storage["fragment_size"],
                node=home or "",
                state="intact" if home else "missing",
            )
        )
    # Fragments nobody showed still need a home, so that repair knows where to put them. If one turns up
    # somewhere else later, reading and repair find it there.
    spare = iter([name for name in inventories if name not in used])
    for fragment in held.fragments:
        if not fragment.node:
            fragment.node = next(spare, f"unassigned-{fragment.position}")
    session.add(held)
    session.flush()
    return held


def _version(manifest: dict[str, Any], raw: bytes, digest: str, held: Object) -> Version:
    version, file, described = manifest["version"], manifest["file"], manifest["format"]
    return Version(
        asset_id=manifest["asset"]["id"],
        number=version["number"],
        object=held,
        filename=file["name"],
        size=file["size"],
        sha256=file["sha256"],
        media_type=described["media_type"][:200],
        format_name=described["name"][:200],
        puid=described["puid"],
        risk=described["risk"]["level"] if described["risk"] else None,
        manifest=raw,
        manifest_sha256=digest,
        note=version["note"],
        created_by=manifest["provenance"]["submitted_by"],
        created_at=version["created_at"],
    )
