"""Export an asset as a capsule: a BagIt (RFC 8493) zip that can be checked without this software."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from importlib import resources
from pathlib import Path

from sqlalchemy import select

from afterlife.core import merkle
from afterlife.core.checkpoint import Verifier

from .db import Asset, Event, User, now
from .objects import Unrecoverable
from .report import render
from .service import Vault

README = """\
{title}
{underline}

This is a preservation capsule for asset {id}, made by {vault}.

  data/       the original files, one folder per version, exactly as they were submitted
  proof/      preservation manifests, ledger entries and the signed checkpoint that covers them
  report.html a readable summary
  verify.py   checks all of the above

To check it, install Python 3.8 or later and run:

  python verify.py

verify.py came to you with the capsule, so someone who altered one could alter the other. If that matters, get
verify.py and the vault's key from a source you trust, and run:

  python verify.py PATH-TO-THIS-FOLDER --vault-key KEY

The folder follows the BagIt standard (RFC 8493), so other preservation tools can read it too. Nothing here
depends on the system that produced it. The files in data/ are the originals and open like any others.
"""

CONTENTS = "digital-afterlife/capsule/1"
_DEVICES = re.compile(r"(?i)^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)")


class NotWitnessedYet(Exception):
    """The ledger entries for this asset are not yet covered by a witnessed checkpoint."""


def portable_name(name: str) -> str:
    """A filename every common system can hold. The manifest keeps the original spelling."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(" .") or "file"
    return f"_{name}" if _DEVICES.match(name) else name


def build(vault: Vault, asset: Asset, reader: User, target: Path, scratch: Path) -> None:
    checkpoint = vault.ledger.witnessed_head()
    with vault.db.read() as session:
        events = {
            event.seq: event
            for event in session.scalars(
                select(Event).where(Event.asset_id == asset.id, Event.type == "version.added")
            )
        }
    keys = vault.ledger.witness_keys()
    added = {json.loads(event.entry)["data"]["version"]: event for event in events.values()}
    if checkpoint is None or any(event.seq >= checkpoint.size for event in added.values()):
        raise NotWitnessedYet
    # The nodes may have changed since this checkpoint was signed. Whoever checks the capsule counts again.
    if sum(Verifier.parse(key).verify(checkpoint) for key in keys) < vault.settings.quorum:
        raise NotWitnessedYet
    if added.keys() != {version.number for version in asset.versions}:
        raise Unrecoverable("a version of this asset is on record but has not been recovered yet")
    leaves = vault.ledger.leaves()[: checkpoint.size]

    root = asset.id
    listing: list[str] = []
    tags: dict[str, bytes] = {}
    total = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as archive:
        for version in asset.versions:
            folder = f"v{version.number}"
            assert version.object_id is not None
            payload = scratch / folder
            vault.archive.check_record(version)
            vault.objects.read(version.object_id, version.sha256, payload)
            name = f"data/{folder}/{portable_name(version.filename)}"
            archive.write(payload, f"{root}/{name}")
            payload.unlink()
            listing.append(f"{version.sha256}  {name.replace('%', '%25')}\n")
            total += version.size

            event = added[version.number]
            proof = [item.hex() for item in merkle.inclusion_proof(leaves, event.seq)]
            tags[f"proof/{folder}/manifest.json"] = version.manifest
            tags[f"proof/{folder}/ledger-entry.json"] = event.entry
            tags[f"proof/{folder}/inclusion.json"] = _json({"index": event.seq, "proof": proof})

        tags["proof/checkpoint.txt"] = checkpoint.text().encode()
        tags["proof/keys.json"] = _json({"vault": str(vault.ledger.signer.verifier), "nodes": keys})
        tags["report.html"] = render(vault, asset, reader).encode()
        tags["README.txt"] = README.format(
            title=asset.title, underline="=" * len(asset.title), id=asset.id, vault=vault.settings.name
        ).encode()
        tags["verify.py"] = (
            resources.files("afterlife.vault")
            .joinpath("verify_capsule.py")
            .read_bytes()
            .replace(b"\r\n", b"\n")
        )
        tags["bagit.txt"] = b"BagIt-Version: 1.0\nTag-File-Character-Encoding: UTF-8\n"
        tags["bag-info.txt"] = (
            f"Bag-Software-Agent: Digital Afterlife Protocol\n"
            f"External-Identifier: {asset.id}\n"
            f"Payload-Oxum: {total}.{len(asset.versions)}\n"
        ).encode()
        tags["manifest-sha256.txt"] = "".join(listing).encode()
        # The listings above are what BagIt asks for, and anyone can rewrite them. This one the vault signs.
        contents = [*listing, *(f"{_digest(data)}  {name}\n" for name, data in tags.items())]
        tags["proof/contents.txt"] = vault.ledger.signer.sign_note(
            f"{CONTENTS}\n{asset.id}\n{len(asset.versions)} versions\n{now()}\n{''.join(sorted(contents))}"
        ).encode()
        tags["tagmanifest-sha256.txt"] = "".join(
            f"{_digest(data)}  {name}\n" for name, data in sorted(tags.items())
        ).encode()
        for name, data in tags.items():
            archive.writestr(f"{root}/{name}", data)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json(value: object) -> bytes:
    return json.dumps(value, indent=1).encode()
