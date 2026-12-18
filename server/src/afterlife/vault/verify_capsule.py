#!/usr/bin/env python3
"""Check a Digital Afterlife capsule. Needs Python 3.8 or later and nothing else.

    python verify.py                         check the capsule this file is in
    python verify.py FOLDER                  check another one
    python verify.py --vault-key KEY         also insist on a vault key you obtained separately

It re-hashes every file, checks that the vault signed the list of them, that the preservation manifests
describe the originals, and that each manifest is proved by a ledger checkpoint which the vault signed and its
storage nodes cosigned.

The keys are inside the capsule, so on their own they prove only that the capsule agrees with itself. To know
who made it, compare the vault key printed below with one you got some other way. A capsule holds the versions
that existed when it was made. It cannot show whether there have been others since.
"""

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent

# --- Ed25519 signature checking, following RFC 8032 section 5.1.7 ---------------------------------------

P = 2**255 - 19
Q = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
SQRT = pow(2, (P - 1) // 4, P)


def _add(a, b):
    """Add points in extended coordinates."""
    u, v = (a[1] - a[0]) * (b[1] - b[0]) % P, (a[1] + a[0]) * (b[1] + b[0]) % P
    c, d = 2 * a[3] * b[3] * D % P, 2 * a[2] * b[2] % P
    e, f, g, h = v - u, d - c, d + c, v + u
    return e * f % P, g * h % P, f * g % P, e * h % P


def _multiply(scalar, point):
    result = (0, 1, 1, 0)
    while scalar:
        if scalar & 1:
            result = _add(result, point)
        point = _add(point, point)
        scalar >>= 1
    return result


def _recover_x(y, sign):
    if y >= P:
        return None
    square = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    if square == 0:
        return None if sign else 0
    x = pow(square, (P + 3) // 8, P)
    if (x * x - square) % P:
        x = x * SQRT % P
    if (x * x - square) % P:
        return None
    return P - x if x & 1 != sign else x


def _point(data):
    number = int.from_bytes(data, "little")
    y = number & ((1 << 255) - 1)
    x = _recover_x(y, number >> 255)
    return None if x is None else (x, y, 1, x * y % P)


BASE_Y = 4 * pow(5, P - 2, P) % P
BASE = (_recover_x(BASE_Y, 0), BASE_Y, 1, _recover_x(BASE_Y, 0) * BASE_Y % P)


def ed25519_valid(public, message, signature):
    if len(public) != 32 or len(signature) != 64:
        return False
    key, commitment = _point(public), _point(signature[:32])
    scalar = int.from_bytes(signature[32:], "little")
    if key is None or commitment is None or scalar >= Q:
        return False
    challenge = int.from_bytes(hashlib.sha512(signature[:32] + public + message).digest(), "little") % Q
    left, right = _multiply(scalar, BASE), _add(commitment, _multiply(challenge, key))
    return (left[0] * right[2] - right[0] * left[2]) % P == 0 and (
        left[1] * right[2] - right[1] * left[2]
    ) % P == 0


# --- checkpoints and proofs -----------------------------------------------------------------------------


def parse_key(text):
    name, identifier, encoded = text.strip().split("+", 2)
    raw = base64.b64decode(encoded, validate=True)
    expected = hashlib.sha256(name.encode() + b"\n" + raw).digest()[:4]
    if len(raw) != 33 or expected.hex() != identifier:
        raise ValueError("malformed key for " + name)
    return {"name": name, "kind": raw[0], "public": raw[1:], "id": expected}


def parse_note(text):
    """A C2SP signed note: some text, an empty line, and signatures."""
    body, _, tail = text.partition("\n\n")
    signatures = []
    for line in tail.splitlines():
        _dash, name, encoded = line.split(" ")
        signatures.append((name, base64.b64decode(encoded, validate=True)))
    return {"body": (body + "\n").encode(), "lines": body.split("\n"), "signatures": signatures}


def parse_checkpoint(text):
    note = parse_note(text)
    origin, size, root = note["lines"]
    return dict(note, origin=origin, size=int(size), root=base64.b64decode(root, validate=True))


def signed_by(note, key):
    for name, blob in note["signatures"]:
        if name != key["name"] or blob[:4] != key["id"]:
            continue
        if key["kind"] == 1 and ed25519_valid(key["public"], note["body"], blob[4:]):
            return True
        if key["kind"] == 4:
            moment = int.from_bytes(blob[4:12], "big")
            message = "cosignature/v1\ntime {}\n".format(moment).encode() + note["body"]
            if ed25519_valid(key["public"], message, blob[12:]):
                return True
    return False


def included(entry, index, size, proof, root):
    """RFC 9162 section 2.1.3.2."""
    if not 0 <= index < size:
        return False
    result, last = hashlib.sha256(b"\x00" + entry).digest(), size - 1
    for sibling in proof:
        if last == 0:
            return False
        if index & 1 or index == last:
            result = hashlib.sha256(b"\x01" + sibling + result).digest()
            while not index & 1 and index:
                index >>= 1
                last >>= 1
        else:
            result = hashlib.sha256(b"\x01" + result + sibling).digest()
        index >>= 1
        last >>= 1
    return last == 0 and result == root


# --- the capsule ----------------------------------------------------------------------------------------


def sha256_of(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            result.update(block)
    return result.hexdigest()


def inside(root, relative):
    path = (root / relative).resolve()
    if root not in path.parents:
        raise ValueError("a listed path leaves the capsule: " + relative)
    return path


class Results:
    def __init__(self):
        self.failed = 0

    def check(self, holds, message):
        print(("  ok    " if holds else "  FAIL  ") + message)
        self.failed += not holds
        return holds


def listed_files(lines):
    """Path and digest from the lines of a checksum file, where a percent sign is written %25."""
    pairs = (line.split(maxsplit=1) for line in lines)
    return {unquote(relative): digest for digest, relative in pairs}


def check_files(results, root, contents):
    """Every file must match the signed list, and nothing may be missing from it or added to it."""
    # These two hold the signature and the BagIt checksum of it, so they cannot be in the list themselves.
    outside = {"proof/contents.txt", "tagmanifest-sha256.txt"}
    present = set()
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            results.check(False, name + " is a link or something else that no capsule contains")
        elif path.is_file():
            present.add(name)
    for relative, digest in sorted(contents.items()):
        path = inside(root, relative)
        results.check(path.is_file() and sha256_of(path) == digest, relative)
    for extra in sorted(present - contents.keys() - outside):
        results.check(False, extra + " is not in the signed list")
    originals = {name for name in contents if name.startswith("data/")}
    about = contents.keys() - originals | {"proof/contents.txt"}
    for name, expected in (("manifest-sha256.txt", originals), ("tagmanifest-sha256.txt", about)):
        listing = listed_files((root / name).read_text(encoding="utf-8").splitlines())
        agrees = listing.keys() == expected and all(
            digest == contents.get(relative, sha256_of(inside(root, relative)))
            for relative, digest in listing.items()
        )
        results.check(agrees, name + " agrees with it")


def check_version(results, root, number, asset, previous, checkpoint):
    """Check one version and return the digest of its manifest, which the next version has to name."""
    folder = root / "proof" / "v{}".format(number)
    manifest_bytes = (folder / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    payload = [path for path in (root / "data" / folder.name).iterdir() if path.is_file()]
    results.check(
        len(payload) == 1 and sha256_of(payload[0]) == manifest["file"]["sha256"],
        "the manifest describes this file",
    )
    results.check(
        manifest["asset"]["id"] == asset
        and manifest["version"]["number"] == number
        and manifest["version"]["previous_manifest_sha256"] == previous,
        "it follows on from the version before" if previous else "it is the first version of this asset",
    )
    digest = hashlib.sha256(manifest_bytes).hexdigest()
    entry_bytes = (folder / "ledger-entry.json").read_bytes()
    entry = json.loads(entry_bytes.decode("utf-8"))
    results.check(
        entry["type"] == "version.added"
        and entry["asset"] == asset
        and entry["data"]["manifest_sha256"] == digest
        and entry["data"]["version"] == number,
        "the ledger recorded this manifest on " + entry["at"],
    )
    inclusion = json.loads((folder / "inclusion.json").read_text(encoding="utf-8"))
    results.check(
        included(
            entry_bytes,
            inclusion["index"],
            checkpoint["size"],
            [bytes.fromhex(item) for item in inclusion["proof"]],
            checkpoint["root"],
        ),
        "that entry is in the checkpoint, at position {}".format(inclusion["index"]),
    )
    return digest


def check_capsule(results, root, expected_key):
    keys = json.loads((root / "proof/keys.json").read_text(encoding="utf-8"))
    vault = parse_key(keys["vault"])
    print("Signatures")
    if expected_key:
        results.check(expected_key.strip() == keys["vault"], "the vault key is the one you expected")
    note = parse_note((root / "proof/contents.txt").read_bytes().decode("utf-8"))
    title, asset, versions, made_at = note["lines"][:4]
    results.check(
        vault["kind"] == 1 and title == "digital-afterlife/capsule/1" and signed_by(note, vault),
        "the vault {} signed the list of contents on {}".format(vault["name"], made_at),
    )
    checkpoint = parse_checkpoint((root / "proof/checkpoint.txt").read_bytes().decode("utf-8"))
    results.check(signed_by(checkpoint, vault), "the vault signed the ledger checkpoint")
    nodes = [key for key in map(parse_key, keys["nodes"]) if key["kind"] == 4]
    distinct = {key["public"] for key in nodes}
    witnesses = {key["public"] for key in nodes if signed_by(checkpoint, key)}
    results.check(
        len(witnesses) >= len(distinct) // 2 + 1,
        "{} of {} storage nodes cosigned the checkpoint".format(len(witnesses), len(distinct)),
    )

    print("\nFiles")
    check_files(results, root, listed_files(note["lines"][4:]))

    total, previous = int(versions.split(" ")[0]), None
    results.check(total > 0, "there is at least one version")
    for number in range(1, total + 1):
        print("\nVersion {}".format(number))
        previous = check_version(results, root, number, asset, previous, checkpoint)
    extra = {path.name for path in (root / "data").iterdir()} - {"v{}".format(n) for n in range(1, total + 1)}
    results.check(not extra, "every version in this capsule has been proved")
    print("\nVault key: " + keys["vault"])


def examine(folder, expected_key=None):
    """Run every check, printing each result."""
    results = Results()
    try:
        check_capsule(results, folder.resolve(), expected_key)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        results.check(False, "part of the capsule is missing or unreadable: {!r}".format(error))
    return results


def main():
    parser = argparse.ArgumentParser(description="Check a Digital Afterlife capsule.")
    parser.add_argument("folder", nargs="?", type=Path, default=ROOT, help="the unpacked capsule")
    parser.add_argument("--vault-key", help="the vault key you expect, obtained separately")
    arguments = parser.parse_args()
    results = examine(arguments.folder, arguments.vault_key)
    if not arguments.vault_key:
        print("This key came with the capsule. Compare it with one you obtained another way.")
    if results.failed:
        print("\n{} check(s) failed. Do not rely on this capsule.".format(results.failed))
        return 1
    print("\nEverything in this capsule checks out.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
