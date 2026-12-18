"""Write proofs made by the Python code for the browser's verifier to check, so the two cannot drift apart."""

import json
import tempfile
from pathlib import Path

from afterlife.core import merkle
from afterlife.core.checkpoint import COSIGNATURE, SIGNATURE, Checkpoint, Signer

TARGET = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "proof.vectors.json"


def build() -> dict:
    entries = [f'{{"seq":{index},"note":"Überfahrt"}}' for index in range(21)]
    leaves = [merkle.leaf_hash(entry.encode()) for entry in entries]
    sizes = range(len(leaves) + 1)
    with tempfile.TemporaryDirectory() as folder:
        vault = Signer.load_or_create(Path(folder) / "a.pem", "vault.test", SIGNATURE)
        node = Signer.load_or_create(Path(folder) / "b.pem", "node-1", COSIGNATURE)
        other = Signer.load_or_create(Path(folder) / "c.pem", "node-1", COSIGNATURE)
        signed = vault.sign(Checkpoint("vault.test/ledger", len(leaves), merkle.root(leaves)))
        checkpoint = signed.with_signatures(node.cosign(signed, 1_790_000_000))
        return {
            "entries": entries,
            "roots": [merkle.root(leaves[:size]).hex() for size in sizes],
            "inclusion": [
                [size, index, [item.hex() for item in merkle.inclusion_proof(leaves[:size], index)]]
                for size in (1, 2, 3, 7, 8, 21)
                for index in range(size)
            ],
            "consistency": [
                [old, new, [item.hex() for item in merkle.consistency_proof(leaves[:new], old)]]
                for new in (1, 2, 7, 8, 13, 21)
                for old in range(new + 1)
            ],
            "checkpoint": checkpoint.text(),
            "vault_key": str(vault.verifier),
            "node_key": str(node.verifier),
            "other_key": str(other.verifier),
        }


if __name__ == "__main__":
    TARGET.write_text(json.dumps(build(), ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
