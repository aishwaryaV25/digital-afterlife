"""Several vaults as real processes, which are killed and frozen at the worst moments.

The nodes are real servers too, and stay up. What has to hold in the end is always the same: each upload is
there exactly once, whole and readable, and nothing is left on a node that the catalogue does not know.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import random
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx2
import pytest
import uvicorn
from sqlalchemy import func, select

from afterlife.vault.db import Asset, Deletion, Fragment, Reservation, Version
from afterlife.vault.nodes import Nodes
from afterlife.vault.service import Vault
from conftest import SECRET
from test_sharing import Fleet, rows, until

pytestmark = pytest.mark.skipif(
    not os.environ.get("AFTERLIFE_TEST_POSTGRES"), reason="only PostgreSQL can be shared"
)

SILENT_AFTER = 12
WINDOWS = sys.platform == "win32"


def freeze(pid, frozen):
    """Stop every thread of a process at once, or let them go on."""
    if not WINDOWS:
        os.kill(pid, signal.SIGSTOP if frozen else signal.SIGCONT)
        return
    suspend_resume = 0x0800
    kernel, nt = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.OpenProcess(suspend_resume, False, pid))
    assert handle.value
    result = (nt.NtSuspendProcess if frozen else nt.NtResumeProcess)(handle)
    kernel.CloseHandle(handle)
    assert result == 0


class Process:
    """A vault in a process of its own."""

    def __init__(self, fleet, name):
        self.fleet, self.name = fleet, name
        self.folder = fleet.world.root / f"control-{name}"
        self.folder.mkdir(exist_ok=True)
        self.starts = 0
        self.start()

    @property
    def port(self):
        """The vault chooses it. Until then this is one where nobody answers."""
        return int(self.port_file.read_text(encoding="ascii")) if self.port_file.exists() else 1

    def environment(self):
        settings = self.fleet.settings(self.name)
        return {
            "AFTERLIFE_DATA": str(settings.data),
            "AFTERLIFE_KEY_FILE": str(settings.key_file),
            "AFTERLIFE_DATABASE_URL": settings.database_url,
            "AFTERLIFE_INSTANCE": self.name,
            "AFTERLIFE_SHARED": "true",
            "AFTERLIFE_SILENT_AFTER_SECONDS": str(SILENT_AFTER),
            "AFTERLIFE_TICK_SECONDS": "1",
            "AFTERLIFE_NODE_TIMEOUT": "10",
            "AFTERLIFE_NODES": json.dumps(self.fleet.addresses),
        }

    def start(self):
        pid = self.folder / "pid"
        pid.unlink(missing_ok=True)
        # A new one each time, because others may be reading the last one.
        self.starts += 1
        self.port_file = self.folder / f"port {self.starts}"
        for left in self.folder.glob("* reached"):
            left.unlink()
        environment = os.environ | self.environment()
        with (self.folder / "log").open("ab") as log:
            command = [
                sys.executable,
                Path(__file__).with_name("stoppable_vault.py"),
                self.port_file,
                self.folder,
            ]
            self.process = subprocess.Popen(command, env=environment, stdout=log, stderr=log)
        self.pid = int(until(lambda: pid.exists() and pid.read_text(encoding="ascii"), 60))

    def ready(self):
        until(self._answers, 60)
        return self

    def _answers(self):
        assert self.process.poll() is None, (self.folder / "log").read_text(errors="replace")[-3000:]
        try:
            return httpx2.get(f"http://127.0.0.1:{self.port}/readyz", timeout=2).status_code == 200
        except httpx2.HTTPError:
            return False

    def stop_at(self, point):
        (self.folder / point).touch()

    def reached(self, point):
        return until((self.folder / f"{point} reached").exists, 30)

    def go_on(self, point):
        (self.folder / f"{point} reached").unlink()

    def freeze(self):
        freeze(self.pid, True)

    def thaw(self):
        freeze(self.pid, False)

    def kill(self):
        """No goodbye: nothing is cleaned up or signed off."""
        if self.process.poll() is None:
            os.kill(self.pid, signal.SIGTERM if WINDOWS else signal.SIGKILL)
            self.process.wait(20)


class RealFleet(Fleet):
    """Vaults in processes, nodes behind real sockets, and one vault in here that only looks."""

    def __init__(self, world):
        super().__init__(world)
        self.processes, self.servers, self.addresses = {}, [], []
        for name in world.names:
            listener = socket.create_server(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{listener.getsockname()[1]}"
            self.addresses.append({"name": name, "url": url, "zone": world.zones[name], "secret": SECRET})
            server = uvicorn.Server(uvicorn.Config(world.apps[name], log_level="error", lifespan="off"))
            thread = threading.Thread(target=server.run, args=([listener],), daemon=True)
            thread.start()
            self.servers.append((server, thread))
        settings = self.settings("observer", silent_after_seconds=SILENT_AFTER)
        self.observer = world.vault = Vault(
            settings.model_copy(update={"nodes": self._addresses()}),
            nodes=Nodes.connect(self._addresses(), 10),
        )
        self.ada, self.key = self.observer.people.add("Ada", "archivist")

    def _addresses(self):
        from afterlife.vault.config import NodeAddress

        return [NodeAddress(**address) for address in self.addresses]

    def settings(self, name, **more):
        more.pop("nodes", None)
        return super().settings(name, **more)

    def launch(self, *names):
        for name in names:
            self.processes[name] = Process(self, name)
        return [self.processes[name].ready() for name in names]

    def leader(self):
        return next(
            (
                m["name"]
                for m in self.observer.members.listing()
                if m["leads"] and m["name"] in self.processes
            ),
            None,
        )

    def send(self, process, key, data, timeout=30.0, name="file.txt"):
        """One try. The caller decides what an error means."""
        return httpx2.post(
            f"http://127.0.0.1:{process.port}/api/assets",
            headers={"authorization": f"Bearer {self.key}", "idempotency-key": key},
            files={"file": (name, data)},
            data={"title": "Sent with care"},
            timeout=timeout,
        )

    def settle(self, seconds=60):
        """Wait until nothing is left over from those that died, and everything is whole."""
        vault = self.observer
        found = {}

        def whole():
            # What any vault may do at any time, whoever leads.
            vault.monitor.tick(check_everything=True)
            with vault.db.read() as session:
                states = sorted(set(session.scalars(select(Fragment.state))))
                reserved = session.execute(select(Reservation.vault, Reservation.node, Reservation.sha256))
                found.update(states=states, reserved=[tuple(row) for row in reserved])
            found["strays"] = self.strays()
            return not found["reserved"] and set(states) <= {"intact"} and not found["strays"]

        try:
            until(whole, seconds)
        except AssertionError as error:
            # Without this, nobody could tell what was left over, and why.
            with vault.db.read() as session:
                queued = [(d.node, d.kind, d.sha256) for d in session.scalars(select(Deletion))]
            raise AssertionError(f"not whole after {seconds} s: {found}, {queued=}") from error
        vault.ledger.publish()
        report = vault.ledger.recheck()
        assert report["chain_intact"] and report["matches_witnesses"]
        assert {node["verdict"] for node in report["nodes"]} == {"agrees"}, report["nodes"]

    def strays(self):
        """Files that no version needs, or that are missing."""
        with self.observer.db.read() as session:
            expected = set(session.execute(select(Fragment.node, Fragment.sha256)).tuples())
        found = {(node.name, sha256) for node in self.observer.nodes for sha256 in node.inventory("blobs")}
        return sorted(found ^ expected)

    def close_everything(self):
        for process in self.processes.values():
            process.kill()
        self.observer.close()
        for server, _ in self.servers:
            server.should_exit = True
        for _, thread in self.servers:
            thread.join(10)
        self.world.vault = None


@pytest.fixture
def fleet(world):
    fleet = RealFleet(world)
    yield fleet
    fleet.close_everything()


@pytest.mark.parametrize(
    "point",
    ["after objects.Objects._store", "before archive.Archive._hand_out", "after archive.Archive._hand_out"],
)
def test_an_upload_survives_the_vault_that_was_storing_it(fleet, world, point):
    one, two = fleet.launch("one", "two")
    data = b"do not lose me " * 100
    one.stop_at(point)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(fleet.send, one, "key", data)
        one.reached(point)
        one.kill()
        with pytest.raises(httpx2.HTTPError):
            first.result()
    again = fleet.send(two, "key", data)
    assert again.status_code == 201
    assert rows(fleet.observer, Asset) == 1
    fleet.settle()
    assert world.read(fleet.ada, again.json()["id"]) == data
    assert rows(fleet.observer, Version) == 1


def test_a_vault_that_freezes_during_an_upload_does_no_harm_when_it_wakes(fleet, world):
    one, two = fleet.launch("one", "two")
    point, data = "after objects.Objects._store", b"slow and steady " * 100
    one.stop_at(point)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(fleet.send, one, "key", data, 90)
        one.reached(point)
        one.freeze()
        answer = fleet.send(two, "key", data)
        assert answer.status_code == 201
        # The others take it for dead, and clean up after it.
        until(lambda: "one" not in [m["name"] for m in fleet.observer.members.listing()], 40)
        until(lambda: rows(fleet.observer, Reservation) == 0, 20)
        one.go_on(point)
        one.thaw()
        late = first.result()
    assert late.status_code in (201, 503), late.text
    if late.status_code == 201:
        assert late.json()["id"] == answer.json()["id"]
    assert rows(fleet.observer, Version) == 1
    until(lambda: "one" in [m["name"] for m in fleet.observer.members.listing()], 30)
    assert fleet.send(one.ready(), "key", data).json()["id"] == answer.json()["id"]
    fleet.settle()
    assert world.read(fleet.ada, answer.json()["id"]) == data


def test_a_vault_that_freezes_while_it_writes_does_not_stop_the_others(fleet):
    """It holds the lock that every writer needs. The database takes it away."""
    one, two = fleet.launch("one", "two")
    point = "after ledger.Ledger.append"
    one.stop_at(point)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(fleet.send, one, "stuck", b"stuck", 90)
        one.reached(point)
        one.freeze()
        began = time.monotonic()
        while (answer := fleet.send(two, "other", b"other")).status_code == 503:
            assert time.monotonic() - began < 30
        assert answer.status_code == 201
        one.go_on(point)
        one.thaw()
        late = first.result()
    assert late.status_code in (201, 503), late.text
    if late.status_code == 503:
        assert fleet.send(two, "stuck", b"stuck").status_code == 201
    assert rows(fleet.observer, Version) == 2
    fleet.settle()


def test_a_deletion_from_a_vault_that_froze_does_not_undo_a_newer_upload(fleet, world):
    """It decides that nobody needs a file, and freezes. Somebody else stores it, and it wakes up."""
    one, two = fleet.launch("one", "two")
    data, point = b"gone and back " * 100, "before nodes.NodeClient.delete"
    old = fleet.send(two, "old", data).json()["id"]
    lead = fleet.processes[until(fleet.leader)]
    other = two if lead is one else one
    lead.stop_at(point)
    fleet.observer.archive.withdraw(fleet.ada, old)
    lead.reached(point)
    lead.freeze()
    answer = fleet.send(other, "new", data, 60)
    assert answer.status_code == 201, answer.text
    lead.go_on(point)
    lead.thaw()
    time.sleep(2)
    assert world.read(fleet.ada, answer.json()["id"]) == data
    fleet.settle()
    assert world.read(fleet.ada, answer.json()["id"]) == data


def test_another_vault_goes_on_with_the_background_work(fleet):
    fleet.launch("one", "two")
    sent = fleet.send(fleet.processes["one"], "key", b"look after me").json()["id"]
    first = until(fleet.leader)
    fleet.processes[first].kill()
    second = next(name for name in fleet.processes if name != first)
    until(lambda: fleet.leader() == second, 20)
    node, sha256 = next((node, sha256) for _, node, sha256, _ in fleet.world.fragments(sent))
    fleet.world.blob(node, sha256).unlink()
    httpx2.post(
        f"http://127.0.0.1:{fleet.processes[second].port}/api/assets/{sent}/versions/1/verify",
        headers={"authorization": f"Bearer {fleet.key}"},
        timeout=30,
    ).raise_for_status()
    until(lambda: fleet.world.blob(node, sha256).exists(), 30)


def test_commands_work_beside_a_running_vault_unless_they_need_it_all(fleet, monkeypatch):
    """Even in its own container, with its settings and its folder."""
    from test_cli import key_in, run

    (one,) = fleet.launch("one")
    for name, value in one.environment().items():
        monkeypatch.setenv(name, value)
    key = key_in(run("new-key", "Ada"))
    me = httpx2.get(f"http://127.0.0.1:{one.port}/api/me", headers={"authorization": f"Bearer {key}"})
    assert me.json()["name"] == "Ada"
    assert run("check").exit_code == 0
    assert fleet.leader() == "one", "the command did not take over"
    refused = run("resurrect", "Eve")
    assert refused.exit_code == 1 and "another vault is already using" in refused.output
    assert "already has" in run("init", "Eve").output
    one.kill()
    refused = run("resurrect", "Eve")
    assert "another vault is already using" in refused.output, "the observer is still there"


def test_nothing_is_lost_or_doubled_while_vaults_die_and_freeze_at_random(fleet, world):
    """People go on working all the while. Set AFTERLIFE_TEST_SEED to repeat a run, as far as that goes."""
    seed = int(os.environ.get("AFTERLIFE_TEST_SEED") or random.randrange(10**6))
    seconds = float(os.environ.get("AFTERLIFE_TEST_CHAOS_SECONDS") or 25)
    print(f"AFTERLIFE_TEST_SEED={seed}")
    vaults = fleet.launch("one", "two", "three")
    end = time.monotonic() + seconds
    kept, lost, trouble = {}, [], []

    def work(number):
        chance = random.Random(seed + number)
        while time.monotonic() < end:
            # Some of it is the same for everyone, so that they store, share and delete the same files.
            data = b"popular %d" % chance.randrange(3) if chance.random() < 0.5 else uuid.uuid4().bytes * 20
            key, tries = uuid.uuid4().hex, 0
            while True:
                tries += 1
                try:
                    answer = fleet.send(chance.choice(vaults), key, data, 6)
                except httpx2.HTTPError:
                    answer = None
                if answer is not None and answer.status_code == 201:
                    break
                if answer is not None and answer.status_code < 500:
                    trouble.append(answer.text)
                    return
                if time.monotonic() > end + 60:
                    trouble.append(f"gave up after {tries} tries")
                    return
                time.sleep(0.2)
            asset_id = answer.json()["id"]
            kept[asset_id] = data
            if chance.random() < 0.3:
                fleet.observer.archive.withdraw(fleet.ada, asset_id)
                kept[asset_id] = None
                lost.append(asset_id)

    chance, history = random.Random(seed), []
    with ThreadPoolExecutor(4) as pool:
        people = [pool.submit(work, number) for number in range(4)]
        while time.monotonic() < end:
            time.sleep(chance.uniform(0.5, 2))
            victim = chance.choice(vaults)
            if chance.random() < 0.5:
                history.append(f"killed {victim.name}")
                victim.kill()
                time.sleep(chance.uniform(0, 1))
                victim.start()
            else:
                history.append(f"froze {victim.name}")
                victim.freeze()
                time.sleep(chance.uniform(0.5, 14))
                victim.thaw()
        for person in people:
            person.result()
    assert not trouble, trouble
    assert kept and history
    print(f"{len(kept)} uploads, {len(lost)} withdrawn, {', '.join(history)}")
    fleet.settle(90)
    with fleet.observer.db.read() as session:
        assert sorted(session.scalars(select(Asset.id))) == sorted(kept)
        assert session.scalar(select(func.count()).select_from(Version)) == len(kept)
    for asset_id, data in kept.items():
        if data is not None:
            assert hashlib.sha256(world.read(fleet.ada, asset_id)).digest() == hashlib.sha256(data).digest()
