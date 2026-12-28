"""Brings a file back from any three of its five saved pieces. Needs only Python, and no internet.

    python bring-back.py photo.jpg.piece-1.afterlife photo.jpg.piece-3.afterlife photo.jpg.piece-5.afterlife

The file appears in the folder where you run this. It never replaces one that is already there.
"""

import hashlib
import json
import sys
from pathlib import Path

EXP, LOG = [0] * 510, [0] * 256
value = 1
for power in range(255):
    EXP[power] = EXP[power + 255] = value
    LOG[value] = power
    value = (value << 1) ^ (0x11D if value & 0x80 else 0)


def times(a, b):
    return EXP[LOG[a] + LOG[b]] if a and b else 0


def over(a, b):
    return EXP[LOG[a] + 255 - LOG[b]] if a else 0


def value_at(place, pieces):
    """The three pieces are values of a curve at known places. This gives its values at another place."""
    total = 0
    length = 0
    for one, content in pieces.items():
        weight = 1
        for other in pieces:
            if other != one:
                weight = times(weight, over(place ^ other, one ^ other))
        length = len(content)
        total ^= int.from_bytes(content.translate(bytes(times(weight, byte) for byte in range(256))), "little")
    return total.to_bytes(length, "little")


def main(paths):
    pieces, about = {}, None
    for path in paths:
        try:
            _words, line, content = Path(path).read_bytes().split(b"\n", 2)
            told = json.loads(line)
            good = hashlib.sha256(content).hexdigest() == told["sha256"]
        except (ValueError, KeyError, TypeError):
            good = False
        if not good:
            print(f"Not used, because it is damaged or not a piece: {path}")
        elif about and told["file"] != about["file"]:
            print(f"Not used, because it belongs to another file: {path}")
        else:
            about = told
            pieces[told["piece"] - 1] = content
    if about is None or len(pieces) < about["enough"]:
        sys.exit(f"There are {len(pieces)} good pieces. It takes 3.")
    known = dict(sorted(pieces.items())[: about["enough"]])
    whole = b"".join(known.get(place) or value_at(place, known) for place in range(about["enough"]))
    whole = whole[: about["size"]]
    if hashlib.sha256(whole).hexdigest() != about["file"]:
        sys.exit("The pieces do not give back the original file.")
    # Only the name. A piece from a stranger must not choose the folder.
    name = about["name"].replace("\\", "/").split("/")[-1].replace(":", "_").strip(". ") or "file"
    try:
        with open(name, "xb") as file:
            file.write(whole)
    except FileExistsError:
        sys.exit(f"There is already a file called {name} here. Run this in another folder.")
    print(f"Brought back, exactly the same as the original: {name}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
