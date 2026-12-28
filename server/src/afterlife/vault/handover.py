"""Passing files on: to someone on a date, or to those left behind once their owner is gone.

Nobody can know that a person has died. So this only ever acts on two things: the owner has not signed in for
as long as they said, or enough of the people they trust say that they are gone. Either one starts a waiting
time, and signing in during that time stops it. After it, the people named in the plan may read what they were
left. Nothing is deleted, nothing changes owner, and nobody can do anything as the owner.

Doubt always goes the owner's way. Time in which they could not have signed in does not count: while their
account was suspended, or their key was lost in a recovery, or the vault was not running. Every plan says up
to when its time was counted. Whatever happens to it counts the time since then first, once, and a pause of
any length for no more than ten minutes. That also keeps a clock that jumps ahead by years from starting
anything.

A plan consists of ids and numbers, so all of it goes into the ledger, and a recovery finds it there. So is
every file that was passed on. Who may read a file now does not tell that, because owners change their minds.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, object_session, selectinload

from afterlife.core import canonical

from .archive import NotFound, Rejected
from .db import Asset, Database, Event, Gift, Grant, Helper, Login, Plan, User, stamp
from .ledger import Ledger
from .members import CLOCK
from .people import has_key

log = logging.getLogger("afterlife.handover")

SILENT_DAYS = (30, 1825)
GRACE_DAYS = (7, 180)
MOST_HELPERS = 10
MOST_GIFTS = 200
FURTHEST = timedelta(days=366 * 100)
AT_ONCE = 500
"""How many files are passed on in one transaction, which keeps everyone else from writing."""
COUNTED = timedelta(minutes=10)
"""What the time between two looks at a plan counts for at most. They are much closer together while a vault
runs. After a longer pause it was off, or its clock was changed."""
WHICHEVER = -1

PLANNED, REMOVED = "handover.planned", "handover.removed"
STARTED, STOPPED, DONE = "handover.started", "handover.stopped", "handover.done"
CONFIRMED, TAKEN_BACK = "handover.confirmed", "handover.taken_back"
GRANTED, CREATED = "access.granted", "asset.created"


class Outdated(Exception):
    """The plan is not the one that was looked at any more."""


@dataclass(frozen=True)
class Wish:
    """One gift as the owner states it. Two that say the same are the same."""

    person: str
    asset: str | None = None
    opens_on: str | None = None


@dataclass(frozen=True)
class Wishes:
    silent_days: int
    grace_days: int
    needed: int = 0
    helpers: list[str] = field(default_factory=list)
    gifts: list[Wish] = field(default_factory=list)


def moment(text: str) -> datetime:
    return datetime.fromisoformat(text)


def later(text: str, by: timedelta) -> str:
    return stamp(moment(text) + by)


def can_sign_in(person: User) -> bool:
    """With a key or with a password. The person has to come from an open session of the catalogue."""
    if not person.active or has_key(person.key_sha256):
        return person.active
    session = object_session(person)
    return session is not None and session.get(Login, person.id) is not None


def missing_gifts(plan: Plan) -> list[dict[str, Any]]:
    """Gifts for files that a recovery has not found yet. They have to stay in the plan until it does."""
    found: list[dict[str, Any]] = json.loads(plan.missing)
    return found


class Handover:
    def __init__(
        self,
        db: Database,
        ledger: Ledger,
        changed: Callable[[str], None] = lambda _topic: None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._db, self._ledger, self._changed, self.clock = db, ledger, changed, clock

    def _present(self, session: Session) -> datetime:
        """The time. Vaults that share a catalogue all go by its clock, because their own can differ."""
        if self.clock:
            return moment(stamp(self.clock()))
        if session.get_bind().dialect.name == "postgresql":
            return moment(session.scalar(text(f"SELECT {CLOCK}")) or stamp(datetime.now(UTC)))
        return moment(stamp(datetime.now(UTC)))

    # --- the owner ----------------------------------------------------------------------------------

    def plan_of(self, session: Session, owner_id: str) -> Plan | None:
        return session.scalar(
            select(Plan)
            .where(Plan.owner_id == owner_id)
            .options(
                selectinload(Plan.helpers).selectinload(Helper.user),
                selectinload(Plan.gifts).selectinload(Gift.user),
                selectinload(Plan.gifts).selectinload(Gift.asset),
            )
        )

    def save(self, owner: User, wishes: Wishes, revision: int | None = WHICHEVER) -> int:
        """Make a plan, or replace the one there is. Whoever does this is there, so it also begins anew.

        `revision` is the plan that they saw when they decided, or None if they saw none. Returns the new one.
        """
        with self._db.write() as session:
            present = self._present(session)
            plan = self.plan_of(session, owner.id)
            _expect(plan, revision)
            self._check(session, owner, wishes, plan, present)
            if plan is None:
                plan = Plan(
                    owner_id=owner.id,
                    silent_days=0,
                    grace_days=0,
                    needed=0,
                    written=0,
                    revision=0,
                    missing="[]",
                )
                session.add(plan)
            elif plan.state == "started":
                self._stop(session, plan, owner.id)
            plan.silent_days, plan.grace_days = wishes.silent_days, wishes.grace_days
            plan.needed, plan.state, plan.done_at = wishes.needed, "resting", None
            plan.seen_at = plan.counted_at = stamp(present)
            plan.stopped_at, plan.partly = None, False
            plan.helpers = [Helper(user_id=person) for person in dict.fromkeys(wishes.helpers)]
            kept = {Wish(gift.user_id, gift.asset_id, gift.opens_on): gift for gift in plan.gifts}
            plan.gifts = [
                kept.get(wish) or Gift(user_id=wish.person, asset_id=wish.asset, opens_on=wish.opens_on)
                for wish in dict.fromkeys(wishes.gifts)
            ]
            plan.run = None
            _afresh(plan)  # It can happen again. What was given stays shared until taken back.
            session.flush()
            _wrote(plan, self._ledger.append(session, PLANNED, actor=owner.id, **_written(plan)))
            revision = plan.revision
        self._changed("plans")
        return revision

    def _check(
        self, session: Session, owner: User, wishes: Wishes, plan: Plan | None, present: datetime
    ) -> None:
        for days, (least, most), what in (
            (wishes.silent_days, SILENT_DAYS, "silence"),
            (wishes.grace_days, GRACE_DAYS, "waiting"),
        ):
            if not least <= days <= most:
                raise Rejected(f"Choose between {least} and {most} days of {what}.")
        helpers, gifts = set(wishes.helpers), set(wishes.gifts)
        if len(helpers) > MOST_HELPERS:
            raise Rejected(f"Choose at most {MOST_HELPERS} people to speak for you.")
        if len(gifts) > MOST_GIFTS:
            raise Rejected(
                f"A plan can hold {MOST_GIFTS} gifts. Leave someone everything to say more with less."
            )
        if not gifts:
            raise Rejected("Say who should receive something.")
        if not 0 <= wishes.needed <= len(helpers) or (helpers and not wishes.needed):
            raise Rejected("Say how many of the people you trust have to agree.")
        people = helpers | {gift.person for gift in gifts}
        already = {one.user_id for one in [*plan.helpers, *plan.gifts]} if plan else set()
        usable = select(User.id).where(User.id.in_(people), or_(User.active, User.id.in_(already)))
        known = set(session.scalars(usable))
        if owner.id in people:
            raise Rejected("You cannot name yourself.")
        if people - known:
            raise Rejected("Someone in this plan is no longer here. Choose someone else.")
        assets = {gift.asset for gift in gifts if gift.asset}
        mine = select(Asset.id).where(
            Asset.id.in_(assets), Asset.owner_id == owner.id, Asset.withdrawn_at.is_(None)
        )
        if assets - set(session.scalars(mine)):
            raise Rejected("You can only pass on files that you own and have not deleted.")
        before = {(gift.user_id, gift.asset_id, gift.opens_on) for gift in plan.gifts} if plan else set()
        today = present.date()
        for gift in gifts:
            if gift.opens_on is None or (gift.person, gift.asset, gift.opens_on) in before:
                continue
            if gift.asset is None:
                raise Rejected(
                    "Choose a file for each date. Everything can only be left for when you are gone."
                )
            try:
                opens = date.fromisoformat(gift.opens_on)
            except ValueError as error:
                raise Rejected("That is not a date.") from error
            if opens.isoformat() != gift.opens_on or not today < opens <= today + FURTHEST:
                raise Rejected("Choose a date after today.")

    def remove(self, owner: User, revision: int | None = WHICHEVER) -> None:
        with self._db.write() as session:
            plan = self.plan_of(session, owner.id)
            if plan is None:
                raise NotFound
            _expect(plan, revision)
            session.delete(plan)
            self._ledger.append(session, REMOVED, actor=owner.id)
        self._changed("plans")

    def here(self, owner: User) -> None:
        """The owner says that they are still there."""
        with self._db.write() as session:
            plan = session.get(Plan, owner.id)
            if plan is None:
                raise NotFound
            mattered = self.seen_in(session, owner.id)
            if not plan.partly:
                plan.stopped_at = None  # They know, because it was them.
        if mattered:
            self._changed("plans")

    def seen_in(self, session: Session, owner_id: str) -> bool:
        """Take note of a sign of life, inside a transaction that does more.

        True if that changed something for anyone else. If not, nobody is told: when someone signs in is their
        own business.
        """
        plan = session.get(Plan, owner_id)
        if plan is None:
            return False
        plan.seen_at = plan.counted_at = stamp(self._present(session))
        stopped = plan.state == "started"
        if stopped:
            self._stop(session, plan, owner_id)
            plan.stopped_at = plan.seen_at
        doubted = [helper for helper in plan.helpers if helper.confirmed_at]
        for helper in doubted:
            helper.confirmed_at = None
        return stopped or bool(doubted)

    def told(self, owner: User) -> None:
        """The owner has read that their plan was stopped."""
        with self._db.write() as session:
            if plan := session.get(Plan, owner.id):
                plan.stopped_at, plan.partly = None, False

    def changing(self, session: Session, owner_id: str) -> None:
        """Whether they can sign in is about to change. The time until now goes by how it was."""
        if plan := session.get(Plan, owner_id):
            _count(plan, self._present(session), closely=True)

    # --- those who are trusted to speak for them ----------------------------------------------------

    def running(self) -> dict[str, str]:
        """Whose files are about to be passed on, and when. For admins, who may know how to reach them."""
        with self._db.read() as session:
            started = select(Plan).where(Plan.state == "started").options(selectinload(Plan.owner))
            plans = session.scalars(started)
            return {one.owner_id: one.opens_at for one in plans if one.opens_at and can_sign_in(one.owner)}

    def asked_of(self, session: Session, person_id: str) -> list[Plan]:
        """The plans in which this person was named as someone to trust."""
        mine = select(Helper.owner_id).where(Helper.user_id == person_id)
        # Someone who is suspended is left out, unless there is something to take back.
        said = mine.where(Helper.confirmed_at.is_not(None))
        found = session.scalars(
            select(Plan)
            .join(Plan.owner)
            .where(Plan.owner_id.in_(mine), or_(User.active, Plan.owner_id.in_(said)))
            .order_by(User.name)
            .options(selectinload(Plan.owner), selectinload(Plan.helpers))
        )
        return list(found)

    def confirm(self, person: User, owner_id: str, gone: bool) -> None:
        """Say that the owner is gone, or take it back."""
        with self._db.write() as session:
            helper = session.get(Helper, (owner_id, person.id))
            plan = self.plan_of(session, owner_id) if helper else None
            if helper is None or plan is None:
                raise NotFound
            if plan.state == "done":
                raise Rejected("Their files have been passed on already.")
            if gone == (helper.confirmed_at is not None):
                return
            present = self._present(session)
            _count(plan, present)
            helper.confirmed_at = stamp(present) if gone else None
            self._ledger.append(session, CONFIRMED if gone else TAKEN_BACK, actor=person.id, owner=owner_id)
            session.flush()
            self._consider(session, plan, present)
        self._changed("plans")

    # --- what happens by itself ---------------------------------------------------------------------

    def round(self) -> None:
        """Look at every plan. Part of each monitoring round, on the vault that leads."""
        happened = False
        while True:
            with self._db.write() as session:
                more, some = self._look(session)
            happened |= some
            if not more:
                break
        if happened:
            self._changed("plans")
            self._changed("assets")

    def _look(self, session: Session) -> tuple[bool, bool]:
        """One transaction's worth. Returns whether there is more to do, and whether anything happened."""
        present, budget, happened = self._present(session), AT_ONCE, False
        query = select(Plan).options(selectinload(Plan.owner), selectinload(Plan.helpers))
        for plan in session.scalars(query.order_by(Plan.owner_id)).all():
            if plan.state != "done":
                if not can_sign_in(plan.owner):
                    continue  # The time is counted when they can again, and all of it is theirs.
                _count(plan, present)
                happened |= self._consider(session, plan, present)
            for gift in self._due(session, plan, present):
                given, finished = self._give(session, plan, gift, budget, present)
                budget -= given
                happened = True
                if not finished:
                    return True, True
            if plan.state == "started" and plan.opens_at and stamp(present) >= plan.opens_at:
                plan.state, plan.done_at, plan.partly = "done", stamp(present), False
                _wrote(plan, self._ledger.append(session, DONE, owner=plan.owner_id))
                happened = True
        return False, happened

    def _consider(self, session: Session, plan: Plan, present: datetime) -> bool:
        """Start the waiting time if there is a reason to, or end it if the reason is gone."""
        said = sum(helper.confirmed_at is not None for helper in plan.helpers)
        agreed = plan.needed > 0 and said >= plan.needed
        silent = stamp(present) >= later(plan.seen_at, timedelta(days=plan.silent_days))
        # While the owner could not stop it, nothing begins. But it ends as soon as there is no reason for it.
        if plan.state == "resting" and (agreed or silent) and can_sign_in(plan.owner):
            plan.state, plan.reason = "started", "silence" if silent else "helpers"
            plan.started_at, plan.stopped_at, plan.partly = stamp(present), None, False
            plan.opens_at = stamp(present + timedelta(days=plan.grace_days))
            plan.run = self._ledger.append(
                session, STARTED, owner=plan.owner_id, reason=plan.reason, opens_at=plan.opens_at
            )
            return True
        if plan.state == "started" and silent:
            plan.reason = "silence"  # From here on only the owner can end it, and no clock.
        elif plan.state == "started" and not agreed and plan.reason != "silence":
            self._stop(session, plan, "vault")
            return True
        return False

    def _stop(self, session: Session, plan: Plan, actor: str) -> None:
        plan.state, plan.reason, plan.started_at, plan.opens_at = "resting", None, None, None
        plan.run = None
        _afresh(plan)  # Someone who comes back halfway through has a whole plan again.
        self._ledger.append(session, STOPPED, actor=actor, owner=plan.owner_id)

    def _due(self, session: Session, plan: Plan, present: datetime) -> list[Gift]:
        over = plan.state == "started" and plan.opens_at is not None and stamp(present) >= plan.opens_at
        # Even after that, a file can turn up that was missing since a recovery.
        gone = over or plan.state == "done"
        today = present.date().isoformat()
        due = Gift.opens_on <= today
        query = select(Gift).where(
            Gift.owner_id == plan.owner_id,
            Gift.given_at.is_(None),
            or_(due, Gift.opens_on.is_(None)) if gone else due,
        )
        # Those for a date come first, so that each has its own entry in the ledger. The others look for one.
        return list(session.scalars(query.order_by(Gift.opens_on.is_(None), Gift.id)))

    def _give(
        self, session: Session, plan: Plan, gift: Gift, budget: int, present: datetime
    ) -> tuple[int, bool]:
        """Share what this gift stands for. Returns how many files that were, and whether that was all.

        Each file goes on record, even if this person can read it already. Otherwise nobody could tell later
        that it was given, and it would be given again after its owner took it back.
        """
        query = select(Asset.id).where(Asset.owner_id == plan.owner_id, Asset.withdrawn_at.is_(None))
        if gift.asset_id:
            query = query.where(Asset.id == gift.asset_id)
        if gift.reached:
            query = query.where(Asset.id > gift.reached)
        if gift.opens_on is None and plan.state == "done":
            # What the owner added after coming back, too late, was not left to anyone.
            before = select(Event.asset_id).where(Event.type == CREATED, Event.seq < plan.written)
            query = query.where(Asset.id.in_(before))
        found = list(session.scalars(query.order_by(Asset.id).limit(budget + 1)))
        files = found[:budget]
        can_read = select(Grant.asset_id).where(Grant.user_id == gift.user_id, Grant.asset_id.in_(files))
        reads, given = set(session.scalars(can_read)), self._given(session, plan, gift, files)
        for asset_id in files:
            if asset_id in given:
                continue
            if asset_id not in reads:
                session.add(Grant(asset_id=asset_id, user_id=gift.user_id))
            self._ledger.append(session, GRANTED, asset=asset_id, reader=gift.user_id, gift=gift.id)
        if files:
            gift.reached = files[-1]
            plan.partly |= gift.opens_on is None and plan.state == "started"
        finished = len(found) <= budget
        if finished:
            gift.given_at = stamp(present)
        session.flush()
        return len(files), finished

    def _given(self, session: Session, plan: Plan, gift: Gift, files: list[str]) -> set[str]:
        """Which of these files this person was given already, according to the ledger.

        On the day the owner is gone, two gifts can name the same file for the same person. It is one promise.
        """
        gone = gift.opens_on is None
        since = plan.run if gone and plan.run is not None else -1
        query = select(Event.asset_id, Event.entry).where(
            Event.type == GRANTED, Event.asset_id.in_(files), Event.seq > since
        )
        given = set()
        for asset_id, entry in session.execute(query):
            said = canonical.decode(entry)["data"]
            if "gift" in said and (said["reader"] == gift.user_id if gone else said["gift"] == gift.id):
                given.add(asset_id)
        return given

    # --- drills -------------------------------------------------------------------------------------

    def pretend(self, owner: User, days: int) -> None:
        """Let this many days pass for one plan, to see what it does."""
        by = timedelta(days=-days)
        with self._db.write() as session:
            plan = self.plan_of(session, owner.id)
            if plan is None:
                raise NotFound
            plan.seen_at = later(plan.seen_at, by)
            if plan.opens_at:
                plan.opens_at = later(plan.opens_at, by)
            for gift in plan.gifts:
                if gift.opens_on and gift.given_at is None:
                    gift.opens_on = (date.fromisoformat(gift.opens_on) + by).isoformat()
            self._ledger.append(session, "drill.run", actor=owner.id, action="days", days=days)
        self.round()


def _expect(plan: Plan | None, revision: int | None) -> None:
    if revision != WHICHEVER and revision != (plan.revision if plan else None):
        raise Outdated


def _wrote(plan: Plan, seq: int) -> None:
    """This entry says what the plan is from now on. Leaves room for changes that are in no entry."""
    plan.written, plan.revision = seq, seq * 1000


def _count(plan: Plan, present: datetime, *, closely: bool = False) -> None:
    """Count the time since this was done last, as far as the owner could have signed in.

    The rest moves the plan along, as if it had not passed. So does a clock that was set back, unless it was
    only by a little. Then nothing counts until it is as late as it was, or those minutes would count twice.
    """
    able = can_sign_in(plan.owner)
    passed = present - moment(plan.counted_at)
    if able and -COUNTED < passed < (timedelta() if closely else COUNTED / 2):
        return  # It will be counted in full, together with what follows. Saves writing it down every time.
    rest = passed - (min(max(passed, timedelta()), COUNTED) if able else timedelta())
    plan.counted_at = stamp(present)
    if rest:
        plan.seen_at = later(plan.seen_at, rest)
        if plan.opens_at:
            plan.opens_at = later(plan.opens_at, rest)


def _afresh(plan: Plan) -> None:
    """What is left for the day the owner is gone can be given once more."""
    for gift in plan.gifts:
        if gift.opens_on is None:
            gift.given_at = gift.reached = None


def _written(plan: Plan) -> dict[str, Any]:
    """All of a plan, in ids and numbers, as it goes into the ledger."""
    gifts = [
        {"id": gift.id, "reader": gift.user_id, "asset": gift.asset_id, "opens_on": gift.opens_on}
        for gift in plan.gifts
    ]
    return {
        "silent_days": plan.silent_days,
        "grace_days": plan.grace_days,
        "needed": plan.needed,
        "helpers": sorted(helper.user_id for helper in plan.helpers),
        "gifts": sorted([*gifts, *missing_gifts(plan)], key=lambda gift: gift["id"]),
    }


def _makes_sense(said: dict[str, Any]) -> bool:
    """Whether this is a plan as `_written` puts it down. One that is not must not stop a recovery."""

    def is_id(value: Any) -> bool:
        return isinstance(value, str) and 0 < len(value) <= 19

    def is_date(value: Any) -> bool:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value

    try:
        days, helpers, gifts = (said["silent_days"], said["grace_days"]), said["helpers"], said["gifts"]
        return (
            all(type(count) is int and 0 < count < 10_000 for count in days)
            and isinstance(helpers, list)
            and isinstance(gifts, list)
            and type(said["needed"]) is int
            and 0 <= said["needed"] <= len(helpers)
            and all(map(is_id, helpers))
            and len(set(helpers)) == len(helpers)
            and all(is_id(gift["id"]) and is_id(gift["reader"]) for gift in gifts)
            and len({gift["id"] for gift in gifts}) == len(gifts)
            and all(gift["asset"] is None or is_id(gift["asset"]) for gift in gifts)
            and all(
                gift["opens_on"] is None or (gift["asset"] and is_date(gift["opens_on"])) for gift in gifts
            )
        )
    except (KeyError, TypeError, ValueError):
        return False


def bring_back(session: Session, start: int, restored: int, present: str, returned: set[str]) -> None:
    """After a recovery: every plan as it was last written down, for the people and files that are known.

    `start` is the entry after which the history still speaks of the same people, and `restored` that of the
    last recovery. The silence begins again,
    because nobody could sign in while there was no vault. Repeated when more files have `returned`. What a
    plan that was carried out left behind is given by the next round, which knows from the ledger what it is.
    """
    kinds = PLANNED, REMOVED, STARTED, DONE, GRANTED
    said_since = select(Event.entry).where(Event.type.in_(kinds), Event.seq > start).order_by(Event.seq)
    planned: dict[str, dict[str, Any]] = {}
    written: dict[str, int] = {}
    run: dict[str, int] = {}
    done: dict[str, str] = {}
    given: dict[str, str] = {}
    for entry in map(canonical.decode, session.scalars(said_since).all()):
        kind, owner = entry["type"], entry["data"].get("owner", entry["actor"])
        if kind in {PLANNED, REMOVED}:
            planned.pop(owner, None)
            done.pop(owner, None)
            if kind == PLANNED and _makes_sense(entry["data"]):
                planned[owner], written[owner] = entry["data"], entry["seq"]
            elif kind == PLANNED:
                log.warning("entry %s holds a plan that makes no sense, so it is left out", entry["seq"])
        elif kind == STARTED:
            run[owner] = entry["seq"]
        elif kind == DONE:
            done[owner], written[owner] = entry["at"], entry["seq"]
        elif "gift" in entry["data"]:
            given[entry["data"]["gift"]] = entry["at"]
    people = set(session.scalars(select(User.id)))
    assets = {row.id: row.owner_id for row in session.execute(select(Asset.id, Asset.owner_id))}
    owners_again = {assets[asset] for asset in returned if asset in assets}

    def put_back(owner: str, said: dict[str, Any]) -> None:
        plan = session.get(Plan, owner)
        if plan is None:
            plan = Plan(
                owner_id=owner,
                silent_days=said["silent_days"],
                grace_days=said["grace_days"],
                needed=said["needed"],
                state="done" if owner in done else "resting",
                done_at=done.get(owner),
                written=written[owner],
                revision=restored * 1000,
                run=run.get(owner) if owner in done else None,
                seen_at=present,
                counted_at=present,
                missing="[]",
                helpers=[Helper(user_id=one) for one in said["helpers"] if one in people],
            )
            session.add(plan)
        elif owner in owners_again:
            _afresh(plan)  # Also one that is being carried out. It may be past the file that came back.
        gifts = [gift for gift in said["gifts"] if gift["reader"] in people]
        # Kept in the plan, although there is nothing yet that it could point to.
        missing = json.dumps([gift for gift in gifts if gift["asset"] and gift["asset"] not in assets])
        if plan.missing != missing:
            plan.missing, plan.revision = missing, plan.revision + 1
        session.flush()
        for gift in gifts:
            theirs = gift["asset"] is None or assets.get(gift["asset"]) == owner
            if not theirs or session.get(Gift, gift["id"]):
                continue
            session.add(
                Gift(
                    id=gift["id"],
                    owner_id=owner,
                    user_id=gift["reader"],
                    asset_id=gift["asset"],
                    opens_on=gift["opens_on"],
                    given_at=given.get(gift["id"]) if gift["opens_on"] else None,
                )
            )

    for owner, said in planned.items():
        if owner not in people:
            continue
        try:
            with session.begin_nested():
                put_back(owner, said)
        except SQLAlchemyError:
            # The files matter more. Without this, one plan could keep all of them from coming back.
            log.exception("the plan in entry %s could not be brought back", written[owner])
