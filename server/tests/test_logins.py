"""Signing in with an email address and a password, and what happens when one is forgotten or guessed."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from afterlife.vault import logins
from afterlife.vault.db import AccountRequest, Event, Login, SignInLink, SignInTry, stamp
from afterlife.vault.logins import MOST_TRIES
from test_api import HOST, Api
from test_recovery import lose_everything

EMAIL, PASSWORD = "priya@example.org", "four quiet harbour lamps"


@pytest.fixture
def api(world):
    world.vault.settings.account_requests = True
    world.vault.settings.secure_cookies = False  # These requests are plain HTTP.
    return Api(world)


@pytest.fixture
def priya(api):
    """Someone with a password, and their key."""
    user, key = api.world.vault.people.add("Priya", "archivist")
    api.ids["Priya"] = user.id
    api.world.vault.logins.change(user.id, EMAIL, PASSWORD, key)
    return key


def sign_in(api, email=EMAIL, password=PASSWORD, client=None):
    browser = client or api.client(origin=HOST)
    return browser.post("/api/session/password", json={"email": email, "password": password})


def set_login(client, proof, email=EMAIL, password=PASSWORD):
    return client.put("/api/me/login", json={"email": email, "password": password, "proof": proof})


def link_for(admin, person):
    made = admin.post(f"/api/people/{person}/link")
    assert made.status_code == 200, made.text
    return made.json()["token"]


def use_link(api, token, email=EMAIL, password=PASSWORD):
    return api.client(origin=HOST).post(
        "/api/session/link", json={"token": token, "email": email, "password": password}
    )


def test_someone_signs_in_with_a_password_and_out_again(api, priya):
    browser = api.client(origin=HOST)
    assert sign_in(api, "  PRIYA@Example.org ", client=browser).json()["name"] == "Priya"
    assert browser.get("/api/me").json()["role"] == "archivist"
    assert browser.get("/api/me/login").json()["email"] == EMAIL
    assert browser.delete("/api/session").status_code == 200
    assert browser.get("/api/me").status_code == 401
    # The key is the spare, and goes on working.
    assert api.client(origin=HOST).post("/api/session", json={"key": priya}).status_code == 200


def test_the_same_password_typed_on_another_keyboard_is_the_same(api, priya):
    vault = api.world.vault
    vault.logins.change(api.ids["Priya"], EMAIL, "caf\u00e9 lamps harbour", priya)
    assert sign_in(api, password="cafe\u0301 lamps harbour").status_code == 200


def test_a_wrong_password_an_unknown_address_and_a_suspended_person_look_alike(api, priya):
    wrong = sign_in(api, password="not the right one")
    unknown = sign_in(api, "nobody@example.org")
    api.world.vault.people.set_active(api.ids["Priya"], False, "root")
    suspended = sign_in(api)
    assert {wrong.status_code, unknown.status_code, suspended.status_code} == {401}
    assert wrong.json() == unknown.json() == suspended.json()


def test_an_unknown_address_costs_as_much_work_as_a_known_one(api, priya, monkeypatch):
    work = []
    real = logins._scrypt
    monkeypatch.setattr(logins, "_scrypt", lambda *how: (work.append(how[2:]), real(*how))[1])
    sign_in(api, password="not the right one")
    known, work[:] = list(work), []
    sign_in(api, "nobody@example.org")
    assert known == work and len(work) == 2


def test_guessing_stops_after_a_few_tries_and_the_key_still_works(api, priya):
    for _ in range(MOST_TRIES):
        assert sign_in(api, password="not the right one").status_code == 401
    # Even the right one is refused now, or a guesser would learn that it was right.
    refused = sign_in(api)
    assert refused.status_code == 429 and "access key" in refused.json()["detail"]
    assert api.client(origin=HOST).post("/api/session", json={"key": priya}).status_code == 200
    assert sign_in(api, "someone@example.org").status_code == 401  # Nobody else is held up.
    with api.world.vault.db.write() as session:
        session.execute(update(SignInTry).values(at=stamp(datetime.now(UTC) - logins.TRIES_COUNT_FOR)))
    assert sign_in(api).status_code == 200


def test_signing_in_forgives_the_mistakes_before(api, priya):
    for _ in range(2):
        for _ in range(MOST_TRIES - 1):
            assert sign_in(api, password="not the right one").status_code == 401
        assert sign_in(api).status_code == 200


def test_many_guesses_at_the_same_moment_are_all_counted(api, priya):
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda n: sign_in(api, password=f"guess number {n}").status_code, range(16)))
    assert answers.count(401) == MOST_TRIES and answers.count(429) == 16 - MOST_TRIES


def test_too_many_at_once_are_asked_to_wait_instead_of_filling_the_memory(api, priya, monkeypatch):
    monkeypatch.setattr(logins, "PATIENCE", 0.05)
    for _ in range(4):
        logins.AT_ONCE.acquire()
    try:
        answer = sign_in(api)
        assert answer.status_code == 503 and answer.headers["retry-after"]
    finally:
        for _ in range(4):
            logins.AT_ONCE.release()
    assert sign_in(api).status_code == 200


def test_a_password_is_stored_only_as_a_slow_hash_and_never_in_the_history(api, priya):
    with api.world.vault.db.read() as session:
        stored = session.scalar(select(Login.password))
        history = b"".join(session.scalars(select(Event.entry)))
        tries = list(session.scalars(select(SignInTry.bucket)))
    assert stored.startswith("scrypt$32768$8$3$") and PASSWORD not in stored
    assert b"person.password_set" in history and b"priya@" not in history and b"scrypt" not in history
    sign_in(api, "stranger@example.org")
    with api.world.vault.db.read() as session:
        assert all("@" not in bucket for bucket in [*tries, *session.scalars(select(SignInTry.bucket))])
    # The same password twice does not look the same.
    assert logins.hashed(PASSWORD) != logins.hashed(PASSWORD)


def test_an_open_browser_is_not_enough_to_take_over_an_account(api, priya):
    browser = api.client(origin=HOST)
    sign_in(api, client=browser)
    for proof in ("", "a guess", "dap_wrong"):
        assert set_login(browser, proof, "thief@example.org").status_code == 403
    assert sign_in(api).status_code == 200


def test_guessing_the_password_from_inside_stops_too(api, priya):
    browser = api.client(origin=HOST)
    sign_in(api, client=browser)
    answers = [set_login(browser, f"guess {n}").status_code for n in range(MOST_TRIES + 1)]
    assert answers == [403] * MOST_TRIES + [429]


def test_changing_the_password_signs_out_every_other_browser(api, priya):
    here, elsewhere = api.client(origin=HOST), api.client(origin=HOST)
    sign_in(api, client=here)
    sign_in(api, client=elsewhere)
    assert set_login(here, PASSWORD, password="a wholly new sentence").status_code == 200
    assert here.get("/api/me").status_code == 200 and elsewhere.get("/api/me").status_code == 401
    assert sign_in(api).status_code == 401
    assert sign_in(api, password="a wholly new sentence").status_code == 200


@pytest.mark.parametrize(
    ("email", "password", "says"),
    [
        ("priya", PASSWORD, "whole email"),
        ("a@b@c.org", PASSWORD, "whole email"),
        ("priya@example.org\nbcc: x@y.z", PASSWORD, "whole email"),
        (EMAIL, "short", "at least 12"),
        (EMAIL, "abababababababab", "same few"),
        ("harbourlamps@example.org", "HarbourLamps", "email address"),
        (EMAIL, "x1y2z" * 50, "under 200"),
    ],
)
def test_what_cannot_be_used_is_explained(api, priya, email, password, says):
    client = api.client(authorization=f"Bearer {priya}")
    answer = set_login(client, priya, email, password)
    assert answer.status_code == 422 and says in answer.json()["detail"]


def test_two_accounts_cannot_share_an_address(api, priya):
    _, key = api.world.vault.people.add("Rae", "reader")
    rae = api.client(authorization=f"Bearer {key}")
    answer = set_login(rae, key, EMAIL.upper(), "another long password")
    assert answer.status_code == 422 and "Another account" in answer.text
    assert sign_in(api).json()["name"] == "Priya"


def test_the_address_can_be_deleted_but_only_with_the_key_that_is_left(api, priya):
    client = api.client(authorization=f"Bearer {priya}")
    assert client.post("/api/me/login/remove", json={"key": PASSWORD}).status_code == 403
    assert client.post("/api/me/login/remove", json={"key": priya}).status_code == 200
    with api.world.vault.db.read() as session:
        assert session.scalar(select(Login)) is None
    assert sign_in(api).status_code == 401 and client.get("/api/me/login").json()["email"] is None


# --- forgotten passwords, and new people ----------------------------------------------------------------


def test_a_link_from_an_admin_sets_a_new_password_once(api, priya):
    root = api.person("Root", "admin")
    signed_in = api.client(origin=HOST)
    sign_in(api, client=signed_in)
    token = link_for(root, api.ids["Priya"])
    assert sign_in(api).status_code == 200  # Nothing changes until it is used.
    shown = api.client(origin=HOST).post("/api/session/link/look", json={"token": token})
    assert shown.json() == {"name": "Priya", "email": EMAIL}
    assert use_link(api, token, password="short").status_code == 422  # A mistake does not use it up.
    assert use_link(api, token, password="a wholly new sentence").json()["name"] == "Priya"
    assert signed_in.get("/api/me").status_code == 401
    assert sign_in(api).status_code == 401
    assert use_link(api, token).status_code == 404


def test_a_link_opens_the_door_for_someone_whose_password_was_being_guessed(api, priya):
    root = api.person("Root", "admin")
    for _ in range(MOST_TRIES):
        sign_in(api, password="not the right one")
    assert (
        use_link(api, link_for(root, api.ids["Priya"]), password="a wholly new sentence").status_code == 200
    )
    assert sign_in(api, password="a wholly new sentence").status_code == 200


def test_links_run_out_and_only_the_newest_works(api, priya):
    root = api.person("Root", "admin")
    first, second = (link_for(root, api.ids["Priya"]) for _ in range(2))
    assert use_link(api, first).status_code == 404
    with api.world.vault.db.write() as session:
        session.execute(update(SignInLink).values(expires_at=stamp(datetime.now(UTC) - timedelta(seconds=1))))
    assert use_link(api, second).status_code == 404


@pytest.mark.parametrize("what", ["suspend", "replace the key", "change the password"])
def test_a_link_stops_working_when(api, priya, what):
    root, people = api.person("Root", "admin"), api.world.vault.people
    token = link_for(root, api.ids["Priya"])
    if what == "suspend":
        people.set_active(api.ids["Priya"], False, "root")
        assert root.post(f"/api/people/{api.ids['Priya']}/link").status_code == 404
    elif what == "replace the key":
        people.replace_key(api.ids["Priya"], "root")
    else:
        api.world.vault.logins.change(api.ids["Priya"], EMAIL, "a wholly new sentence", priya)
    assert use_link(api, token).status_code == 404


def test_only_admins_make_links_or_see_addresses(api, priya):
    archivist = api.client(authorization=f"Bearer {priya}")
    assert archivist.post(f"/api/people/{api.ids['Priya']}/link").status_code == 403
    root = api.person("Root", "admin")
    assert EMAIL in root.get("/api/people").text and EMAIL not in archivist.get("/api/people").text
    link_for(root, api.ids["Priya"])
    (made,) = api.world.events("person.link_made")
    assert made["actor"] == api.ids["Root"]


def test_another_website_cannot_try_passwords_or_links(api, priya):
    intruder = api.client(origin="https://elsewhere.example")
    assert sign_in(api, client=intruder).status_code == 403
    for path in ("/api/session/link", "/api/session/link/look"):
        body = {"token": "x", "email": EMAIL, "password": PASSWORD}
        assert intruder.post(path, json=body).status_code == 403


# --- asking for an account with a password --------------------------------------------------------------


def ask(api, **more):
    body = {"name": "Priya", "email": EMAIL, "password": PASSWORD} | more
    return api.client(origin=HOST).post("/api/requests", json=body)


def test_a_password_from_a_request_works_once_an_admin_approves(api):
    root = api.person("Root", "admin")
    assert ask(api).status_code == 201
    early = sign_in(api)
    assert early.status_code == 403 and "not approved" in early.text
    assert sign_in(api, password="not the right one").status_code == 401
    (request,) = root.get("/api/requests").json()
    assert request["email"] == EMAIL and "password" not in request
    root.post(f"/api/requests/{request['id']}/approve", json={"role": "reader"})
    assert sign_in(api).json()["role"] == "reader"


def test_a_request_needs_both_or_neither(api):
    assert ask(api, password=None).status_code == 422
    assert ask(api, email=None).status_code == 422
    assert ask(api, email=None, password=None).status_code == 201


def test_a_stranger_is_not_told_that_an_address_is_taken_but_the_admin_is(api, priya):
    root = api.person("Root", "admin")
    assert ask(api, name="Mallory", password="somebody elses words").status_code == 201
    (request,) = root.get("/api/requests").json()
    answer = root.post(f"/api/requests/{request['id']}/approve", json={"role": "admin"})
    assert answer.status_code == 422 and "uses the email address" in answer.text
    assert sign_in(api).json()["name"] == "Priya"
    root.delete(f"/api/requests/{request['id']}")
    with api.world.vault.db.read() as session:
        assert session.scalar(select(AccountRequest)) is None


def test_the_public_demo_has_no_accounts_to_sign_in_to(api, priya):
    api.world.vault.settings.demo = api.world.vault.settings.demo_read_only = True
    assert sign_in(api).status_code == 404


# --- after a disaster -----------------------------------------------------------------------------------


def two_people(world):
    keys = {}
    for name, role in (("Root", "admin"), ("Priya", "archivist")):
        user, key = world.vault.people.add(name, role)
        world.vault.logins.change(user.id, f"{name}@example.org", PASSWORD, key)
        keys[name] = user.id, key
    return keys


def test_passwords_come_back_with_the_vault(world):
    two_people(world)
    secret = world.vault.kits.new_key()
    world.vault.ledger.publish()
    report, key = lose_everything(world, secret)
    assert key is None and not report.need_a_new_password
    assert world.vault.logins.sign_in("priya@example.org", PASSWORD)[0].name == "Priya"


def test_a_password_changed_after_the_kit_was_made_does_not_come_back_as_the_old_one(world):
    keys = two_people(world)
    secret = world.vault.kits.new_key()
    person, key = keys["Priya"]
    # The vault dies before it can make another kit. Perhaps someone had seen the old password.
    world.vault.logins.change(person, "priya@example.org", "a wholly new sentence", key)
    root, root_key = keys["Root"]
    world.vault.logins.forget(root, root_key)
    world.vault.ledger.publish()
    report, _ = lose_everything(world, secret)
    assert report.need_a_new_password == ["Priya"]
    for password in (PASSWORD, "a wholly new sentence"):
        assert world.vault.logins.sign_in("priya@example.org", password) is None
    assert world.vault.logins.sign_in("root@example.org", PASSWORD) is None
    assert world.vault.people.by_key(key).name == "Priya"


def test_a_new_password_makes_a_new_kit_at_once(world, monkeypatch):
    nudged = []
    monkeypatch.setattr(world.vault.logins, "_changed", lambda: nudged.append(1))
    two_people(world)
    assert len(nudged) == 2
