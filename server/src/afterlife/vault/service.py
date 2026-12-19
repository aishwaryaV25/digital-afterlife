"""Everything a running vault is made of, wired together once."""

from __future__ import annotations

import logging
from collections.abc import Callable

from afterlife.core.checkpoint import Signer
from afterlife.only_one import OnlyOne

from .archive import Archive
from .config import Settings
from .db import Database
from .kit import Kits
from .ledger import Ledger
from .monitor import Monitor
from .nodes import Nodes
from .objects import Objects
from .people import People
from .rebuilds import Rebuilds
from .requests import Requests

log = logging.getLogger("afterlife.vault")


class Vault:
    def __init__(
        self,
        settings: Settings,
        *,
        nodes: Nodes | None = None,
        signer: Signer | None = None,
        changed: Callable[[str], None] = lambda _topic: None,
    ) -> None:
        self.settings = settings
        self._only_one = OnlyOne(settings.data / "vault.lock")
        self.db = Database(settings.url)
        try:
            self.db.claim()
        except BaseException:
            self._only_one.release()
            raise
        self.db.migrate()
        self.nodes = nodes or Nodes.connect(settings.nodes, settings.node_timeout)
        self.ledger = Ledger(self.db, self.nodes, settings.data, settings.name, settings.quorum, signer)
        self.objects = Objects(
            self.db, self.nodes, self.ledger, settings.data / "scratch", settings.relocate_after_seconds
        )
        self.kits = Kits(settings.data, settings.name, self.db, self.nodes, self.ledger, changed)
        self.people = People(self.db, self.ledger, settings.session_hours, changed=self.kits.nudge)
        self.requests = Requests(self.db, self.people, changed=self.kits.nudge)
        self.archive = Archive(settings, self.db, self.nodes, self.ledger, self.objects, changed)
        self.monitor = Monitor(
            settings,
            self.db,
            self.nodes,
            self.ledger,
            self.objects,
            self.archive,
            changed,
            on_return=self._finish_recovery,
        )
        self.rebuilds = Rebuilds(settings, self.db, self.ledger, self.objects, self.archive, changed)

    def _finish_recovery(self) -> None:
        from .resurrect import finish

        try:
            finish(self)
        except Exception:
            # The monitor has other things to do, and comes back to this.
            log.exception("what a recovery is still missing could not be brought back")

    def start(self) -> None:
        """Begin the background work."""
        self.monitor.start()
        self.rebuilds.start()
        self.kits.start()

    def close(self) -> None:
        self.kits.stop()
        self.rebuilds.stop()
        self.monitor.stop()
        self.ledger.stop()
        self.nodes.close()
        self.db.close()
        self._only_one.release()
