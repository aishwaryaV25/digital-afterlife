"""Starting again with nothing but the nodes and the recovery key.

The nodes bring back the files and the history (see resurrect.py). The kit brings back the people and the
vault's signing key. The history then says what changed after the kit was made, and who owned and shared what.

Everything is looked at before anything is written, and the catalogue is filled in a single transaction. So a
recovery that is refused or interrupted has changed nothing, and can be run again.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from afterlife.core import merkle
from afterlife.core.checkpoint import SIGNATURE, Signer

from .db import Login, User, now
from .kit import (
    KEY_CONFIRMED,
    KEY_MADE,
    KIND,
    CannotRecover,
    fetch,
    key_from,
    open_kit,
    read_key,
    write_secret,
)
from .nodes import NodeClient, Nodes
from .people import has_key, no_key
from .resurrect import RESTORED, Findings, History, Report, first_check, hand_back, read_history, rebuild
from .service import Vault

log = logging.getLogger("afterlife.recover")

FINISHED = "recovery.finished"
MOST = 1000
PATIENCE = 60.0
"""How long one node may take over showing its kits, in seconds. The others are asked at the same time."""


@dataclass
class Recovered(Report):
    kit_made_at: str = ""
    people: int = 0
    need_a_new_key: list[str] = field(default_factory=list)
    need_a_new_password: list[str] = field(default_factory=list)
    joined_later: int = 0
    accounts_were_reset: bool = False
    recovery_key_was_replaced: bool = False


# --- finding a kit --------------------------------------------------------------------------------------


def find(nodes: Nodes, secret: str) -> dict[str, Any]:
    """The newest kit on any node that this key opens."""
    read_key(secret)
    results = nodes.each(lambda node: _offered(node, secret), list(nodes))
    answers = [result for result in results if isinstance(result, tuple)]
    opened = [kit for _, kit in answers if kit]
    for node, result in zip(nodes, results, strict=True):
        if not isinstance(result, tuple):
            log.warning("no recovery kit from %s: %s", node.name, result)
    if opened:
        return max(opened, key=_age)
    if not answers:
        raise CannotRecover("No node answers. Check their addresses and secrets in AFTERLIFE_NODES")
    if not any(seen for seen, _ in answers):
        raise CannotRecover(f"{len(answers)} nodes answer, but none of them has a recovery kit")
    raise CannotRecover("The nodes have recovery kits, but none that this key opens")


def _age(kit: dict[str, Any]) -> tuple[int, str]:
    return kit["entries"], kit["made_at"]


def _offered(node: NodeClient, secret: str) -> tuple[int, dict[str, Any] | None]:
    """How many kits one node has, and what is in the newest that the key opens."""
    until, seen, best = time.monotonic() + PATIENCE, 0, None
    for digest in sorted(node.inventory(KIND))[:MOST]:
        if time.monotonic() > until:
            log.warning("%s was too slow to show all of its recovery kits", node.name)
            break
        sealed = fetch(node, digest)
        if sealed is not None:
            seen += 1
            if kit := open_kit(sealed, secret):
                best = max(best or kit, kit, key=_age)
    return seen, best


def signer_from(kit: dict[str, Any], path: Path, name: str) -> Signer:
    """The lost vault's signing key, to open the new one with. Writes nothing."""
    if kit["vault"] != name:
        raise CannotRecover(f"This kit belongs to the vault {kit['vault']}. Set AFTERLIFE_NAME to that first")
    if path.exists() and path.read_text(encoding="ascii") != kit["vault_key"]:
        raise CannotRecover(f"{path} is the key of another vault. Start from an empty data folder")
    return Signer.from_pem(kit["vault_key"].encode("ascii"), name, SIGNATURE)


# --- bringing everything back ---------------------------------------------------------------------------


def recover(
    vault: Vault,
    kit: dict[str, Any],
    secret: str,
    *,
    accept_fewer: bool = False,
    tell: Callable[[str], None] = lambda _key: None,
) -> tuple[Recovered, str | None]:
    """Rebuild the catalogue from the nodes and give everyone back their account and their files.

    The vault has to be opened with signer_from. Returns an access key only if none of the admins has one that
    still works. Whoever runs this is told that key as soon as it is valid, because what follows takes a while
    and can be interrupted.
    """
    report = Recovered(kit_made_at=kit["made_at"])
    history = read_history(vault, report, accept_fewer)
    _belong_together(kit, history, accept_fewer)
    later = history.decoded[kit["entries"] :]
    # Someone rebuilt the vault without a kit after this one was made, and began with new people.
    report.accounts_were_reset = any(e["type"] == RESTORED and e["data"].get("reset", True) for e in later)
    confirmed, still_good = _standing(kit["recipient"], history)
    report.recovery_key_was_replaced = not still_good
    findings = Findings.about(vault, history)

    # First, because a catalogue without its signing key is of no use. A second try writes the same again.
    write_secret(vault.settings.key_path, kit["vault_key"].encode("ascii"))
    # A folder that was not quite empty must not bring a key back into use that was replaced.
    vault.kits.adopt(key_from(secret) if still_good else None)
    with vault.db.write() as session:
        stand_in, key = rebuild(
            vault,
            session,
            history,
            findings,
            f"Recovery {now()}",
            report,
            reset=report.accounts_were_reset,
        )
        if not report.accounts_were_reset:
            _bring_back_people(session, kit, history, later, report)
        if any(_can_manage(person) for person in session.query(User) if person.id != stand_in.id):
            stand_in.active, stand_in.key_sha256 = False, no_key()
            vault.ledger.append(session, "person.suspended", person=stand_in.id)
            key = None
        hand_back(session)
        if still_good and not confirmed:
            # Whoever typed it has it.
            vault.ledger.append(session, KEY_CONFIRMED, recipient=kit["recipient"])
        vault.ledger.append(
            session, FINISHED, people=report.people, kit_entries=kit["entries"], stand_in=stand_in.id
        )
    if key:
        tell(key)
    first_check(vault, report)
    return report, key


def _can_manage(person: User) -> bool:
    return person.role == "admin" and person.active and has_key(person.key_sha256)


def _belong_together(kit: dict[str, Any], history: History, accept_fewer: bool) -> None:
    """Check the history from the nodes against what the kit, which no node can forge, says about it."""
    size = kit["entries"]
    if len(history.entries) < size:
        if accept_fewer:
            return
        raise CannotRecover(
            f"The nodes that answer show {len(history.entries)} entries of history, but there were {size} "
            "when the kit was made. Bring more nodes back, or add --accept-fewer to go ahead. Then recent "
            "uploads may be missing, and access that was taken away may be back"
        )
    if merkle.root([merkle.leaf_hash(entry) for entry in history.entries[:size]]).hex() != kit["root"]:
        raise CannotRecover("The history on the nodes is not the one that this kit belongs to")


def _standing(recipient: str, history: History) -> tuple[bool, bool]:
    """Whether a recovery key was confirmed, and whether it has not been replaced since.

    At most two count at any time: the one that was confirmed last, and the newest one made after it.
    """
    seen: set[str] = set()
    confirmed = waiting = None
    for entry in history.decoded:
        if entry["type"] == KEY_MADE:
            waiting = entry["data"]["recipient"]
            seen.add(waiting)
        elif entry["type"] == KEY_CONFIRMED:
            confirmed, waiting = entry["data"]["recipient"], None
            seen.add(confirmed)
    return confirmed == recipient, recipient in {confirmed, waiting} or recipient not in seen


def _bring_back_people(
    session: Session,
    kit: dict[str, Any],
    history: History,
    later: list[dict[str, Any]],
    report: Recovered,
) -> None:
    """Everyone as they were in the kit, except for what the history says happened later."""
    people = {person["id"]: dict(person) for person in kit["people"]}
    logins = dict(kit.get("logins", {}))
    outdated = set()
    # Those who only stood in during an earlier recovery are not missed.
    stood_in = {entry["data"]["stand_in"] for entry in history.decoded if entry["type"] == FINISHED}
    for entry in later:
        kind = entry["type"]
        if kind in {"person.password_set", "person.password_removed"}:
            # The kit has the password from before. Like a key that was replaced, it must not work again.
            logins.pop(entry["data"]["person"], None)
            (outdated.add if kind == "person.password_set" else outdated.discard)(entry["data"]["person"])
        if kind not in {"person.added", "person.key_replaced", "person.suspended", "person.restored"}:
            continue
        person = people.get(entry["data"]["person"])
        if person is None:
            # Nobody but the lost catalogue knew their name.
            report.joined_later += kind == "person.added" and entry["data"]["person"] not in stood_in
        elif kind == "person.key_replaced":
            # The kit has the key they had before. It was replaced for a reason, so it must not work again.
            person["key_sha256"] = no_key()
        elif kind != "person.added":
            person["active"] = kind == "person.restored"
    session.add_all(User(**person) for person in people.values())
    session.flush()
    session.add_all(Login(user_id=person, **login) for person, login in logins.items())
    report.people = len(people)
    report.need_a_new_password = sorted(
        people[person]["name"] for person in outdated if person in people and people[person]["active"]
    )
    report.need_a_new_key = sorted(
        person["name"] for person in people.values() if person["active"] and not has_key(person["key_sha256"])
    )
