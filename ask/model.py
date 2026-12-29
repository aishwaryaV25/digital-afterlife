"""Asks a language model that runs on this computer, through Ollama. Nothing leaves the computer."""

from __future__ import annotations

import json
import urllib.request
from datetime import date, timedelta
from typing import Any

from archive import FIELDS, KINDS, World

ADDRESS = "http://127.0.0.1:11434/api/chat"

RULES = """\
You turn a question about a family archive into a search form. Answer with JSON only.

The person asking is {me}. Others who add files: {people}.
{calendar}

Fields:
- "words": the subject of the files, in English and spelled correctly. If the question names a subject, it must
  be here. Leave out words for the kind of file, for who added it, for when, and words like "files",
  "everything" or "stuff". Use [] only if no subject is named.
- "kind": "photo", "video", "sound", "document" (also papers and scans) or "table" (spreadsheets), if the
  question asks for one kind of file. Otherwise null.
- "by": who added or shared the files: one of the names above, or "me" if the question says "my" or "I added".
  Null if the question does not say who. In "Ann's photos" the photos are by Ann. In "Ann's birthday" Ann is part of
  the subject, so she belongs in "words".
- "since", "until": the first and the last day the files were added, as YYYY-MM-DD. Null if the question says
  nothing about time. For "since" fill in only the first day. For "before" fill in only the last day, which is
  the day before the time that is named."""  # noqa: E501

# With names, days and subjects that are in neither set of questions.
EXAMPLES: list[tuple[str, tuple[Any, ...]]] = [
    ("zoo", (["zoo"], None, None, None, None)),
    ("Leo's pictures of the zoo from last year", (["zoo"], "photo", "Leo", "2023-01-01", "2023-12-31")),
    ("everything I added since April", ([], None, "me", "2024-04-01", None)),
    ("Leo's birthday", (["Leo", "birthday"], None, None, None, None)),
    ("Mia's vidoes of Leo's brithday", (["Leo", "birthday"], "video", "Mia", None, None)),
    ("tractor papers before 2022", (["tractor"], "document", None, None, "2021-12-31")),
    ("les documents de Mia", ([], "document", "Mia", None, None)),
    ("files from March 2022", ([], None, None, "2022-03-01", "2022-03-31")),
]
# Added after the first try with Groq, for what went wrong with the practice questions.
MORE_EXAMPLES: list[tuple[str, tuple[Any, ...]]] = [
    ("my pictures of the zoo", (["zoo"], "photo", "me", None, None)),
    ("fotos de Leo de 2022", ([], "photo", "Leo", "2022-01-01", "2022-12-31")),
    ("what I shared of Mia's concert", (["Mia", "concert"], None, "me", None, None)),
    ("the contract from Leo", (["contract"], None, "Leo", None, None)),
]
TAKE_CARE = """\
Take care:
- "my", "mine" and "I added", in any language, mean that "by" is "me".
- A name is "by" if it belongs to a word for files, or to nothing else, also in other languages: "fotos de Leo".
- A name that belongs to an event or a thing is part of the subject, so it goes into "words", and not into "by".
- "kind" is only for a question that says photo, video, paper or the like. A contract is a subject."""  # noqa: E501
EXAMPLE_DAY = "In these examples today is Friday, 2024-06-14, and the others are Leo and Mia."


def calendar_of(today: date) -> str:
    """Small models are bad at counting days, and a program is not."""
    monday, first = today - timedelta(days=today.weekday()), today.replace(day=1)
    before = first - timedelta(days=1)
    spans = {
        "yesterday": (today - timedelta(days=1),) * 2,
        "this week": (monday, today),
        "last week": (monday - timedelta(days=7), monday - timedelta(days=1)),
        "this month": (first, today),
        "last month": (before.replace(day=1), before),
        "this year": (date(today.year, 1, 1), today),
        "last year": (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)),
    }
    told = "; ".join(f"{name} is {since} to {until}" for name, (since, until) in spans.items())
    return f"Today is {today:%A}, {today}. Here {told}."


DAY = {"type": ["string", "null"], "pattern": r"^\d{4}-\d{2}-\d{2}$"}


def form_of(world: World) -> dict[str, Any]:
    """The model can only write forms like this, so what is measured is what it understood."""
    return {
        "type": "object",
        "properties": {
            "words": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
            "kind": {"enum": [*KINDS, None]},
            "by": {"enum": ["me", *world.people, None]},
            "since": DAY,
            "until": DAY,
        },
        "required": ["words", "kind", "by", "since", "until"],
        "additionalProperties": False,
    }


def messages(question: str, world: World, *, examples: bool) -> list[dict[str, str]]:
    system = RULES.format(calendar=calendar_of(world.today), me=world.me, people=", ".join(world.people))
    if examples:
        shown = "\n".join(
            f"{asked}\n{json.dumps(dict(zip(FIELDS, form, strict=True)))}" for asked, form in EXAMPLES
        )
        system += f"\n\n{EXAMPLE_DAY}\n{shown}"
    return [{"role": "system", "content": system}, {"role": "user", "content": question}]


def groq_messages(question: str, world: World) -> list[dict[str, str]]:
    """Much the same instructions, for Groq. What is the same for everyone comes first, because Groq does not
    count a beginning that it has just seen, and there are only so many words a minute.
    """
    rules = RULES.replace("The person asking is {me}. Others who add files: {people}.\n{calendar}\n\n", "")
    rules = rules.replace("one of the names above", "one of the names at the end")
    shown = "\n".join(
        f"{asked}\n{json.dumps(dict(zip(FIELDS, form, strict=True)))}"
        for asked, form in EXAMPLES + MORE_EXAMPLES
    )
    now = (
        f"Now for the real question. The person asking is {world.me}. "
        f"Others who add files: {', '.join(world.people)}.\n{calendar_of(world.today)}"
    )
    return [
        {"role": "system", "content": f"{rules}\n\n{TAKE_CARE}\n\n{EXAMPLE_DAY}\n{shown}\n\n{now}"},
        {"role": "user", "content": question},
    ]


def short_messages(question: str, world: World) -> list[dict[str, str]]:
    """For a trained model. It has learned the rest, so it can answer sooner."""
    system = (
        f"Turn the question into a search form.\nAsking: {world.me}. Others: {', '.join(world.people)}.\n"
        f"{calendar_of(world.today)}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": question}]


def understand(
    question: str, world: World, *, name: str, examples: bool = False, trained: bool = False
) -> Any:
    body = {
        "model": name,
        "messages": short_messages(question, world)
        if trained
        else messages(question, world, examples=examples),
        "format": form_of(world),
        "stream": False,
        "keep_alive": "3m",
        # Small, because this has to fit beside everything else on a laptop.
        "options": {"temperature": 0, "seed": 1, "num_ctx": 1536, "num_predict": 160},
    }
    request = urllib.request.Request(ADDRESS, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=300) as answer:  # noqa: S310
        return json.loads(json.load(answer)["message"]["content"])
