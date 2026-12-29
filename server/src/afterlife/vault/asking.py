"""Turns a question such as "Sana's videos from last month" into a search.

A language model at Groq does it if the operator has a key for that, and fixed rules for English if not.
Either way the result is only a filled-in form. The search itself is done by the catalogue, which shows people
nothing that they may not see. So the worst that a wrong answer, or a trick in someone's name, can do is a
search for the wrong thing.

Groq is a company. It gets the question, the day, the first name of the person and those of the people whose
files they can see, or whole names if two are the same. It gets no file and no result. It is only asked for
people whose page told them so.

The rules and the request to the model are those that were measured, as ask/README.md describes.
"""

from __future__ import annotations

import calendar
import json
import logging
import re
import threading
import time
from collections import Counter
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
"""Whom the model is told about. Nobody else's name has to leave the vault."""
MOST_TITLES = 2000
AT_ONCE = 8
GROQ = "https://api.groq.com/openai/v1"
LONGEST_REST = 3600.0
"""Seconds. However long Groq says that its free share is used up, it is asked again after this."""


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


INSTRUCTIONS = """\
You turn a question about a family archive into a search form. Answer with JSON only.

Fields:
- "words": the subject of the files, in English and spelled correctly. If the question names a subject, it must
  be here. Leave out words for the kind of file, for who added it, for when, and words like "files",
  "everything" or "stuff". Use [] only if no subject is named.
- "kind": "photo", "video", "sound", "document" (also papers and scans) or "table" (spreadsheets), if the
  question asks for one kind of file. Otherwise null.
- "by": who added or shared the files: one of the names at the end, or "me" if the question says "my" or "I added".
  Null if the question does not say who. In "Ann's photos" the photos are by Ann. In "Ann's birthday" Ann is part of
  the subject, so she belongs in "words".
- "since", "until": the first and the last day the files were added, as YYYY-MM-DD. Null if the question says
  nothing about time. For "since" fill in only the first day. For "before" fill in only the last day, which is
  the day before the time that is named.

Take care:
- "my", "mine" and "I added", in any language, mean that "by" is "me".
- A name is "by" if it belongs to a word for files, or to nothing else, also in other languages: "fotos de Leo".
- A name that belongs to an event or a thing is part of the subject, so it goes into "words", and not into "by".
- "kind" is only for a question that says photo, video, paper or the like. A contract is a subject.

In these examples today is Friday, 2024-06-14, and the others are Leo and Mia.
zoo
{"words": ["zoo"], "kind": null, "by": null, "since": null, "until": null}
Leo's pictures of the zoo from last year
{"words": ["zoo"], "kind": "photo", "by": "Leo", "since": "2023-01-01", "until": "2023-12-31"}
everything I added since April
{"words": [], "kind": null, "by": "me", "since": "2024-04-01", "until": null}
Leo's birthday
{"words": ["Leo", "birthday"], "kind": null, "by": null, "since": null, "until": null}
Mia's vidoes of Leo's brithday
{"words": ["Leo", "birthday"], "kind": "video", "by": "Mia", "since": null, "until": null}
tractor papers before 2022
{"words": ["tractor"], "kind": "document", "by": null, "since": null, "until": "2021-12-31"}
les documents de Mia
{"words": [], "kind": "document", "by": "Mia", "since": null, "until": null}
files from March 2022
{"words": [], "kind": null, "by": null, "since": "2022-03-01", "until": "2022-03-31"}
my pictures of the zoo
{"words": ["zoo"], "kind": "photo", "by": "me", "since": null, "until": null}
fotos de Leo de 2022
{"words": [], "kind": "photo", "by": "Leo", "since": "2022-01-01", "until": "2022-12-31"}
what I shared of Mia's concert
{"words": ["Mia", "concert"], "kind": null, "by": "me", "since": null, "until": null}
the contract from Leo
{"words": ["contract"], "kind": null, "by": "Leo", "since": null, "until": null}"""  # noqa: E501


def messages(question: str, asker: Asker) -> list[dict[str, str]]:
    """What is the same for everyone comes first. Groq does not count a beginning that it has just seen.

    Models count days badly, so it is told them.
    """
    today = asker.today
    told = "; ".join(f"{name} is {since} to {until}" for name, (since, until) in _spans(today).items())
    now = (
        f"Now for the real question. The person asking is {asker.me}. "
        f"Others who add files: {', '.join(asker.others)}.\n"
        f"Today is {today:%A}, {today}. Here {told}."
    )
    return [
        {"role": "system", "content": f"{INSTRUCTIONS}\n\n{now}"},
        {"role": "user", "content": question},
    ]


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
        "additionalProperties": False,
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
    " ".join(split).encode()  # Half a character cannot be sent to a browser. That is a ValueError too.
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
        if settings.groq_key and client is None:
            self._client = httpx2.Client(
                base_url=GROQ,
                headers={"authorization": f"Bearer {settings.groq_key.get_secret_value()}"},
                # Nobody has to wait long to learn that it cannot be reached today.
                timeout=httpx2.Timeout(settings.ask_seconds, connect=3.0),
            )
        # So that a slow answer cannot keep everyone else waiting. Whoever comes then gets the rules.
        self._free = threading.BoundedSemaphore(AT_ONCE)
        self._rested = 0.0
        # Everyone who visits a public demo is the same person there, so nobody could be told apart.
        self._share = 0 if settings.demo_read_only else settings.ask_per_person
        self._day, self._asked, self._counting = 0, Counter[str](), threading.Lock()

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

    def understand(
        self, user: User, question: str, today: date, *, groq: bool
    ) -> tuple[Search, Literal["model", "rules"]]:
        """What the question looks for, and who read it. Nothing about it is logged here."""
        called = single_words({user.name, *self.owners(user)})
        full = {short: name for name, short in called.items()}
        question = _renamed(" ".join(question.split()), called)
        me = called[user.name]
        asker = Asker(me, _likely(set(full) - {me}, question), today)
        search, reader = self._ask_model(user, question, asker) if groq else None, "model"
        if search is None:
            everyone = replace(asker, others=tuple(sorted(set(full) - {me})))
            search, reader = by_rules(question, everyone, self._known(user)), "rules"
        by = full[search.by] if search.by else None
        return replace(search, by=by, words=search.words[:MOST_WORDS]), reader

    def _has_a_share_left(self, user: User) -> bool:
        """So that one person cannot use up what Groq gives everyone together."""
        if not self._share:
            return True
        with self._counting:
            if (day := int(time.monotonic() // 86400)) != self._day:
                self._day = day
                self._asked.clear()
            self._asked[user.id] += 1
            return self._asked[user.id] <= self._share

    def _ask_model(self, user: User, question: str, asker: Asker) -> Search | None:
        """None if there is no key, or if Groq is used up, slow or wrong. The rules have to do then."""
        if self._client is None or time.monotonic() < self._rested or not self._free.acquire(blocking=False):
            return None
        try:
            if not self._has_a_share_left(user):
                return None
            response = self._client.post(
                "/chat/completions",
                json={
                    "model": self._model,
                    "messages": messages(question, asker),
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {"name": "search", "strict": True, "schema": form(asker)},
                    },
                    "reasoning_effort": "low",
                    "temperature": 0,
                    "max_completion_tokens": 1000,
                },
            )
            if response.status_code == 429:
                said = response.headers.get("retry-after", "")
                self._rest(float(said) if said.replace(".", "", 1).isdigit() else 60.0)
                log.warning("Groq has no room for more questions now, so the rules read them")
                return None
            if response.status_code in {401, 403}:
                self._rest(LONGEST_REST)
                log.error("Groq refuses the key in AFTERLIFE_GROQ_KEY, so the rules read the questions")
                return None
            response.raise_for_status()
            answer = json.loads(response.json()["choices"][0]["message"]["content"])
            # An empty form would look for everything, and seem to have understood.
            if not isinstance(answer, dict) or set(answer) != set(form(asker)["required"]):
                raise ValueError("not the whole form")
            return read(answer, asker)
        except (httpx2.HTTPError, ValueError, LookupError, TypeError) as error:
            # Without its text, which could repeat the question.
            log.warning("the model gave no usable answer: %s", type(error).__name__)
            return None
        finally:
            self._free.release()

    def _rest(self, seconds: float) -> None:
        """Asking again before that is over helps nobody, and sends questions for nothing."""
        with self._counting:
            self._rested = max(self._rested, time.monotonic() + min(seconds, LONGEST_REST))

    def close(self) -> None:
        if self._client:
            self._client.close()
