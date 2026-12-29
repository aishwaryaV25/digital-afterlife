"""Puts everything into one notebook for Google Colab, so that there is only one file to open there.

python make_notebook.py
"""

# ruff: noqa: E501
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent
FILES = [
    "archive.py", "questions.py", "rules.py", "model.py", "measure.py", "examples.py", "train.py",
    "questions/practice.txt", "questions/test.txt", "questions/final.txt", "questions/final.sha256",
]  # fmt: skip
# Those that the code was tried with.
PACKAGES = "trl==1.20.0 peft==0.22.0 transformers==5.27.1 datasets==5.2.0 accelerate==1.16.0"

INTRO = """# Ask your archive: training a small model

It teaches Qwen2.5-1.5B to turn a question such as *"photos of Goa that Ravi shared last year"* into an exact search.

1. **SFT:** it learns from 8000 made-up questions with their right answers.
2. **RFT:** it practises on new ones, and a program scores whether its search finds the right files.

All people, files and questions are made up. Nothing personal is used.

**To run it:** *Runtime → Change runtime type → T4 GPU*, then *Runtime → Run all*. Keep the page open until the end. The last
cell downloads the results and the trained parts as one file, `ask-trained.zip`."""

SUMMARY = """import json
import pathlib

print(f"{'':22}{'alone':>8}{'tidied':>8}{'after the rules':>17}")
for which, about in (("test", "looked into before"), ("final", "never used before")):
    print(f"{which} questions, {about}")
    for name in ("untrained", "sft", "rft"):
        path = pathlib.Path(f"results/{which}-{name}.json")
        if path.exists():
            right = json.loads(path.read_text(encoding="utf-8"))["right"]
            print(f"  {name:20}{right['alone']:>8}{right['tidied']:>8}{right['after the rules']:>17}")"""

SAVE = """import pathlib
import shutil

from google.colab import files

kept = pathlib.Path("kept")
shutil.rmtree(kept, ignore_errors=True)
kept.mkdir()
shutil.copytree("results", kept / "results")
for name in ("sft", "rft"):
    if pathlib.Path("trained", name).exists():
        shutil.copytree(f"trained/{name}", kept / name)
shutil.make_archive("ask-trained", "zip", kept)
files.download("ask-trained.zip")"""


def cell(kind: str, text: str) -> dict[str, object]:
    made: dict[str, object] = {"cell_type": kind, "metadata": {}, "source": text.splitlines(keepends=True)}
    return made | ({"execution_count": None, "outputs": []} if kind == "code" else {})


def main() -> None:
    cells = [
        cell("markdown", INTRO),
        cell(
            "code",
            "import torch\n\nassert torch.cuda.is_available(), 'Choose Runtime > Change runtime type > T4 GPU, and run this again'\nprint(torch.cuda.get_device_name(0))\n!mkdir -p questions",
        ),
        cell("code", f"!pip install -q {PACKAGES}"),
        cell("markdown", "## The code\nThe same files as in the folder `ask/` of the project."),
    ]
    for name in FILES:
        cells.append(cell("code", f"%%writefile {name}\n{(HERE / name).read_text(encoding='utf-8')}"))
    cells += [
        cell("markdown", "## The model as it is"),
        cell(
            "code",
            "!sha256sum -c questions/final.sha256 && python train.py measure\nassert _exit_code == 0, 'This step failed, so the rest was not run'  # noqa: F821",
        ),
        cell("markdown", "## SFT: learning from right answers"),
        cell(
            "code",
            "!python train.py sft\nassert _exit_code == 0, 'This step failed, so the rest was not run'  # noqa: F821",
        ),
        cell("markdown", "## RFT: learning from a score"),
        cell(
            "code",
            "!python train.py rft\nassert _exit_code == 0, 'This step failed, so the rest was not run'  # noqa: F821",
        ),
        cell("markdown", "## What came of it"),
        cell("code", SUMMARY),
        cell("code", SAVE),
    ]
    notebook = {
        "cells": cells,
        "metadata": {
            "accelerator": "GPU",
            "colab": {"provenance": [], "gpuType": "T4"},
            "kernelspec": {"name": "python3", "display_name": "Python 3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 0,
    }
    (HERE / "colab.ipynb").write_text(
        json.dumps(notebook, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    main()
