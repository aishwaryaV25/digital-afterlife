"""Start the containers, break them, and check that nothing is lost. Needs Docker and only standard Python.

    python deploy/smoke.py          the demo, with damage and outages
    python deploy/smoke.py public   HTTPS and monitoring, then the loss of everything but the nodes and a key

It uses a project name of its own and throwaway secrets, and removes everything it made when it is done.
"""

from __future__ import annotations

import base64
import http.server
import json
import os
import re
import secrets
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PORT = int(os.environ.get("AFTERLIFE_SMOKE_PORT", "8790"))
PROJECT = f"afterlife-smoke-{os.getpid()}"
PUBLIC = sys.argv[1:] == ["public"]
ADDRESS = f"https://localhost:{PORT}" if PUBLIC else f"http://localhost:{PORT}"
FILES = [
    "compose.yaml",
    *(["compose.public.yaml", "compose.monitoring.yaml"] if PUBLIC else ["compose.demo.yaml"]),
]
SECRETS = {
    "AFTERLIFE_NODE_SECRET": secrets.token_urlsafe(32),
    "AFTERLIFE_DATABASE_PASSWORD": secrets.token_urlsafe(24),
    "AFTERLIFE_PORT": str(PORT),
    "AFTERLIFE_ACCOUNT_REQUESTS": "true",
    "AFTERLIFE_DOMAIN": "localhost",
    "AFTERLIFE_HTTPS_PORT": str(PORT),
    "AFTERLIFE_HTTP_PORT": str(PORT + 1),
    "AFTERLIFE_GRAFANA_PORT": str(PORT + 2),
    "AFTERLIFE_GRAFANA_PASSWORD": secrets.token_urlsafe(24),
    "AFTERLIFE_METRICS_TOKEN": secrets.token_urlsafe(32),
    "AFTERLIFE_ALERT_WEBHOOK": f"http://host.docker.internal:{PORT + 3}/alerts",
}


def compose(*args: str, quiet: bool = False, typed: str | None = None) -> str:
    files = [part for name in FILES for part in ("-f", name)]
    result = subprocess.run(
        ["docker", "compose", "-p", PROJECT, "--env-file", os.devnull, *files, *args],
        cwd=ROOT,
        env=os.environ | SECRETS,
        check=False,
        # Nothing typed means nothing, and not what the person running this types.
        input=typed or "",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if quiet else None,
        text=True,
        encoding="utf-8",
    )
    if result.returncode:
        raise SystemExit(f"{' '.join(args)} failed:\n{result.stdout[-4000:]}")
    return result.stdout


class Browser:
    def __init__(self, address: str, trusted: ssl.SSLContext | None = None) -> None:
        self.address, self.trusted, self.cookie = address, trusted, ""

    def __call__(self, method: str, path: str, body: Any = None) -> Any:
        request = urllib.request.Request(self.address + path, method=method)  # noqa: S310
        request.add_header("Origin", self.address)
        if self.cookie:
            request.add_header("Cookie", self.cookie)
        data = None
        if body is not None and not isinstance(body, bytes):
            data = json.dumps(body).encode()
            request.add_header("Content-Type", "application/json")
        if isinstance(body, bytes):
            data = body
            request.add_header("Content-Type", "multipart/form-data; boundary=smoke")
        with urllib.request.urlopen(request, data, timeout=60, context=self.trusted) as response:  # noqa: S310
            if set_cookie := response.headers.get("Set-Cookie"):
                self.cookie = set_cookie.split(";")[0]
            content = response.read()
            is_json = response.headers.get_content_type() == "application/json"
            if response.status == 204:
                return None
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


def demo() -> None:
    compose("up", "--build", "--detach", "--wait", quiet=True)
    print("The containers are up", flush=True)
    assert isolated()
    print("  ok  the nodes cannot reach each other", flush=True)
    ask = Browser(ADDRESS)
    until("the sample content is being served", lambda: ask("POST", "/api/session/demo"))
    items = until("the sample content is there", lambda: ask("GET", "/api/assets")["items"])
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
    spoil = f"p=open('/data/blobs/{sha256[:2]}/{sha256}','r+b'); p.write(b'XX'); p.close()"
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


class Pager(http.server.BaseHTTPRequestHandler):
    """Whoever should hear about alerts."""

    heard: set[str] = set()  # noqa: RUF012

    def do_POST(self) -> None:
        news = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.heard |= {
            alert["labels"]["alertname"] for alert in news["alerts"] if alert["status"] == "firing"
        }
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_: object) -> None:
        pass


def status_of(address: str, trusted: ssl.SSLContext | None = None) -> tuple[int, Any]:
    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_: object) -> None:
            return None

    opener = urllib.request.build_opener(Stay, urllib.request.HTTPSHandler(context=trusted))
    try:
        with opener.open(address, timeout=10) as response:
            return response.status, response.headers
    except urllib.error.HTTPError as error:
        return error.code, error.headers


def grafana(path: str) -> Any:
    request = urllib.request.Request(f"http://localhost:{PORT + 2}{path}")
    login = base64.b64encode(f"admin:{SECRETS['AFTERLIFE_GRAFANA_PASSWORD']}".encode()).decode()
    request.add_header("Authorization", f"Basic {login}")
    with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
        return json.load(response)


def measured(query: str) -> list[Any]:
    """Asked through the dashboard, which is the only way to Prometheus from outside."""
    path = "/api/datasources/proxy/uid/prometheus/api/v1/query?" + urllib.parse.urlencode({"query": query})
    return grafana(path)["data"]["result"]


def public() -> None:
    compose("build", quiet=True)
    said = compose("run", "--rm", "--no-TTY", "vault", "afterlife", "init", "Ada")
    access, paper = re.findall(r"^  (dap_\S+|AGE-SECRET-KEY-PQ-1\S+)\s*$", said, re.M)
    said = compose(
        "run", "--rm", "--no-TTY", "vault", "afterlife", "recovery-key", "--confirm", typed=paper + "\n"
    )
    assert "counts from now on" in said, said
    compose("up", "--detach", "--wait", quiet=True)
    print("The containers are up", flush=True)

    # Certificates for localhost come from an authority that Caddy makes up. Trust that one and no other.
    root = compose("exec", "proxy", "cat", "/data/caddy/pki/authorities/local/root.crt")
    trusted = ssl.create_default_context(cadata=root)
    ask = Browser(ADDRESS, trusted)
    assert ask("POST", "/api/session", {"key": access})["name"] == "Ada"
    code, headers = status_of(ADDRESS, trusted)
    assert code == 200 and "max-age" in headers["Strict-Transport-Security"], headers
    code, headers = status_of(f"http://localhost:{PORT + 1}/nodes")
    assert code == 308 and headers["Location"] == f"{ADDRESS}/nodes", headers
    print("  ok  people sign in over HTTPS, and plain HTTP sends them there", flush=True)
    assert status_of(f"{ADDRESS}/metrics", trusted)[0] == 404
    outside = "import socket; socket.create_connection(('1.1.1.1', 443), 3)"
    reach = f"try:\n {outside}\n print('open')\nexcept OSError: print('closed')"
    assert compose("exec", "vault", "python", "-c", reach).strip() == "closed"
    print("  ok  metrics are hidden, and the vault cannot reach the internet", flush=True)

    letter = secrets.token_bytes(100_000)
    asset = upload(ask, letter)
    people = ask("POST", "/api/people", {"name": "Eve", "role": "reader"})
    ask("PUT", f"/api/assets/{asset}/readers/{people['id']}")
    stranger = Browser(ADDRESS, trusted)
    asked = stranger("POST", "/api/requests", {"name": "Priya", "note": "From the harbour archive"})
    assert refused(stranger, asked["key"]) == 403
    (request,) = ask("GET", "/api/requests")
    visitor = ask("POST", f"/api/requests/{request['id']}/approve", {"role": "reader"})
    ask("PUT", f"/api/assets/{asset}/readers/{visitor['id']}")
    assert stranger("POST", "/api/session", {"key": asked["key"]})["name"] == "Priya"
    print("  ok  a visitor asked for an account, and their key worked once it was approved", flush=True)
    until("the history is witnessed", lambda: settled(ask))
    until("every node has the recovery kit", lambda: len(ask("GET", "/api/recovery")["nodes"]) == 5)

    until("Prometheus reads the vault", lambda: measured('afterlife_files{state="safe"} == 1'))
    dashboard = grafana("/api/dashboards/uid/afterlife")["dashboard"]
    queries = [
        target["expr"].replace("$__rate_interval", "5m").replace("$job", ".*")
        for p in dashboard["panels"]
        for target in p["targets"]
    ]
    for query in queries:
        # Nothing is wrong yet, so the list of alerts is the one that should be empty.
        until(
            f"the dashboard has {query[:70]}",
            lambda query=query: measured(query) or query.startswith("ALERTS"),
        )
    rules = grafana("/api/datasources/proxy/uid/prometheus/api/v1/rules")["data"]["groups"]
    assert sum(len(group["rules"]) for group in rules) >= 15
    assert all(rule["health"] == "ok" for group in rules for rule in group["rules"])
    print("  ok  every alert rule is being watched", flush=True)

    pager = http.server.ThreadingHTTPServer(("0.0.0.0", PORT + 3), Pager)  # noqa: S104
    threading.Thread(target=pager.serve_forever, daemon=True).start()
    compose("stop", "vault", quiet=True)
    until("someone is told that the vault is down", lambda: "VaultDown" in Pager.heard, 300)
    pager.shutdown()

    compose("down", quiet=True)
    subprocess.run(
        ["docker", "volume", "rm", f"{PROJECT}_vault", f"{PROJECT}_catalogue"],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    print("The vault and its catalogue are gone. The nodes and the paper are left", flush=True)
    compose("up", "--detach", "--wait", *(f"node-{number}" for number in range(1, 6)), quiet=True)
    said = compose("run", "--rm", "--no-TTY", "vault", "afterlife", "recover", typed=paper.lower() + "\n")
    assert "Everyone can sign in with the key they had" in said, said
    compose("up", "--detach", "--wait", quiet=True)
    for key in (access, people["key"], asked["key"]):
        ask = Browser(ADDRESS, trusted)
        ask("POST", "/api/session", {"key": key})
        content, _ = ask("GET", f"/api/assets/{asset}/versions/1/content")
        assert content == letter
    print("  ok  the key on paper brought back everyone, the file, and who may read it", flush=True)


def refused(ask: Browser, key: str) -> int:
    """How signing in fails. 0 if it does not."""
    try:
        ask("POST", "/api/session", {"key": key})
    except urllib.error.HTTPError as error:
        return error.code
    return 0


def upload(ask: Browser, content: bytes) -> str:
    """Store a file and return its number."""
    form = b'--smoke\r\nContent-Disposition: form-data; name="file"; filename="letter.bin"\r\n\r\n'
    return ask("POST", "/api/assets", form + content + b"\r\n--smoke--\r\n")["id"]


def settled(ask: Browser) -> bool:
    seen = ask("GET", "/api/overview")
    return seen["ledger_size"] == seen["witnessed_size"]


if __name__ == "__main__":
    try:
        public() if PUBLIC else demo()
    except BaseException:
        print(compose("logs", "--tail", "40", quiet=True), file=sys.stderr)
        raise
    finally:
        compose("down", "--volumes", quiet=True)
    print("Everything held")
