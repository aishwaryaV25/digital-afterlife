"""Starts the public demonstration as a free hosting plan would, and checks what a visitor can and cannot do.

    python deploy/smoke_site.py

It gets 512 MB of memory and a tenth of a processor. Needs nothing but Python and Docker.
"""

from __future__ import annotations

import http.client
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME, PORT, START_WITHIN = "afterlife-site-test", 8796, 90


def docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args], check=True, cwd=ROOT, stdout=subprocess.PIPE, text=True
    ).stdout.strip()


def ask(method: str, path: str, cookie: str = "", body: object = None) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    # As a hosting service passes it on: the name that was typed, and the page it came from.
    headers = {"Host": "demo.example", "Origin": "https://demo.example", "Cookie": cookie}
    data = None if body is None else json.dumps(body)
    connection.request(method, path, data, headers | {"Content-Type": "application/json"})
    answer = connection.getresponse()
    return answer.status, {name.lower(): value for name, value in answer.getheaders()}, answer.read()


def check(what: str, held: bool, found: object = "") -> None:
    print(f"  {'ok ' if held else 'FAILED'} {what}" + ("" if held else f": {found}"), flush=True)
    if not held:
        raise SystemExit(1)


def main() -> None:
    docker("build", "--quiet", "--tag", "afterlife-site", "--file", "deploy/Dockerfile", ".")
    began = time.monotonic()
    docker("run", "--detach", "--name", NAME, "--memory", "512m", "--memory-swap", "512m", "--cpus", "0.1",
           "--env", "PORT=10000", "--publish", f"127.0.0.1:{PORT}:10000", "afterlife-site")  # fmt: skip
    try:
        while True:
            try:
                if ask("GET", "/healthz")[0] == 200:
                    break
            except (OSError, http.client.HTTPException):
                pass
            running = docker("inspect", "--format", "{{.State.Running}}", NAME) == "true"
            if not running or time.monotonic() - began > START_WITHIN:
                check("it starts", False, docker("logs", "--tail", "5", NAME))
            time.sleep(1)
        print(f"  ok  it starts, after {time.monotonic() - began:.0f} s")

        status, _, page = ask("GET", "/")
        check("the website opens", status == 200 and b"<html" in page, status)
        status, headers, answer = ask("POST", "/api/session/demo")
        check("a visitor gets in", status == 200 and json.loads(answer)["role"] == "reader", answer)
        check("the cookie travels over HTTPS only", "secure" in headers["set-cookie"].lower())
        cookie = headers["set-cookie"].split(";")[0]
        assets = json.loads(ask("GET", "/api/assets", cookie)[2])["items"]
        check("all six samples are there", len(assets) == 6, len(assets))
        nodes = json.loads(ask("GET", "/api/nodes", cookie)[2])
        check("five nodes answer", len(nodes) == 5 and all(node["up"] for node in nodes), nodes)
        for method, path, body in (
            ("POST", f"/api/assets/{assets[0]['id']}/withdraw", None),
            ("POST", "/api/people", {"name": "Eve", "role": "admin"}),
            ("POST", "/api/nodes/node-1/drill", {"action": "offline"}),
        ):
            status, _, _ = ask(method, path, cookie, body)
            check(f"a visitor may not {method} {path}", status == 403, status)
        about = json.loads(ask("GET", "/api/about")[2])
        check("nobody can ask for an account", not about["account_requests"], about)
        print("      memory in use:", docker("stats", "--no-stream", "--format", "{{.MemUsage}}", NAME))
        docker("stop", "--time", "30", NAME)
        code = docker("inspect", "--format", "{{.State.ExitCode}}", NAME)
        check("it stops when asked", code != "137", code)
    finally:
        subprocess.run(["docker", "rm", "--force", "--volumes", NAME], check=False, capture_output=True)
    print("Everything held")


if __name__ == "__main__":
    sys.exit(main())
