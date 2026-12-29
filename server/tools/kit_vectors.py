"""Write recovery kits for the console's tests, so that its own check is compared with the vault's.

kit.x25519.vectors.json stays as it is. It was made when keys were not safe from quantum computers yet, and
shows that they still work.

python tools/kit_vectors.py > ../web/src/lib/kit.vectors.json
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

from afterlife.core import age
from afterlife.vault import kit

TARGET = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "kit.vectors.json"

secret = str(age.Identity.generate())
key = kit.key_from(secret)
recipient = key.recipient
body = {
    "format": kit.FORMAT,
    "about": kit.ABOUT,
    "vault": "vault.example.org",
    "recipient": recipient,
    "vault_key": "(not a real one)",
    "people": [{"id": "0000-0000-0000-0000", "name": "Zoë", "role": "admin"}] * 3,
    "made_at": "2026-12-18T12:00:00.000Z",
    "entries": 42,
    "root": "0" * 64,
}
sealed = {
    "kit": kit._seal(body, recipient, key.code_key),
    # Anyone who knows the recipient can make one of these, but not the code at its end.
    "forged": kit._seal(body, recipient, b"a guess"),
    "other_format": kit._seal(body | {"format": "something-else/1"}, recipient, key.code_key),
}
vectors = {name: base64.b64encode(data).decode() for name, data in sealed.items()}
secrets = {"recipient": recipient, "secret": secret, "other_secret": str(age.Identity.generate())}
TARGET.write_text(json.dumps(secrets | vectors, indent=1) + "\n", encoding="utf-8", newline="\n")
