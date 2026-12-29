"""The questions, and the archives they are asked of.

`practice` is for writing instructions and rules. `test` was measured on 2026-12-28 and then looked into, so
by now it is only good for practice. `final` is for trained models.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path

from archive import File, Search, World, fill

FOLDER = Path(__file__).parent / "questions"
SEEN = ("photo", "video")
PAPER = ("document", "photo")

WORLDS = {
    "test": World(
        date(2026, 8, 19),
        "Asha",
        ("Ravi", "Meera", "Grandma", "Dev", "Joseph", "Priya"),
        {
            "Goa beach": SEEN,
            "Meera's wedding": (*SEEN, "sound"),
            "Cousin's wedding": SEEN,
            "Meera's school play": SEEN,
            "Diwali at home": SEEN,
            "Kerala houseboat": SEEN,
            "Grandpa's letters": PAPER,
            "Electricity bill": ("document", "table"),
            "Hospital bill": PAPER,
            "School report": PAPER,
            "Car insurance": PAPER,
            "Passport scan": PAPER,
            "Mango pickle recipe": PAPER,
            "Cricket final": SEEN,
            "Jaipur fort": SEEN,
            "Baby's first steps": SEEN,
            "Temple festival": (*SEEN, "sound"),
            "Violin lesson": ("sound", "video"),
            "Tax return": ("document", "table"),
            "Rent agreement": PAPER,
            "Birthday cake": SEEN,
            "Garden roses": SEEN,
            "Monsoon flood": SEEN,
            "Office farewell": SEEN,
            "Train journey to Delhi": SEEN,
            "Lullaby": ("sound", "video"),
            "Family tree": ("document", "table"),
            "Apple tree": SEEN,
            "Family dinner": SEEN,
            "Kitchen repair": (*PAPER, "table"),
            "College admission": PAPER,
            "Old neighbourhood": SEEN,
            "Puppy Bruno": SEEN,
        },
    ),
    "final": World(
        date(2027, 2, 3),
        "Nila",
        ("Kiran", "Fatima", "Grandpa", "Leela", "Victor", "Sana"),
        {
            "Munnar tea hills": SEEN,
            "Kiran's engagement": SEEN,
            "Sister's engagement": SEEN,
            "Kiran's workshop": SEEN,
            "Holi morning": SEEN,
            "Mumbai flat": PAPER,
            "Water bill": ("document", "table"),
            "Gas bill": ("document", "table"),
            "Exam results": PAPER,
            "Bike licence": PAPER,
            "Land deed": PAPER,
            "Biryani recipe": PAPER,
            "Football match": SEEN,
            "Red Fort visit": SEEN,
            "Dance rehearsal": SEEN,
            "Flute practice": ("sound", "video"),
            "Salary slip": PAPER,
            "Bank statement": ("document", "table"),
            "New year party": SEEN,
            "Retirement party": SEEN,
            "New year fireworks": SEEN,
            "Rice field": SEEN,
            "Shimla snowfall": SEEN,
            "Boat race": SEEN,
            "Bicycle race": SEEN,
            "Boat harbour": SEEN,
            "Bedtime story": ("sound", "video"),
            "Grandpa's diary": PAPER,
            "Leela's diary": PAPER,
            "Grandpa's radio": PAPER,
            "Wall painting": SEEN,
            "Visa application": PAPER,
            "Village well": SEEN,
            "Village school": SEEN,
            "Cat Momo": SEEN,
            "Dentist visit": PAPER,
            "Moon eclipse": SEEN,
            "Solar panels": (*PAPER, "table"),
        },
    ),
    "practice": World(
        date(2026, 3, 10),
        "Sam",
        ("Tom", "Ines", "Yuki", "Noor"),
        {
            "Lisbon": SEEN,
            "Boat engine": (*PAPER, "video"),
            "Pottery class": SEEN,
            "Lake cabin": SEEN,
            "Household budget": ("document", "table"),
            "Choir concert": ("sound", "video"),
            "Roof repair": PAPER,
            "Snow day": SEEN,
            "Marathon": SEEN,
            "Flat lease": PAPER,
            "Yuki's graduation": SEEN,
            "Yuki's piano": ("sound", "video"),
            "Noor's graduation": SEEN,
            "Grandfather's medals": PAPER,
        },
    ),
}


@dataclass(frozen=True)
class Question:
    hard: str
    text: str
    meant: Search


def meaning(written: str, world: World) -> Search:
    form: dict[str, object] = {}
    words = []
    for part in written.split():
        name, equals, value = part.partition("=")
        if equals:
            form[name] = value
        else:
            words.append(part)
    return Search.read(form | {"words": words}, world)


@cache
def load(which: str) -> tuple[World, list[File], list[Question]]:
    world, questions = WORLDS[which], []
    for line in (FOLDER / f"{which}.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            hard, text, written = (part.strip() for part in line.split("|"))
            questions.append(Question(hard, text, meaning(written, world)))
    return world, fill(world, [one.meant for one in questions], seed=len(which)), questions
