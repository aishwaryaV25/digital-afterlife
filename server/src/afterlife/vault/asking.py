"""Turns a question such as "Sana's videos from last month" into a search.

A small language model does it if the operator runs one, and fixed rules for English if not. Either way the
result is only a filled-in form. The search itself is done by the catalogue, which shows people nothing that
they may not see. So the worst that a wrong answer, or a trick in someone's name, can do is a search for the
wrong thing.

The rules and the request to the model are those that were measured, as ask/README.md describes.
"""

from __future__ import annotations

import calendar
import json
import logging
import re
import threading
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from difflib import SequenceMatcher, get_close_matches
from typing import Any, Literal

import httpx2
from sqlalchemy import select

from .archive import Archive
from .config import Settings
from .db import Asset, Database, User
from .kinds import KINDS, Kind

log = logging.getLogger("afterlife.asking")

LONGEST = 200
MOST_WORDS = 8
MOST_PEOPLE = 12
"""Whom the model is told about. It learned with a handful, and a long list would not fit."""
MOST_TITLES = 2000
AT_ONCE = 2


@dataclass(frozen=True)
class Search:
    words: tuple[str, ...] = ()
    kind: Kind | None = None
    by: str | None = None
    since: date | None = None
    until: date | None = None


@dataclass(frozen=True)
class Asker:
    """Who asks, on which day, and whose files they can see. The names are single words."""

    me: str
    others: tuple[str, ...]
    today: date


# --- the rules --------------------------------------------------------------------------------------------

KIND_WORDS: dict[Kind, str] = {
    "photo": "photo photos picture pictures pic pics image images snap snaps snapshot snapshots",
    "video": "video videos clip clips film films movie movies footage",
    "sound": "sound sounds recording recordings audio song songs music",
    "document": "document documents doc docs paper papers paperwork pdf pdfs scan scans",
    "table": "spreadsheet spreadsheets table tables excel sheet sheets",
}
_KIND_OF = {word: kind for kind, words in KIND_WORDS.items() for word in words.split()}
_IDLE_WORDS = (
    "a about add added all and any anything are at aunt by did do document everything file files find "
    "for from get give had has have i in is it just looking me my mine need of on one ones or our "
    "please put s see share shared show so some stuff that the there thing things this to uncle upload "
    "uploaded us was we what when where which who with you came come last year month week since before "
    "after until between up end"
)
_IDLE = frozenset(_IDLE_WORDS.split())
_MONTHS = {name.lower(): number for number, name in enumerate(calendar.month_name) if name}
_MONTHS |= {name.lower(): number for number, name in enumerate(calendar.month_abbr) if name and name != "May"}


def _month(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _spans(today: date) -> dict[str, tuple[date, date]]:
    monday, first = today - timedelta(days=today.weekday()), today.replace(day=1)
    before = first - timedelta(days=1)
    return {
        "yesterday": (today - timedelta(days=1), today - timedelta(days=1)),
        "this week": (monday, today),
        "last week": (monday - timedelta(days=7), monday - timedelta(days=1)),
        "this month": (first, today),
        "last month": (before.replace(day=1), before),
        "this year": (date(today.year, 1, 1), today),
        "last year": (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)),
    }


def _span(text: str, today: date) -> tuple[date, date, str] | None:
    """The first span of days that is named, and the words that name it."""
    for words, (since, until) in ({"today": (today, today)} | _spans(today)).items():
        if re.search(rf"\b{words}\b", text):
            return since, until, words
    if found := re.search(rf"\b({'|'.join(_MONTHS)})\b(?: (20\d\d))?", text):
        month = _MONTHS[found[1]]
        year = int(found[2]) if found[2] else today.year - (month > today.month)
        return *_month(year, month), found[0]
    if found := re.search(r"\b20\d\d\b", text):
        return date(int(found[0]), 1, 1), date(int(found[0]), 12, 31), found[0]
    return None


def _spelled(text: str, asker: Asker, known: frozenset[str]) -> str:
    """Words that nobody knows, replaced by one that looks much like it, if there is one."""
    names = {name.lower() for name in asker.others}
    good = known | names | set(_KIND_OF) | set(_MONTHS) | _IDLE | {"today", "yesterday"}
    choices = sorted(good)

    def right(found: re.Match[str]) -> str:
        word = found[0]
        if word in good or len(word) < 4 or not word.isalpha():
            return word
        return next(iter(get_close_matches(word, choices, 1, 0.75)), word)

    return re.sub(r"\w+", right, text)


def by_rules(question: str, asker: Asker, known: frozenset[str] = frozenset()) -> Search:
    text = re.sub(r"[^\w' ]", " ", question.lower()).replace("where's", "where")
    if known:
        text = _spelled(text, asker, known)
    since = until = None
    if span := _span(text, asker.today):
        first, last, named = span
        before = text[: text.index(named)].split()[-2:]
        text = text.replace(named, " ")
        if "since" in before:
            since = first
        elif "after" in before:
            since = last + timedelta(days=1)
        elif "before" in before:
            until = first - timedelta(days=1)
        elif "until" in before:
            until = last
        else:
            since, until = first, last
    words = text.split()
    names, by = {name.lower(): name for name in asker.others}, None
    for at, word in enumerate(words):
        name = names.get(word.removesuffix("'s"))
        after = words[at + 1] if at + 1 < len(words) else ""
        # "Tom's photos" are from Tom, but "Yuki's graduation" is about Yuki.
        if name and (not word.endswith("'s") or after in _KIND_OF or after in {"files", ""}):
            by, words[at] = name, ""
            break
    if by is None and re.search(r"\bmy\b|\bmine\b|\bi (added|uploaded|put|shared)\b", text):
        by = asker.me
    kind = next((_KIND_OF[word] for word in words if word in _KIND_OF), None)
    left = [word.removesuffix("'s") for word in words if word not in _KIND_OF and word not in _IDLE]
    # Nothing is left of "yesterday's" once the day has been taken out.
    return Search(tuple(filter(None, left)), kind, by, since, until)


# --- the model --------------------------------------------------------------------------------------------


def messages(question: str, asker: Asker) -> list[dict[str, str]]:
    """What the model was trained with, word for word. Small models count days badly, so it is told them."""
    today = asker.today
    told = "; ".join(f"{name} is {since} to {until}" for name, (since, until) in _spans(today).items())
    system = (
        f"Turn the question into a search form.\nAsking: {asker.me}. Others: {', '.join(asker.others)}.\n"
        f"Today is {today:%A}, {today}. Here {told}."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": question}]


def form(asker: Asker) -> dict[str, Any]:
    """The model cannot write anything but this."""
    day = {"type": ["string", "null"], "pattern": r"^\d{4}-\d{2}-\d{2}$"}
    return {
        "type": "object",
        "properties": {
            "words": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
            "kind": {"enum": [*KINDS, None]},
            "by": {"enum": ["me", *asker.others, None]},
            "since": day,
            "until": day,
        },
        "required": ["words", "kind", "by", "since", "until"],
    }


def read(answer: Any, asker: Asker) -> Search:
    """Raises ValueError for anything that is not such a form. It comes from a program that makes mistakes."""
    if not isinstance(answer, dict):
        raise ValueError("not a form")
    words, kind, by = answer.get("words") or [], answer.get("kind") or None, answer.get("by") or None
    if not isinstance(words, list) or not all(isinstance(word, str) for word in words):
        raise ValueError("words is a list of texts")
    if kind not in (*KINDS, None):
        raise ValueError("no such kind")
    names = {name.lower(): name for name in (asker.me, *asker.others)} | {"me": asker.me}
    if by is not None and (not isinstance(by, str) or by.lower() not in names):
        raise ValueError("no such person")
    days = [answer.get("since") or None, answer.get("until") or None]
    if not all(day is None or isinstance(day, str) for day in days):
        raise ValueError("a day is a text")
    since, until = (date.fromisoformat(day) if day else None for day in days)
    if since and until and since > until:
        raise ValueError("ends before it begins")
    split = tuple(word.lower() for text in words for word in text.split())
    return Search(split, kind, names[by.lower()] if by else None, since, until)


# --- both ---------------------------------------------------------------------------------------------------


def single_words(names: Iterable[str]) -> dict[str, str]:
    """What to call each person in one word: by their first name, unless someone else has it too."""
    plain = {name: re.sub(r"[\W_]", "", name.split()[0]) for name in names}
    first = [short.lower() for short in plain.values()]
    return {
        name: short if short and first.count(short.lower()) == 1 else re.sub(r"[\W_]", "", name) or "someone"
        for name, short in plain.items()
    }


def _renamed(question: str, called: dict[str, str]) -> str:
    """The question with those single words in place of longer names."""
    swaps = {name.lower(): short for name, short in called.items()}
    # A first name with a hyphen or the like, which its single word does not have.
    swaps |= {
        name.split()[0].lower(): short for name, short in called.items() if not name.split()[0].isalnum()
    }
    longest_first = "|".join(re.escape(name) for name in sorted(swaps, key=len, reverse=True))
    pattern = rf"(?<!\w)({longest_first})(?!\w)"
    return re.sub(pattern, lambda found: swaps[found[0].lower()], question, flags=re.IGNORECASE)


def _likely(names: Iterable[str], question: str) -> tuple[str, ...]:
    """Those who could be meant, if there are too many to mention everyone."""
    everyone = sorted(names)
    if len(everyone) <= MOST_PEOPLE:
        return tuple(everyone)
    words = re.findall(r"\w+", question.lower())

    def likeness(name: str) -> float:
        return max((SequenceMatcher(None, name.lower(), word).ratio() for word in words), default=0)

    return tuple(sorted(sorted(everyone, key=likeness, reverse=True)[:MOST_PEOPLE]))


class Asking:
    def __init__(self, settings: Settings, db: Database, client: httpx2.Client | None = None) -> None:
        self._db, self._model = db, settings.ask_model
        self._client = client
        if self._model and client is None:
            # Nobody has to wait long to learn that there is no model today.
            patience = httpx2.Timeout(settings.ask_seconds, connect=1.0)
            self._client = httpx2.Client(base_url=settings.ask_address, timeout=patience, trust_env=False)
        # A model takes all of a small computer. Whoever comes while it is busy gets the rules.
        self._free = threading.BoundedSemaphore(AT_ONCE)

    def owners(self, user: User) -> list[str]:
        """Everyone whose files this person can see."""
        with self._db.read() as session:
            seen = Archive.visible_to(user, select(Asset.owner_id).where(Asset.withdrawn_at.is_(None)))
            return list(session.scalars(select(User.name).where(User.id.in_(seen)).order_by(User.name)))

    def _known(self, user: User) -> frozenset[str]:
        """The words in the titles this person can see, to correct spelling with."""
        with self._db.read() as session:
            newest = select(Asset.title, Asset.description).where(Asset.withdrawn_at.is_(None))
            newest = Archive.visible_to(user, newest).order_by(Asset.created_at.desc()).limit(MOST_TITLES)
            texts = [f"{title} {description[:500]}" for title, description in session.execute(newest)]
        return frozenset(re.findall(r"\w+", " ".join(texts).lower()))

    def understand(self, user: User, question: str, today: date) -> tuple[Search, Literal["model", "rules"]]:
        """What the question looks for, and who read it. Nothing about it is logged here."""
        called = single_words({user.name, *self.owners(user)})
        full = {short: name for name, short in called.items()}
        question = _renamed(" ".join(question.split()), called)
        me = called[user.name]
        asker = Asker(me, _likely(set(full) - {me}, question), today)
        search, reader = self._ask_model(question, asker), "model"
        if search is None:
            everyone = replace(asker, others=tuple(sorted(set(full) - {me})))
            search, reader = by_rules(question, everyone, self._known(user)), "rules"
        by = full[search.by] if search.by else None
        return replace(search, by=by, words=search.words[:MOST_WORDS]), reader

    def _ask_model(self, question: str, asker: Asker) -> Search | None:
        """None if there is no model, or if it is busy, slow or wrong. The rules have to do then."""
        if self._client is None or not self._free.acquire(blocking=False):
            return None
        try:
            response = self._client.post(
                "/api/chat",
                json={
                    "model": self._model,
                    "messages": messages(question, asker),
                    "format": form(asker),
                    "stream": False,
                    "keep_alive": "5m",
                    # Small, because this may have to fit beside everything else on a laptop.
                    "options": {"temperature": 0, "seed": 1, "num_ctx": 1536, "num_predict": 160},
                },
            )
            response.raise_for_status()
            return read(json.loads(response.json()["message"]["content"]), asker)
        except (httpx2.HTTPError, ValueError, KeyError, TypeError) as error:
            # Without its text, which could repeat the question.
            log.warning("the model gave no usable answer: %s", type(error).__name__)
            return None
        finally:
            self._free.release()

    def close(self) -> None:
        if self._client:
            self._client.close()
