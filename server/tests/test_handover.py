"""Passing files on, and above all not passing them on."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import partial
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import delete, select, update

import conftest
from afterlife.vault import handover
from afterlife.vault.archive import NotFound, Rejected
from afterlife.vault.db import Asset, Database, Gift, Grant, User, new_id
from afterlife.vault.handover import Handover, Outdated, Wish, Wishes
from afterlife.vault.ledger import Ledger
from afterlife.vault.nodes import Nodes
from afterlife.vault.people import fingerprint, no_key
from afterlife.vault.views import Views
from test_api import Api, add
from test_recovery import lose_everything, only_node_5_has_the_manifests, readers, recovery_key

START = datetime(2027, 1, 1, 12, tzinfo=UTC)
DAY = timedelta(days=1)


class Clock:
    """Time that passes only when a test says so, with a round of the monitor every day."""

    def __init__(self, engine, start=START):
        self.now, self.engine = start, engine
        engine.clock = lambda: self.now
        engine.round()  # From here on, whatever the clock on the wall says.

    def days(self, count):
        for _ in range(count):
            self.now += DAY
            self.engine.round()

    def without_the_vault(self, days):
        self.now += timedelta(days=days)
        self.engine.round()


PASSWORD = "a long enough password"


@pytest.fixture
def clock(world, monkeypatch):
    # Rounds are a day apart here, and seconds apart in life.
    monkeypatch.setattr(handover, "COUNTED", DAY)
    return Clock(world.vault.handover)


@pytest.fixture
def family(world):
    """Ada has two files, a daughter, and two friends whom she trusts."""
    ada, key = world.vault.people.add("Ada", "archivist")
    eve, ben, cleo = (world.person(name, "reader") for name in ("Eve", "Ben", "Cleo"))
    letter, _ = world.add(ada, b"Dear Eve", title="Letter")
    photo, _ = world.add(ada, b"a photo", title="Photo")
    return SimpleNamespace(ada=ada, key=key, eve=eve, ben=ben, cleo=cleo, letter=letter, photo=photo)


def plan_of(world, person):
    with world.vault.db.read() as session:
        return world.vault.handover.plan_of(session, person.id)


def shown(world, person):
    with world.vault.db.read() as session:
        plan = world.vault.handover.plan_of(session, person.id)
        return Views(session, world.vault.settings, world.vault.nodes).plan(plan)


def make(world, family, gifts=None, **more):
    said = {"silent_days": 90, "grace_days": 14} | more
    world.vault.handover.save(family.ada, Wishes(gifts=gifts or [Wish(family.eve.id)], **said))


def trusted(family, needed=2):
    return {"helpers": [family.ben.id, family.cleo.id], "needed": needed}


# --- silence --------------------------------------------------------------------------------------------


def test_files_are_passed_on_after_silence_and_a_waiting_time(world, clock, family):
    make(world, family)
    clock.days(89)
    assert plan_of(world, family.ada).state == "resting" and not readers(world, family.letter)
    clock.days(1)
    plan = plan_of(world, family.ada)
    assert (plan.state, plan.reason) == ("started", "silence")
    clock.days(13)
    assert not readers(world, family.letter), "nothing opens before the waiting time is over"
    clock.days(1)
    assert plan_of(world, family.ada).state == "done"
    assert readers(world, family.letter) == readers(world, family.photo) == {"Eve"}
    assert world.read(family.eve, family.letter) == b"Dear Eve"
    kinds = [entry["type"] for kind in (handover.STARTED, handover.DONE) for entry in world.events(kind)]
    assert kinds == [handover.STARTED, handover.DONE]
    assert len(world.events("access.granted")) == 2


def test_signing_in_stops_it_and_says_so_once(world, clock, family):
    make(world, family)
    clock.days(100)
    assert plan_of(world, family.ada).state == "started"
    assert world.vault.people.sign_in(family.key)
    plan = plan_of(world, family.ada)
    assert plan.state == "resting" and plan.stopped_at and plan.opens_at is None
    clock.days(89)
    assert not readers(world, family.letter), "the silence begins again"
    world.vault.handover.told(family.ada)
    assert plan_of(world, family.ada).stopped_at is None


def test_nobody_is_told_when_someone_with_a_plan_signs_in(world, clock, family, monkeypatch):
    told = []
    monkeypatch.setattr(world.vault.people, "after_arrival", lambda: told.append("sign-in"))
    monkeypatch.setattr(world.vault.handover, "_changed", told.append)
    make(world, family, **trusted(family))
    told.clear()
    assert world.vault.people.sign_in(family.key)
    world.vault.handover.here(family.ada)
    assert not told
    world.vault.handover.confirm(family.ben, family.ada.id, True)
    told.clear()
    assert world.vault.people.sign_in(family.key)
    assert told == ["sign-in"], "those who said that Ada is gone have to see that it no longer counts"


def test_a_program_that_uses_a_key_is_not_a_sign_of_life(world, clock, family):
    make(world, family)
    for _ in range(104):
        assert world.vault.people.by_key(family.key)
        clock.days(1)
    assert readers(world, family.letter) == {"Eve"}


def test_time_without_a_vault_is_not_silence(world, clock, family):
    make(world, family)
    clock.days(80)
    clock.without_the_vault(1000)  # Counts for as much as the time between two rounds, here a day.
    clock.days(8)
    assert plan_of(world, family.ada).state == "resting"
    clock.days(1)
    assert plan_of(world, family.ada).state == "started"
    clock.without_the_vault(1000)
    assert plan_of(world, family.ada).state == "started", "the waiting time does not pass either"
    clock.days(12)
    assert not readers(world, family.letter)
    clock.days(1)
    assert readers(world, family.letter) == {"Eve"}


def test_a_clock_that_goes_back_and_forth_starts_nothing(world, clock, family):
    make(world, family)
    clock.days(5)
    clock.without_the_vault(-4000)
    clock.without_the_vault(4000)
    clock.without_the_vault(4000)
    clock.days(80)
    assert plan_of(world, family.ada).state == "resting"


def test_somebody_who_cannot_sign_in_is_not_silent(world, clock, family):
    make(world, family)
    clock.days(80)
    world.vault.people.set_active(family.ada.id, False, "vault")
    clock.days(500)
    assert plan_of(world, family.ada).state == "resting"
    world.vault.people.set_active(family.ada.id, True, "vault")
    clock.days(9)
    assert plan_of(world, family.ada).state == "resting"
    clock.days(1)
    assert plan_of(world, family.ada).state == "started"


def test_signing_in_with_a_password_is_a_sign_of_life(world, clock, family):
    make(world, family)
    world.vault.logins.change(family.ada.id, "ada@example.com", PASSWORD, family.key)
    clock.days(95)
    assert plan_of(world, family.ada).state == "started"
    assert world.vault.logins.sign_in("ada@example.com", PASSWORD)
    assert plan_of(world, family.ada).state == "resting"


def test_silence_counts_only_once_a_password_replaces_a_lost_key(world, clock, family):
    make(world, family)
    clock.days(80)
    # As a recovery leaves someone who had joined after its kit was made.
    with world.vault.db.write() as session:
        world.vault.handover.changing(session, family.ada.id)
        session.get(User, family.ada.id).key_sha256 = no_key()
    clock.days(500)
    assert plan_of(world, family.ada).state == "resting"
    token, _ = world.vault.logins.new_link(family.ada.id, "vault")
    assert world.vault.logins.use_link(token, "ada@example.com", PASSWORD)
    # Signing in began the count anew, and from here a password is enough for it to go on.
    clock.days(89)
    assert plan_of(world, family.ada).state == "resting"
    clock.days(1)
    assert plan_of(world, family.ada).state == "started"
    assert family.ada.id in world.vault.handover.running()


def test_a_vault_whose_clock_is_behind_does_not_shorten_the_wait(world, clock, family):
    make(world, family, grace_days=7, **trusted(family, needed=1))
    clock.days(20)
    slow = Handover(world.vault.db, world.vault.ledger, clock=lambda: clock.now - 8 * DAY)
    slow.confirm(family.ben, family.ada.id, True)
    assert plan_of(world, family.ada).state == "started"
    clock.days(6)
    assert not readers(world, family.letter)
    clock.days(1)
    assert readers(world, family.letter) == {"Eve"}


def test_time_passes_as_usual_when_vaults_take_turns(world, clock, family):
    make(world, family)
    engines = [Handover(world.vault.db, world.vault.ledger, clock=lambda: clock.now) for _ in range(2)]
    for day in range(1, 105):
        clock.now += DAY
        engines[day % 2].round()
        assert (plan_of(world, family.ada).state == "done") == (day == 104)


def test_minutes_do_not_count_twice_when_a_clock_is_corrected(world, clock, family, monkeypatch):
    make(world, family)
    clock.days(103)
    monkeypatch.undo()
    engine, minute = world.vault.handover, timedelta(minutes=1)
    for _ in range(143):
        clock.now += 10 * minute
        engine.round()
    clock.now += 5 * minute  # Five are left.
    engine.round()
    for minutes in (-6, 6, -6, 6):
        clock.now += minutes * minute
        engine.round()
        assert not readers(world, family.letter)
    clock.now -= 6 * minute
    world.vault.people.replace_key(family.ada.id, "vault")
    clock.now += 5 * minute
    engine.round()
    assert not readers(world, family.letter), "a new key does not change that"
    clock.now += 6 * minute
    engine.round()
    assert readers(world, family.letter) == {"Eve"}


def test_a_clock_that_is_corrected_does_not_begin_a_wait_anew(world, clock, family, monkeypatch):
    make(world, family, grace_days=7, **trusted(family, needed=1))
    engine = world.vault.handover
    clock.days(85)
    engine.confirm(family.ben, family.ada.id, True)
    clock.days(5)
    engine.confirm(family.ben, family.ada.id, False)
    plan = plan_of(world, family.ada)
    assert (plan.state, plan.reason) == ("started", "silence"), "by now, Ada is silent as well"
    clock.now -= timedelta(minutes=5)
    engine.round()
    assert plan_of(world, family.ada).opens_at == plan.opens_at


def test_a_pause_counts_for_ten_minutes_at_most(world, clock, family, monkeypatch):
    make(world, family)
    clock.days(103)
    monkeypatch.undo()
    for _ in range(142):
        clock.now += timedelta(minutes=10)
        world.vault.handover.round()
    clock.now += timedelta(hours=5)
    started_again = Handover(world.vault.db, world.vault.ledger, clock=lambda: clock.now)
    started_again.round()
    assert plan_of(world, family.ada).state == "started", "twenty minutes were left when the vault stopped"
    for _ in range(9):
        clock.now += timedelta(minutes=1)
        started_again.round()
    assert not readers(world, family.letter)
    clock.now += timedelta(minutes=1)
    started_again.round()
    assert readers(world, family.letter) == {"Eve"}


def test_being_locked_out_between_two_rounds_does_not_count_either(world, clock, family):
    make(world, family)
    clock.days(103)
    before = plan_of(world, family.ada).opens_at
    world.vault.people.set_active(family.ada.id, False, "vault")
    clock.now += timedelta(hours=23)
    world.vault.people.set_active(family.ada.id, True, "vault")
    clock.now += timedelta(hours=1)
    world.vault.handover.round()
    plan = plan_of(world, family.ada)
    assert plan.state == "started" and plan.opens_at == handover.later(before, timedelta(hours=23))


def test_being_locked_out_twice_counts_once_each_time(world, clock, family):
    make(world, family)
    clock.days(100)
    before = plan_of(world, family.ada).opens_at
    for _ in range(2):
        world.vault.people.set_active(family.ada.id, False, "vault")
        clock.now += timedelta(hours=5)
        world.vault.people.set_active(family.ada.id, True, "vault")
        clock.now += timedelta(hours=1)
    for _ in range(2):  # The second one as after a restart.
        Handover(world.vault.db, world.vault.ledger, clock=lambda: clock.now).round()
        assert plan_of(world, family.ada).opens_at == handover.later(before, timedelta(hours=10))


# --- people who are trusted -----------------------------------------------------------------------------


def test_enough_trusted_people_start_it_and_the_owner_can_still_stop_it(world, clock, family):
    make(world, family, **trusted(family))
    engine = world.vault.handover
    engine.confirm(family.ben, family.ada.id, True)
    clock.days(20)
    assert plan_of(world, family.ada).state == "resting", "one of two is not enough"
    engine.confirm(family.cleo, family.ada.id, True)
    plan = plan_of(world, family.ada)
    assert (plan.state, plan.reason) == ("started", "helpers")
    clock.days(13)
    world.vault.people.sign_in(family.key)
    assert not any(helper.confirmed_at for helper in plan_of(world, family.ada).helpers)
    clock.days(20)
    assert not readers(world, family.letter)
    said = [entry["actor"] for entry in world.events(handover.CONFIRMED)]
    assert said == [family.ben.id, family.cleo.id], "who said it is on record"


def test_taking_it_back_stops_it_unless_the_owner_is_silent_as_well(world, clock, family):
    make(world, family, **trusted(family, needed=1))
    engine = world.vault.handover
    engine.confirm(family.ben, family.ada.id, True)
    clock.days(10)
    engine.confirm(family.ben, family.ada.id, False)
    assert plan_of(world, family.ada).state == "resting"
    clock.days(75)
    engine.confirm(family.ben, family.ada.id, True)
    clock.days(6)
    engine.confirm(family.ben, family.ada.id, False)
    assert plan_of(world, family.ada).state == "started"


def test_taking_it_back_ends_the_wait_even_while_the_owner_is_suspended(world, clock, family):
    make(world, family, grace_days=7, **trusted(family, needed=1))
    engine, ada = world.vault.handover, family.ada.id
    engine.confirm(family.ben, ada, True)
    clock.days(6)
    world.vault.people.set_active(ada, False, "vault")
    clock.days(2)
    with world.vault.db.read() as session:
        assert [one.owner_id for one in engine.asked_of(session, family.ben.id)] == [ada], "to take it back"
        assert not engine.asked_of(session, family.cleo.id)
    engine.confirm(family.ben, ada, False)
    engine.confirm(family.ben, ada, True)
    assert plan_of(world, family.ada).state == "resting", "nothing begins while Ada could not stop it"
    world.vault.people.set_active(ada, True, "vault")
    clock.days(7)
    assert plan_of(world, family.ada).state == "started" and not readers(world, family.letter)
    clock.days(1)
    assert readers(world, family.letter) == {"Eve"}


def test_only_those_who_were_named_have_a_say(world, clock, family):
    make(world, family, **trusted(family))
    engine = world.vault.handover
    for stranger in (family.eve, world.person("Mallory", "admin")):
        with pytest.raises(NotFound):
            engine.confirm(stranger, family.ada.id, True)
    engine.confirm(family.ben, family.ada.id, True)
    engine.confirm(family.ben, family.ada.id, True)
    assert plan_of(world, family.ada).state == "resting", "nobody counts twice"


# --- dates ----------------------------------------------------------------------------------------------


def test_a_gift_for_a_date_opens_on_that_date_and_only_once(world, clock, family):
    birthday = Wish(family.eve.id, family.letter, "2027-01-11")
    make(world, family, [birthday, Wish(family.ben.id)])
    clock.days(9)
    assert not readers(world, family.letter)
    clock.days(1)
    assert readers(world, family.letter) == {"Eve"} and not readers(world, family.photo)
    assert plan_of(world, family.ada).state == "resting"
    world.vault.archive.share(family.ada, family.letter, family.eve.id, allowed=False)
    make(world, family, [birthday, Wish(family.ben.id)])
    clock.days(5)
    assert not readers(world, family.letter), "taken back is taken back"


@pytest.mark.parametrize("when", ["2027-01-01", "2020-01-01", "2199-01-01", "soon", "20270601", "2027-02-30"])
def test_a_date_has_to_be_a_day_that_can_still_come(world, clock, family, when):
    with pytest.raises(Rejected):
        make(world, family, [Wish(family.eve.id, family.letter, when)])


# --- what a plan may say --------------------------------------------------------------------------------


def test_nobody_can_pass_on_what_is_not_theirs(world, clock, family):
    root = world.person("Root", "admin")
    theirs, _ = world.add(root, b"Root's own")
    world.vault.archive.share(root, theirs, family.ada.id, allowed=True)
    gone, _ = world.add(family.ada, b"deleted later")
    world.vault.archive.withdraw(family.ada, gone)
    for asset in (theirs, gone, new_id()):
        with pytest.raises(Rejected, match="you own"):
            make(world, family, [Wish(family.eve.id, asset)])
    # Not even an admin, who can read everything.
    with pytest.raises(Rejected, match="you own"):
        plan = Wishes(90, 14, gifts=[Wish(family.eve.id, family.letter)])
        world.vault.handover.save(root, plan)


def test_a_plan_that_makes_no_sense_is_refused(world, clock, family):
    someone_gone = world.person("Gone")
    world.vault.people.set_active(someone_gone.id, False, "vault")
    for wrong in (
        {"silent_days": 1},
        {"silent_days": 5000},
        {"grace_days": 0},
        {"needed": 1},
        {"helpers": [family.ben.id], "needed": 2},
        {"helpers": [family.ben.id], "needed": 0},
        {"helpers": [family.ada.id], "needed": 1},
        {"gifts": [Wish(family.ada.id)]},
        {"gifts": [Wish(someone_gone.id)]},
        {"gifts": [Wish(new_id())]},
        {"gifts": [Wish(family.eve.id, None, "2030-01-01")]},
    ):
        with pytest.raises(Rejected):
            make(world, family, **wrong)
    assert plan_of(world, family.ada) is None


def test_what_was_deleted_or_added_meanwhile_is_taken_into_account(world, clock, family):
    make(world, family)
    clock.days(50)
    world.vault.archive.withdraw(family.ada, family.photo)
    newer, _ = world.add(family.ada, b"added later")
    clock.days(60)
    assert readers(world, family.letter) == readers(world, newer) == {"Eve"}
    assert not readers(world, family.photo)


def test_a_plan_can_be_used_again(world, clock, family):
    make(world, family)
    clock.days(104)
    assert plan_of(world, family.ada).state == "done"
    world.vault.people.sign_in(family.key)
    assert plan_of(world, family.ada).state == "done", "it stays visible that it happened"
    world.vault.archive.share(family.ada, family.letter, family.eve.id, allowed=False)
    make(world, family)
    clock.days(103)
    assert not readers(world, family.letter)
    clock.days(1)
    assert readers(world, family.letter) == {"Eve"}


def test_very_many_files_are_passed_on_in_parts(world, clock, family, monkeypatch):
    monkeypatch.setattr(handover, "AT_ONCE", 3)
    more = [world.add(family.ada, f"file {number}".encode())[0] for number in range(8)]
    make(world, family, [Wish(family.eve.id), Wish(family.ben.id, family.letter)])
    clock.days(104)
    assert plan_of(world, family.ada).state == "done"
    assert all(readers(world, asset) == {"Eve"} for asset in more)
    assert readers(world, family.letter) == {"Eve", "Ben"}


def test_a_pause_counts_for_everyone_although_one_person_leaves_a_lot(world, clock, family, monkeypatch):
    monkeypatch.setattr(handover, "AT_ONCE", 1)
    others = [world.person(f"Other {number}") for number in range(6)]
    for other in others:
        world.add(other, other.name.encode())
        world.vault.handover.save(other, Wishes(90, 14, gifts=[Wish(family.eve.id)]))
    make(world, family, [Wish(family.eve.id, asset, "2027-01-03") for asset in (family.letter, family.photo)])
    clock.without_the_vault(300)
    assert readers(world, family.letter) == readers(world, family.photo) == {"Eve"}
    assert {plan_of(world, person).state for person in [family.ada, *others]} == {"resting"}


def test_a_plan_that_changed_since_it_was_read_is_not_replaced(world, clock, family):
    engine, wishes = world.vault.handover, Wishes(90, 14, gifts=[Wish(family.eve.id)])
    engine.save(family.ada, wishes, None)
    seen = plan_of(world, family.ada).revision
    engine.save(family.ada, wishes, seen)
    for late in (lambda: engine.save(family.ada, wishes, seen), lambda: engine.remove(family.ada, seen)):
        with pytest.raises(Outdated):
            late()
    engine.remove(family.ada, plan_of(world, family.ada).revision)


def test_someone_who_comes_back_halfway_has_a_whole_plan_again(world, clock, family, monkeypatch):
    make(world, family)
    clock.days(103)
    engine = world.vault.handover
    monkeypatch.setattr(handover, "AT_ONCE", 1)
    clock.now += DAY
    with world.vault.db.write() as session:
        more, _ = engine._look(session)
    assert more
    assert world.vault.people.sign_in(family.key)
    engine.round()
    assert plan_of(world, family.ada).state == "resting"
    assert len(readers(world, family.letter)) + len(readers(world, family.photo)) == 1
    clock.days(104)
    assert readers(world, family.letter) == readers(world, family.photo) == {"Eve"}


def test_what_was_taken_back_between_two_parts_stays_so(world, clock, family, monkeypatch):
    make(world, family)
    clock.days(103)
    monkeypatch.setattr(handover, "AT_ONCE", 1)
    clock.now += DAY
    with world.vault.db.write() as session:
        world.vault.handover._look(session)
    (given,) = [one for one in (family.letter, family.photo) if readers(world, one)]
    world.vault.archive.share(family.ada, given, family.eve.id, allowed=False)
    world.vault.handover.round()
    assert plan_of(world, family.ada).state == "done"
    assert not readers(world, given)
    assert len(readers(world, family.letter)) + len(readers(world, family.photo)) == 1


def test_what_was_left_twice_is_given_once(world, clock, family, monkeypatch):
    """A gift of everything and one of a single file can mean the same file for the same person."""
    make(world, family, [Wish(family.eve.id), Wish(family.eve.id, family.letter)])
    clock.days(103)
    monkeypatch.setattr(handover, "AT_ONCE", 1)
    clock.now += DAY
    more, engine = True, world.vault.handover
    while more:
        with world.vault.db.write() as session:
            more, _ = engine._look(session)
        for one in (family.letter, family.photo):
            if readers(world, one):
                world.vault.archive.share(family.ada, one, family.eve.id, allowed=False)
    assert plan_of(world, family.ada).state == "done"
    assert not readers(world, family.letter) and not readers(world, family.photo)
    assert len(world.events("access.granted")) == 2


def test_a_plan_can_come_true_with_nothing_left_to_give(world, clock, family):
    make(world, family, [Wish(family.eve.id, family.letter)])
    before = shown(world, family.ada)["revision"]
    world.vault.archive.withdraw(family.ada, family.letter)
    clock.days(104)
    plan = plan_of(world, family.ada)
    said = shown(world, family.ada)
    assert plan.state == "done" and not said["gave"], "and the console must not say that anyone got files"
    assert said["revision"] > before, "a window with the old plan has to notice"


def test_who_comes_back_halfway_or_too_late_is_told_so(world, clock, family, monkeypatch):
    make(world, family)
    clock.days(100)
    world.vault.people.sign_in(family.key)
    assert not plan_of(world, family.ada).partly
    clock.days(103)
    clock.now += DAY
    with monkeypatch.context() as patch:
        patch.setattr(handover, "AT_ONCE", 1)
        with world.vault.db.write() as session:
            world.vault.handover._look(session)
    world.vault.handover.here(family.ada)
    plan = plan_of(world, family.ada)
    assert plan.state == "resting" and plan.partly and plan.stopped_at
    world.vault.handover.told(family.ada)
    assert not plan_of(world, family.ada).partly
    clock.days(104)
    world.vault.handover.here(family.ada)
    assert plan_of(world, family.ada).state == "done", "it cannot be stopped any more, and does not say so"


def test_open_pages_hear_that_someone_was_suspended(world, monkeypatch):
    heard = []
    monkeypatch.setattr(conftest, "Vault", partial(conftest.Vault, changed=heard.append))
    vault = world.open("vault")
    ada, _ = vault.people.add("Ada", "archivist")
    for change in (
        lambda: vault.people.set_active(ada.id, False, "vault"),
        lambda: vault.people.replace_key(ada.id, "vault"),
    ):
        heard.clear()
        change()
        assert "people" in heard


def test_a_mistake_in_a_plan_does_not_keep_copies_from_being_repaired(world, family, monkeypatch):
    monkeypatch.setattr(world.vault.monitor, "_also", lambda: 1 / 0)
    _, node, sha256, _ = world.fragments(family.letter)[0]
    world.fault(node, "corrupt", sha256)
    assert world.vault.monitor.tick(check_everything=True)["repaired"] == 1


# --- losing the vault -----------------------------------------------------------------------------------


def test_a_plan_survives_the_loss_of_the_vault(world, clock, family):
    secret = recovery_key(world)
    make(
        world,
        family,
        [
            Wish(family.eve.id),
            Wish(family.ben.id, family.photo, "2027-01-03"),
            Wish(family.ben.id, family.letter, "2040-01-01"),
        ],
        **trusted(family),
    )
    clock.days(10)
    world.vault.archive.share(family.ada, family.photo, family.ben.id, allowed=False)
    world.vault.handover.confirm(family.ben, family.ada.id, True)
    world.vault.ledger.publish()

    lose_everything(world, secret)
    plan = plan_of(world, family.ada)
    assert (plan.silent_days, plan.grace_days, plan.needed, plan.state) == (90, 14, 2, "resting")
    assert {helper.user_id for helper in plan.helpers} == {family.ben.id, family.cleo.id}
    assert not any(helper.confirmed_at for helper in plan.helpers), "they are asked again"
    assert {(g.user_id, g.asset_id, g.opens_on, bool(g.given_at)) for g in plan.gifts} == {
        (family.eve.id, None, None, False),
        (family.ben.id, family.photo, "2027-01-03", True),
        (family.ben.id, family.letter, "2040-01-01", False),
    }
    after = Clock(world.vault.handover, datetime.now(UTC))
    after.days(89)
    assert not readers(world, family.letter) and not readers(world, family.photo), (
        "what was taken back stays so"
    )
    after.days(15)
    assert readers(world, family.letter) == {"Eve"}


def test_a_plan_that_was_removed_or_carried_out_does_not_come_back_to_life(world, clock, family):
    root = world.person("Root", "admin")
    secret = recovery_key(world)
    world.add(root, b"of Root")
    world.vault.handover.save(root, Wishes(90, 14, gifts=[Wish(family.eve.id)]))
    world.vault.handover.remove(root)
    make(world, family)
    clock.days(104)
    world.vault.ledger.publish()
    lose_everything(world, secret)
    assert world.vault.people.by_name("Root") and plan_of(world, root) is None
    assert plan_of(world, family.ada).state == "done"
    assert readers(world, family.letter) == {"Eve"}


def test_what_was_taken_back_does_not_return_with_a_recovery(world, clock, family):
    """Also if the gift was for someone who could read the file already."""
    secret = recovery_key(world)
    world.vault.archive.share(family.ada, family.letter, family.eve.id, allowed=True)
    make(world, family, [Wish(family.eve.id, family.letter, "2027-01-03"), Wish(family.ben.id)])
    clock.days(3)
    world.vault.archive.share(family.ada, family.letter, family.eve.id, allowed=False)
    clock.days(104)
    world.vault.archive.share(family.ada, family.photo, family.ben.id, allowed=False)
    new, _ = world.add(family.ada, b"added after it was over")
    world.vault.ledger.publish()
    lose_everything(world, secret)
    assert plan_of(world, family.ada).state == "done"
    newer, _ = world.add(family.ada, b"added after the recovery")
    Clock(world.vault.handover, datetime.now(UTC)).days(3)
    assert readers(world, family.letter) == {"Ben"}
    assert not any(readers(world, one) for one in (family.photo, new, newer))


def test_a_gift_for_a_date_that_is_due_at_the_same_time_is_the_same_promise(
    world, clock, family, monkeypatch
):
    make(world, family, [Wish(family.eve.id), Wish(family.eve.id, family.letter, "2027-04-15")])
    with world.vault.db.write() as session:  # Not by luck, but although its id sorts last.
        session.execute(update(Gift).where(Gift.opens_on.is_(None)).values(id="0"))
    clock.days(103)
    clock.now += DAY
    with monkeypatch.context() as patch:
        patch.setattr(handover, "AT_ONCE", 1)
        with world.vault.db.write() as session:
            world.vault.handover._look(session)
    assert readers(world, family.letter) == {"Eve"}, "the date comes first"
    world.vault.archive.share(family.ada, family.letter, family.eve.id, allowed=False)
    world.vault.handover.round()
    assert plan_of(world, family.ada).state == "done"
    assert not readers(world, family.letter) and readers(world, family.photo) == {"Eve"}


def test_a_file_that_returns_behind_the_others_is_not_missed(world, clock, family, monkeypatch):
    make(world, family)
    clock.days(103)
    monkeypatch.setattr(handover, "AT_ONCE", 1)
    clock.now += DAY
    with world.vault.db.write() as session:
        world.vault.handover._look(session)
        (first,) = session.scalars(select(Grant.asset_id))
    # As if it had been missing until now, and was not the one that this round had given.
    with world.vault.db.write() as session:
        session.execute(delete(Grant))
        plan = world.vault.handover.plan_of(session, family.ada.id)
        assert plan.state == "started" and plan.gifts[0].reached == first
        handover.bring_back(session, -1, 0, plan.counted_at, {first})
        assert plan.gifts[0].reached is None, "it begins again, and the ledger knows what was given"
    world.vault.handover.here(family.ada)
    assert plan_of(world, family.ada).partly, "and so does Ada, if she comes back now"


@pytest.mark.parametrize("everything", [True, False])
def test_a_file_that_returns_after_the_handover_is_still_passed_on(world, clock, everything):
    ada, eve = world.person("Ada", "archivist"), world.person("Eve", "reader")
    secret = recovery_key(world)
    late, _ = world.add(ada, b"on every node", policy_id="copies-5")
    world.vault.handover.save(ada, Wishes(90, 14, gifts=[Wish(eve.id, None if everything else late)]))
    only_node_5_has_the_manifests(world)
    world.fault("node-5", "offline")
    lose_everything(world, secret)
    after = Clock(world.vault.handover, datetime.now(UTC))
    after.days(104)
    assert plan_of(world, ada).state == "done" and not readers(world, late)
    world.fault("node-5", "online")
    world.vault.monitor.tick()
    after.days(1)
    assert readers(world, late) == {"Eve"}


def test_saving_while_a_file_is_missing_does_not_drop_its_gift(world, clock):
    ada, eve, ben = world.person("Ada", "archivist"), world.person("Eve"), world.person("Ben")
    secret = recovery_key(world)
    late, _ = world.add(ada, b"on every node", policy_id="copies-5")
    gone, _ = world.add(ada, b"deleted", policy_id="copies-5")
    only_node_5_has_the_manifests(world)
    here, _ = world.add(ada, b"found at once")
    wishes = [Wish(eve.id, here), Wish(eve.id, late), Wish(ben.id, late, "2040-01-01"), Wish(eve.id, gone)]
    engine = world.vault.handover
    engine.save(ada, Wishes(90, 14, gifts=wishes))
    before = {gift.id for gift in plan_of(world, ada).gifts}
    world.vault.archive.withdraw(ada, gone)
    world.vault.ledger.publish()
    world.fault("node-5", "offline")
    lose_everything(world, secret)
    engine, plan = world.vault.handover, plan_of(world, ada)
    names = {here: "here", late: "late", gone: "gone"}
    assert {names[gift.asset_id] for gift in plan.gifts} == {"here", "gone"}
    assert shown(world, ada)["missing"] == 2, "deleted is not missing"
    seen = engine.save(ada, Wishes(180, 14, gifts=[Wish(eve.id, here)]), plan.revision)
    world.fault("node-5", "online")
    world.vault.monitor.tick()
    plan = plan_of(world, ada)
    with pytest.raises(Outdated):  # Whoever saw the plan before that cannot know what they would drop.
        engine.save(ada, Wishes(180, 14, gifts=[Wish(eve.id, here)]), seen)
    assert {(gift.user_id, gift.asset_id, gift.opens_on) for gift in plan.gifts} == {
        (eve.id, here, None),
        (eve.id, late, None),
        (ben.id, late, "2040-01-01"),
    }
    assert {gift.id for gift in plan.gifts} < before
    assert plan.silent_days == 180 and shown(world, ada)["missing"] == 0
    world.vault.ledger.publish()
    lose_everything(world, secret, "third")
    assert plan_of(world, ada).revision > plan.revision, "no window from before can be mistaken for a new one"


def everything_on_a_date(family):
    return {"gifts": [{"id": "x", "reader": family.eve.id, "asset": None, "opens_on": "2027-01-03"}]}


def twice(family):
    return {"helpers": [family.ben.id, family.ben.id], "needed": 2}


@pytest.mark.parametrize(
    "wrong",
    [
        {"grace_days": None},
        {"silent_days": 10**12},
        {"gifts": [{"id": "x"}]},
        {"gifts": None},
        {"helpers": [7]},
        {"helpers": "abc", "needed": 0},
        everything_on_a_date,
        twice,
    ],
)
def test_a_plan_that_cannot_be_read_does_not_stop_a_recovery(world, clock, family, wrong, caplog):
    root = world.person("Root", "admin")
    secret = recovery_key(world)
    world.add(root, b"of Root")
    world.vault.handover.save(root, Wishes(90, 14, gifts=[Wish(family.eve.id)]))
    make(world, family)
    with world.vault.db.write() as session:
        said = handover._written(world.vault.handover.plan_of(session, family.ada.id))
        said |= wrong(family) if callable(wrong) else wrong
        world.vault.ledger.append(session, handover.PLANNED, actor=family.ada.id, **said)
    world.vault.ledger.publish()
    lose_everything(world, secret)
    assert plan_of(world, family.ada) is None and plan_of(world, root).state == "resting"
    assert "makes no sense" in caplog.text


def test_not_even_a_plan_that_the_database_refuses_stops_a_recovery(
    world, clock, family, monkeypatch, caplog
):
    root = world.person("Root", "admin")
    secret = recovery_key(world)
    world.add(root, b"of Root")
    make(world, family)
    with world.vault.db.write() as session:
        said = handover._written(world.vault.handover.plan_of(session, family.ada.id)) | twice(family)
        world.vault.ledger.append(session, handover.PLANNED, actor=family.ada.id, **said)
    world.vault.handover.save(root, Wishes(90, 14, gifts=[Wish(family.eve.id)]))
    world.vault.ledger.publish()
    monkeypatch.setattr(handover, "_makes_sense", lambda _said: True)
    lose_everything(world, secret)
    assert plan_of(world, family.ada) is None and plan_of(world, root).state == "resting"
    assert "could not be brought back" in caplog.text
    assert world.read(family.ada, family.letter) == b"Dear Eve"


# --- over the network -----------------------------------------------------------------------------------


def test_the_api_tells_each_person_only_their_part(world, clock):
    api = Api(world)
    ada, ben, eve = api.person("Ada"), api.person("Ben", "reader"), api.person("Eve", "reader")
    letter = add(ada, title="Letter to Eve")
    assert ada.get("/api/plan").json() is None
    body = {
        "silent_days": 90,
        "grace_days": 14,
        "needed": 1,
        "helpers": [api.ids["Ben"]],
        "gifts": [{"person": api.ids["Eve"], "asset": letter}, {"person": api.ids["Eve"]}],
    }
    api.witness()
    saved = ada.put("/api/plan", json=body)
    assert saved.status_code == 200 and saved.json()["recorded"]
    mine = ada.get("/api/plan").json()
    assert mine["revision"] == saved.json()["revision"]
    assert mine["gifts"][0]["asset"] in (None, {"id": letter, "title": "Letter to Eve"})
    assert ben.get("/api/plan").json() is None and eve.get("/api/trusted-by").json() == []
    (asked,) = ben.get("/api/trusted-by").json()
    assert asked["owner"] == {"id": api.ids["Ada"], "name": "Ada"} and not asked["mine"]
    assert "Letter" not in str(asked) and "Eve" not in str(asked), "not what is left, or to whom"
    assert eve.put(f"/api/trusted-by/{api.ids['Ada']}").status_code == 404
    root = api.person("Root", "admin")
    add(root, title="Not Ada's")
    assert [one["id"] for one in ada.get("/api/assets?mine=true").json()["items"]] == [letter]
    assert [one["title"] for one in root.get("/api/assets?mine=true").json()["items"]] == ["Not Ada's"]
    assert ben.put("/api/plan", json=body).status_code == 403, "a reader has no files to pass on"

    assert ben.put(f"/api/trusted-by/{api.ids['Ada']}").status_code == 204
    plan = ada.get("/api/plan").json()
    assert plan["state"] == "started"
    waiting = {one["name"]: one["passed_on_at"] for one in root.get("/api/people").json()}
    assert waiting["Ada"] == plan["opens_at"] and waiting["Ben"] is None, "an admin can ask Ada"
    assert all("passed_on_at" not in one for one in ada.get("/api/people").json())
    assert ada.post("/api/plan/here").json()["state"] == "resting"
    assert ada.post("/api/plan/told").status_code == 204
    assert ada.get("/api/plan").json()["stopped_at"] is None

    events = ada.get("/api/ledger").json()["entries"]
    assert {"handover.planned", "handover.started", "handover.stopped"} <= {e.get("type") for e in events}
    assert not any(
        (e.get("type") or "").startswith("handover") for e in eve.get("/api/ledger").json()["entries"]
    )

    ada.post("/api/plan/drill", json={"days": 91})
    assert ada.get("/api/plan").json()["state"] == "started"
    assert eve.get(f"/api/assets/{letter}").status_code == 404
    ada.post("/api/plan/drill", json={"days": 14})
    assert ada.get("/api/plan").json()["state"] == "done"
    assert eve.get(f"/api/assets/{letter}").status_code == 200
    assert ada.delete("/api/plan").status_code == 422, "of which plan?"
    revision = ada.get("/api/plan").json()["revision"]
    assert ada.delete(f"/api/plan?revision={revision - 1}").status_code == 409
    assert ada.delete(f"/api/plan?revision={revision}").status_code == 200
    assert ada.get("/api/plan").json() is None
    assert ada.post("/api/plan/here").status_code == 404


def test_a_forgotten_window_cannot_undo_a_newer_plan_or_touch_that_of_someone_else(world, clock):
    api = Api(world)
    ada, eve, ben = api.person("Ada"), api.person("Eve", "reader"), api.person("Ben")
    both = [{"person": api.ids["Eve"]}, {"person": api.ids["Ben"]}]
    body = {"silent_days": 90, "grace_days": 14, "gifts": both}
    first = ada.put("/api/plan", json=body).json()["revision"]
    assert ada.put("/api/plan", json=body).status_code == 409, "it says that there was none"
    without_ben = body | {"gifts": both[:1], "revision": first}
    second = ada.put("/api/plan", json=without_ben).json()["revision"]
    late = ada.put("/api/plan", json=body | {"grace_days": 30, "revision": first})
    assert late.status_code == 409 and "another window" in late.json()["detail"]
    plan = ada.get("/api/plan").json()
    assert (plan["revision"], plan["grace_days"], len(plan["gifts"])) == (second, 14, 1)
    mine = {"x-afterlife-user": api.ids["Ada"]}
    assert ben.put("/api/plan", json=body, headers=mine).status_code == 409
    assert ben.get("/api/plan").json() is None and eve.get("/api/trusted-by").json() == []


def test_days_cannot_be_skipped_in_a_real_vault(world):
    api = Api(world)
    ada = api.person("Ada")
    world.vault.settings.allow_faults = False
    assert ada.post("/api/plan/drill", json={"days": 91}).status_code == 404


# --- any order of events -------------------------------------------------------------------------------

EVENTS = st.lists(
    st.one_of(
        st.tuples(st.just("days"), st.integers(1, 40)),
        st.tuples(st.just("away"), st.integers(2, 400)),
        st.tuples(st.just("back"), st.integers(2, 400)),
        st.tuples(st.sampled_from(["sign in", "suspend", "restore", "lock out"]), st.none()),
        st.tuples(st.sampled_from(["says gone", "takes back"]), st.integers(0, 1)),
    ),
    min_size=3,
    max_size=25,
)


@settings(max_examples=40, deadline=None)
@given(events=EVENTS, needed=st.integers(0, 2))
def test_nothing_is_passed_on_unless_the_owner_had_the_whole_waiting_time_to_stop_it(
    tmp_path_factory, events, needed
):
    db = Database("sqlite://")
    db.migrate()
    ledger = Ledger(db, Nodes([]), tmp_path_factory.mktemp("ledger"), "vault.test", 1)
    engine = Handover(db, ledger)
    clock = Clock(engine)
    counted, handover.COUNTED = handover.COUNTED, DAY
    try:
        with db.write() as session:
            people = [
                User(name=n, role="archivist", key_sha256=fingerprint(n))
                for n in ("Ada", "Eve", "Ben", "Cleo")
            ]
            session.add_all(people)
            session.flush()
            ada, eve, *friends = people
            session.add(Asset(title="Letter", owner_id=ada.id, k=1, n=3))
        helpers = [friend.id for friend in friends] if needed else []
        engine.save(ada, Wishes(30, 10, needed, helpers, [Wish(eve.id)]))
        able, since_seen, since_started = True, 0, 0

        def one_round(days):
            nonlocal since_seen, since_started
            clock.without_the_vault(days)
            if able and days > 0:  # However many there were, only one of them counts.
                since_seen += 1
                since_started += 1
            with db.read() as session:
                plan = engine.plan_of(session, ada.id)
                opened = session.scalar(select(Grant.user_id)) is not None
                agreed = needed and sum(bool(h.confirmed_at) for h in plan.helpers) >= needed
            assert opened == (plan.state == "done")
            if opened:
                assert since_seen >= 10 and since_started >= 10, "the owner had no chance to stop it"
                assert since_seen >= 30 or agreed, "there was no reason"
            return plan.state

        state = "resting"
        for what, detail in events:
            if what == "days":
                for _ in range(detail):
                    before, state = state, one_round(1)
                    if before != "started" and state == "started":
                        since_started = 0
                    if state == "done":
                        return
            elif what in {"away", "back"}:
                before, state = state, one_round(detail if what == "away" else -detail)
                if before != "started" and state == "started":
                    since_started = 0
                if state == "done":
                    return
            elif what == "sign in" and able:
                with db.write() as session:
                    engine.seen_in(session, ada.id)
                since_seen = 0
            elif what in {"suspend", "restore", "lock out"}:
                with db.write() as session:
                    user = session.get(User, ada.id)
                    engine.changing(session, ada.id)
                    user.active = what != "suspend"
                    user.key_sha256 = "none-0" if what == "lock out" else fingerprint("Ada")
                able = what == "restore"
            elif what in {"says gone", "takes back"} and needed:
                engine.confirm(friends[detail], ada.id, what == "says gone")
            with db.read() as session:
                plan = engine.plan_of(session, ada.id)
            if state != "started" and plan.state == "started":
                since_started = 0
            state = plan.state
            assert state != "done", "only a day that passes can bring this about"
    finally:
        handover.COUNTED = counted
        db.close()
