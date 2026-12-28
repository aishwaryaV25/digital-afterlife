"""Real storage nodes on this computer, each in its own process. Used by the demo, the benchmark and tests."""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx2
import uvicorn
from pydantic import SecretStr

from .node.app import NodeSettings, create_node
from .node.table import connect
from .vault.config import NodeAddress

HOST = "127.0.0.1"
ZONES = ("Harbour", "Harbour", "Hillside", "Hillside", "Island")


class CannotStart(RuntimeError):
    """A node process did not come up."""


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        return probe.getsockname()[1]


class Cluster:
    """Storage nodes that can be stopped and started for real. They exit when this process does."""

    def __init__(
        self,
        root: Path,
        count: int = 5,
        first_port: int | None = None,
        *,
        together: bool = False,
        database: str | None = None,
        room: int = 1 << 30,
    ) -> None:
        """If they run together, they share this process. That saves most of the memory and time to start, for
        a small computer, but then none of them can be stopped while the others go on.

        With a database they keep everything in there, and nothing in the folder."""
        if database and not together:
            raise ValueError("nodes that share a database run together")
        root.mkdir(parents=True, exist_ok=True)
        self._root, self._together = root, together
        self._processes: dict[str, subprocess.Popen[bytes]] = {}
        self._ports = {
            f"node-{index + 1}": first_port + index if first_port else free_port() for index in range(count)
        }
        self._database, self._room = database, room
        self._engine = connect(database) if database else None
        keep = root / "node-secret"
        if not keep.exists():
            keep.write_text(secrets.token_urlsafe(32))
        self.secret = keep.read_text()
        try:
            self.start(*self._ports)
        except BaseException:
            self.close()
            raise

    @property
    def addresses(self) -> list[NodeAddress]:
        return [
            NodeAddress(
                name=name,
                url=f"http://{HOST}:{port}",
                zone="One database" if self._database else ZONES[index % len(ZONES)],
                secret=self.secret,  # type: ignore[arg-type]
            )
            for index, (name, port) in enumerate(self._ports.items())
        ]

    def folder(self, name: str) -> Path:
        return self._root / name

    def start(self, *names: str) -> None:
        for name in names:
            self._launch(name)
        for name in names:
            self._wait(name)

    def stop(self, name: str) -> None:
        """End the process without warning, as a power cut would."""
        if self._together:
            raise RuntimeError("Nodes that run together end with this process.")
        process = self._processes.pop(name)
        process.kill()
        process.wait()

    def close(self) -> None:
        # Those that share this process have none of their own, and end with it.
        for name in list(self._processes):
            self.stop(name)
        if self._engine:
            self._engine.dispose()

    def _launch(self, name: str) -> None:
        port = self._ports[name]
        with socket.socket() as probe:
            # Windows takes two seconds to say that nobody is there. Anyone who is answers at once.
            probe.settimeout(0.2)
            if probe.connect_ex((HOST, port)) == 0:
                raise CannotStart(f"Port {port} is already in use, so {name} cannot start there.")
        if self._together:
            secret = SecretStr(self.secret)
            kept = {"database_url": self._database, "database_room": self._room} if self._database else {}
            # Only a demonstration may be damaged on purpose.
            about = NodeSettings(
                name=name, secret=secret, data=self.folder(name), faults=not self._database, **kept
            )
            node = create_node(about, self._engine)
            config = uvicorn.Config(node, host=HOST, port=port, log_level="warning", access_log=False)
            threading.Thread(target=uvicorn.Server(config).run, name=name, daemon=True).start()
            return
        settings = {
            "AFTERLIFE_NODE_NAME": name,
            "AFTERLIFE_NODE_SECRET": self.secret,
            "AFTERLIFE_NODE_DATA": str(self.folder(name)),
            "AFTERLIFE_NODE_FAULTS": "true",
            "PYTHONPATH": os.pathsep.join(filter(None, sys.path)),
        }
        self._processes[name] = subprocess.Popen(
            [sys.executable, "-m", "afterlife.local", str(port)],
            env=os.environ | settings,
            stdin=subprocess.PIPE,
        )

    def _wait(self, name: str) -> None:
        headers = {"authorization": f"Bearer {self.secret}"}
        # Every step takes a while if the database is on another continent.
        deadline, patience = (time.monotonic() + 90, 20) if self._database else (time.monotonic() + 30, 2)
        while time.monotonic() < deadline:
            if name in self._processes and self._processes[name].poll() is not None:
                raise CannotStart(f"{name} stopped as it was starting. Its message is above.")
            try:
                url = f"http://{HOST}:{self._ports[name]}/health"
                if httpx2.get(url, headers=headers, timeout=patience).status_code == 200:
                    return
            except httpx2.HTTPError:
                pass
            time.sleep(0.05)
        raise CannotStart(f"{name} did not answer in time.")


def _exit_with_parent() -> None:
    """The parent holds the other end of this pipe. It closes however the parent ends."""
    sys.stdin.buffer.read()
    os._exit(0)


if __name__ == "__main__":
    threading.Thread(target=_exit_with_parent, daemon=True).start()
    node = create_node(NodeSettings())  # type: ignore[call-arg]
    uvicorn.run(node, host=HOST, port=int(sys.argv[1]), log_level="warning")
