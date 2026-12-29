"""The site with real accounts, as it runs without a disk: paused at any time, and started again empty."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import httpx2
import pytest

from afterlife.local import free_port
from conftest import POSTGRES, drop_database, new_database
from test_fleet import freeze

pytestmark = pytest.mark.skipif(not POSTGRES, reason="needs a PostgreSQL server")

# Says which process it is, because on Windows a virtual environment starts another one.
PROGRAM = """
import os, sys
from afterlife.cli import app
print("pid", os.getpid(), file=sys.stderr, flush=True)
app()
"""
AFTERLIFE = [sys.executable, "-c", PROGRAM]
START_WITHIN, ANSWER_WITHIN = 60, 30
DATA = b"what someone wants to keep " * 40


class Site:
    """Each one starts with an empty folder, like a new container."""

    def __init__(self, environment, folder):
        self.port = free_port()
        self.log = folder / f"log-{self.port}"
        with self.log.open("ab") as log:
            self.process = subprocess.Popen(
                [*AFTERLIFE, "site", "--port", str(self.port)],
                env=environment,
                stdout=log,
                stderr=log,
            )

    def ready(self):
        deadline = time.monotonic() + START_WITHIN
        while time.monotonic() < deadline:
            assert self.process.poll() is None, self.log.read_text(errors="replace")[-3000:]
            try:
                if self.ask("GET", "/readyz").status_code == 200:
                    return self
            except httpx2.HTTPError:
                time.sleep(0.2)
        raise AssertionError(self.log.read_text(errors="replace")[-3000:])

    def ask(self, method, path, key=None, **more):
        # What a browser says when a page of the site itself asks.
        headers = {"sec-fetch-site": "same-origin"} | ({"authorization": f"Bearer {key}"} if key else {})
        return httpx2.request(
            method, f"http://127.0.0.1:{self.port}{path}", headers=headers, timeout=ANSWER_WITHIN, **more
        )

    def keep(self, key, data=DATA):
        return self.ask("POST", "/api/assets", key, files={"file": ("a.txt", data)}, data={"title": "Mine"})

    @property
    def pid(self):
        return int(self.log.read_text(errors="replace").split("pid ", 1)[1].split()[0])

    def kill(self):
        self.process.kill()
        self.process.wait(20)


@pytest.fixture
def environment(tmp_path):
    url = new_database()
    command = [*AFTERLIFE, "site-key"]
    key = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    yield os.environ | {
        # As Neon gives it.
        "DATABASE_URL_UNPOOLED": url.replace("postgresql+psycopg://", "postgres://"),
        "AFTERLIFE_SITE_KEY": key,
    }
    drop_database(url)


@pytest.fixture
def admin(environment):
    command = [*AFTERLIFE, "site", "--first-admin", "Ada"]
    said = subprocess.run(command, env=environment, capture_output=True, text=True, check=False)
    assert said.returncode == 0, said.stderr
    return said.stdout.split("shown only now:")[1].split()[0]


@pytest.fixture
def start(environment, tmp_path):
    sites = []

    def start():
        sites.append(Site(environment, tmp_path))
        return sites[-1]

    yield start
    for site in sites:
        site.kill()


def test_accounts_and_files_outlive_the_container(start, admin):
    first, second = start(), start()
    first.ready()
    about = first.ask("GET", "/api/about").json()
    assert (about["demo"], about["account_requests"]) == (False, True) and "one database" in about["notice"]
    kept = first.keep(admin)
    assert kept.status_code == 201, kept.text
    asset = kept.json()["id"]
    policies = first.ask("GET", "/api/me", admin).json()["policies"]
    assert (policies[0]["k"], policies[0]["n"]) == (4, 5), "the least room, for what is in one place anyway"
    login = {"email": "ada@example.com", "password": "a long enough password", "proof": admin}
    changed = second.ready().ask("PUT", "/api/me/login", admin, json=login)
    assert changed.status_code == 200, changed.text
    first.kill()
    second.kill()

    third = start().ready()
    listed = third.ask("GET", "/api/assets", admin).json()
    assert asset in str(listed)
    del login["proof"]
    assert third.ask("POST", "/api/session/password", json=login).status_code == 200
    nodes = third.ask("GET", "/api/nodes", admin).json()
    assert "One database" in str(nodes)


def test_the_first_save_after_a_pause_works(start, admin):
    site = start().ready()
    assert site.keep(admin).status_code == 201
    freeze(site.pid, True)
    # Longer than the database keeps a silent connection.
    time.sleep(13)
    freeze(site.pid, False)
    after = site.keep(admin, DATA + b"again")
    assert after.status_code == 201, after.text


def test_it_does_not_start_without_its_secrets(environment):
    command = [*AFTERLIFE, "site"]
    for name in ("AFTERLIFE_SITE_KEY", "DATABASE_URL_UNPOOLED"):
        less = {key: value for key, value in environment.items() if key != name}
        said = subprocess.run(command, env=less, capture_output=True, text=True, timeout=60, check=False)
        assert said.returncode == 1 and "AFTERLIFE_SITE_KEY" in said.stderr
