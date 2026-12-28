"""Starts the public demonstration as a free hosting plan would, and checks what a visitor can and cannot do.

Then it starts the same image as a site with accounts, pauses it, throws it away, and looks for what was kept.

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
DATABASE = "afterlife-site-test-database"
SMALL = ["--memory", "512m", "--memory-swap", "512m"]


def docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args], check=True, cwd=ROOT, stdout=subprocess.PIPE, text=True
    ).stdout.strip()


def ask(
    method: str, path: str, cookie: str = "", body: object = None, key: str = ""
) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    # As a hosting service passes it on: the name that was typed, and the page it came from.
    headers = {"Host": "demo.example", "Origin": "https://demo.example", "Cookie": cookie}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if isinstance(body, bytes):
        # One small file, as a form would send it.
        about = 'Content-Disposition: form-data; name="file"; filename="a.txt"'
        body = f"--line\r\n{about}\r\n\r\n".encode() + body + b"\r\n--line--\r\n"
        headers["Content-Type"] = "multipart/form-data; boundary=line"
    else:
        body = None if body is None else json.dumps(body)
        headers["Content-Type"] = "application/json"
    connection.request(method, path, body, headers)
    answer = connection.getresponse()
    return answer.status, {name.lower(): value for name, value in answer.getheaders()}, answer.read()


def check(what: str, held: bool, found: object = "") -> None:
    print(f"  {'ok ' if held else 'FAILED'} {what}" + ("" if held else f": {found}"), flush=True)
    if not held:
        raise SystemExit(1)


def wait_until_it_answers() -> None:
    began = time.monotonic()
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


def main() -> None:
    docker("build", "--quiet", "--tag", "afterlife-site", "--file", "deploy/Dockerfile", ".")
    demonstration()
    with_accounts()
    print("Everything held")


def demonstration() -> None:
    docker("run", "--detach", "--name", NAME, *SMALL, "--cpus", "0.1",
           "--env", "PORT=10000", "--publish", f"127.0.0.1:{PORT}:10000", "afterlife-site")  # fmt: skip
    try:
        wait_until_it_answers()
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
        remove(NAME)


def remove(*names: str) -> None:
    subprocess.run(["docker", "rm", "--force", "--volumes", *names], check=False, capture_output=True)


def with_accounts() -> None:
    print("With accounts, and a database instead of a disk")
    secret = docker("run", "--rm", "afterlife-site", "afterlife", "site-key")
    address = f"postgres://postgres:only-here@{DATABASE}/postgres"
    settings = ["--env", f"AFTERLIFE_SITE_KEY={secret}", "--env", f"DATABASE_URL_UNPOOLED={address}"]
    settings += ["--link", DATABASE]

    def start() -> None:
        remove(NAME)
        docker("run", "--detach", "--name", NAME, *SMALL, "--cpus", "1", *settings,
               "--env", "PORT=10000", "--publish", f"127.0.0.1:{PORT}:10000", "afterlife-site")  # fmt: skip
        wait_until_it_answers()

    try:
        docker(
            "run",
            "--detach",
            "--name",
            DATABASE,
            "--env",
            "POSTGRES_PASSWORD=only-here",
            "postgres:18-alpine",
        )
        for _ in range(60):
            ready = ["docker", "exec", DATABASE, "pg_isready", "--host", "127.0.0.1"]
            if subprocess.run(ready, check=False, capture_output=True).returncode == 0:
                break
            time.sleep(1)
        said = docker("run", "--rm", *settings, "afterlife-site", "afterlife", "site", "--first-admin", "Ada")
        key = said.split("shown only now:")[1].split()[0]
        start()
        about = json.loads(ask("GET", "/api/about")[2])
        check("people can ask for an account", about["account_requests"] and not about["demo"], about)
        check("it says where everything is", "one database" in about["notice"], about)
        login = {"email": "ada@example.com", "password": "a long enough password"}
        status, _, answer = ask("PUT", "/api/me/login", body=login | {"proof": key}, key=key)
        check("the admin chooses a password", status == 200, answer)
        docker("pause", NAME)
        time.sleep(15)
        docker("unpause", NAME)
        status, _, answer = ask("POST", "/api/assets", body=b"keep me", key=key)
        check("the first file after a pause is kept", status == 201, answer)
        file = json.loads(answer)["id"]
        start()
        status, headers, answer = ask("POST", "/api/session/password", body=login)
        check("the password works in a new container", status == 200, answer)
        cookie = headers["set-cookie"].split(";")[0]
        status, _, answer = ask("GET", f"/api/assets/{file}", cookie)
        check("the file is still there", status == 200, answer)
        status, _, answer = ask("GET", f"/api/assets/{file}/versions/1/content", cookie)
        check("and still the same", answer == b"keep me", answer)
    finally:
        remove(NAME, DATABASE)


if __name__ == "__main__":
    sys.exit(main())
