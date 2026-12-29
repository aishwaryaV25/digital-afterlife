"""A whole vault with real node services, all inside the test process."""

from __future__ import annotations

import atexit
import functools
import hashlib
import os
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, select, text

from afterlife.core import canonical
from afterlife.node.app import NodeSettings, create_node
from afterlife.vault.archive import Submission
from afterlife.vault.config import NodeAddress, PolicyOption, Settings
from afterlife.vault.db import Database, Event, Version
from afterlife.vault.nodes import NodeClient, Nodes
from afterlife.vault.service import Vault

SECRET = "a-test-secret-that-is-long-enough"
ZONES = ["a", "a", "b", "b", "c"]
POLICIES = [
    PolicyOption(id="copies-3", label="Three copies", k=1, n=3),
    PolicyOption(id="copies-5", label="Five copies", k=1, n=5),
    PolicyOption(id="coded-3-5", label="Coded, any 3 of 5", k=3, n=5),
    PolicyOption(id="coded-4-5", label="Coded, any 4 of 5", k=4, n=5),
]


# Give the address of a PostgreSQL server to run the same tests on it. Each catalogue gets its own database.
POSTGRES = os.environ.get("AFTERLIFE_TEST_POSTGRES")


class World:
    """Five nodes and a vault. Nodes outlive the vault, as they would in life."""

    def __init__(self, root, count=5, encrypt=True):
        self.encrypt = encrypt
        self.root = root
        self.databases = {}
        self.names = [f"node-{index + 1}" for index in range(count)]
        self.zones = dict(zip(self.names, ZONES, strict=False))
        self.apps = {}
        for name in self.names:
            self.start_node(name)
        self.vault = None
        self.open("vault")

    def start_node(self, name):
        """Start a node, or restart it."""
        if name in self.apps:
            self.apps[name].state.only_one.release()
        settings = NodeSettings(name=name, secret=SECRET, data=self.root / name, faults=True)
        self.apps[name] = create_node(settings)

    def open(self, folder, names=None, signer=None, **overrides):
        """Start a vault, closing the one that was running."""
        if self.vault:
            self.vault.close()
        names = names or self.names
        settings = Settings(
            data=self.root / folder,
            nodes=[
                NodeAddress(name=name, url="http://node", zone=self.zones[name], secret=SECRET)
                for name in names
            ],
            policies=POLICIES,
            **{
                "relocate_after_seconds": 3600,
                "allow_faults": True,
                "encrypt": self.encrypt,
                "database_url": self.database(folder),
            }
            | overrides,
        )
        headers = {"authorization": f"Bearer {SECRET}"}
        clients = [
            NodeClient(name, self.zones[name], TestClient(self.apps[name], headers=headers)) for name in names
        ]
        self.vault = Vault(settings, nodes=Nodes(clients), signer=signer)
        return self.vault

    def database(self, folder):
        """Empty for the default, which is an SQLite file in the vault's folder."""
        if POSTGRES and folder not in self.databases:
            self.databases[folder] = new_database(template=migrated())
        return self.databases.get(folder, "")

    def close(self):
        if self.vault:
            self.vault.close()
        for url in self.databases.values():
            drop_database(url)

    def person(self, name="Ada", role="archivist"):
        return self.vault.people.add(name, role)[0]

    def submission(self, data=b"hello", filename="note.txt", **more):
        sha256 = hashlib.sha256(data).hexdigest()
        # A file of its own, as each upload has. Threads would otherwise empty it while another reads it.
        path = self.root / f"upload-{secrets.token_hex(8)}"
        path.write_bytes(data)
        return Submission(path=path, filename=filename, sha256=sha256, size=len(data), **more)

    def add(self, user, data=b"hello", filename="note.txt", asset_id=None, **more):
        return self.vault.archive.ingest(user, self.submission(data, filename, **more), asset_id)[:2]

    def object_id(self, asset_id, number=1):
        with self.vault.db.read() as session:
            return session.get(Version, (asset_id, number)).object_id

    def read(self, user, asset_id, number=1):
        with self.vault.db.read() as session:
            asset = self.vault.archive.get(session, user, asset_id)
            version = self.vault.archive.version(asset, number)
        target = self.root / "download"
        self.vault.objects.read(version.object_id, version.sha256, target)
        return target.read_bytes()

    def fragments(self, asset_id, number=1):
        with self.vault.db.read() as session:
            held = session.get(Version, (asset_id, number)).object
            return [(f.position, f.node, f.sha256, f.state) for f in held.fragments]

    def states(self, asset_id):
        return {state for *_, state in self.fragments(asset_id)}

    def fault(self, node, action, sha256=None):
        self.vault.nodes[node].inject(action, sha256)

    def blob(self, node, sha256):
        return self.root / node / "blobs" / sha256[:2] / sha256

    def raw_entries(self):
        with self.vault.db.read() as session:
            return list(session.scalars(select(Event.entry).order_by(Event.seq)))

    def events(self, kind):
        entries = [canonical.decode(raw) for raw in self.raw_entries()]
        return [entry for entry in entries if entry["type"] == kind]


def on_server(statement):
    engine = create_engine(POSTGRES, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text(statement))
    engine.dispose()


def new_database(template="template0"):
    # Nobody can connect to template0. A hosted server may be using template1, which then cannot be copied.
    name = f"afterlife_test_{secrets.token_hex(6)}"
    on_server(f'CREATE DATABASE "{name}" TEMPLATE "{template}"')
    return make_url(POSTGRES).set(database=name).render_as_string(False)


def drop_database(url):
    on_server(f'DROP DATABASE "{make_url(url).database}" WITH (FORCE)')


@functools.cache
def migrated():
    """An empty catalogue for the tests to copy, because building one takes longer than most tests do."""
    url = new_database()
    database = Database(url)
    database.migrate()
    database.close()
    atexit.register(drop_database, url)
    return make_url(url).database


@pytest.fixture
def world(tmp_path, request):
    world = World(tmp_path, encrypt=not request.node.get_closest_marker("plain"))
    world.vault.monitor.tick()
    yield world
    world.close()


@pytest.fixture
def catalogue_file(world):
    """For tests that reach into the database behind the vault's back."""
    if POSTGRES:
        pytest.skip("edits the SQLite file directly")
    return world.root / "vault/catalogue.db"
