"""Start the containers, break them, and check that nothing is lost. Needs Docker and only standard Python.

It uses a project name of its own and throwaway secrets, and removes everything it made when it is done.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PORT = os.environ.get("AFTERLIFE_SMOKE_PORT", "8790")
PROJECT = f"afterlife-smoke-{os.getpid()}"
ADDRESS = f"http://localhost:{PORT}"
SECRETS = {
    "AFTERLIFE_NODE_SECRET": secrets.token_urlsafe(32),
    "AFTERLIFE_DATABASE_PASSWORD": secrets.token_urlsafe(24),
    "AFTERLIFE_PORT": PORT,
}


def compose(*args: str, demo: bool = True, quiet: bool = False) -> str:
    files = ["-f", "compose.yaml", *(["-f", "compose.demo.yaml"] if demo else [])]
    command = [
        "docker",
        "compose",
        "-p",
        PROJECT,
        "--env-file",
        os.devnull,
        *files,
        *args,
    ]
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=os.environ | SECRETS,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if quiet else None,
        text=True,
        encoding="utf-8",
    )
    if result.returncode:
        raise SystemExit(f"{' '.join(args)} failed:\n{result.stdout[-4000:]}")
    return result.stdout


class Browser:
    def __init__(self) -> None:
        self.cookie = ""

    def __call__(self, method: str, path: str, body: Any = None) -> Any:
        request = urllib.request.Request(ADDRESS + path, method=method)  # noqa: S310
        request.add_header("Origin", ADDRESS)
        if self.cookie:
            request.add_header("Cookie", self.cookie)
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            request.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(request, data, timeout=60) as response:  # noqa: S310
            if set_cookie := response.headers.get("Set-Cookie"):
                self.cookie = set_cookie.split(";")[0]
            content = response.read()
            is_json = response.headers.get_content_type() == "application/json"
            return json.loads(content) if is_json else (content, response.headers)


def until(what: str, check: Any, seconds: float = 60) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if found := check():
                print(f"  ok  {what}", flush=True)
                return found
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(0.5)
    raise SystemExit(f"FAILED: {what}")


def isolated() -> bool:
    """One node cannot even find another, though both know the same secret."""
    look = "import socket\ntry: print(socket.gethostbyname('node-2'))\nexcept OSError: print('hidden')"
    return compose("exec", "node-1", "python", "-c", look).strip() == "hidden"


def main() -> None:
    compose("up", "--build", "--detach", "--wait", quiet=True)
    print("The containers are up", flush=True)
    assert isolated()
    print("  ok  the nodes cannot reach each other", flush=True)
    ask = Browser()
    until(
        "the sample content is being served", lambda: ask("POST", "/api/session/demo")
    )
    items = until(
        "the sample content is there", lambda: ask("GET", "/api/assets")["items"]
    )
    asset = ask("GET", f"/api/assets/{items[0]['id']}")
    latest = asset["versions"][0]
    path = f"/api/assets/{asset['id']}/versions/{latest['number']}"
    homes = [copy["node"] for copy in latest["copies"]]
    original, _ = ask("GET", f"{path}/content")

    lost = homes[0]
    compose("stop", lost, quiet=True)
    content, headers = ask("GET", f"{path}/content")
    assert content == original and lost not in headers["X-Served-From"]
    print(f"  ok  the file is readable with {lost} stopped", flush=True)
    until(
        f"the vault noticed that {lost} is gone",
        lambda: ask("GET", "/api/overview")["nodes_up"] == 4,
    )

    # Not a drill. The bytes are changed on the disk of a running node, behind everyone's back.
    damaged, sha256 = latest["copies"][1]["node"], latest["copies"][1]["sha256"]
    spoil = (
        f"p=open('/data/blobs/{sha256[:2]}/{sha256}','r+b'); p.write(b'XX'); p.close()"
    )
    compose("exec", damaged, "python", "-c", spoil, quiet=True)
    found = ask("POST", f"{path}/verify")["findings"]
    assert {item["node"]: item["outcome"] for item in found}[damaged] == "corrupt"
    print(f"  ok  the damage on {damaged} was found", flush=True)
    compose("start", lost, quiet=True)

    def whole() -> bool:
        copies = ask("GET", f"/api/assets/{asset['id']}")["versions"][0]["copies"]
        return all(copy["state"] == "intact" and copy["reachable"] for copy in copies)

    until("every copy is whole again", whole)

    compose("restart", "vault", quiet=True)
    until("the vault answers after a restart", lambda: ask("GET", "/api/me"))
    content, _ = ask("GET", f"{path}/content")
    assert content == original
    ledger = ask("POST", "/api/ledger/recheck")
    assert ledger["chain_intact"] and ledger["matches_witnesses"]
    print("  ok  the ledger matches what the nodes remember", flush=True)

    compose("stop", "node-3", "vault", quiet=True)
    compose("up", "--detach", "--no-deps", "vault", quiet=True)
    until(
        "the vault starts while a node is down",
        lambda: ask("GET", "/api/overview")["nodes_up"] == 4,
    )
    compose("start", "node-3", quiet=True)
    until("and takes it back in", lambda: ask("GET", "/api/overview")["nodes_up"] == 5)

    program = next(item for item in items if item["title"] == "Tide table program")
    version = f"/api/assets/{program['id']}/versions/1"
    job = ask("POST", f"{version}/rebuilds")["id"]
    until(
        "the archived program was rebuilt and printed what it should",
        lambda: ask("GET", f"/api/rebuilds/{job}")["state"] == "reconstructed",
    )


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        print(compose("logs", "--tail", "40", quiet=True), file=sys.stderr)
        raise
    finally:
        compose("down", "--volumes", quiet=True)
    print("Everything held")
