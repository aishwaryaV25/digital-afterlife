"""The append-only history, and getting nodes to witness it."""

from __future__ import annotations

import logging
import secrets
import threading
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from afterlife.core import canonical, merkle
from afterlife.core.checkpoint import SIGNATURE, BadCheckpoint, Checkpoint, Signer, Verifier

from .db import Database, Event, Head, NodeState, Version, now
from .nodes import NodeClient, NodeRefused, Nodes, Testimony, Unreachable

log = logging.getLogger("afterlife.ledger")

GENESIS = "0" * 64
BATCH = 2000
WITNESSES = "witnesses.changed"
CORRECTIONS = 20
TURNS = 5


def count_unrecovered(session: Session) -> int:
    """How many versions are on record but not in the catalogue.

    Asked in one statement. An upload that finished between two would make up for one that is missing, and
    what a missing version needs is safe from deletion only as long as it is known to be missing.
    """
    recorded = select(func.count()).where(Event.type == "version.added").scalar_subquery()
    known = select(func.count()).select_from(Version).scalar_subquery()
    return session.scalar(select(recorded - known)) or 0


def unrecovered(session: Session) -> list[dict[str, Any]]:
    """Versions that are on record but not in the catalogue: a recovery has not found their manifests yet.

    In the usual case, where nothing is missing, this costs one statement.
    """
    if not count_unrecovered(session):
        return []
    added = Event.type == "version.added"
    known = {(row.asset_id, row.number) for row in session.execute(select(Version.asset_id, Version.number))}
    entries = map(canonical.decode, session.scalars(select(Event.entry).where(added).order_by(Event.seq)))
    return [entry for entry in entries if (entry["asset"], entry["data"]["version"]) not in known]


@dataclass(frozen=True)
class Ahead:
    """A node holds, or wants, more history than it was offered."""

    size: int


class Ledger:
    def __init__(
        self, db: Database, nodes: Nodes, data: Path, name: str, quorum: int, signer: Signer | None = None
    ) -> None:
        self._db, self._nodes, self._quorum = db, nodes, quorum
        self.signer = signer or Signer.load_or_create(data / "vault-key.pem", name, SIGNATURE)
        self.origin = f"{name}/ledger"
        self._leaves: list[bytes] = []
        self._frontier = merkle.Frontier()
        self._cache_lock = threading.Lock()
        self._publishing = threading.Lock()
        self._publisher = ThreadPoolExecutor(1, thread_name_prefix="publisher")

    def stop(self) -> None:
        """Returns once nothing here uses the nodes or the catalogue any more."""
        self._publisher.shutdown(cancel_futures=True)

    # --- writing ------------------------------------------------------------------------------------

    def append(
        self,
        session: Session,
        kind: str,
        *,
        actor: str = "vault",
        asset: str | None = None,
        object_id: str | None = None,
        **data: Any,
    ) -> int:
        """Add an entry inside the caller's transaction, so history and state change together or not at all.

        Entries can never be redacted. Do not put names, titles or filenames in them.
        """
        last = session.execute(select(Event.seq, Event.leaf).order_by(Event.seq.desc()).limit(1)).first()
        sequence = last.seq + 1 if last else 0
        moment = now()
        entry = canonical.encode(
            {
                "v": 1,
                "seq": sequence,
                "at": moment,
                "type": kind,
                "actor": actor,
                "asset": asset,
                "object": object_id,
                "data": data,
                "prev": last.leaf if last else GENESIS,
                # Without this, someone shown only the hash of an entry could confirm a guess at its contents.
                "salt": secrets.token_hex(16),
            }
        )
        session.add(
            Event(
                seq=sequence,
                entry=entry,
                leaf=merkle.leaf_hash(entry).hex(),
                type=kind,
                at=moment,
                asset_id=asset,
                object_id=object_id,
            )
        )
        session.flush()
        return sequence

    def note_witnesses(self, session: Session) -> None:
        """Put on record which nodes count as witnesses, whenever that changes.

        A recovery has to hear from enough of the nodes that witnessed the newest entries. The configuration
        it is started with may name others.
        """
        current = {"nodes": sorted(node.name for node in self._nodes), "quorum": self._quorum}
        latest = session.scalar(
            select(Event.entry).where(Event.type == WITNESSES).order_by(Event.seq.desc()).limit(1)
        )
        before = canonical.decode(latest)["data"] if latest else current
        if len(set(before["nodes"]) - set(current["nodes"])) > 1:
            log.warning("several nodes were removed at once. Change one at a time, so that enough remember")
        if latest is None or before != current:
            self.append(session, WITNESSES, **current)

    # --- reading ------------------------------------------------------------------------------------

    def _catch_up(self) -> None:
        with self._db.read() as session:
            fresh = session.scalars(
                select(Event.leaf).where(Event.seq >= len(self._leaves)).order_by(Event.seq)
            )
            for leaf in fresh:
                self._leaves.append(bytes.fromhex(leaf))
                self._frontier.append(self._leaves[-1])

    def leaves(self) -> list[bytes]:
        with self._cache_lock:
            self._catch_up()
            return list(self._leaves)

    def size(self) -> int:
        with self._db.read() as session:
            last = session.scalar(select(func.max(Event.seq)))
        return 0 if last is None else last + 1

    def head(self, size: int | None = None) -> Checkpoint:
        """A tree head signed by the vault. Not necessarily witnessed yet."""
        with self._cache_lock:
            self._catch_up()
            if size is None or size == self._frontier.size:
                size, root = self._frontier.size, self._frontier.root()
            else:
                root = merkle.root(self._leaves[:size])
        return self.signer.sign(Checkpoint(self.origin, size, root))

    def witnessed_head(self) -> Checkpoint | None:
        """The newest head that a quorum of nodes has cosigned."""
        with self._db.read() as session:
            text = session.scalar(
                select(Head.text).where(Head.witnesses >= self._quorum).order_by(Head.size.desc()).limit(1)
            )
        return Checkpoint.parse(text) if text else None

    def witness_keys(self) -> list[str]:
        """Public keys of the nodes that count as witnesses now. Retired ones are left out."""
        with self._db.read() as session:
            states = session.scalars(select(NodeState).where(NodeState.verifier.is_not(None)))
            return sorted(state.verifier for state in states if state.name in self._nodes)

    def witnesses(self, checkpoint: Checkpoint) -> list[str]:
        """The nodes whose own keys, as recorded when they joined, really signed this checkpoint."""
        with self._db.read() as session:
            states = session.scalars(select(NodeState).where(NodeState.verifier.is_not(None))).all()
        return sorted(_signers(checkpoint, states).values())

    def recheck(self) -> dict[str, Any]:
        """Read every entry back from the database and test it against what each node testifies to now.

        The checkpoints come from the nodes and not from the catalogue, which is the thing being examined.
        `matches_witnesses` is None when too few nodes answered to say either way.
        """
        with self._db.read() as session:
            pinned = {state.name: state.verifier for state in session.scalars(select(NodeState))}
        names = [node.name for node in self._nodes]
        testimony = {
            name: self._judge(answer, pinned.get(name))
            for name, answer in zip(
                names, self._nodes.each(lambda n: self._nodes[n].ledger(), names), strict=True
            )
        }
        roots: dict[int, bytes] = {}
        wanted = {found.size for found in testimony.values() if isinstance(found, Checkpoint)}

        frontier, previous, problem = merkle.Frontier(), GENESIS, None
        with self._db.read() as session:
            for event in session.scalars(select(Event).order_by(Event.seq).execution_options(yield_per=500)):
                leaf = merkle.leaf_hash(event.entry)
                try:
                    body = canonical.decode(event.entry)
                    sound = (
                        event.seq == frontier.size == body["seq"]
                        and body["prev"] == previous
                        and leaf.hex() == event.leaf
                        and (body["type"], body["at"], body["asset"], body["object"])
                        == (event.type, event.at, event.asset_id, event.object_id)
                    )
                except (canonical.NotCanonical, KeyError, TypeError):
                    sound = False
                if not sound and problem is None:
                    problem = event.seq
                frontier.append(leaf)
                previous = leaf.hex()
                if frontier.size in wanted:
                    roots[frontier.size] = frontier.root()

        nodes = []
        for name, found in testimony.items():
            if isinstance(found, Checkpoint):
                verdict = "agrees" if roots.get(found.size) == found.root else "disagrees"
                nodes.append({"node": name, "size": found.size, "verdict": verdict})
            else:
                nodes.append({"node": name, "size": None, "verdict": found})
        agreeing = sorted((node["size"] for node in nodes if node["verdict"] == "agrees"), reverse=True)
        enough = len(agreeing) >= self._quorum
        return {
            "entries": frontier.size,
            "chain_intact": problem is None,
            "first_problem": problem,
            "witnessed_size": agreeing[self._quorum - 1] if enough else 0,
            "matches_witnesses": (
                False if any(node["verdict"] == "disagrees" for node in nodes) else True if enough else None
            ),
            "nodes": nodes,
        }

    def _judge(self, answer: Testimony | Unreachable | NodeRefused, pinned: str | None) -> Checkpoint | str:
        """A checkpoint that both this vault and the node signed, or a word for why there is none.

        Without both signatures a node could raise a false alarm, or vouch for something it never signed.
        """
        if isinstance(answer, (Unreachable, NodeRefused)):
            return "unreachable"
        if answer.damaged or not answer.checkpoint:
            return "nothing to show"
        try:
            checkpoint = Checkpoint.parse(answer.checkpoint)
        except BadCheckpoint:
            return "unverified"
        signed = pinned is not None and Verifier.parse(pinned).verify(checkpoint)
        if not signed or checkpoint.origin != self.origin or not self.signer.verifier.verify(checkpoint):
            return "unverified"
        return checkpoint

    # --- witnessing ---------------------------------------------------------------------------------

    def publish(self) -> bool:
        """Offer the current head to every node that has not cosigned it. Safe to call at any time.

        Returns True if everything in the ledger when this was called is now witnessed by a quorum.
        """
        needed = self.size()
        with self._publishing:
            for _ in range(TURNS):
                results = self._publish_once(needed)
                witnessed = self.witnessed_head()
                if witnessed and witnessed.size >= needed:
                    return True
                # Another vault was publishing as well, and the nodes signed some of each. Offer the newest.
                if not any(isinstance(result, Ahead) for result in results):
                    break
            return self.size() == 0

    def _publish_once(self, needed: int) -> list[Any]:
        witnessed = self.witnessed_head()
        if witnessed and witnessed.size >= needed and not self._any_behind(witnessed.size):
            return []
        head = self.head()
        if head.size == 0:
            return []
        with self._db.write() as session:
            if session.get(Head, head.size) is None:
                session.add(Head(size=head.size, text=head.text()))
            behind = {
                state.name: state.witnessed
                for state in session.scalars(select(NodeState).where(NodeState.up))
                if state.name in self._nodes and (state.witnessed < head.size or state.complaint)
            }
        names = list(behind)
        results = self._nodes.each(
            lambda name: self._offer(self._nodes[name], behind[name], head.size), names
        )
        for name, result in zip(names, results, strict=True):
            self._record(name, head.size, result)
        return results

    def publish_soon(self, patience: float = 10.0) -> bool:
        """The same for someone whose answer must not get lost, such as a key that is shown only once.

        A node can be slow, or far behind. After a while this says "not yet" and goes on in the background.
        """
        try:
            return self._publisher.submit(self.publish).result(patience)
        except TimeoutError:
            return False
        except Exception:
            log.exception("the newest entries could not be published")
            return False

    def _any_behind(self, size: int) -> bool:
        with self._db.read() as session:
            behind = NodeState.up, or_(NodeState.witnessed < size, NodeState.complaint.is_not(None))
            return bool(session.scalar(select(exists().where(*behind))))

    def entries(self, start: int, end: int) -> list[str]:
        with self._db.read() as session:
            rows = session.scalars(
                select(Event.entry).where(Event.seq >= start, Event.seq < end).order_by(Event.seq)
            )
            return [row.decode("utf-8") for row in rows]

    def _offer(self, node: NodeClient, start: int, size: int) -> str | Ahead | None:
        """Bring one node up to date, in batches, letting it say where it really is.

        Returns its cosignature, or Ahead if it holds more than this, or None if it wants more.

        It may correct the starting point again, because another vault can be bringing it up to date as well.
        Each time it has to be further along.
        """
        corrected, corrections = -1, 0
        while True:
            end = min(size, start + BATCH)
            try:
                answer = node.extend_ledger(
                    {
                        "checkpoint": self.head(end).text(),
                        "vault_key": str(self.signer.verifier),
                        "start": start,
                        "entries": self.entries(start, end),
                    }
                )
            except NodeRefused as refusal:
                held = refusal.body.get("size")
                corrections += 1
                if refusal.status != 409 or type(held) is not int or held <= corrected:
                    raise
                if corrections > CORRECTIONS:
                    raise Unreachable(f"{node.name}: keeps changing its mind") from refusal
                if held > size:
                    return Ahead(held)
                start = corrected = held
                continue
            if end == size:
                return answer.cosignature
            start = end

    def _record(self, name: str, size: int, result: str | Ahead | Unreachable | NodeRefused | None) -> None:
        if isinstance(result, Unreachable):
            return
        with self._db.write() as session:
            state = session.get_one(NodeState, name)
            if isinstance(result, NodeRefused):
                state.complaint = str(result)
                return
            if isinstance(result, Ahead):
                # Look again. Another vault may have added to the history since, and published it already.
                # That vault also records what this node signed.
                newest = session.scalar(select(func.max(Event.seq)))
                if newest is not None and newest + 1 >= result.size:
                    return
            if result is None or isinstance(result, Ahead):
                state.complaint = "this node signed a longer history than this vault now has"
                return
            head = session.get_one(Head, size)
            checkpoint = Checkpoint.parse(head.text)
            key = Verifier.parse(state.verifier) if state.verifier else None
            # Tested on its own, so an older valid signature cannot cover for a bad new one.
            offered = (key.name if key else name, bytes.fromhex(result))
            alone = Checkpoint(checkpoint.origin, checkpoint.size, checkpoint.root, (offered,))
            if key is None or not key.verify(alone):
                state.complaint = "this node's cosignature does not match the key it joined with"
                return
            others = tuple(signature for signature in checkpoint.signatures if signature[0] != key.name)
            checkpoint = Checkpoint(checkpoint.origin, checkpoint.size, checkpoint.root, (*others, offered))
            # Another vault may have got further with this node while the answer was on its way.
            state.witnessed, state.complaint = max(state.witnessed, size), None
            session.flush()
            # A node that has been retired may have signed this too, but no longer counts towards the quorum.
            states = [state for state in session.scalars(select(NodeState)) if state.name in self._nodes]
            head.text, head.witnesses = checkpoint.text(), len(_signers(checkpoint, states))


def _signers(checkpoint: Checkpoint, states: Iterable[NodeState]) -> dict[bytes, str]:
    """Distinct keys with a valid signature. One node reachable under two names still counts once."""
    keys = {state.name: Verifier.parse(state.verifier) for state in states if state.verifier}
    return {key.public: name for name, key in keys.items() if key.verify(checkpoint)}
