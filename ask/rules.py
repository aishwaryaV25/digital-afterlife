"""What a program without any AI makes of a question. A model has to be better than this to be worth having.

Written while looking at the practice questions only.
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Iterable
from datetime import date, timedelta
from difflib import get_close_matches
from typing import Any

from archive import File, World

KIND_WORDS = {
    "photo": "photo photos picture pictures pic pics image images snap snaps snapshot snapshots",
    "video": "video videos clip clips film films movie movies footage",
    "sound": "sound sounds recording recordings audio song songs music",
    "document": "document documents doc docs paper papers paperwork pdf pdfs scan scans",
    "table": "spreadsheet spreadsheets table tables excel sheet sheets",
}
KINDS = {word: kind for kind, words in KIND_WORDS.items() for word in words.split()}
IDLE = frozenset(
    [
        "a",
        "about",
        "add",
        "added",
        "all",
        "and",
        "any",
        "anything",
        "are",
        "at",
        "aunt",
        "by",
        "did",
        "do",
        "document",
        "everything",
        "file",
        "files",
        "find",
        "for",
        "from",
        "get",
        "give",
        "had",
        "has",
        "have",
        "i",
        "in",
        "is",
        "it",
        "just",
        "looking",
        "me",
        "my",
        "mine",
        "need",
        "of",
        "on",
        "one",
        "ones",
        "or",
        "our",
        "please",
        "put",
        "s",
        "see",
        "share",
        "shared",
        "show",
        "so",
        "some",
        "stuff",
        "that",
        "the",
        "there",
        "thing",
        "things",
        "this",
        "to",
        "uncle",
        "upload",
        "uploaded",
        "us",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "with",
        "you",
        "came",
        "come",
        "last",
        "year",
        "month",
        "week",
        "since",
        "before",
        "after",
        "until",
        "between",
        "up",
        "end",
    ]
)
MONTHS = {name.lower(): number for number, name in enumerate(calendar.month_name) if name}
MONTHS |= {name.lower(): number for number, name in enumerate(calendar.month_abbr) if name and name != "May"}


def _month(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _span(text: str, today: date) -> tuple[date, date, str] | None:
    """The first span of days that is named, and the words that name it."""
    monday = today - timedelta(days=today.weekday())
    first = today.replace(day=1)
    named = {
        "today": (today, today),
        "yesterday": (today - timedelta(days=1),) * 2,
        "this week": (monday, today),
        "last week": (monday - timedelta(days=7), monday - timedelta(days=1)),
        "this month": (first, today),
        "last month": _month((first - timedelta(days=1)).year, (first - timedelta(days=1)).month),
        "this year": (date(today.year, 1, 1), today),
        "last year": (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)),
    }
    for words, (since, until) in named.items():
        if re.search(rf"\b{words}\b", text):
            return since, until, words
    if found := re.search(rf"\b({'|'.join(MONTHS)})\b(?: (20\d\d))?", text):
        month = MONTHS[found[1]]
        year = int(found[2]) if found[2] else today.year - (month > today.month)
        return *_month(year, month), found[0]
    if found := re.search(r"\b20\d\d\b", text):
        return date(int(found[0]), 1, 1), date(int(found[0]), 12, 31), found[0]
    return None


def known_words(files: Iterable[File]) -> frozenset[str]:
    return frozenset(
        re.findall(r"\w+", " ".join(f"{file.title} {file.description}" for file in files).lower())
    )


def spelled(text: str, world: World, known: frozenset[str]) -> str:
    """Words that nobody knows, replaced by one that looks much like it, if there is one."""
    names = {name.lower() for name in world.people}
    good = known | names | set(KINDS) | set(MONTHS) | IDLE | {"today", "yesterday"}

    def right(found: re.Match[str]) -> str:
        word = found[0]
        if word in good or len(word) < 4 or not word.isalpha():
            return word
        return next(iter(get_close_matches(word, sorted(good), 1, 0.75)), word)

    return re.sub(r"\w+", right, text)


def understand(question: str, world: World, known: frozenset[str] = frozenset()) -> dict[str, Any]:
    text = re.sub(r"[^\w' ]", " ", question.lower()).replace("where's", "where")
    if known:
        text = spelled(text, world, known)
    form: dict[str, Any] = {}
    if span := _span(text, world.today):
        since, until, words = span
        before = text[: text.index(words)].split()
        text = text.replace(words, " ")
        if "since" in before[-2:]:
            form["since"] = since
        elif "after" in before[-2:]:
            form["since"] = until + timedelta(days=1)
        elif "before" in before[-2:]:
            form["until"] = since - timedelta(days=1)
        elif "until" in before[-2:]:
            form["until"] = until
        else:
            form |= {"since": since, "until": until}
    words = text.split()
    names = {name.lower(): name for name in world.people}
    for at, word in enumerate(words):
        name = names.get(word.removesuffix("'s"))
        after = words[at + 1] if at + 1 < len(words) else ""
        # "Tom's photos" are from Tom, but "Yuki's graduation" is about Yuki.
        if name and (not word.endswith("'s") or after in KINDS or after in {"files", ""}):
            form["by"], words[at] = name, ""
            break
    if "by" not in form and re.search(r"\bmy\b|\bmine\b|\bi (added|uploaded|put|shared)\b", text):
        form["by"] = "me"
    kind = next((KINDS[word] for word in words if word in KINDS), None)
    form["kind"] = kind
    form["words"] = [
        word.removesuffix("'s") for word in words if word and word not in KINDS and word not in IDLE
    ]
    return {field: str(value) if isinstance(value, date) else value for field, value in form.items()}
