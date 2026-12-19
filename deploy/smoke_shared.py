"""Run three vaults behind a balancer, take them away one after the other, and check that nobody notices much.

    python deploy/smoke_shared.py

All the while, people store files through the balancer. In the end each file has to be there exactly once.
Like smoke.py, it needs Docker and only standard Python, and removes everything it made when it is done.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PORT = int(os.environ.get("AFTERLIFE_SMOKE_PORT", "8795"))
PROJECT = f"afterlife-shared-{os.getpid()}"
# Not localhost, for which Windows tries another address first and waits two seconds.
ADDRESS = f"http://127.0.0.1:{PORT}"
ONE = ["-f", "compose.yaml"]
THREE = [*ONE, "-f", "compose.shared.yaml"]
VAULTS = {"vault-1": "vault", "vault-2": "vault-2", "vault-3": "vault-3"}
SECRETS = {
    "AFTERLIFE_NODE_SECRET": secrets.token_urlsafe(32),
    "AFTERLIFE_DATABASE_PASSWORD": secrets.token_urlsafe(24),
    "AFTERLIFE_PORT": str(PORT),
}


def docker(*args: str) -> str:
    result = subprocess.run(
        ["docker", *args],
        cwd=ROOT,
        env=os.environ | SECRETS,
        check=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    if result.returncode:
        raise SystemExit(f"docker {' '.join(args)} failed:\n{result.stdout[-4000:]}")
    return result.stdout


def compose(*args: str, files: list[str] = THREE) -> str:
    return docker("compose", "-p", PROJECT, "--env-file", os.devnull, *files, *args)


def call(key: str, method: str, path: str, body: bytes | None = None, **headers: str) -> Any:
    request = urllib.request.Request(ADDRESS + path, method=method)  # noqa: S310
    for name, value in {"authorization": f"Bearer {key}", **headers}.items():
        request.add_header(name.replace("_", "-"), value)
    with urllib.request.urlopen(request, body, timeout=40) as response:  # noqa: S310
        content = response.read()
        return json.loads(content) if response.headers.get_content_type() == "application/json" else content


def until(what: str, check: Any, seconds: float = 60) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if found := check():
                print(f"  ok  {what}", flush=True)
                return found
        except (OSError, HTTPException):
            pass
        time.sleep(0.5)
    raise SystemExit(f"FAILED: {what}")


class People:
    """Four who keep storing files, and one who keeps reading them."""

    def __init__(self, key: str) -> None:
        self.key, self.sent, self.troubles = key, {}, []
        self.reads = 0
        self._stop = threading.Event()
        self._threads = [threading.Thread(target=self._store) for _ in range(4)]
        self._threads.append(threading.Thread(target=self._read))
        for thread in self._threads:
            thread.start()

    def _store(self) -> None:
        while not self._stop.is_set():
            content, attempt = os.urandom(2000), uuid.uuid4().hex
            form = (
                b'--s\r\nContent-Disposition: form-data; name="file"; filename="a.bin"\r\n\r\n%s\r\n--s--\r\n'
            )
            give_up = time.monotonic() + 90
            while True:
                try:
                    answer = call(
                        self.key,
                        "POST",
                        "/api/assets",
                        form % content,
                        content_type="multipart/form-data; boundary=s",
                        idempotency_key=attempt,
                    )
                    self.sent[answer["id"]] = content
                    break
                except (OSError, HTTPException) as error:
                    self._note("storing", error)
                    if time.monotonic() > give_up:
                        raise
                    time.sleep(0.3)
            time.sleep(0.05)

    def _read(self) -> None:
        while not self._stop.is_set():
            for asset, content in list(self.sent.items())[-1:]:
                try:
                    assert call(self.key, "GET", f"/api/assets/{asset}/versions/1/content") == content
                    self.reads += 1
                except (OSError, HTTPException) as error:
                    self._note("reading", error)
            time.sleep(0.1)

    def _note(self, doing: str, error: Exception) -> None:
        said = (
            error.read().decode(errors="replace")[:200] if isinstance(error, urllib.error.HTTPError) else ""
        )
        self.troubles.append(f"{doing}: {type(error).__name__} {error} {said}".strip())

    def leave(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(120)


def main() -> None:
    # As docs/operations.md says: an archive with one vault, which then gets two more.
    compose("build", files=ONE)
    said = compose("run", "--rm", "--no-TTY", "vault", "afterlife", "init", "Ada", files=ONE)
    (first_key,) = re.findall(r"^  (dap_\S+)\s*$", said, re.M)
    compose("up", "--detach", "--wait", files=ONE)
    recovery = call(first_key, "GET", "/api/recovery")
    compose("stop", "vault", files=ONE)
    compose("run", "--rm", "--no-TTY", "--no-deps", "vault", "cp", "/data/vault-key.pem", "/keys/")
    compose("up", "--detach", "--wait")
    print("One vault became three", flush=True)
    now = call(first_key, "GET", "/api/recovery")
    assert (now["recipient"], now["waiting"]) == (recovery["recipient"], recovery["waiting"]), (recovery, now)
    print("  ok  they know its people and its recovery key", flush=True)
    said = compose("exec", "--no-TTY", "vault-2", "afterlife", "new-key", "Ada")
    (key,) = re.findall(r"^  (dap_\S+)\s*$", said, re.M)
    print("  ok  a command works beside a running vault", flush=True)

    def vaults() -> list[dict[str, Any]]:
        return [one for one in call(key, "GET", "/api/vaults") if one["answering"]]

    def leader() -> str | None:
        return next((one["name"] for one in vaults() if one["leads"]), None)

    until("three vaults share the archive, and one of them leads", lambda: len(vaults()) == 3 and leader())
    answered = {one["name"] for _ in range(12) for one in call(key, "GET", "/api/vaults") if one["here"]}
    assert len(answered) > 1, answered
    print(f"  ok  the balancer uses {len(answered)} of them", flush=True)
    people = People(key)

    def phase(what: str) -> None:
        print(
            f"      {what}: {len(people.sent)} files stored, {len(people.troubles)} requests failed",
            flush=True,
        )

    try:
        until("people are storing files", lambda: len(people.sent) > 20)
        assert not people.troubles, people.troubles
        for name, service in VAULTS.items():
            compose("up", "--detach", "--wait", "--no-deps", "--force-recreate", service)
            print(f"  ok  {name} was replaced", flush=True)
        until("all three are back", lambda: len(vaults()) == 3 and leader())
        phase("while each was replaced")
        assert not people.troubles, people.troubles[:5]
        print("  ok  nobody noticed", flush=True)

        first = until("one of them leads", leader)
        compose("kill", VAULTS[first])
        second = until(
            f"another leads after {first} was killed", lambda: leader() not in (None, first) and leader()
        )
        before = len(people.sent)
        until("people can still store files", lambda: len(people.sent) > before + 20)
        compose("up", "--detach", "--wait", "--no-deps", VAULTS[first])
        phase(f"after {first} was killed")

        compose("pause", VAULTS[second])
        until(f"another leads after {second} froze", lambda: leader() not in (None, second) and leader())
        before = len(people.sent)
        until("people can still store files", lambda: len(people.sent) > before + 20)
        time.sleep(35)  # Until the others count it as gone.
        compose("unpause", VAULTS[second])
        until("it came back by itself", lambda: len(vaults()) == 3)
        phase(f"after {second} was frozen")
    finally:
        people.leave()
    for trouble in sorted({each[:160] for each in people.troubles}):
        print(f"      {trouble}", flush=True)

    stored, offset = set(), 0
    while page := call(key, "GET", f"/api/assets?limit=100&offset={offset}")["items"]:
        stored |= {item["id"] for item in page}
        offset += 100
    assert stored == set(people.sent), (len(stored), len(people.sent))
    assert call(key, "GET", "/api/assets")["total"] == len(people.sent)

    def same(asset: str) -> bool:
        return call(key, "GET", f"/api/assets/{asset}/versions/1/content") == people.sent[asset]

    with ThreadPoolExecutor(6) as pool:
        assert all(pool.map(same, people.sent))
    print(f"  ok  all {len(stored)} files are there exactly once, and read back the same", flush=True)

    def whole() -> bool:
        call(key, "POST", "/api/nodes/check")
        seen = call(key, "GET", "/api/overview")
        return seen["states"]["safe"] == len(stored) and seen["ledger_size"] == seen["witnessed_size"]

    until("every copy is whole", whole, 90)
    ledger = call(key, "POST", "/api/ledger/recheck")
    assert ledger["chain_intact"] and ledger["matches_witnesses"], ledger
    assert all(node["verdict"] == "agrees" for node in ledger["nodes"]), ledger
    print("  ok  there is one history, and every node agrees with it", flush=True)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        print(compose("logs", "--tail", "60"), file=sys.stderr)
        raise
    finally:
        compose("down", "--volumes")
    print("Everything held")
