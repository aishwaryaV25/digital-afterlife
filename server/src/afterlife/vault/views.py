"""What the API says about things. Anything a person may not know about is left out here."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from afterlife.core import canonical

from .archive import Archive, health, may_see
from .config import Settings
from .db import Asset, Check, Deletion, Event, Fragment, Gift, NodeState, Plan, User, Version
from .handover import later, missing_gifts
from .nodes import Nodes
from .rebuilds import CannotRebuild, runner_for


class Views:
    """Formats rows for one request, looking up shared facts once."""

    def __init__(self, session: Session, settings: Settings, nodes: Nodes) -> None:
        self._session, self._settings = session, settings
        self._zones = {node.name: node.zone for node in nodes}
        self.states = {state.name: state for state in session.scalars(select(NodeState))}
        self.up = {name for name, state in self.states.items() if state.up and name in self._zones}
        self._names: dict[str, str] = {}

    def person(self, user_id: str) -> str:
        if not self._names:
            self._names = {user.id: user.name for user in self._session.scalars(select(User))}
        return self._names.get(user_id, "the vault" if user_id == "vault" else "someone no longer here")

    def listed(self, asset: Asset) -> dict[str, Any]:
        latest = asset.versions[-1]
        return {
            "id": asset.id,
            "title": asset.title,
            "owner": asset.owner.name,
            "created_at": asset.created_at,
            "withdrawn_at": asset.withdrawn_at,
            "policy": self._settings.describe(asset.k, asset.n),
            "versions": len(asset.versions),
            "latest": {
                "number": latest.number,
                "filename": latest.filename,
                "size": latest.size,
                "sha256": latest.sha256,
                "format": latest.format_name,
                "risk": latest.risk,
                "created_at": latest.created_at,
            },
            "health": self._worst(asset),
        }

    def _worst(self, asset: Asset) -> dict[str, Any]:
        """An asset is only as safe as its weakest version."""
        order = {"unreadable": 0, "weakened": 1, "safe": 2, "withdrawn": 3}
        every = [health(version, self.up) for version in asset.versions]
        return min(every, key=lambda item: (order[item["state"]], item["good"] - item["k"]))

    def version(self, version: Version, user: User) -> dict[str, Any]:
        manifest = canonical.decode(version.manifest) if version.manifest else None
        held = version.object
        return {
            "number": version.number,
            "filename": version.filename,
            "size": version.size,
            "sha256": version.sha256,
            "media_type": version.media_type,
            "note": version.note,
            "created_at": version.created_at,
            "created_by": self.person(version.created_by),
            "manifest_sha256": version.manifest_sha256,
            "format": manifest["format"] if manifest else None,
            "environment": manifest["environment"] if manifest else None,
            "rebuild": self._rebuild(version, manifest["environment"]) if manifest else None,
            "source": manifest["provenance"]["source"] if manifest else "",
            "checksum_supplied": bool(manifest and manifest["provenance"]["checksum_supplied"]),
            "related": self._related(manifest["related"], user) if manifest else [],
            "health": health(version, self.up),
            "stored": self._stored(version),
            "copies": [
                {
                    "position": fragment.position,
                    "node": fragment.node,
                    "zone": self._zones.get(fragment.node),
                    "state": fragment.state,
                    "reachable": fragment.node in self.up,
                    "sha256": fragment.sha256,
                    "found_sha256": self._found(fragment, version.created_at),
                    "size": fragment.size,
                    "checked_at": last_check(fragment, version),
                }
                for fragment in (held.fragments if held else [])
            ],
        }

    def _rebuild(self, version: Version, environment: dict[str, Any] | None) -> dict[str, Any] | None:
        """Whether this software can be rebuilt here, and if not, what stands in the way."""
        if environment is None:
            return None
        try:
            return {"runner": runner_for(self._settings, version.sha256, environment), "reason": None}
        except CannotRebuild as reason:
            return {"runner": None, "reason": str(reason)}

    def _related(self, links: list[dict[str, str]], user: User) -> list[dict[str, str]]:
        """Links this person can follow. The manifest itself, which readers can also have, lists them all."""
        targets = select(Asset.id).where(Asset.id.in_([link["asset"] for link in links]))
        visible = set(self._session.scalars(Archive.visible_to(user, targets))) if links else set()
        return [link for link in links if link["asset"] in visible]

    def _found(self, fragment: Fragment, since: str) -> str | None:
        """What a damaged fragment hashed to when it was last read."""
        if fragment.state != "corrupt":
            return None
        return self._session.scalar(
            select(Check.sha256)
            .where(
                Check.object_id == fragment.object_id,
                Check.position == fragment.position,
                Check.node == fragment.node,
                Check.outcome == "corrupt",
                Check.at >= since,
            )
            .order_by(Check.id.desc())
            .limit(1)
        )

    @staticmethod
    def _stored(version: Version) -> dict[str, Any] | None:
        """How large it is as it is kept, and which version it builds on if it is only what changed."""
        held = version.object
        if held is None:
            return None
        before = (v.number for v in version.asset.versions if held.base_id and v.object_id == held.base_id)
        return {
            "size": held.stored[1],
            "encrypted": held.locked_key is not None,
            "only_changes": held.base_id is not None,
            "since": next(before, None),
        }

    def detail(self, asset: Asset, user: User) -> dict[str, Any]:
        can_manage = user.role == "admin" or asset.owner_id == user.id
        waiting = self._session.scalars(
            select(Deletion.node)
            .where(Deletion.asset_id == asset.id, Deletion.done_at.is_(None))
            .distinct()
            .order_by(Deletion.node)
        )
        return {
            "id": asset.id,
            "title": asset.title,
            "description": asset.description,
            "owner": asset.owner.name,
            "created_at": asset.created_at,
            "withdrawn_at": asset.withdrawn_at,
            "policy": self._settings.describe(asset.k, asset.n),
            "can_manage": can_manage,
            "shared_with": (
                [{"id": grant.user_id, "name": grant.user.name} for grant in asset.grants]
                if can_manage
                else []
            ),
            "deletions_waiting_on": list(waiting) if asset.withdrawn_at else [],
            "versions": [self.version(version, user) for version in reversed(asset.versions)],
        }

    def plan(self, plan: Plan) -> dict[str, Any]:
        """A plan, for whoever made it."""

        def shown(gift: Gift) -> bool:
            return gift.asset is None or gift.asset.withdrawn_at is None

        order = sorted(plan.gifts, key=lambda gift: (gift.opens_on or "9999", gift.user.name, gift.id))
        return {
            "revision": plan.revision,
            "silent_days": plan.silent_days,
            "grace_days": plan.grace_days,
            "needed": plan.needed,
            "state": plan.state,
            "reason": plan.reason,
            "seen_at": plan.seen_at,
            "silent_at": later(plan.seen_at, timedelta(days=plan.silent_days)),
            "started_at": plan.started_at,
            "opens_at": plan.opens_at,
            "stopped_at": plan.stopped_at,
            "partly": plan.partly,
            "missing": len(missing_gifts(plan)),
            # Whether there was anything left to pass on.
            "gave": any(gift.reached for gift in plan.gifts if gift.opens_on is None),
            "done_at": plan.done_at,
            "helpers": [
                {"id": helper.user_id, "name": helper.user.name, "confirmed_at": helper.confirmed_at}
                for helper in sorted(plan.helpers, key=lambda helper: helper.user.name)
            ],
            "gifts": [
                {
                    "id": gift.id,
                    "person": {"id": gift.user_id, "name": gift.user.name},
                    "asset": {"id": gift.asset.id, "title": gift.asset.title} if gift.asset else None,
                    "opens_on": gift.opens_on,
                    "given_at": gift.given_at,
                }
                for gift in order
                if shown(gift)
            ],
        }

    def asked(self, plan: Plan, user: User) -> dict[str, Any]:
        """What someone may know about a plan that names them as a helper. Not what it leaves, or to whom."""
        said = {helper.user_id for helper in plan.helpers if helper.confirmed_at}
        return {
            "owner": {"id": plan.owner_id, "name": plan.owner.name},
            "state": plan.state,
            "opens_at": plan.opens_at,
            "needed": plan.needed,
            "helpers": len(plan.helpers),
            "said": len(said),
            "mine": user.id in said,
        }

    def event(self, event: Event) -> dict[str, Any]:
        """A readable entry, with the exact text that was hashed so that a browser can check it."""
        body = canonical.decode(event.entry)
        return {
            "seq": event.seq,
            "at": event.at,
            "type": event.type,
            "actor": self.person(body["actor"]),
            "asset": event.asset_id,
            "data": body["data"],
            "leaf": event.leaf,
            "entry": event.entry.decode("utf-8"),
        }

    @staticmethod
    def sealed(event: Event) -> dict[str, Any]:
        """An entry the reader may not see. Its hash is enough to check the rest of the history."""
        return {"seq": event.seq, "leaf": event.leaf, "entry": None}

    def node(self, name: str) -> dict[str, Any]:
        state = self.states.get(name)
        return {
            "name": name,
            "zone": self._zones[name],
            "up": name in self.up,
            "since": state.since if state else None,
            "last_seen": state.last_seen if state else None,
            "blobs": state.blobs if state else 0,
            "bytes": state.bytes if state else 0,
            "disk_free": state.disk_free if state else 0,
            "disk_total": state.disk_total if state else 0,
            "witnessed": state.witnessed if state else 0,
            "complaint": state.complaint if state else None,
            "verifier": state.verifier if state else None,
        }


def visible_events(
    archive: Archive, session: Session, user: User, start: int, limit: int
) -> list[tuple[Event, bool]]:
    """Ledger entries, newest first, each with whether this person may read it."""
    events = list(
        session.scalars(select(Event).where(Event.seq < start).order_by(Event.seq.desc()).limit(limit))
    )
    if user.role == "admin":
        return [(event, True) for event in events]
    query = archive.visible_to(user, select(Asset.id, Asset.owner_id))
    owners = {row.id: row.owner_id for row in session.execute(query)}

    def visible(event: Event) -> bool:
        if event.asset_id:
            return event.asset_id in owners and may_see(user, owners[event.asset_id], event)
        if event.type.startswith("handover."):
            said = canonical.decode(event.entry)
            return user.id in {said["actor"], said["data"].get("owner")}
        # Entries about stored bytes name no asset, because several may share them. Readers find those in the
        # asset's own history. Entries about people are for admins.
        return event.type.startswith("node.")

    return [(event, visible(event)) for event in events]


def last_check(fragment: Fragment, version: Version) -> str | None:
    """When a copy was last checked for this version.

    The same bytes may have been here first on someone else's behalf, which is not theirs to learn.
    """
    checked = fragment.checked_at
    return checked if checked and checked >= version.created_at else None
