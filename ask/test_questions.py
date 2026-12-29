"""A test is worth nothing if half an answer passes it, or if its own answers are wrong."""

from __future__ import annotations

import io
import json
from dataclasses import replace
from itertools import combinations
from urllib.error import HTTPError

import hosted
import pytest
from archive import KINDS, Search, fill
from examples import ABROAD, PEOPLE, SUBJECTS, make
from measure import judged
from questions import WORLDS, load
from rules import known_words, understand

BOTH = pytest.mark.parametrize("which", WORLDS)


@BOTH
def test_every_question_has_an_answer_and_every_part_of_it_matters(which):
    _, files, questions = load(which)
    everything = {"words": (), "kind": None, "by": None, "since": None, "until": None}
    for one in questions:
        found = one.meant.find(files)
        assert 1 <= len(found) < len(files) * 2 / 3, one
        for field, empty in everything.items():
            if getattr(one.meant, field) != empty:
                without = replace(one.meant, **{field: empty})
                assert without.find(files) != found, (field, one)


@BOTH
def test_every_filter_reaches_the_wrong_files_too(which):
    """Another kind, another person: a wrong guess never happens to find the same files."""
    world, files, questions = load(which)
    for one in questions:
        found = one.meant.find(files)
        if one.meant.kind:
            for kind in KINDS:
                assert kind == one.meant.kind or replace(one.meant, kind=kind).find(files) != found
        if one.meant.by:
            for name in (world.me, *world.people):
                assert name == one.meant.by or replace(one.meant, by=name).find(files) != found


def test_nothing_is_in_two_sets():
    sets = [load(which) for which in WORLDS]
    for (one, _, some), (two, _, others) in combinations(sets, 2):
        assert not {q.text.lower() for q in some} & {q.text.lower() for q in others}
        assert not {one.me, *one.people} & {two.me, *two.people} and not set(one.subjects) & set(two.subjects)
        assert one.today != two.today
    assert [len(load(which)[2]) for which in ("test", "final")] == [100, 100]


@BOTH
def test_the_archive_is_the_same_every_time(which):
    assert load.__wrapped__(which)[1] == load(which)[1]
    assert all(file.added <= load(which)[0].today for file in load(which)[1])


@pytest.mark.parametrize(
    "form",
    [
        [],
        {"word": ["goa"]},
        {"words": "goa"},
        {"words": [1]},
        {"kind": "picture"},
        {"by": "Nobody"},
        {"since": "last year"},
        {"until": "2025-02-30"},
        {"delete": True},
    ],
)
def test_a_form_that_is_not_one_is_refused(form):
    with pytest.raises((ValueError, TypeError)):
        Search.read(form, WORLDS["test"])


def test_a_form_is_read_the_way_it_is_meant():
    world = WORLDS["test"]
    assert Search.read({"words": ["Goa beach"], "by": "me"}, world) == Search(("goa", "beach"), by="Asha")
    assert Search.read({"words": [], "kind": None, "since": ""}, world) == Search()


def test_the_rules_understand_what_they_were_written_for():
    world, files, _ = load("practice")
    known = known_words(files)
    assert understand("Tom's photos from last week", world, known) == {
        "since": "2026-03-02",
        "until": "2026-03-08",
        "by": "Tom",
        "kind": "photo",
        "words": [],
    }
    assert understand("Yuki's graduation", world, known)["words"] == ["yuki", "graduation"]
    assert understand("potery class", world, known)["words"] == ["pottery", "class"]


def test_the_score_counts_only_exactly_the_right_files():
    world, files, questions = load("test")
    one = next(q for q in questions if q.text == "photos of Goa that Ravi shared last year")
    right = {"words": ["goa"], "kind": "photo", "by": "Ravi", "since": "2025-01-01", "until": "2025-12-31"}
    assert judged(right, one, world, files) == {"right": True, "score": 1.0, "wrong": []}
    for field in right:
        verdict = judged({name: value for name, value in right.items() if name != field}, one, world, files)
        assert not verdict["right"] and verdict["wrong"] == [field] and 0 < verdict["score"] < 1
    assert (
        judged({"kind": "picture"}, one, world, files)["score"]
        == judged(None, one, world, files)["score"]
        == 0
    )
    assert judged({"by": "me"}, one, world, files)["score"] == 0


@pytest.fixture(scope="module")
def made():
    return make(2000, 9)


def test_the_answers_to_learn_from_are_right(made):
    """Each finds something, and nothing in it is without effect."""
    for seed, example in enumerate(made[:400]):
        meant = Search.read(example.form, example.world)
        files = fill(example.world, [meant], seed)
        found = meant.find(files)
        assert found, example
        for field in ("kind", "by", "since"):
            if getattr(meant, field):
                assert replace(meant, **{field: None}).find(files) != found, (field, example)


def test_nothing_that_is_measured_is_learned(made):
    worlds = WORLDS.values()
    assert not {name for world in worlds for name in (world.me, *world.people)} & set(PEOPLE)
    assert not {title for world in worlds for title in world.subjects} & set(SUBJECTS)
    assert not {title for world in worlds for title in world.subjects} & set(ABROAD)


def test_examples_are_the_same_every_time_and_all_different(made):
    again = make(2000, 9)
    assert again == made and len({one.question.lower() for one in made}) == 2000
    assert len({one.language for one in made}) == 9
    assert all(one.form["by"] in (None, "me", *one.world.people) for one in made)


def test_a_key_goes_only_to_its_own_service_and_a_busy_service_is_asked_again(monkeypatch, tmp_path):
    keys = tmp_path / "keys.env"
    keys.write_text("GROQ_API_KEY = one\nGEMINI_API_KEY='two'\n")
    monkeypatch.setattr(hosted, "KEYS", keys)
    monkeypatch.setattr(hosted.time, "sleep", lambda _seconds: None)
    seen = []

    def answer(request, timeout):
        seen.append((request.host, request.get_header("Authorization")))
        if len(seen) == 1:
            raise HTTPError(request.full_url, 429, "busy", {"Retry-After": "2"}, io.BytesIO(b""))
        said = {"choices": [{"message": {"content": 'Here:\n```json\n{"words": ["goa"]}\n```'}}]}
        return io.BytesIO(json.dumps(said).encode())

    monkeypatch.setattr(hosted.urllib.request, "urlopen", answer)
    assert hosted.ask("groq/some/model", [])[0] == {"words": ["goa"]}
    assert hosted.ask("gemini/other", [])[0] == {"words": ["goa"]}
    groq, google = ("api.groq.com", "Bearer one"), ("generativelanguage.googleapis.com", "Bearer two")
    assert seen == [groq, groq, google]
