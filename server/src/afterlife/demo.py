"""Content for trying the system out: the invented archive of an invented harbour.

Everything goes through the same code as a real upload, including the damage and its repair.
"""

from __future__ import annotations

import hashlib
import io
import math
import random
import struct
import time
import wave
import zipfile
import zlib
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select

from .vault.archive import Submission
from .vault.db import Asset, Fragment, NodeState, User, Version
from .vault.handover import Wish, Wishes
from .vault.kit import key_from, write_secret
from .vault.people import VISITOR
from .vault.service import Vault

CURATOR = "Demo curator"

LOG = """\
LANTERN HARBOUR. Keeper's log, January 1911

3 Jan   Wind NW 7, rising. Lamp lit 16.10. Two trawlers sheltering behind the east wall.
4 Jan   Gale from the NW all night. {oil} of oil used. Glass on the seaward side cracked.
5 Jan   Wind easing. Replaced the pane with the spare from the store. No vessels.
9 Jan   Fog from 05.30. Signal sounded for eleven hours. {relief}
14 Jan  Relief boat landed stores, post and a new clock.
"""


def seed(vault: Vault, samples: Path | None) -> None:
    """Fill an empty vault. Does nothing if anyone is already there."""
    if vault.people.everyone():
        return
    _wait_for_nodes(vault)
    curator, _ = vault.people.add(CURATOR, "admin")
    maya, _ = vault.people.add("Maya Okafor", "archivist")
    ines, _ = vault.people.add("Ines Carvalho", "reader")
    # A real vault shows this once and keeps it nowhere. Here it is kept, so that a recovery can be tried out.
    recovery_key = vault.kits.new_key(curator.id)
    write_secret(vault.settings.data / "demo-recovery-key.txt", recovery_key.encode("ascii"))
    vault.kits.confirm_key(key_from(recovery_key).recipient, curator.id)

    def add(user: User, name: str, data: bytes, asset_id: str | None = None, **about: str) -> str:
        with vault.objects.workspace() as folder:
            path = folder / "upload"
            path.write_bytes(data)
            submission = Submission(
                path=path, filename=name, sha256=hashlib.sha256(data).hexdigest(), size=len(data), **about
            )
            return vault.archive.ingest(user, submission, asset_id)[0]

    add(
        maya,
        "harbour-opening.swf",
        _flash(),
        title="Harbour website, opening animation",
        description="The animation that greeted visitors to the harbour's first website.",
        source="Backup disc found in the harbour office, 2019",
    )
    mistake = add(maya, "visitor-list.csv", b"name,phone\nexample,000\n", title="Visitor contact list")
    vault.archive.withdraw(maya, mistake)
    readings = add(
        maya,
        "tide-gauge-1908-1912.csv",
        _tide_gauge(),
        title="Tide gauge readings, 1908 to 1912",
        description="Hourly water levels copied from the paper rolls of the east wall gauge.",
        source="Transcribed from paper rolls",
        policy_id="coded-3-5",
    )
    add(
        curator,
        "fog-signal.wav",
        _fog_signal(),
        title="Fog signal, reconstructed",
        description="The two-tone signal, rebuilt from the engineer's description of its pitches.",
        policy_id="copies-5",
    )
    if project := tide_table(samples):
        add(
            curator,
            "tide-table.zip",
            project,
            title="Tide table program",
            description="Prints a day of predicted tides. Archived with its one library and expected output.",
            policy_id="copies-5",
        )
    log = add(
        maya,
        "keepers-log-1911-01.txt",
        LOG.format(oil="Three gallons", relief="Relief expected Thursday.").encode(),
        title="Keeper's log, January 1911",
        description="Transcript of the first pages of the surviving volume.",
        source="Transcribed from the bound original",
    )
    for note, oil, relief in (
        ("Corrected the oil measure after a second reading", "Two gallons", "Relief expected Thursday."),
        ("Filled the gap on 9 January", "Two gallons", "Relief expected Thursday, weather allowing."),
    ):
        text = LOG.format(oil=oil, relief=relief).encode()
        add(maya, "keepers-log-1911-01.txt", text, log, note=note)
    photo = add(
        curator,
        "lamp-room-at-dusk.png",
        _picture(),
        title="Lighthouse at dusk",
        description="Drawing used on the cover of the 1974 visitor guide.",
        source="Scan of the printed cover",
    )
    for asset in (readings, log):
        vault.archive.share(maya, asset, ines.id, allowed=True)
    if vault.settings.demo_read_only:
        visitor, _ = vault.people.add(VISITOR, "reader")
        with vault.db.read() as session:
            shown = session.scalars(select(Asset).where(Asset.withdrawn_at.is_(None))).all()
        owners = {curator.id: curator, maya.id: maya}
        for asset in shown:
            vault.archive.share(owners[asset.owner_id], asset.id, visitor.id, allowed=True)
    in_five_years = f"{datetime.now(UTC).year + 5}-06-21"
    gifts = [Wish(maya.id), Wish(ines.id, photo, in_five_years)]
    vault.handover.save(curator, Wishes(180, 30, needed=2, helpers=[maya.id, ines.id], gifts=gifts))
    vault.handover.save(maya, Wishes(365, 30, needed=1, helpers=[curator.id], gifts=[Wish(ines.id)]))
    _rehearse_damage(vault, curator, photo)
    vault.monitor.tick(check_everything=True)


def _wait_for_nodes(vault: Vault, seconds: float = 60) -> None:
    """Containers start in any order. The samples are stored on all five nodes, so let them arrive first."""
    until = time.monotonic() + seconds
    while True:
        vault.monitor.tick()
        with vault.db.read() as session:
            up = session.scalar(select(func.count()).where(NodeState.up)) or 0
        if up == len(vault.nodes) or time.monotonic() > until:
            return
        time.sleep(1)


def _rehearse_damage(vault: Vault, curator: User, asset_id: str) -> None:
    """Break one copy, so that the first history anyone opens shows a detection and a repair."""
    if not vault.settings.allow_faults:
        return
    with vault.db.read() as session:
        home = session.execute(
            select(Fragment.node, Fragment.sha256, Fragment.object_id)
            .join(Version, Version.object_id == Fragment.object_id)
            .where(Version.asset_id == asset_id, Fragment.position == 0)
        ).one()
    vault.nodes[home.node].inject("corrupt", home.sha256)
    with vault.db.write() as session:
        vault.ledger.append(
            session, "drill.run", actor=curator.id, asset=asset_id, node=home.node, action="corrupt"
        )
    vault.objects.verify(home.object_id)
    vault.objects.repair(home.object_id)


# --- the files ------------------------------------------------------------------------------------------


def tide_table(samples: Path | None) -> bytes | None:
    folder = samples / "tide-table" if samples else None
    if folder is None or not folder.is_dir():
        return None
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                # A fixed date, so the same project always gives the same archive.
                name = path.relative_to(samples or folder).as_posix()
                archive.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), path.read_bytes())
    return result.getvalue()


def _tide_gauge() -> bytes:
    noise = random.Random(1908)
    lines = ["station,hours_since_1908,level_m"]
    for hour in range(0, 43_848, 3):
        level = 2.4 + 1.5 * math.cos(hour / 12.42 * math.tau) + 0.45 * math.cos(hour / 12 * math.tau)
        lines.append(f"east-wall,{hour},{level + noise.gauss(0, 0.04):.2f}")
    return ("\n".join(lines) + "\n").encode()


def _fog_signal(rate: int = 11_025) -> bytes:
    samples = bytearray()
    for tone, seconds in ((185.0, 1.6), (123.5, 1.2), (0.0, 0.6)):
        count = int(rate * seconds)
        for index in range(count):
            envelope = min(1.0, index / 900, (count - index) / 900)
            phase = math.tau * tone * index / rate
            wobble = math.sin(phase) + 0.4 * math.sin(2 * phase)
            samples += struct.pack("<h", int(15_000 * envelope * wobble))
    result = io.BytesIO()
    with wave.open(result, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(bytes(samples))
    return result.getvalue()


def _picture(width: int = 640, height: int = 420) -> bytes:
    """A lighthouse at dusk, as a PNG written by hand."""
    grain = random.Random(7)
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        sky = y / (height * 0.72)
        for x in range(width):
            if y > height * 0.72:
                ripple = 12 * math.sin(x / 17 + y * 1.7) * (y / height)
                colour = (34 + ripple, 58 + ripple, 78 + ripple)
            else:
                colour = (58 + 168 * sky**2, 84 + 78 * sky, 122 - 16 * sky)
            land = height * 0.72 - 46 * math.exp(-(((x - 430) / 120) ** 2))
            tower = 12 + (y - 150) * 0.045
            if abs(x - 430) < tower and 150 < y < land + 6:
                colour = (214, 206, 190) if (y - 150) // 34 % 2 else (126, 54, 50)
            elif abs(x - 430) < 11 and 126 < y <= 150:
                colour = (250, 226, 150)
            elif y > land and y <= height * 0.72:
                colour = (30, 40, 42)
            elif 60 < y < 220 and x < 420 and abs(y - 138 + (420 - x) * 0.09) < (420 - x) * 0.07:
                colour = tuple(c + 30 * (1 - (420 - x) / 420) for c in colour)
            noise = grain.uniform(-5, 5)
            rows += bytes(max(0, min(255, int(c + noise))) for c in colour)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + chunk(b"IEND", b"")
    )


def _flash() -> bytes:
    """The smallest honest Flash 7 movie: a blue stage, one frame, the end."""
    stage = bytes([0x78, 0x00, 0x05, 0x5F, 0x00, 0x00, 0x0F, 0xA0, 0x00])
    body = stage + struct.pack("<HH", 12 << 8, 1)
    body += struct.pack("<H", (9 << 6) | 3) + bytes([0x1E, 0x4A, 0x66])
    body += struct.pack("<H", 1 << 6) + struct.pack("<H", 0)
    return b"FWS" + bytes([7]) + struct.pack("<I", len(body) + 8) + body
