"""The HTTP API as a browser, a script and an intruder would use it."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from collections import defaultdict
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from afterlife.core import canonical, merkle
from afterlife.core.checkpoint import Checkpoint, Verifier
from afterlife.demo import seed
from afterlife.vault import verify_capsule
from afterlife.vault.app import COOKIE, SMALL_BODY, Guard, Topics, create_app
from afterlife.vault.archive import Rejected
from afterlife.vault.capsule import build
from afterlife.vault.db import User
from afterlife.vault.kit import key_from, open_kit

HOST = "http://vault.test"
SAMPLES = Path(__file__).parents[2] / "samples"


class Api:
    """The app with a client per person."""

    def __init__(self, world):
        self.world = world
        # Not entered as a context manager, so the background monitor stays off and each test sets the pace.
        self.topics = Topics()
        self.app = create_app(world.vault, self.topics)
        self.ids = {}

    def client(self, **headers):
        return TestClient(self.app, base_url=HOST, headers=headers, raise_server_exceptions=True)

    def person(self, name, role="archivist"):
        user, key = self.world.vault.people.add(name, role)
        self.ids[name] = user.id
        return self.client(authorization=f"Bearer {key}")

    def witness(self):
        self.world.vault.monitor.tick()


@pytest.fixture
def api(world):
    return Api(world)


def add(client, data=b"hello", name="note.txt", path="/api/assets", **fields):
    response = client.post(path, files={"file": (name, data)}, data=fields)
    assert response.status_code == 201, response.text
    return response.json()["id"]


# --- signing in -----------------------------------------------------------------------------------------


def test_everything_but_the_front_door_needs_a_sign_in(api):
    anonymous = api.client()
    open_routes = {"/api/about", "/healthz", "/api/openapi.json"}
    paths = api.app.openapi()["paths"]
    assert len(paths) > 30
    for path, methods in paths.items():
        for method in methods:
            if (
                path in open_routes
                or path.startswith("/api/session")
                or (method, path) == ("post", "/api/requests")
            ):
                continue
            url = path.replace("{number}", "1").replace("{seq}", "0")
            response = anonymous.request(method.upper(), url, json={} if method != "get" else None)
            assert response.status_code == 401, (method, path, response.status_code)


def test_a_browser_swaps_a_key_for_a_cookie_scripts_cannot_read(api):
    _, key = api.world.vault.people.add("Ada", "archivist")
    browser = api.client(origin=HOST)
    browser.base_url = HOST.replace("http:", "https:")
    browser.headers["origin"] = str(browser.base_url)
    assert browser.get("/api/me").status_code == 401
    response = browser.post("/api/session", json={"key": f"  {key} "})
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Ada"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
    assert key not in response.text + cookie

    assert browser.get("/api/me").json()["role"] == "archivist"
    assert browser.delete("/api/session").status_code == 200
    assert browser.get("/api/me").status_code == 401
    assert browser.post("/api/session", json={"key": key + "x"}).status_code == 401


def test_another_website_cannot_use_a_signed_in_browser(api):
    _, key = api.world.vault.people.add("Ada", "archivist")
    _, token = api.world.vault.people.sign_in(key)
    upload = {"files": {"file": ("a.txt", b"a")}}
    for headers, expected in (
        ({"origin": "https://elsewhere.example"}, 403),
        ({"origin": "null"}, 403),
        ({"sec-fetch-site": "cross-site"}, 403),
        ({"sec-fetch-site": "same-site"}, 403),
        ({}, 403),
        ({"origin": HOST}, 201),
        ({"sec-fetch-site": "same-origin"}, 201),
    ):
        browser = api.client(cookie=f"{COOKIE}={token}", **headers)
        assert browser.post("/api/assets", **upload).status_code == expected, headers
    intruder = api.client(origin="https://elsewhere.example")
    assert intruder.post("/api/session", json={"key": "dap_x"}).status_code == 403


def test_the_demo_door_is_closed_unless_this_is_a_demo(api):
    visitor = api.client(origin=HOST)
    api.world.vault.people.add("Demo curator", "admin")
    assert visitor.post("/api/session/demo").status_code == 404
    api.world.vault.settings.demo = True
    assert visitor.post("/api/session/demo").json()["name"] == "Demo curator"


def test_visitors_of_a_public_demo_see_everything_and_change_nothing(api):
    vault = api.world.vault
    vault.settings.demo = vault.settings.demo_read_only = True
    vault.settings.secure_cookies = False  # These requests are plain HTTP.
    seed(vault, SAMPLES)
    visitor = api.client(origin=HOST)
    assert visitor.post("/api/session/demo").json()["role"] == "reader"
    assert visitor.get("/api/me").json()["faults"] is False
    assert visitor.get("/api/stream").status_code == 204
    # Another copy of the same archive knows this visitor too, and one leaving does not sign out the others.
    other = api.client(origin=HOST, cookie=f"{COOKIE}=Visitor")
    assert other.delete("/api/session").status_code == 200
    assert visitor.get("/api/me").status_code == 200
    shown = visitor.get("/api/assets").json()["items"]
    assert len(shown) == 6
    for asset in shown:
        assert visitor.get(f"/api/assets/{asset['id']}/versions/1/content").status_code == 200
    changing = [
        (method.upper(), path.format_map(defaultdict(lambda: "x", asset_id=shown[0]["id"], number=1)))
        for path, methods in api.app.openapi()["paths"].items()
        for method in methods
        if method != "get"
    ]
    tried = [
        (method, path)
        for method, path in changing
        if not path.startswith("/api/session") and path != "/api/requests"
    ]
    assert len(tried) > 10
    before = visitor.get("/api/ledger/checkpoint").json()
    for method, path in tried:
        # Anyone may have the copies looked at, or ask what a question means. That only reads.
        expected = 200 if path.endswith("/verify") or path == "/api/ask" else 403
        body = {"question": "photos", "today": "2026-12-29"} if path == "/api/ask" else None
        assert visitor.request(method, path, json=body).status_code == expected, (method, path)
    assert visitor.get("/api/ledger/checkpoint").json() == before


def test_a_public_demo_does_not_let_visitors_in_as_the_admin_of_older_data(api):
    api.world.vault.people.add("Demo curator", "admin")
    api.world.vault.settings.demo = api.world.vault.settings.demo_read_only = True
    assert api.client(origin=HOST).post("/api/session/demo").status_code == 404


def test_the_name_of_the_visitors_opens_nothing_but_a_public_demo(api):
    api.world.vault.people.add("Visitor", "reader")
    api.world.vault.settings.demo = True
    assert api.client(cookie=f"{COOKIE}=Visitor").get("/api/me").status_code == 401


def test_people_are_managed_by_admins_only(api):
    root, ada, rae = api.person("Root", "admin"), api.person("Ada"), api.person("Rae", "reader")
    assert ada.post("/api/people", json={"name": "Eve", "role": "admin"}).status_code == 403
    added = root.post("/api/people", json={"name": "Grace", "role": "reader"})
    assert added.status_code == 201 and added.json()["key"].startswith("dap_")
    assert root.post("/api/people", json={"name": "Grace", "role": "reader"}).status_code == 422
    assert root.post("/api/people", json={"name": "X", "role": "owner"}).status_code == 422
    grace = api.client(authorization=f"Bearer {added.json()['key']}")
    assert grace.get("/api/me").json()["name"] == "Grace"

    assert {"role", "active"} <= root.get("/api/people").json()[0].keys()
    assert all(person.keys() == {"id", "name"} for person in ada.get("/api/people").json())
    assert rae.get("/api/people").json() == []
    assert "key" not in root.get("/api/people").text

    new_key = root.post(f"/api/people/{added.json()['id']}/key").json()["key"]
    assert grace.get("/api/me").status_code == 401
    grace = api.client(authorization=f"Bearer {new_key}")
    assert grace.get("/api/me").status_code == 200
    assert root.patch(f"/api/people/{added.json()['id']}", json={"active": False}).status_code == 200
    assert grace.get("/api/me").status_code == 401
    assert root.patch(f"/api/people/{api.ids['Root']}", json={"active": False}).status_code == 422


# --- assets ---------------------------------------------------------------------------------------------


def test_upload_find_open_and_download(api):
    ada = api.person("Ada")
    body = "Überfahrt, 1911\n".encode()
    asset = add(ada, body, "Überfahrt 1911.txt", title="Crossing log", source="Harbour office", note="Scan")
    listed = ada.get("/api/assets", params={"q": "crossing"}).json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == asset
    assert listed["items"][0]["health"] == {"state": "safe", "good": 3, "k": 1, "n": 3}
    assert ada.get("/api/assets", params={"q": "nothing like it"}).json()["total"] == 0

    detail = ada.get(f"/api/assets/{asset}").json()
    version = detail["versions"][0]
    assert version["filename"] == "Überfahrt 1911.txt" and version["source"] == "Harbour office"
    assert version["created_by"] == "Ada" and detail["can_manage"]
    assert len({copy["node"] for copy in version["copies"]}) == 3

    content = ada.get(f"/api/assets/{asset}/versions/1/content")
    assert content.content == body
    assert content.headers["x-content-sha256"] == hashlib.sha256(body).hexdigest()
    assert content.headers["x-served-from"] in {copy["node"] for copy in version["copies"]}

    manifest = ada.get(f"/api/assets/{asset}/versions/1/manifest").content
    assert hashlib.sha256(manifest).hexdigest() == version["manifest_sha256"]


def test_stored_files_can_never_act_as_part_of_the_site(api):
    ada = api.person("Ada")
    asset = add(ada, b"<script>alert(1)</script>", 'page"; filename="x.html')
    for path in ("content", "manifest"):
        headers = ada.get(f"/api/assets/{asset}/versions/1/{path}").headers
        assert headers["content-security-policy"].startswith("sandbox")
        assert headers["x-content-type-options"] == "nosniff"
    content = ada.get(f"/api/assets/{asset}/versions/1/content").headers
    assert content["content-type"] == "application/octet-stream"
    assert content["content-disposition"].startswith("attachment; filename")
    assert "x.html" not in content["content-disposition"].partition("filename*=")[0]


def test_versions_keep_their_originals(api):
    ada = api.person("Ada")
    asset = add(ada, b"first draft", "draft.txt")
    add(ada, b"second draft", "draft.txt", path=f"/api/assets/{asset}/versions", note="Fixed the ending")
    detail = ada.get(f"/api/assets/{asset}").json()
    assert [version["number"] for version in detail["versions"]] == [2, 1]
    assert ada.get(f"/api/assets/{asset}/versions/1/content").content == b"first draft"
    assert ada.get(f"/api/assets/{asset}/versions/2/content").content == b"second draft"
    assert ada.get(f"/api/assets/{asset}/versions/3/content").status_code == 404
    same = ada.post(f"/api/assets/{asset}/versions", files={"file": ("draft.txt", b"second draft")})
    assert same.status_code == 422 and "identical" in same.json()["detail"]


@pytest.mark.parametrize(
    ("files", "fields", "message"),
    [
        ({}, {"title": "No file"}, "Choose a file"),
        ({"file": ("empty.txt", b"")}, {}, "empty"),
        ({"file": ("a.txt", b"a")}, {"sha256": "0" * 64}, "does not match"),
        ({"file": ("a.txt", b"a")}, {"sha256": "nonsense"}, "not a SHA-256"),
        ({"file": ("a.txt", b"a")}, {"policy": "copies-99"}, "unknown storage policy"),
        ({"file": ("a.txt", b"a")}, {"related": "{"}, "related assets"),
        ({"file": ("a.txt", b"a")}, {"related": '[{"asset": "0000-0000-0000-0000"}]'}, "no asset"),
    ],
)
def test_bad_uploads_are_refused_with_a_reason(api, files, fields, message):
    ada = api.person("Ada")
    response = ada.post("/api/assets", files=files or None, data=fields)
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert ada.get("/api/assets").json()["total"] == 0


def test_an_upload_stops_once_it_is_too_large(api):
    ada = api.person("Ada")
    guard = next(layer for layer in api.app.user_middleware if "max_upload" in layer.kwargs)
    guard.kwargs["max_upload"] = 1 << 20

    sent = 0

    def endless():
        nonlocal sent
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="big"\r\n\r\n'
        for _ in range(64):
            sent += 1 << 18
            yield bytes(1 << 18)

    headers = {"content-type": "multipart/form-data; boundary=b"}
    response = ada.post("/api/assets", content=endless(), headers=headers)
    assert response.status_code == 413 and "1 MB" in response.json()["detail"]
    long_key = api.client(origin=HOST).post("/api/session", content=b"x" * 100_000)
    assert long_key.status_code == 413


def test_nothing_more_is_read_once_an_upload_is_too_large():
    asked = 0

    async def receive():
        nonlocal asked
        asked += 1
        return {"type": "http.request", "body": bytes(SMALL_BODY), "more_body": True}

    async def swallow_everything(_scope, receive, _send):
        while True:
            await receive()

    guard = Guard(swallow_everything, max_upload=4 * SMALL_BODY, after_change=lambda: None)
    scope = {"type": "http", "method": "POST", "path": "/api/assets"}
    with pytest.raises(HTTPException) as refusal:
        asyncio.run(guard(scope, receive, None))
    assert refusal.value.status_code == 413 and asked == 6


def test_private_means_indistinguishable_from_absent(api):
    ada, eve, rae = api.person("Ada"), api.person("Eve"), api.person("Rae", "reader")
    asset = add(ada, b"secret", "private.txt")
    missing = "0000-0000-0000-0000"
    for method, path in (
        ("GET", ""),
        ("GET", "/history"),
        ("GET", "/report"),
        ("GET", "/capsule"),
        ("GET", "/versions/1/content"),
        ("GET", "/versions/1/manifest"),
        ("GET", "/versions/1/sbom"),
        ("GET", "/versions/1/rebuilds"),
        ("GET", "/compare?old=1&new=1"),
        ("POST", "/versions/1/rebuilds"),
        ("POST", "/versions/1/verify"),
        ("POST", "/versions/1/repair"),
        ("POST", "/withdraw"),
        ("PUT", f"/readers/{api.ids['Eve']}"),
    ):
        real = eve.request(method, f"/api/assets/{asset}{path}")
        absent = eve.request(method, f"/api/assets/{missing}{path}")
        assert real.status_code == absent.status_code == 404, path
        assert real.content == absent.content, path
    assert eve.get("/api/assets").json() == {"total": 0, "items": []}

    assert rae.post("/api/assets", files={"file": ("a", b"a")}).status_code == 403
    assert ada.put(f"/api/assets/{asset}/readers/{api.ids['Rae']}").status_code == 204
    detail = rae.get(f"/api/assets/{asset}").json()
    assert not detail["can_manage"] and detail["shared_with"] == []
    assert rae.get(f"/api/assets/{asset}/versions/1/content").content == b"secret"
    assert rae.post(f"/api/assets/{asset}/versions/1/verify").status_code == 200
    assert rae.post(f"/api/assets/{asset}/withdraw").status_code == 403
    assert ada.delete(f"/api/assets/{asset}/readers/{api.ids['Rae']}").status_code == 200
    assert rae.get(f"/api/assets/{asset}").status_code == 404


def test_withdrawal_ends_access_to_content_but_not_to_the_record(api):
    ada = api.person("Ada")
    asset = add(ada, b"regretted", "embarrassing name.txt", title="Embarrassing title")
    assert ada.post(f"/api/assets/{asset}/withdraw").json() == {"recorded": True}
    assert ada.get(f"/api/assets/{asset}/versions/1/content").status_code == 410
    assert ada.get(f"/api/assets/{asset}/capsule").status_code == 410
    detail = ada.get(f"/api/assets/{asset}")
    assert detail.json()["withdrawn_at"] and "mbarrassing" not in detail.text
    assert "mbarrassing" not in ada.get(f"/api/assets/{asset}/history").text
    assert ada.get("/api/assets").json()["total"] == 0
    assert ada.get("/api/assets", params={"withdrawn": True}).json()["total"] == 1


def test_sharing_one_asset_reveals_nothing_about_others(api):
    ada, ben, cy = api.person("Ada"), api.person("Ben"), api.person("Cy", "reader")
    private = add(ada, b"b", "b.txt")
    links = json.dumps([{"asset": private, "relation": "companion"}])
    shared = add(ada, b"a", "a.txt", related=links)
    for name in ("Ben", "Cy"):
        assert ada.put(f"/api/assets/{shared}/readers/{api.ids[name]}").status_code == 204
    assert ada.get(f"/api/assets/{shared}").json()["versions"][0]["related"]
    assert ben.get(f"/api/assets/{shared}").json()["versions"][0]["related"] == []

    api.witness()
    assert cy.get(f"/api/assets/{shared}/capsule").status_code == 200
    pages = [f"/api/assets/{shared}/history", "/api/ledger", f"/api/assets/{shared}"]
    assert not any(api.ids["Cy"] in ben.get(page).text for page in pages)
    assert any(event["type"] == "access.granted" for event in ada.get(pages[0]).json())
    sealed = [entry for entry in ben.get("/api/ledger").json()["entries"] if entry["entry"] is None]
    assert sealed, "their hashes stay, so that Ben can still check the history"
    assert "given to another person" not in ben.get(f"/api/assets/{shared}/report").text


def test_the_map_shows_every_piece_of_what_a_person_may_see_and_nothing_else(api):
    ada, eve = api.person("Ada"), api.person("Eve")
    asset = add(ada, b"one", "one.txt", title="Plans", policy="coded-3-5")
    add(ada, b"two", "two.txt", path=f"/api/assets/{asset}/versions")
    gone = add(ada, b"gone", "gone.txt")
    ada.post(f"/api/assets/{gone}/withdraw")
    damaged = ada.get(f"/api/assets/{asset}").json()["versions"][0]["copies"][0]
    api.world.fault(damaged["node"], "corrupt", damaged["sha256"])
    ada.post(f"/api/assets/{asset}/versions/2/verify")

    answer = ada.get("/api/placement").json()
    (item,) = answer["items"]
    assert (answer["total"], item["id"], item["title"]) == (1, asset, "Plans")
    assert [(version["number"], version["k"]) for version in item["versions"]] == [(2, 3), (1, 3)]
    for version in item["versions"]:
        assert sorted(piece["node"] for piece in version["pieces"]) == sorted(api.world.names)
    broken = [piece["node"] for piece in item["versions"][0]["pieces"] if not piece["intact"]]
    assert broken == [damaged["node"]]
    assert eve.get("/api/placement").json() == {"total": 0, "missing": 0, "items": []}


def test_a_second_owner_cannot_tell_that_the_file_was_here_before(api):
    ada, ben = api.person("Ada"), api.person("Ben")
    # On all five nodes, so that the copy on the one that goes away cannot be put anywhere else.
    first = add(ada, b"common knowledge" * 99, policy="copies-5")
    api.witness()
    away = ada.get(f"/api/assets/{first}").json()["versions"][0]["copies"][0]["node"]
    api.world.fault(away, "offline")
    api.world.vault.monitor.poll_nodes()
    second = ben.get(f"/api/assets/{add(ben, b'common knowledge' * 99, policy='copies-5')}").json()[
        "versions"
    ][0]
    checked = {copy["node"]: copy["checked_at"] for copy in second["copies"]}
    assert checked.pop(away) is None and all(at >= second["created_at"] for at in checked.values() if at)


def test_the_live_stream_ends_with_the_right_to_listen(api):
    api.person("Ada")
    _, key = api.world.vault.people.add("Ben", "reader")
    ben = api.client(authorization=f"Bearer {key}")
    received = []
    listening = threading.Thread(target=lambda: received.append(ben.get("/api/stream").text))
    listening.start()
    while not api.topics._listeners:
        listening.join(0.01)
    api.topics.announce("assets")
    user = api.world.vault.people.by_key(key)
    api.world.vault.people.set_active(user.id, False, actor="vault")
    api.topics.announce("nodes")
    listening.join(10)
    assert not listening.is_alive() and "hello" in received[0] and "nodes" not in received[0]


def test_a_slow_browser_does_not_build_up_a_backlog():
    async def listen():
        topics = Topics()
        stream = topics.listen(pause=5)
        assert await anext(stream) == ["hello"]
        for _ in range(1000):
            topics.announce("assets")
        topics.announce("nodes")
        await asyncio.sleep(0.05)
        assert await anext(stream) == ["assets", "nodes"]
        await stream.aclose()
        assert not topics._listeners

    asyncio.run(listen())


# --- damage and recovery --------------------------------------------------------------------------------


def test_a_drill_is_detected_and_repaired_through_the_api(api):
    root = api.person("Root", "admin")
    asset = add(root, b"precious" * 1000, "precious.bin")
    node = root.get(f"/api/assets/{asset}").json()["versions"][0]["copies"][0]["node"]
    drill = {"action": "corrupt", "asset": asset, "version": 1}
    assert root.post(f"/api/nodes/{node}/drill", json=drill).status_code == 204

    findings = root.post(f"/api/assets/{asset}/versions/1/verify").json()["findings"]
    bad = [finding for finding in findings if finding["outcome"] != "intact"]
    assert [(f["node"], f["outcome"]) for f in bad] == [(node, "corrupt")]
    assert bad[0]["actual"] != bad[0]["expected"] and len(bad[0]["actual"]) == 64
    shown = {copy["node"]: copy for copy in root.get(f"/api/assets/{asset}").json()["versions"][0]["copies"]}
    assert shown[node]["state"] == "corrupt" and shown[node]["found_sha256"] == bad[0]["actual"]
    health = root.get("/api/assets").json()["items"][0]["health"]
    assert health["state"] == "weakened" and health["good"] == 2
    assert root.get(f"/api/assets/{asset}/versions/1/content").content == b"precious" * 1000

    repaired = root.post(f"/api/assets/{asset}/versions/1/repair").json()
    assert [item["node"] for item in repaired["restored"]] == [node]
    assert root.get("/api/assets").json()["items"][0]["health"]["state"] == "safe"
    kinds = [event["type"] for event in root.get(f"/api/assets/{asset}/history").json()]
    assert kinds[:3] == ["fragment.repaired", "fragment.damaged", "drill.run"]


def test_drills_need_an_admin_and_a_vault_that_allows_them(api):
    root, ada = api.person("Root", "admin"), api.person("Ada")
    assert ada.post("/api/nodes/node-1/drill", json={"action": "offline"}).status_code == 403
    assert root.post("/api/nodes/node-9/drill", json={"action": "offline"}).status_code == 404
    assert root.post("/api/nodes/node-1/drill", json={"action": "corrupt"}).status_code == 422
    assert root.post("/api/nodes/node-1/drill", json={"action": "offline"}).status_code == 204
    assert [node["up"] for node in root.get("/api/nodes").json()] == [False, True, True, True, True]
    assert root.post("/api/nodes/node-1/drill", json={"action": "online"}).status_code == 204
    assert all(node["up"] for node in root.get("/api/nodes").json())
    api.world.vault.settings.allow_faults = False
    assert root.post("/api/nodes/node-1/drill", json={"action": "offline"}).status_code == 404


def test_the_vault_says_when_it_cannot_serve(api):
    root = api.person("Root", "admin")
    asset = add(root, b"unlucky", "unlucky.txt")
    for copy in root.get(f"/api/assets/{asset}").json()["versions"][0]["copies"]:
        root.post(f"/api/nodes/{copy['node']}/drill", json={"action": "offline"})
    response = root.get(f"/api/assets/{asset}/versions/1/content")
    assert response.status_code == 503 and "0 of the 1 fragments" in response.json()["detail"]
    assert root.post("/api/assets", files={"file": ("b.txt", b"bb")}).status_code in {201, 503}
    overview = root.get("/api/overview").json()
    assert overview["states"]["unreadable"] >= 1 and overview["nodes_up"] == 2


def test_a_drill_cannot_put_free_text_in_the_permanent_record(api):
    root = api.person("Root", "admin")
    drill = {"action": "offline", "asset": "Margaret's medical file"}
    assert root.post("/api/nodes/node-1/drill", json=drill).status_code == 422
    assert all(node["up"] for node in root.get("/api/nodes").json())


# --- evidence -------------------------------------------------------------------------------------------


def test_a_reader_can_check_the_ledger_without_seeing_what_is_private(api):
    ada, eve = api.person("Ada"), api.person("Eve")
    mine = add(eve, b"eve's own", "eve.txt")
    hidden = add(ada, b"not for eve", "ada.txt")
    api.witness()

    page = eve.get("/api/ledger", params={"limit": 200}).json()
    assert hidden not in json.dumps(page) and mine in json.dumps(page)
    sealed = [entry for entry in page["entries"] if entry["entry"] is None]
    assert sealed and all(entry.keys() == {"seq", "leaf", "entry"} for entry in sealed)
    assert not any(entry.get("type", "").startswith("person.") for entry in page["entries"])

    trust = eve.get("/api/ledger/checkpoint").json()
    checkpoint = Checkpoint.parse(trust["checkpoint"])
    assert Verifier.parse(trust["vault_key"]).verify(checkpoint)
    assert sum(Verifier.parse(key).verify(checkpoint) for key in trust["node_keys"]) >= trust["quorum"]
    for entry in page["entries"]:
        if entry["entry"]:
            assert merkle.leaf_hash(entry["entry"].encode()).hex() == entry["leaf"]
        if entry["seq"] < checkpoint.size:
            proof = eve.get(f"/api/ledger/{entry['seq']}/proof").json()
            assert merkle.verify_inclusion(
                bytes.fromhex(entry["leaf"]),
                entry["seq"],
                proof["size"],
                [bytes.fromhex(item) for item in proof["proof"]],
                Checkpoint.parse(proof["checkpoint"]).root,
            )
    # Someone who holds an older checkpoint can ask for a proof that fits it.
    older = eve.get("/api/ledger/1/proof", params={"size": 3}).json()
    root = merkle.root([bytes.fromhex(entry["leaf"]) for entry in reversed(page["entries"])][:3])
    path = [bytes.fromhex(item) for item in older["proof"]]
    assert merkle.verify_inclusion(bytes.fromhex(older["leaf"]), 1, 3, path, root)
    for seq, size in ((3, 3), (1, checkpoint.size + 1), (1, -1)):
        assert eve.get(f"/api/ledger/{seq}/proof", params={"size": size}).status_code == 404


def test_a_remembered_checkpoint_can_be_compared_with_a_later_one(api):
    ada = api.person("Ada")
    api.witness()
    earlier = Checkpoint.parse(ada.get("/api/ledger/checkpoint").json()["checkpoint"])
    add(ada)
    api.witness()
    answer = ada.get("/api/ledger/consistency", params={"since": earlier.size}).json()
    later = Checkpoint.parse(answer["checkpoint"])
    assert later.size > earlier.size
    proof = [bytes.fromhex(item) for item in answer["proof"]]
    assert merkle.verify_consistency(earlier.size, later.size, earlier.root, later.root, proof)
    assert ada.get("/api/ledger/consistency", params={"since": later.size + 1}).status_code == 409


def unpack(response, folder):
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        archive.extractall(folder)
    (root,) = folder.iterdir()
    return root


def run_verifier(root, *arguments):
    # -S and -I: no installed packages and nothing from the surrounding environment.
    command = [sys.executable, "-I", "-S", str(root / "verify.py"), *arguments]
    return subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)


def test_a_capsule_proves_itself_without_this_software(api, tmp_path):
    ada = api.person("Ada")
    asset = add(ada, b"version one", 'what: is "this"?.txt', title="Odd names")
    add(ada, b"version two", "100% done.txt", path=f"/api/assets/{asset}/versions")
    api.witness()
    root = unpack(ada.get(f"/api/assets/{asset}/capsule"), tmp_path / "out")
    assert (root / "bagit.txt").read_text().startswith("BagIt-Version: 1.0")
    assert (root / "data/v1").is_dir() and "Odd names" in (root / "report.html").read_text("utf-8")

    result = run_verifier(root)
    assert result.returncode == 0, result.stdout + result.stderr
    key = api.world.vault.ledger.signer.verifier
    assert run_verifier(root, "--vault-key", str(key)).returncode == 0
    assert run_verifier(root, "--vault-key", str(key)[:-4] + "AAA=").returncode == 1
    # The same check, run with a verifier that did not come in the capsule.
    elsewhere = tmp_path / "trusted"
    elsewhere.mkdir()
    shutil.copy(Path(verify_capsule.__file__), elsewhere / "verify.py")
    assert run_verifier(elsewhere, str(root), "--vault-key", str(key)).returncode == 0
    api.witness()
    assert ada.get(f"/api/assets/{asset}/history").json()[0]["type"] == "capsule.exported"


def rewrite_listings(root):
    """What a careful forger would do after changing a file."""
    for name in ("manifest-sha256.txt", "tagmanifest-sha256.txt"):
        lines = []
        for line in (root / name).read_text("utf-8").splitlines():
            relative = line.split(maxsplit=1)[1]
            if not (root / relative.replace("%25", "%")).exists():
                continue
            digest = hashlib.sha256((root / relative.replace("%25", "%")).read_bytes()).hexdigest()
            lines.append(f"{digest}  {relative}\n")
        (root / name).write_bytes("".join(lines).encode())


def test_the_capsule_verifier_notices_every_kind_of_tampering(api, tmp_path):
    ada = api.person("Ada")
    asset = add(ada, b"the true account", "account.txt")
    api.witness()
    bundle = ada.get(f"/api/assets/{asset}/capsule")

    def tampered(number, change, *, relist=True):
        root = unpack(bundle, tmp_path / str(number))
        change(root)
        if relist:
            rewrite_listings(root)
        return run_verifier(root)

    def replace(path, old, new):
        def change(root):
            data = (root / path).read_bytes()
            assert old in data
            (root / path).write_bytes(data.replace(old, new, 1))

        return change

    changes = [
        replace("data/v1/account.txt", b"true", b"fake"),
        replace("proof/v1/manifest.json", b"account.txt", b"another.txt"),
        replace("proof/v1/ledger-entry.json", b'"version":1', b'"version":2'),
        replace("proof/v1/inclusion.json", b'"index": ', b'"index": 1'),
        replace("proof/checkpoint.txt", b"/ledger\n", b"/ledgex\n"),
        replace("proof/contents.txt", b"1 versions", b"2 versions"),
        replace("report.html", b"account.txt", b"a forgery.txt"),
        # Everything that remains is genuine. What is missing is the proof.
        lambda root: shutil.rmtree(root / "proof/v1"),
        lambda root: (root / "proof/v1/inclusion.json").unlink(),
        lambda root: shutil.copytree(root / "data/v1", root / "data/v2"),
    ]
    for number, change in enumerate(changes):
        result = tampered(number, change)
        assert result.returncode == 1 and "FAIL" in result.stdout, (number, result.stdout, result.stderr)
    extra = tampered(90, lambda root: (root / "data/v1/extra.txt").write_bytes(b"x"), relist=False)
    assert extra.returncode == 1 and "not in the signed list" in extra.stdout
    plain = tampered(91, changes[0], relist=False)
    assert plain.returncode == 1
    emptied = tampered(92, lambda root: (root / "tagmanifest-sha256.txt").write_bytes(b""), relist=False)
    assert emptied.returncode == 1

    def link(root):
        (root / "data/v1/more").symlink_to(tmp_path, target_is_directory=True)

    try:
        linked = tampered(93, link, relist=False)
    except OSError:
        return  # Windows lets only some accounts make links.
    assert linked.returncode == 1 and "is a link" in linked.stdout


def test_a_capsule_made_after_nodes_were_retired_still_checks_out(api, tmp_path):
    """Two of three signatures are enough now. The checker must not count the nodes that have left."""
    world = api.world
    ada = world.person()
    asset_id, _ = world.add(ada, b"kept")
    world.vault.monitor.tick()
    vault = world.open("vault", names=world.names[:3])
    vault.monitor.poll_nodes()
    world.fault("node-3", "offline")
    vault.monitor.tick()
    capsule = tmp_path / "capsule.zip"
    with vault.db.read() as session:
        build(vault, vault.archive.get(session, ada, asset_id), ada, capsule, tmp_path)
    with zipfile.ZipFile(capsule) as bag:
        bag.extractall(tmp_path / "out")
    result = run_verifier(tmp_path / "out" / asset_id)
    assert result.returncode == 0 and "2 of 3 storage nodes" in result.stdout, result.stdout
    assert len(vault.ledger.witness_keys()) == 3


def test_a_capsule_waits_for_witnesses(api):
    root = api.person("Root", "admin")
    api.witness()
    for name in ("node-1", "node-2", "node-3"):
        api.world.fault(name, "offline")
    api.world.vault.monitor.poll_nodes()
    response = root.post("/api/assets", files={"file": ("a.txt", b"a")})
    assert response.status_code == 201, "copies may be degraded, but two are enough to accept a file"
    assert root.get(f"/api/assets/{response.json()['id']}/capsule").status_code == 409


def test_the_report_escapes_what_people_typed(api):
    ada = api.person("Ada")
    asset = add(ada, b"x", "<b>.txt", title="<img src=x onerror=alert(1)>", source="<script>")
    page = ada.get(f"/api/assets/{asset}/report")
    assert page.status_code == 200
    assert "<img" not in page.text and "<script" not in page.text and "&lt;b&gt;" in page.text
    assert "sandbox" in page.headers["content-security-policy"]


def test_manifests_are_canonical_and_mention_no_access_keys(api):
    ada = api.person("Ada")
    raw = ada.get(f"/api/assets/{add(ada)}/versions/1/manifest").content
    assert canonical.encode(canonical.decode(raw)) == raw
    assert b"dap_" not in raw


def test_software_exports(api):
    ada = api.person("Ada")
    plain = add(ada)
    assert ada.get(f"/api/assets/{plain}/versions/1/sbom").status_code == 404
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("tool/requirements.txt", "requests==2.32.0\n")
    asset = add(ada, buffer.getvalue(), "tool.zip")
    bom = ada.get(f"/api/assets/{asset}/versions/1/sbom")
    assert bom.json()["components"][0]["purl"] == "pkg:pypi/requests@2.32.0"
    assert ".cdx.json" in bom.headers["content-disposition"]
    refused = ada.get(f"/api/assets/{asset}/versions/1/containerfile")
    assert refused.status_code == 404 and "rebuild" in refused.json()["detail"]


# --- the console ----------------------------------------------------------------------------------------


def test_the_console_is_served_without_hiding_the_api_or_the_disk(api, tmp_path):
    site = tmp_path / "site"
    (site / "assets").mkdir(parents=True)
    (site / "index.html").write_text("<title>console</title>")
    (site / "assets/app-1234.js").write_text("1")
    (tmp_path / "secret.txt").write_text("secret")
    api.world.vault.settings.web_root = site
    browser = TestClient(create_app(api.world.vault, Topics()), base_url=HOST)
    page = browser.get("/assets-of-mine/42")
    assert "console" in page.text and "script-src" not in page.headers["content-security-policy"]
    assert page.headers["content-security-policy"].startswith("default-src 'self'")
    assert "immutable" in browser.get("/assets/app-1234.js").headers["cache-control"]
    assert browser.get("/api/nothing").status_code == 404
    for name in ("open-locked-file.html", "open-locked-file.HTML"):
        lost = browser.get(f"/{name}")
        assert lost.status_code == 404 and "console" not in lost.text, "or people would save the wrong page"
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%5csecret.txt", "/assets/..%2f..%2fsecret.txt"):
        assert "secret" not in browser.get(path).text, path


def test_the_console_never_looks_outside_its_folder(api, tmp_path, monkeypatch):
    """On Windows, only asking whether \\\\server\\share exists already contacts that server."""
    (tmp_path / "index.html").write_text("console")
    api.world.vault.settings.web_root = tmp_path
    browser = TestClient(create_app(api.world.vault, Topics()), base_url=HOST)
    looked_up, real = [], Path.resolve

    def resolve(path, *args, **options):
        looked_up.append(str(path))
        return real(path, *args, **options)

    monkeypatch.setattr(Path, "resolve", resolve)
    for rest in (
        "//server/share/x",
        "/%5c%5cserver%5cshare%5cx",
        "/C:/Windows/win.ini",
        "/a/../../b",
        "/x:y",
    ):
        assert browser.get(f"{HOST}{rest}").text == "console", rest
    assert not any("server" in path or "win.ini" in path or "x:y" in path for path in looked_up), looked_up


def test_only_admins_see_the_recovery_kit_and_its_key_is_shown_once(api):
    root, ada = api.person("Root", "admin"), api.person("Ada")
    for method, path, body in (
        ("get", "/api/recovery", {}),
        ("post", "/api/recovery/key", {}),
        ("post", "/api/recovery/key/confirm", {"json": {"recipient": "age1"}}),
        ("get", "/api/recovery/kit", {}),
    ):
        assert getattr(ada, method)(path, **body).status_code == 403
    assert root.get("/api/recovery").json()["recipient"] is None
    assert root.get("/api/recovery/kit").status_code == 404
    made = root.post("/api/recovery/key").json()
    assert made["enough"] and made["key"].startswith("AGE-SECRET-KEY-1")
    assert made["key"] not in root.get("/api/recovery").text
    download = root.get("/api/recovery/kit")
    assert download.content.startswith(b"age-encryption.org/v1\n")
    assert "attachment" in download.headers["content-disposition"]
    kit = open_kit(download.content, made["key"])
    # Two people who join in the same millisecond can come in any order.
    assert {person["name"] for person in kit["people"]} == {"Root", "Ada"}


def test_a_recovery_key_counts_once_somebody_has_it(api):
    root = api.person("Root", "admin")
    first = root.post("/api/recovery/key").json()
    assert first["recipient"] is None and first["waiting"] == key_from(first["key"]).recipient
    newer = root.post("/api/recovery/key").json()["key"]
    # Whoever wants to confirm it can try it first.
    waiting = root.get("/api/recovery/kit", params={"recipient": key_from(newer).recipient})
    assert open_kit(waiting.content, newer)
    assert root.get("/api/recovery/kit", params={"recipient": first["waiting"]}).status_code == 404
    late = root.post("/api/recovery/key/confirm", json={"recipient": first["waiting"]})
    assert late.status_code == 409 and "Throw this one away" in late.json()["detail"]
    now = root.post("/api/recovery/key/confirm", json={"recipient": key_from(newer).recipient}).json()
    assert now["recipient"] == key_from(newer).recipient and now["waiting"] is None


def test_taking_something_away_is_on_record_at_once(api):
    """Otherwise a recovery would give it back."""
    root, ada = api.person("Root", "admin"), api.person("Ada")
    api.person("Eve", "reader")
    api.witness()
    asset, ledger = add(ada), api.world.vault.ledger
    ada.put(f"/api/assets/{asset}/readers/{api.ids['Eve']}")
    for act in (
        lambda: ada.delete(f"/api/assets/{asset}/readers/{api.ids['Eve']}"),
        lambda: root.post(f"/api/people/{api.ids['Eve']}/key"),
        lambda: root.patch(f"/api/people/{api.ids['Eve']}", json={"active": False}),
    ):
        assert act().json()["recorded"] is True
        assert ledger.witnessed_head().size == ledger.size()
    for name in api.world.names[:3]:
        api.world.fault(name, "offline")
    assert root.patch(f"/api/people/{api.ids['Ada']}", json={"active": False}).json()["recorded"] is False


def test_a_slow_node_does_not_cost_anyone_their_new_key(api, monkeypatch):
    """It is shown once, and the old one has stopped working already."""
    root = api.person("Root", "admin")
    api.person("Ada")
    go_on, ledger = threading.Event(), api.world.vault.ledger
    monkeypatch.setattr(type(ledger).publish_soon, "__defaults__", (0.2,))

    def stuck():
        go_on.wait(30)
        raise OSError("gone")

    monkeypatch.setattr(ledger, "publish", stuck)
    for _ in range(2):
        started = time.monotonic()
        answer = root.post(f"/api/people/{api.ids['Ada']}/key").json()
        assert time.monotonic() - started < 10
        assert answer["recorded"] is False
        assert api.world.vault.people.by_key(answer["key"]).name == "Ada"
        go_on.set()


def test_a_new_key_comes_with_its_own_name(api, monkeypatch):
    """Someone else makes another one before the answer is written."""
    root, kits = api.person("Root", "admin"), api.world.vault.kits
    real = kits.new_key

    def and_another(actor):
        key = real(actor)
        real(actor)
        return key

    monkeypatch.setattr(kits, "new_key", and_another)
    made = root.post("/api/recovery/key").json()
    assert made["issued"] == key_from(made["key"]).recipient != made["waiting"]
    assert root.post("/api/recovery/key/confirm", json={"recipient": made["issued"]}).status_code == 409


def test_an_upload_is_only_taken_from_the_person_who_began_it(api):
    ada, bob = api.person("Ada"), api.person("Bob")
    for client, status in ((ada, 201), (bob, 409)):
        answer = client.post(
            "/api/assets", files={"file": ("a.txt", b"Ada's")}, headers={"x-afterlife-user": api.ids["Ada"]}
        )
        assert answer.status_code == status
    assert bob.get("/api/assets").json()["total"] == 0
    assert bob.get("/api/assets", headers={"x-afterlife-user": api.ids["Ada"]}).status_code == 409


def test_an_upload_sent_twice_arrives_once(api, monkeypatch):
    """The second time while the first is still being stored."""
    ada = api.person("Ada")
    archive, inside, go_on = api.world.vault.archive, threading.Event(), threading.Event()
    real, answers = archive.ingest, []

    def slow(*args):
        inside.set()
        go_on.wait(10)
        return real(*args)

    monkeypatch.setattr(archive, "ingest", slow)

    def send(attempt, data=b"once"):
        response = ada.post(
            "/api/assets", files={"file": ("a.txt", data)}, headers={"idempotency-key": attempt}
        )
        answers.append(response.json())

    senders = [threading.Thread(target=send, args=("one",)) for _ in range(2)]
    senders[0].start()
    assert inside.wait(10)
    senders[1].start()
    time.sleep(0.3)
    go_on.set()
    for sender in senders:
        sender.join(10)
    send("one")
    assert len({answer["id"] for answer in answers}) == 1
    assert ada.get("/api/assets").json()["total"] == 1
    # Another attempt is meant.
    send("two")
    assert ada.get("/api/assets").json()["total"] == 2


def test_an_upload_that_failed_can_be_sent_again(api, monkeypatch):
    ada, archive = api.person("Ada"), api.world.vault.archive
    again = {"files": {"file": ("a.txt", b"x")}, "headers": {"idempotency-key": "one"}}
    with monkeypatch.context() as patch:
        patch.setattr(archive, "ingest", lambda *_args: (_ for _ in ()).throw(Rejected("Not now.")))
        assert ada.post("/api/assets", **again).status_code == 422
    assert ada.post("/api/assets", **again).status_code == 201


def test_only_the_same_content_is_found_by_its_fingerprint(api):
    """A description may mention the fingerprint of a file that is not here."""
    ada, bob = api.person("Ada"), api.person("Bob")
    wanted = hashlib.sha256(b"older").hexdigest()
    add(ada, b"another", description=f"See {wanted}")
    assert ada.get(f"/api/assets?q={wanted}").json()["total"] == 1
    assert ada.get(f"/api/assets?sha256={wanted}").json()["total"] == 0
    asset = add(ada, b"older")
    add(ada, b"newer", path=f"/api/assets/{asset}/versions")
    assert [found["id"] for found in ada.get(f"/api/assets?sha256={wanted}").json()["items"]] == [asset]
    assert bob.get(f"/api/assets?sha256={wanted}").json()["total"] == 0
    assert ada.get("/api/assets?sha256=abc").status_code == 422


def test_a_node_that_was_removed_has_nothing_to_offer(api):
    ada = api.person("Ada")
    asset = add(ada, b"coded " * 100, policy="coded-3-5")
    world = api.world
    world.open("vault", names=world.names[:4])
    with world.vault.db.read() as session:
        person = session.get(User, api.ids["Ada"])
    client = Api(world).client(authorization=f"Bearer {world.vault.people.replace_key(person.id, 'vault')}")
    (item,) = client.get("/api/placement").json()["items"]
    assert item["id"] == asset
    intact = {piece["node"]: piece["intact"] for piece in item["versions"][0]["pieces"]}
    assert intact == {name: name != "node-5" for name in world.names}


def test_versions_that_a_recovery_did_not_find_are_not_passed_over(api):
    ada = api.person("Ada")
    add(ada)
    assert ada.get("/api/overview").json()["missing"] == 0
    with api.world.vault.db.write() as session:
        api.world.vault.ledger.append(session, "version.added", asset="lost", version=1)
    assert ada.get("/api/overview").json()["missing"] == 1
    assert ada.get("/api/placement").json()["missing"] == 1


def test_browsers_notice_a_new_website_even_if_its_files_look_as_old_and_as_large(api, tmp_path):
    page = tmp_path / "index.html"
    api.world.vault.settings.web_root = tmp_path
    tags = []
    for words in ("<html>one</html>", "<html>two</html>"):
        page.write_text(words)
        os.utime(page, (1_540_000_000, 1_540_000_000))
        browser = TestClient(create_app(api.world.vault, Topics()), base_url=HOST)
        tags.append(browser.get("/").headers["etag"])
    assert tags[0] != tags[1]


def test_people_see_how_much_room_they_have_left(world):
    world.open("vault", room_per_person=1000)
    api = Api(world)
    ada, ben = api.person("Ada"), api.person("Ben")
    add(ada, b"a" * 900)
    assert ada.get("/api/me/room").json() == {"used": 900, "room": 1000}
    assert ben.get("/api/me/room").json() == {"used": 0, "room": 1000}
    refused = ada.post("/api/assets", files={"file": ("more.txt", b"b" * 101)})
    assert refused.status_code == 422 and "no room" in refused.json()["detail"]
    assert ada.get("/api/me").json()["encrypted"] is True
