"""How often does a question find exactly the right files?

    python measure.py practice rules
    python measure.py practice groq/openai/gpt-oss-120b

Writes every answer to results/, so that a number can be looked into, and goes on where it was interrupted.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import hosted
import model
import rules
from archive import File, Search, World
from questions import Question, load

WITHOUT_AI = ("today", "rules", "rules-spelling")
RESULTS = Path(__file__).parent / "results"


def whole_question(text: str, _world: World) -> dict[str, Any]:
    """What the vault does today: it looks for all the words of the question."""
    return {"words": re.findall(r"\w+", text)[:8]}


def judged(form: Any, one: Question, world: World, files: list[File]) -> dict[str, Any]:
    right = one.meant.find(files)
    try:
        search = Search.read(form, world)
    except (ValueError, TypeError):
        return {"right": False, "score": 0.0, "wrong": ["not a search"]}
    found = search.find(files)
    both = len(found & right)
    score = 2 * both / (len(found) + len(right)) if found or right else 1.0
    fields = [
        field
        for field in ("words", "kind", "by", "since", "until")
        if getattr(search, field) != getattr(one.meant, field)
    ]
    return {"right": found == right, "score": round(score, 3), "wrong": [] if found == right else fields}


def range_of(right: int, asked: int) -> tuple[float, float]:
    """Where the true share probably is (95 %, Wilson), because a hundred questions are not many."""
    z, share = 1.96, right / asked
    middle = (share + z * z / (2 * asked)) / (1 + z * z / asked)
    half = z * math.sqrt(share * (1 - share) / asked + z * z / (4 * asked**2)) / (1 + z * z / asked)
    return middle - half, middle + half


def tidied(form: Any) -> Any:
    """Without words that only repeat the person or the kind of file.

    Thought of after looking at the answers to the test questions. So what it gains there is a hint and not a
    result, until it is measured with new questions.
    """
    if not isinstance(form, dict):
        return form
    said = {str(form.get("by")).lower()} | (set(rules.KINDS) if form.get("kind") else set())
    words = [word for text in form.get("words") or [] for word in text.split()]
    return form | {"words": [word for word in words if word.lower().removesuffix("'s") not in said]}


def sure(form: Any, world: World, files: list[File], known: frozenset[str]) -> bool:
    """Whether the archive knows every word that the rules made of a question. No right answer is needed."""
    search = Search.read(form, world)
    return all(any(one.startswith(word) for one in known) for word in search.words) and bool(
        search.find(files)
    )


def main() -> None:
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("which", choices=("practice", "test", "final"))
    options.add_argument("who", help="`today`, `rules`, `rules-spelling`, or a model as `groq/NAME`")
    options.add_argument("--examples", action="store_true", help="show the model a few examples")
    options.add_argument(
        "--rules-first", action="store_true", help="ask the model only if the rules are unsure"
    )
    options.add_argument("--trained", action="store_true", help="the model was trained with train.py")
    options.add_argument("--tidy", action="store_true", help="drop words that repeat the person or the kind")
    chosen = options.parse_args()
    world, files, questions = load(chosen.which)
    known = rules.known_words(files)
    title = f"{re.sub(r'[:/]', '-', chosen.who)}{'-examples' if chosen.examples else ''}"
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{chosen.which}-{title}.json"
    answers = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for one in questions:
        if one.text in answers and chosen.who not in WITHOUT_AI:
            continue
        began = time.perf_counter()
        form: Any
        if chosen.who == "today":
            form = whole_question(one.text, world)
        elif chosen.who == "rules":
            form = rules.understand(one.text, world)
        elif chosen.who == "rules-spelling":
            form = rules.understand(one.text, world, known)
        elif chosen.who.partition("/")[0] in hosted.SERVICES:
            if chosen.who.startswith("groq/"):
                form, _ = hosted.ask(chosen.who, model.groq_messages(one.text, world), model.form_of(world))
            else:
                form, _ = hosted.ask(chosen.who, model.messages(one.text, world, examples=chosen.examples))
        else:
            try:
                form = model.understand(
                    one.text, world, name=chosen.who, examples=chosen.examples, trained=chosen.trained
                )
            except json.JSONDecodeError:
                form = None
        answers[one.text] = {"form": form, "seconds": round(time.perf_counter() - began, 2)}
        path.write_text(json.dumps(answers, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    if chosen.tidy:
        title += ", tidied"
        answers = {text: answer | {"form": tidied(answer["form"])} for text, answer in answers.items()}
    if chosen.rules_first:
        # From the answers above, so that this needs no more time.
        asked = 0
        for one in questions:
            form = rules.understand(one.text, world, known)
            if sure(form, world, files, known):
                answers[one.text] = {"form": form, "seconds": 0.0}
            else:
                asked += 1
        title = f"rules, then {title} for {asked}"

    verdicts = [(one, judged(answers[one.text]["form"], one, world, files)) for one in questions]
    right = sum(verdict["right"] for _, verdict in verdicts)
    low, high = range_of(right, len(questions))
    print(
        f"{chosen.which}, {title}: {right} of {len(questions)} found exactly the right files "
        f"({low:.0%} to {high:.0%}), overlap {statistics.mean(v['score'] for _, v in verdicts):.2f}, "
        f"{statistics.median(answers[one.text]['seconds'] for one in questions):.1f} s each"
    )
    groups, fields = defaultdict(list), defaultdict(int)
    for one, verdict in verdicts:
        groups[one.hard].append(verdict["right"])
        for field in verdict["wrong"]:
            fields[field] += 1
    print("  " + ", ".join(f"{hard} {sum(got)}/{len(got)}" for hard, got in groups.items()))
    print("  wrong fields: " + (", ".join(f"{name} {times}" for name, times in fields.items()) or "none"))
    if chosen.which == "practice":
        for one, verdict in verdicts:
            if not verdict["right"]:
                print("   -", one.text, "->", json.dumps(answers[one.text]["form"], ensure_ascii=False))


if __name__ == "__main__":
    main()
