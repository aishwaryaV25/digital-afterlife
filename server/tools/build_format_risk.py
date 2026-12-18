"""Turn NARA's published preservation plans into the lookup table the vault ships with.

Source (CC0): https://github.com/usnationalarchives/digital-preservation
Usage: python tools/build_format_risk.py <NARA_PreservationActionPlan_FileFormats_*.csv> <release date>
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

LEVELS = {"Low Risk": "low", "Moderate Risk": "moderate", "High Risk": "high"}
SEVERITY = ["low", "moderate", "high"]
TARGET = Path(__file__).parents[1] / "src/afterlife/formats/nara_risk.json"


def main(source: Path, release: str) -> None:
    formats: dict[str, dict[str, str]] = {}
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            level = LEVELS.get(row["NARA Risk Level"].strip())
            if level is None:
                continue
            for puid in re.findall(r"(?:x-)?fmt/\d+", row["PRONOM URL"]):
                known = formats.get(puid)
                # Several NARA rows can name one PRONOM format. Keep the most cautious.
                if known and SEVERITY.index(known["level"]) >= SEVERITY.index(level):
                    continue
                formats[puid] = {
                    "level": level,
                    "action": row["NARA Preservation Action"].strip(),
                    "plan": " ".join(row["NARA Proposed Preservation Plan"].split()),
                    "nara_id": row["NARA Format ID"].strip(),
                }
    document = {
        "source": "U.S. National Archives Digital Preservation Framework",
        "licence": "CC0-1.0",
        "release": release,
        "formats": dict(sorted(formats.items())),
    }
    TARGET.write_text(
        json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{len(formats)} formats written to {TARGET}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
