"""A stranger asks for an account, and an admin answers."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from afterlife.vault.db import AccountRequest, Event, User, stamp
from afterlife.vault.requests import KEPT_FOR, MOST_WAITING
from test_api import HOST, Api


@pytest.fixture
def api(world):
    world.vault.settings.account_requests = True
    return Api(world)


def ask(api, name="Priya Raman", **more):
    response = api.client(origin=HOST).post("/api/requests", json={"name": name, **more})
    assert response.status_code == 201, response.text
    return response.json()["key"]


def sign_in(api, key):
    return api.client(origin=HOST).post("/api/session", json={"key": key})


def test_a_key_opens_nothing_until_an_admin_approves_it(api):
    root = api.person("Root", "admin")
    key = ask(api, note="I look after the harbour archive")
    assert sign_in(api, key).status_code == 403 and "not approved" in sign_in(api, key).text
    assert api.client(authorization=f"Bearer {key}").get("/api/me").status_code == 401

    (request,) = root.get("/api/requests").json()
    assert request["name"] == "Priya Raman" and request["note"] == "I look after the harbour archive"
    approved = root.post(f"/api/requests/{request['id']}/approve", json={"role": "archivist"})
    assert approved.status_code == 200 and key not in approved.text
    assert sign_in(api, key).json() == approved.json() | {"role": "archivist"}
    assert root.get("/api/requests").json() == []
    assert root.post(f"/api/requests/{request['id']}/approve", json={"role": "admin"}).status_code == 404


def test_the_admin_chooses_the_role_and_the_visitor_cannot(api):
    root = api.person("Root", "admin")
    key = ask(api, role="admin", active=True)
    request = root.get("/api/requests").json()[0]
    assert root.post(f"/api/requests/{request['id']}/approve", json={}).status_code == 422
    assert root.post(f"/api/requests/{request['id']}/approve", json={"role": "owner"}).status_code == 422
    root.post(f"/api/requests/{request['id']}/approve", json={"role": "reader"})
    assert sign_in(api, key).json()["role"] == "reader"


def test_declining_forgets_everything_the_visitor_wrote(api):
    root = api.person("Root", "admin")
    key = ask(api, note="Please")
    request = root.get("/api/requests").json()[0]
    assert root.delete(f"/api/requests/{request['id']}").status_code == 204
    assert root.delete(f"/api/requests/{request['id']}").status_code == 404
    assert sign_in(api, key).status_code == 401
    with api.world.vault.db.read() as session:
        assert session.scalar(select(AccountRequest)) is None


def test_only_admins_see_or_answer_requests(api):
    ask(api)
    with api.world.vault.db.read() as session:
        request = session.scalar(select(AccountRequest.id))
    for client, expected in (
        (api.person("Ada"), 403),
        (api.person("Rae", "reader"), 403),
        (api.client(), 401),
    ):
        assert client.get("/api/requests").status_code == expected
        assert client.post(f"/api/requests/{request}/approve", json={"role": "admin"}).status_code == expected
        assert client.delete(f"/api/requests/{request}").status_code == expected
    assert len(api.world.vault.requests.waiting()) == 1


def test_a_vault_that_takes_no_requests_says_so(api):
    api.world.vault.settings.account_requests = False
    visitor = api.client(origin=HOST)
    assert visitor.get("/api/about").json()["account_requests"] is False
    assert visitor.post("/api/requests", json={"name": "Priya"}).status_code == 404
    assert api.world.vault.requests.waiting() == []


def test_another_website_cannot_ask_in_a_visitors_name(api):
    for headers in ({"origin": "https://elsewhere.example"}, {}):
        assert api.client(**headers).post("/api/requests", json={"name": "Priya"}).status_code == 403


def test_asking_does_not_tell_who_has_an_account(api):
    """The admin finds out, and can give the newcomer another name."""
    root = api.person("Root", "admin")
    api.person("Priya Raman")
    key = ask(api, "Priya Raman")
    path = f"/api/requests/{root.get('/api/requests').json()[0]['id']}/approve"
    clash = root.post(path, json={"role": "reader"})
    assert clash.status_code == 422 and "already has that name" in clash.text
    assert len(root.get("/api/requests").json()) == 1, "a clash must not lose the request"
    assert root.post(path, json={"role": "reader", "name": "Priya R."}).status_code == 200
    assert sign_in(api, key).json()["name"] == "Priya R."


@pytest.mark.parametrize(
    "body", [{}, {"name": "  \n "}, {"name": "x" * 81}, {"name": "x", "note": "y" * 501}]
)
def test_requests_that_make_no_sense_are_refused(api, body):
    assert api.client(origin=HOST).post("/api/requests", json=body).status_code == 422
    assert api.world.vault.requests.waiting() == []


def test_what_a_visitor_types_arrives_as_one_plain_line(api):
    ask(api, " Priya\u202e\n Raman\x00 ", note="two\r\nlines")
    (request,) = api.world.vault.requests.waiting()
    assert request.name == "Priya Raman" and request.note == "two lines"


def test_requests_run_out_and_cannot_fill_the_vault(api):
    root = api.person("Root", "admin")
    keys = [ask(api, f"Visitor {number}") for number in range(MOST_WAITING)]
    visitor = api.client(origin=HOST)
    assert visitor.post("/api/requests", json={"name": "One more"}).status_code == 429
    request = root.get("/api/requests").json()[0]["id"]
    with api.world.vault.db.write() as session:
        long_ago = stamp(datetime.now(UTC) - KEPT_FOR - timedelta(minutes=1))
        session.execute(update(AccountRequest).values(created_at=long_ago))
    assert root.get("/api/requests").json() == []
    assert root.post(f"/api/requests/{request}/approve", json={"role": "reader"}).status_code == 404
    assert sign_in(api, keys[0]).status_code == 401
    ask(api, "One more")
    with api.world.vault.db.read() as session:
        assert session.scalars(select(AccountRequest.name)).all() == ["One more"]


def test_what_a_visitor_wrote_goes_after_a_while_even_if_nobody_else_asks(api):
    ask(api, note="Please")
    api.world.vault.settings.account_requests = False
    api.world.vault.monitor.tick()
    assert len(api.world.vault.requests.waiting()) == 1
    with api.world.vault.db.write() as session:
        session.execute(update(AccountRequest).values(created_at=stamp(datetime.now(UTC) - KEPT_FOR)))
    api.world.vault.monitor.tick()
    with api.world.vault.db.read() as session:
        assert session.scalar(select(AccountRequest)) is None


def test_two_visitors_with_the_same_name_can_be_told_apart(api):
    root = api.person("Root", "admin")
    receipts = [
        api.client(origin=HOST).post("/api/requests", json={"name": "Priya Raman"}).json() for _ in range(2)
    ]
    assert receipts[0]["code"] != receipts[1]["code"]
    expected = receipts[1]
    (request,) = [r for r in root.get("/api/requests").json() if r["code"] == expected["code"]]
    root.post(f"/api/requests/{request['id']}/approve", json={"role": "archivist"})
    assert sign_in(api, expected["key"]).status_code == 200
    assert sign_in(api, receipts[0]["key"]).status_code == 403


def test_a_name_that_only_looks_like_another_is_taken(api):
    """An accented letter can be one character, or a letter and an accent."""
    root = api.person("Root", "admin")
    api.person("Zo\u00eb")
    ask(api, "Zoe\u0308")
    path = f"/api/requests/{root.get('/api/requests').json()[0]['id']}/approve"
    assert root.post(path, json={"role": "reader"}).status_code == 422
    assert root.post("/api/people", json={"name": "Zoe\u0308", "role": "reader"}).status_code == 422
    assert api.world.vault.people.by_name("Zoe\u0308").name == "Zo\u00eb"


def test_a_key_approved_while_it_is_tried_is_not_called_unknown(api, monkeypatch):
    root = api.person("Root", "admin")
    key = ask(api)
    path = f"/api/requests/{root.get('/api/requests').json()[0]['id']}/approve"
    look = api.world.vault.requests.is_waiting

    def approved_right_after(asked):
        waiting = look(asked)
        root.post(path, json={"role": "reader"})
        return waiting

    monkeypatch.setattr(api.world.vault.requests, "is_waiting", approved_right_after)
    assert sign_in(api, key).status_code == 200


def test_only_admins_hear_that_someone_asked(api):
    heard = {}
    people = api.world.vault.people
    for name, role in (("Root", "admin"), ("Rae", "reader")):
        person, key = people.add(name, role)
        client = api.client(authorization=f"Bearer {key}")

        def listen(name=name, client=client):
            heard[name] = client.get("/api/stream").text

        listening = threading.Thread(target=listen)
        listening.start()
        while not api.topics._listeners:
            listening.join(0.01)
        ask(api, f"Friend of {name}")
        api.topics.announce("assets")
        people.set_active(person.id, False, actor="vault")
        api.topics.announce("nodes")
        listening.join(10)
        assert not listening.is_alive()
    assert "requests" in heard["Root"]
    assert "requests" not in heard["Rae"] and "hello" in heard["Rae"]


def test_the_vault_keeps_no_key_and_the_ledger_no_name(api):
    root = api.person("Root", "admin")
    key = ask(api, note="Written by a stranger")
    root.post(f"/api/requests/{root.get('/api/requests').json()[0]['id']}/approve", json={"role": "reader"})
    with api.world.vault.db.read() as session:
        person = session.scalar(select(User).where(User.name == "Priya Raman"))
        entry = session.scalars(select(Event.entry).order_by(Event.seq.desc()).limit(1)).one()
    assert key not in person.key_sha256
    assert person.id.encode() in entry and b"Priya" not in entry and b"stranger" not in entry
