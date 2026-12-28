"""What Prometheus reads at /metrics.

Only numbers and the names of nodes. No titles, people or digests: whoever watches the machinery does not have
to know what is in the archive.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from typing import Any

from prometheus_client import CollectorRegistry, Counter, Histogram, ProcessCollector
from prometheus_client.core import GaugeMetricFamily, InfoMetricFamily, Metric
from sqlalchemy import func, select

from afterlife import __version__

from .db import Deletion, Fragment, NodeState, Object
from .ledger import count_unrecovered
from .service import Vault

METHODS = {"GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"}
SECONDS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30)


def seconds(moment: str) -> float:
    return datetime.fromisoformat(moment).timestamp()


class Metrics:
    def __init__(self, vault: Vault) -> None:
        self.registry = CollectorRegistry()
        self._vault = vault
        self._counted: dict[str, Any] | None = None
        self._checked, self._damaged, self._repaired = (
            Counter(f"afterlife_copies_{what}", text, registry=self.registry)
            for what, text in (
                ("checked", "Copies read back by the monitor"),
                ("damaged", "Copies that the monitor found changed or missing"),
                ("repaired", "Copies that the monitor restored"),
            )
        )
        self._answers = Histogram(
            "afterlife_http_answer_seconds",
            "Time until an answer begins",
            ["method", "route", "status"],
            buckets=SECONDS,
            registry=self.registry,
        )
        self.registry.register(self)
        ProcessCollector(registry=self.registry)

    def answered(self, method: str, route: str, status: int, took: float) -> None:
        # Anyone can make up a method, and every new one would take up memory for good.
        method = method if method in METHODS else "other"
        self._answers.labels(method, route, f"{status // 100}xx").observe(took)

    def heard(self, topic: str) -> None:
        """Count a monitoring round once, when it is announced."""
        done = self._vault.monitor.last_run
        if topic == "monitor" and done and done is not self._counted:
            self._counted = done
            self._checked.inc(done["checked"])
            self._damaged.inc(done["damaged"])
            self._repaired.inc(done["repaired"])

    def describe(self) -> list[Metric]:
        """Nothing yet. Without this, registering would already ask the database."""
        return []

    def collect(self) -> Iterator[Metric]:
        vault, settings = self._vault, self._vault.settings
        yield InfoMetricFamily("afterlife", "This vault", {"version": __version__, "name": settings.name})

        def gauge(name: str, text: str, value: float | None) -> Iterator[Metric]:
            # A number that is not known is left out, which alerts can tell apart from zero.
            if value is not None:
                yield GaugeMetricFamily(f"afterlife_{name}", text, value)

        with vault.db.read() as session:
            states = {state.name: state for state in session.scalars(select(NodeState))}
            up = {node.name for node in vault.nodes if node.name in states and states[node.name].up}
            good = (
                select(Fragment.object_id, func.count().label("good"))
                .where(Fragment.state == "intact", Fragment.node.in_(up))
                .group_by(Fragment.object_id)
                .subquery()
            )
            left = func.coalesce(good.c.good, 0)
            contents = session.execute(
                select(Object.k, Object.n, left, func.count())
                .outerjoin(good, good.c.object_id == Object.id)
                .where(Object.committed)
                .group_by(Object.k, Object.n, left)
            ).all()
            oldest = session.scalar(
                select(func.min(Fragment.checked_at)).where(Fragment.state == "intact", Fragment.node.in_(up))
            )
            waiting = (
                session.scalar(select(func.count()).select_from(Deletion).where(Deletion.done_at.is_(None)))
                or 0
            )
            missing = count_unrecovered(session)

        yield from self._nodes(states, up)
        files = GaugeMetricFamily(
            "afterlife_files",
            "Distinct files kept, by whether every copy is intact and within reach",
            labels=["state"],
        )
        count = {"safe": 0, "weakened": 0, "unreadable": 0}
        for k, n, intact, number in contents:
            count["safe" if intact >= n else "weakened" if intact >= k else "unreadable"] += number
        for state, number in count.items():
            files.add_metric([state], number)
        yield files
        yield from gauge(
            "versions_missing",
            "Versions in the history that a recovery has not found on any node yet",
            missing,
        )
        yield from gauge(
            "spare_copies",
            "How many more copies or pieces the worst protected file can lose and still be read",
            min((intact - k for k, _, intact, _ in contents), default=None),
        )
        yield from gauge(
            "oldest_check_timestamp_seconds",
            "When the copy that was not checked for the longest time was last checked",
            seconds(oldest) if oldest else None,
        )
        yield from gauge(
            "check_interval_seconds",
            "How often every copy should be checked",
            settings.audit_every_seconds,
        )
        yield from gauge("deletions_waiting", "Copies that still have to be deleted", waiting)

        head = vault.ledger.witnessed_head()
        yield from gauge("ledger_entries", "Entries in the history", vault.ledger.size())
        yield from gauge(
            "ledger_witnessed_entries", "Entries that enough nodes have signed for", head.size if head else 0
        )
        done = vault.monitor.last_round()
        yield from gauge(
            "round_timestamp_seconds",
            "When the last monitoring round ended",
            seconds(done["at"]) if done else None,
        )
        yield from gauge(
            "round_duration_seconds", "How long it took", done["duration_ms"] / 1000 if done else None
        )
        yield from gauge("leads", "Whether this vault does the background work", bool(vault.members.leads))
        if vault.members.shared:
            running = sum(member["answering"] for member in vault.members.listing())
            yield from gauge("vaults", "Vaults that share this archive and are running", running)
        # The same people whom an admin sees marked on the People page.
        started = len(vault.handover.running())
        yield from gauge("handovers_started", "People whose files are passed on unless they sign in", started)
        kit = vault.kits.status()
        yield from gauge("recovery_key", "Whether there is a recovery key", bool(kit["recipient"]))
        yield from gauge("recovery_kit_nodes", "Nodes that hold the newest recovery kit", len(kit["nodes"]))
        yield from gauge(
            "recovery_kit_confirmed_timestamp_seconds",
            "When enough nodes last confirmed that they hold it",
            seconds(kit["confirmed_at"]) if kit["confirmed_at"] else None,
        )

    def _nodes(self, states: dict[str, NodeState], up: set[str]) -> Iterator[Metric]:
        def family(name: str, text: str) -> GaugeMetricFamily:
            return GaugeMetricFamily(f"afterlife_node_{name}", text, labels=["node", "zone"])

        answering = family("up", "Whether the node answers")
        distrusted = family("distrusted", "Whether the node did something that it never should")
        stored = family("stored_bytes", "What the node holds")
        free = family("disk_free_bytes", "Free space on its disk")
        total = family("disk_total_bytes", "Size of its disk")
        for node in self._vault.nodes:
            state, labels = states.get(node.name), [node.name, node.zone]
            answering.add_metric(labels, node.name in up)
            distrusted.add_metric(labels, bool(state and state.complaint))
            if state and state.disk_total:
                stored.add_metric(labels, state.bytes)
                free.add_metric(labels, state.disk_free)
                total.add_metric(labels, state.disk_total)
        yield from (answering, distrusted, stored, free, total)
