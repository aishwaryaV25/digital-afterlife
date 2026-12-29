"""Everything a running vault is made of, wired together once."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from sqlalchemy import exists, select

from afterlife.core.checkpoint import SIGNATURE, Signer
from afterlife.only_one import OnlyOne

from .archive import Archive
from .asking import Asking
from .config import Settings
from .db import Database, Event, Unavailable, fact, state_fact
from .handover import Handover
from .kit import Kits
from .ledger import Ledger
from .logins import Logins
from .members import KITS, NUDGE, Alone, Members, Shared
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
        alone: bool = False,
    ) -> None:
        """`alone` refuses to start while others share the archive, and keeps them out until it is closed."""
        self.settings = settings
        # Set while the vault still serves people, but wants no new ones.
        self.leaving = threading.Event()
        self._only_one = OnlyOne(settings.data / "vault.lock")
        self.members: Members = Alone()
        self.db = Database(settings.url, shared=settings.shared)
        try:
            self.db.claim(alone=alone)
            self.db.migrate()
            # The database drops a connection that was silent for too long, and that can have taken a while.
            self.db.renew_claim()
            if settings.shared:
                self.members = Shared(self.db, settings.instance, settings.silent_after_seconds)
                signer = self._agree_on_a_key(signer)
        except BaseException:
            self.members.stop()
            self.db.close()
            self._only_one.release()
            raise
        signer = signer or Signer.load_or_create(settings.key_path, settings.name, SIGNATURE)
        self.nodes = nodes or Nodes.connect(settings.nodes, settings.node_timeout)
        self.ledger = Ledger(self.db, self.nodes, settings.data, settings.name, settings.quorum, signer)
        self.objects = Objects(
            self.db,
            self.nodes,
            self.ledger,
            settings.data / "scratch",
            settings.relocate_after_seconds,
            self.members,
            encrypt=settings.encrypt,
        )
        self.kits = Kits(
            settings.data,
            settings.name,
            self.db,
            self.nodes,
            self.ledger,
            changed,
            settings.key_path,
            self.members,
        )

        def people_changed() -> None:
            self.kits.nudge()
            changed("people")

        self.people = People(self.db, self.ledger, settings.session_hours, people_changed)
        self.requests = Requests(self.db, self.people, changed=self.kits.nudge)
        self.logins = Logins(self.db, self.ledger, self.people, changed=self.kits.nudge)
        self.archive = Archive(settings, self.db, self.nodes, self.ledger, self.objects, changed)
        self.asking = Asking(settings, self.db)
        self.handover = Handover(self.db, self.ledger, changed)
        self.people.arrived = self.handover.seen_in
        self.people.changing = self.handover.changing
        self.people.after_arrival = lambda: changed("plans")
        self.monitor = Monitor(
            settings,
            self.db,
            self.nodes,
            self.ledger,
            self.objects,
            self.archive,
            changed,
            on_return=self._finish_recovery,
            members=self.members,
            also=self.handover.round,
        )
        self.rebuilds = Rebuilds(
            settings, self.db, self.ledger, self.objects, self.archive, changed, self.members
        )
        self.members.listeners.append(self._heard)

    def _agree_on_a_key(self, signer: Signer | None) -> Signer:
        """Vaults that share an archive have to sign with one key, or the nodes would refuse all but one.

        It is only ever made together with an empty catalogue, and by whoever is there first.
        """
        settings = self.settings
        with self.db.write() as session:
            agreed = fact(session, "vault_key")
            missing = signer is None and not settings.key_path.exists()
            if missing and (agreed or session.scalar(select(exists(select(Event.seq))))):
                raise Unavailable(f"this archive has a signing key already. Put it at {settings.key_path}")
            signer = signer or Signer.load_or_create(settings.key_path, settings.name, SIGNATURE)
            if agreed is None:
                state_fact(session, "vault_key", str(signer.verifier))
            elif agreed != str(signer.verifier):
                raise Unavailable(f"{settings.key_path} is not the key that this archive is signed with")
        return signer

    def _heard(self, topic: str) -> None:
        """What another vault said, or this one to itself on taking the lead."""
        if topic == NUDGE and self.members.leads:
            self.monitor.nudge()
        elif topic == KITS and self.members.leads:
            self.kits.nudge()
        elif topic == "rebuilds":
            self.rebuilds.nudge()

    def _finish_recovery(self) -> None:
        from .resurrect import finish

        try:
            finish(self)
        except Exception:
            # The monitor has other things to do, and comes back to this.
            log.exception("what a recovery is still missing could not be brought back")

    def start(self) -> None:
        """Begin the background work. Where several vaults share an archive, one of them does most of it."""
        self.members.stand()
        self.monitor.start()
        self.rebuilds.start()
        self.kits.start()

    def close(self) -> None:
        self.kits.stop()
        self.rebuilds.stop()
        self.monitor.stop()
        self.ledger.stop()
        self.asking.close()
        self.nodes.close()
        self.members.stop()
        self.db.close()
        self._only_one.release()
