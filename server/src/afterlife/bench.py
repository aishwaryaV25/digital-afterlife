"""Measure what each storage policy costs and how fast it heals, on real node processes.

Everything runs on one computer over loopback, with every node on the same disk. The results compare policies
with each other. They say little about machines in different places.
"""

from __future__ import annotations

import hashlib
import os
import platform
import random
import statistics
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import select

from . import __version__
from .core.erasure import Policy
from .local import Cluster
from .vault.config import DEFAULT_POLICIES, Settings
from .vault.db import Fragment, Object, now
from .vault.objects import Unrecoverable
from .vault.service import Vault

SIZES = {"64 KB": 64 << 10, "2 MB": 2 << 20, "16 MB": 16 << 20}
REPEATS = 5


def _summary(samples: list[float]) -> dict[str, Any]:
    ordered = sorted(samples)
    return {
        "median": round(statistics.median(ordered), 2),
        "low": round(ordered[0], 2),
        "high": round(ordered[-1], 2),
        "samples": [round(sample, 2) for sample in samples],
    }


def _timed(action: Callable[[], Any]) -> float:
    started = time.perf_counter()
    action()
    return (time.perf_counter() - started) * 1000


class _Bench:
    def __init__(self, vault: Vault, cluster: Cluster, folder: Path) -> None:
        self.vault, self.cluster, self.folder = vault, cluster, folder
        self.random = random.Random(2026)

    def stored(self, policy: Policy, size: int) -> tuple[str, float]:
        """Store fresh random bytes, so nothing can be skipped. Returns the object and how long it took."""
        source, data = self.folder / "source", self.random.randbytes(size)
        source.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        started = time.perf_counter()
        with self.vault.objects.locked(digest):
            object_id, _ = self.vault.objects.store(source, digest, size, policy)
        elapsed = (time.perf_counter() - started) * 1000
        with self.vault.db.write() as session:
            session.get_one(Object, object_id).committed = True
        return object_id, elapsed

    def read(self, object_id: str) -> float:
        with self.vault.db.read() as session:
            sha256 = session.get_one(Object, object_id).sha256
        return _timed(lambda: self.vault.objects.read(object_id, sha256, self.folder / "read"))

    def copies(self, object_id: str) -> list[tuple[str, str]]:
        with self.vault.db.read() as session:
            rows = session.execute(
                select(Fragment.node, Fragment.sha256)
                .where(Fragment.object_id == object_id)
                .order_by(Fragment.position)
            )
            return [(row.node, row.sha256) for row in rows]

    def on_disk(self, object_id: str) -> int:
        return sum(
            (self.cluster.folder(node) / "blobs" / sha256[:2] / sha256).stat().st_size
            for node, sha256 in self.copies(object_id)
        )

    def heal(self, object_id: str, action: str) -> float:
        """Damage one copy, notice it, and time putting it right."""
        node, sha256 = self.copies(object_id)[0]
        self.vault.nodes[node].inject(action, sha256)
        self.vault.objects.verify(object_id)
        started = time.perf_counter()
        repair = self.vault.objects.repair(object_id)
        elapsed = (time.perf_counter() - started) * 1000
        if [item["node"] for item in repair.restored] != [node]:
            raise AssertionError("the damaged copy was not repaired")
        return elapsed

    def discard(self, object_id: str) -> None:
        with self.vault.db.write() as session:
            self.vault.objects.release(session, object_id)
        self.vault.objects.process_deletions()


def _one_pass(bench: _Bench, policy: Policy, size: int) -> dict[str, float]:
    object_id, stored = bench.stored(policy, size)
    result = {
        "overhead": bench.on_disk(object_id) / size,
        "store_ms": stored,
        "read_ms": bench.read(object_id),
        "repair_missing_ms": bench.heal(object_id, "delete"),
        "repair_corrupt_ms": bench.heal(object_id, "corrupt"),
    }
    bench.discard(object_id)
    return result


def _timings(bench: _Bench, size: int) -> list[dict[str, Any]]:
    """Take turns between policies, so that a busy moment on this computer does not fall on just one."""
    passes: list[list[dict[str, float]]] = [[] for _ in DEFAULT_POLICIES]
    for turn in range(REPEATS + 1):
        for option, results in zip(DEFAULT_POLICIES, passes, strict=True):
            result = _one_pass(bench, option.policy, size)
            if turn:  # The first turn only warms things up.
                results.append(result)
    return [
        {"size": size, "overhead": round(results[0]["overhead"], 4)}
        | {key: _summary([result[key] for result in results]) for key in results[0] if key != "overhead"}
        for results in passes
    ]


def _survival(bench: _Bench) -> list[dict[str, Any]]:
    """Kill nodes one at a time, and see after which loss each policy stops being readable."""
    held = [bench.stored(option.policy, 1 << 20)[0] for option in DEFAULT_POLICIES]
    homes = [[node for node, _ in bench.copies(object_id)] for object_id in held]
    fewest = min(homes, key=len)
    order = fewest + [node.name for node in bench.vault.nodes if node.name not in fewest]
    steps: list[list[dict[str, Any]]] = [[] for _ in held]
    for count in range(1, len(order) + 1):
        bench.cluster.stop(order[count - 1])
        bench.vault.monitor.poll_nodes()
        for object_id, nodes, results in zip(held, homes, steps, strict=True):
            lost = len(set(nodes) & set(order[:count]))
            if results and (results[-1]["read_ms"] is None or results[-1]["lost"] == lost):
                continue
            try:
                elapsed: float | None = round(bench.read(object_id), 2)
            except Unrecoverable:
                elapsed = None
            results.append({"lost": lost, "read_ms": elapsed})
    return [
        {"steps": results, "survived": sum(step["read_ms"] is not None for step in results)}
        for results in steps
    ]


def run(folder: Path, say: Callable[[str], None]) -> dict[str, Any]:
    """Measure every default policy at every size. Takes about a minute."""
    started = time.perf_counter()
    say("Starting five storage nodes")
    cluster = Cluster(folder / "nodes")
    try:
        vault = Vault(Settings(data=folder / "vault", nodes=cluster.addresses, allow_faults=True))
        try:
            vault.monitor.poll_nodes()
            bench = _Bench(vault, cluster, folder)
            sizes = {}
            for label, size in SIZES.items():
                say(f"Storing, reading and repairing {label}")
                sizes[label] = _timings(bench, size)
            say("Killing nodes one at a time")
            survival = _survival(bench)
        finally:
            vault.close()
    finally:
        cluster.close()
    return {
        "schema": 1,
        "measured_at": now(),
        "software": __version__,
        "repeats": REPEATS,
        "nodes": len(cluster.addresses),
        "took_seconds": round(time.perf_counter() - started, 1),
        "machine": {
            "system": platform.system(),
            "processors": os.cpu_count(),
            "python": platform.python_version(),
        },
        "policies": [
            {
                "id": option.id,
                "label": option.label,
                "k": option.k,
                "n": option.n,
                "sizes": {label: results[index] for label, results in sizes.items()},
                "survival": survival[index],
            }
            for index, option in enumerate(DEFAULT_POLICIES)
        ],
    }
