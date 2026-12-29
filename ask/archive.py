"""A made-up archive, and the search that a question has to be turned into.

A search is a small form. Every field may be left out, and a file has to fit all that are filled in:

    {"words": ["goa"], "kind": "photo", "by": "Ravi", "since": "2025-01-01", "until": "2025-12-31"}

`words` works like the search of the vault (Archive.search): each has to be somewhere in the title or the
description. The vault cannot filter by the other fields yet. Only the standard library is used, so that this
also runs on a rented computer.
"""

from __future__ import annotations

import random
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

KINDS = ("photo", "video", "sound", "document", "table")
FIELDS = ("words", "kind", "by", "since", "until")


@dataclass(frozen=True)
class File:
    title: str
    description: str
    kind: str
    by: str
    added: date


@dataclass(frozen=True)
class World:
    """Who asks, on which day, and what there is."""

    today: date
    me: str
    people: tuple[str, ...]
    subjects: dict[str, tuple[str, ...]]
    """What files are about, and the kinds of file there are of it."""


@dataclass(frozen=True)
class Search:
    words: tuple[str, ...] = ()
    kind: str | None = None
    by: str | None = None
    since: date | None = None
    until: date | None = None

    @classmethod
    def read(cls, form: Any, world: World) -> Search:
        """Raises ValueError for anything that is not such a form. Nothing is guessed or put right."""
        if not isinstance(form, dict) or not set(form) <= set(FIELDS):
            raise ValueError("not a search")
        words = form.get("words") or []
        if not isinstance(words, list) or not all(isinstance(word, str) for word in words):
            raise ValueError("words is a list of texts")
        kind, by = form.get("kind") or None, form.get("by") or None
        if kind is not None and kind not in KINDS:
            raise ValueError("no such kind")
        if by is not None:
            names = {name.lower(): name for name in (world.me, *world.people)} | {"me": world.me}
            if not isinstance(by, str) or by.lower() not in names:
                raise ValueError("no such person")
            by = names[by.lower()]
        since, until = (
            date.fromisoformat(form[end]) if form.get(end) else None for end in ("since", "until")
        )
        return cls(tuple(word.lower() for text in words for word in text.split()), kind, by, since, until)

    def fits(self, file: File) -> bool:
        text = f"{file.title}\n{file.description}".lower()
        return (
            all(word in text for word in self.words)
            and self.kind in (None, file.kind)
            and self.by in (None, file.by)
            and (self.since is None or file.added >= self.since)
            and (self.until is None or file.added <= self.until)
        )

    def find(self, files: Iterable[File]) -> frozenset[int]:
        return frozenset(number for number, file in enumerate(files) if self.fits(file))


DETAILS = ("kept for the family", "from the old phone", "the good one", "second try", "to look at again", "")


def fill(world: World, searches: Iterable[Search], seed: int) -> list[File]:
    """An archive in which every one of these searches finds something, and in which every part of it matters.

    For each there are two files that fit, and some that are wrong in only one respect.
    """
    dice = random.Random(seed)
    everyone, subjects = (world.me, *world.people), list(world.subjects)
    long_ago = world.today - timedelta(days=4 * 365)

    def some_day(since: date | None, until: date | None) -> date:
        first, last = since or long_ago, min(until or world.today, world.today)
        first = min(first, last)
        return first + timedelta(days=dice.randint(0, (last - first).days))

    def about(words: tuple[str, ...]) -> str:
        fitting = [subject for subject in subjects if all(word in subject.lower() for word in words)]
        if not fitting:
            raise ValueError(f"nothing is about {words}")
        return dice.choice(fitting)

    def file(subject: str, kind: str | None, by: str | None, added: date) -> File:
        return File(
            subject,
            dice.choice(DETAILS),
            kind or dice.choice(world.subjects[subject]),
            by or dice.choice(everyone),
            added,
        )

    files = [file(dice.choice(subjects), None, None, some_day(None, None)) for _ in range(300)]
    for one in searches:
        for _ in range(2):
            files.append(file(about(one.words), one.kind, one.by, some_day(one.since, one.until)))
        inside = some_day(one.since, one.until)
        if one.words:
            other = [s for s in subjects if not all(word in s.lower() for word in one.words)]
            files.append(file(dice.choice(other), one.kind, one.by, inside))
            for word in one.words:
                # Fits the other words only, if there is something like that.
                rest = [s for s in other if all(w in s.lower() for w in one.words if w != word)]
                if rest and len(one.words) > 1:
                    files.append(file(dice.choice(rest), one.kind, one.by, inside))
        if one.kind:
            other_kind = dice.choice([kind for kind in KINDS if kind != one.kind])
            files.append(file(about(one.words), other_kind, one.by, inside))
        if one.by:
            other_person = dice.choice([name for name in everyone if name != one.by])
            files.append(file(about(one.words), one.kind, other_person, inside))
        if one.since:
            before = one.since - timedelta(days=dice.randint(1, 5))
            files.append(file(about(one.words), one.kind, one.by, before))
        if one.until and one.until < world.today:
            after = min(world.today, one.until + timedelta(days=dice.randint(1, 5)))
            files.append(file(about(one.words), one.kind, one.by, after))
    dice.shuffle(files)
    return files
