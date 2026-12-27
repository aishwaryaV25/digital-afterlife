"""Rebuilding archived software through the vault, and comparing versions."""

from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
import zipfile
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from afterlife.cli import REPOSITORY
from afterlife.core import canonical
from afterlife.demo import tide_table
from afterlife.environments import _process
from afterlife.environments.rebuild import RebuildResult, Step
from afterlife.vault import compare as compare_module
from afterlife.vault import rebuilds as module
from afterlife.vault.app import Topics, create_app
from afterlife.vault.archive import NotFound
from afterlife.vault.db import Rebuild, Version
from afterlife.vault.rebuilds import CannotRebuild

# The sample asks for Python 3.11. Any other refuses it, which has a test of its own in test_environments.py.
on_the_samples_python = pytest.mark.skipif(
    sys.version_info[:2] != (3, 11), reason="the sample needs Python 3.11"
)

DIGEST = "ab" * 32
DECLARATION = f'[rebuild]\ncommand = ["python", "main.py"]\nexpected_stdout_sha256 = "{DIGEST}"'


def zipped(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in files.items():
            archive.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), value)
    return buffer.getvalue()


def tool(changes=None):
    files = {
        "tool/.python-version": "3.11",
        "tool/afterlife.toml": DECLARATION,
        "tool/requirements.txt": f"foam==2.1 --hash=sha256:{DIGEST}\n",
        "tool/vendor/foam-2.1-py3-none-any.whl": b"wheel",
        "tool/main.py": "print('hello')\n",
    }
    return zipped({name: data for name, data in (files | (changes or {})).items() if data is not None})


def outcome_of(world, job_id):
    with world.vault.db.read() as session:
        return session.get(Rebuild, job_id)


@pytest.fixture
def docker(world, monkeypatch):
    """Rebuilds allowed, with the container itself replaced by whatever a test wants to happen."""
    world.vault.settings.rebuilds = "docker"
    good = RebuildResult(
        True, "docker", DIGEST, DIGEST, "hello\n", "", 5, "3.11.9", [Step("output", True, 1)]
    )

    def fake(path, environment, *, runner, timeout, stop, on_step, name):
        fake.calls.append((path.read_bytes(), environment, runner))
        fake.stop = stop
        result = fake.result() if callable(fake.result) else fake.result
        for step in result.steps:
            on_step(step)
        return result

    fake.result, fake.calls, fake.good = good, [], good
    fake.cleaned = []
    monkeypatch.setattr(module, "run_rebuild", fake)
    monkeypatch.setattr(module, "clean_up", fake.cleaned.append)
    return fake


# --- for real -------------------------------------------------------------------------------------------


@on_the_samples_python
def test_the_sample_comes_back_to_life_despite_damage_and_an_outage(world):
    """The whole promise at once. Nothing is faked: the program is installed, run and compared."""
    ada, project = world.person(), tide_table(REPOSITORY / "samples")
    submission = world.submission(project, "tide-table.zip")
    world.vault.settings.trusted_rebuilds = frozenset([submission.sha256])
    world.vault.settings.rebuild_timeout = 120
    asset, number, _ = world.vault.archive.ingest(ada, submission)
    (_, first, digest, _), (_, second, *_), _ = world.fragments(asset)
    world.fault(first, "corrupt", digest)
    world.fault(second, "offline")

    job = world.vault.rebuilds.request(ada, asset, number)
    assert world.vault.rebuilds.work()
    done = outcome_of(world, job)
    assert done.state == "reconstructed", done.log
    steps = json.loads(done.steps)
    assert [step["name"] for step in steps] == [
        *("content", "manifest", "recipe", "unpack", "runtime", "dependencies", "program", "output")
    ]
    assert all(step["ok"] for step in steps)
    assert done.stdout_sha256 == done.expected_sha256 and done.runner == "venv"
    assert done.output.startswith("Lantern Harbour")
    assert done.python_version.startswith("3.11.")
    (entry,) = world.events("rebuild.finished")
    assert entry["data"]["outcome"] == "reconstructed" and entry["actor"] == ada.id
    assert "corrupt" in world.states(asset), "the bad copy was noticed on the way"


def test_stopping_ends_the_program(tmp_path):
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    started = time.monotonic()
    with pytest.raises(_process.Stopped):
        _process.run(
            [sys.executable, "-I", "-c", "import time; time.sleep(60)"],
            cwd=tmp_path,
            env=dict(os.environ),
            deadline=started + 60,
            stop=stop,
        )
    assert time.monotonic() - started < 20


# --- what may run ---------------------------------------------------------------------------------------


def test_nothing_runs_unless_the_operator_allowed_it(world, docker):
    ada = world.person()
    asset, _ = world.add(ada, tool(), "tool.zip")
    world.vault.settings.rebuilds = "off"
    with pytest.raises(CannotRebuild, match="does not run"):
        world.vault.rebuilds.request(ada, asset, 1)
    # Trust is in exact bytes. It does not extend to the next version.
    world.vault.settings.trusted_rebuilds = frozenset([world.submission(tool()).sha256])
    world.vault.rebuilds.request(ada, asset, 1)
    world.add(ada, tool({"tool/main.py": "import os"}), "tool.zip", asset)
    with pytest.raises(CannotRebuild, match="does not run"):
        world.vault.rebuilds.request(ada, asset, 2)
    world.vault.settings.rebuilds = "docker"
    assert world.vault.rebuilds.work()
    assert docker.calls[0][2] == "docker", "a container is used whenever there is one"


def test_permission_removed_while_waiting_is_respected(world, docker):
    ada = world.person()
    asset, _ = world.add(ada, tool(), "tool.zip")
    job = world.vault.rebuilds.request(ada, asset, 1)
    world.vault.settings.rebuilds = "off"
    assert world.vault.rebuilds.work()
    assert not docker.calls and outcome_of(world, job).state == "failed"


def test_files_that_cannot_be_rebuilt_say_why(world, docker):
    ada = world.person()
    plain, _ = world.add(ada, b"just text")
    with pytest.raises(CannotRebuild, match="No software project"):
        world.vault.rebuilds.request(ada, plain, 1)
    unwheeled, _ = world.add(ada, tool({"tool/vendor/foam-2.1-py3-none-any.whl": None}), "tool.zip")
    with pytest.raises(CannotRebuild, match="wheels"):
        world.vault.rebuilds.request(ada, unwheeled, 1)


def test_only_those_in_charge_of_an_asset_can_run_it(world, docker):
    ada, eve = world.person(), world.person("Eve")
    asset, _ = world.add(ada, tool(), "tool.zip")
    world.vault.archive.share(ada, asset, eve.id, allowed=True)
    with pytest.raises(NotFound):
        world.vault.rebuilds.request(eve, asset, 1)


# --- outcomes -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        ([Step("runtime", False, 1, "no image")], "failed"),
        ([Step("dependencies", True, 1), Step("program", False, 1, "exited with status 1")], "partial"),
        ([Step("dependencies", True, 1), Step("program", True, 1), Step("output", False, 1)], "partial"),
    ],
)
def test_a_program_that_merely_started_is_not_a_success(world, docker, steps, expected):
    ada = world.person()
    asset, _ = world.add(ada, tool(), "tool.zip")
    docker.result = replace(docker.good, ok=False, steps=steps, log="why")
    job = world.vault.rebuilds.request(ada, asset, 1)
    world.vault.rebuilds.work()
    done = outcome_of(world, job)
    assert done.state == expected and done.log == "why"
    assert world.events("rebuild.finished")[0]["data"]["outcome"] == expected


def test_asking_twice_queues_once_and_order_is_kept(world, docker):
    ada = world.person()
    first, _ = world.add(ada, tool(), "tool.zip")
    second, _ = world.add(ada, tool({"tool/main.py": "print(2)"}), "tool.zip")
    job = world.vault.rebuilds.request(ada, first, 1)
    time.sleep(0.005)  # Requests are ordered by a time kept to the millisecond.
    world.vault.rebuilds.request(ada, second, 1)
    assert world.vault.rebuilds.request(ada, first, 1) == job
    assert world.vault.rebuilds.work() and world.vault.rebuilds.work() and not world.vault.rebuilds.work()
    assert docker.calls[0][0] == tool()
    assert world.vault.rebuilds.request(ada, first, 1) != job, "a finished rebuild can be repeated"


def test_unreachable_content_is_a_failed_rebuild_not_a_crash(world, docker):
    ada = world.person()
    asset, _ = world.add(ada, tool(), "tool.zip")
    for _, node, *_ in world.fragments(asset):
        world.fault(node, "offline")
    job = world.vault.rebuilds.request(ada, asset, 1)
    assert world.vault.rebuilds.work()
    done = outcome_of(world, job)
    assert done.state == "failed" and "0 of the 1 fragments" in done.log and not docker.calls
    (step,) = json.loads(done.steps)
    assert step["name"] == "content" and not step["ok"]


def test_instructions_changed_behind_the_ledgers_back_are_not_followed(world, docker):
    ada = world.person()
    asset, _ = world.add(ada, tool(), "tool.zip")
    with world.vault.db.write() as session:
        manifest = canonical.decode(session.get(Version, (asset, 1)).manifest)
        manifest["environment"]["rebuild"]["command"] = ["python", "evil.py"]
        session.execute(update(Version).values(manifest=canonical.encode(manifest)))
    job = world.vault.rebuilds.request(ada, asset, 1)
    world.vault.rebuilds.work()
    done = outcome_of(world, job)
    assert done.state == "failed" and "not the one the ledger recorded" in done.log and not docker.calls


# --- restarts and withdrawal ----------------------------------------------------------------------------


def test_a_restart_keeps_the_queue_but_never_repeats_what_was_running(world, docker):
    ada = world.person()
    running, _ = world.add(ada, tool(), "tool.zip")
    waiting, _ = world.add(ada, tool({"tool/main.py": "print(2)"}), "tool.zip")
    first = world.vault.rebuilds.request(ada, running, 1)
    second = world.vault.rebuilds.request(ada, waiting, 1)
    with world.vault.db.write() as session:
        session.execute(update(Rebuild).where(Rebuild.id == first).values(state="running"))
    world.open("vault", rebuilds="docker")
    assert outcome_of(world, first).state == "interrupted"
    assert docker.cleaned == [first], "its container may still be running"
    assert world.events("rebuild.finished")[0]["data"]["outcome"] == "interrupted"
    assert world.vault.rebuilds.work() and not world.vault.rebuilds.work()
    assert outcome_of(world, second).state == "reconstructed"


def test_a_result_that_could_not_be_saved_does_not_block_the_next_attempt(world, docker, monkeypatch):
    ada = world.person()
    asset, _ = world.add(ada, tool(), "tool.zip")
    rebuilds = world.vault.rebuilds
    first = rebuilds.request(ada, asset, 1)
    with monkeypatch.context() as patch:
        patch.setattr(rebuilds, "_finish", lambda *_args: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            rebuilds.work()
    assert outcome_of(world, first).state == "running"
    assert not rebuilds.work()
    assert outcome_of(world, first).state == "interrupted"
    second = rebuilds.request(ada, asset, 1)
    assert second != first and rebuilds.work()
    assert outcome_of(world, second).state == "reconstructed"


def test_withdrawing_erases_what_the_software_printed_even_mid_run(world, docker):
    ada = world.person()
    asset, _ = world.add(ada, tool(), "tool.zip")
    world.vault.rebuilds.request(ada, asset, 1)
    world.vault.rebuilds.work()

    def withdraw_meanwhile():
        world.vault.archive.withdraw(ada, asset)
        return docker.good

    docker.result = withdraw_meanwhile
    world.vault.rebuilds.request(ada, asset, 1)
    assert world.vault.rebuilds.work()
    with world.vault.db.read() as session:
        assert session.scalars(select(Rebuild)).all() == []
    with pytest.raises(CannotRebuild, match="withdrawn"):
        world.vault.rebuilds.request(ada, asset, 1)


def test_withdrawing_stops_the_program_that_is_running(world, docker):
    ada = world.person()
    asset, _ = world.add(ada, tool(), "tool.zip")

    def keep_running():
        world.vault.archive.withdraw(ada, asset)
        assert docker.stop.wait(0) is False
        deadline = time.monotonic() + 10
        while not docker.stop.is_set() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert docker.stop.is_set()
        return replace(docker.good, ok=False, steps=[])

    docker.result = keep_running
    world.vault.rebuilds.request(ada, asset, 1)
    assert world.vault.rebuilds.work()
    assert not world.vault.rebuilds._stopping.is_set()


def test_output_no_database_would_take_is_still_recorded(world, docker):
    ada = world.person()
    asset, _ = world.add(ada, tool(), "tool.zip")
    docker.result = replace(docker.good, stdout="a\0b", log="\0")
    job = world.vault.rebuilds.request(ada, asset, 1)
    world.vault.rebuilds.work()
    assert outcome_of(world, job).output == "a\N{REPLACEMENT CHARACTER}b"


# --- over HTTP ------------------------------------------------------------------------------------------


@pytest.fixture
def http(world):
    app = create_app(world.vault, Topics())

    def client(name, role="archivist"):
        user, key = world.vault.people.add(name, role)
        result = TestClient(app, base_url="http://vault.test", headers={"authorization": f"Bearer {key}"})
        result.user = user
        return result

    return client


def put(client, data, name, path="/api/assets"):
    response = client.post(path, files={"file": (name, data)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_following_a_rebuild_through_the_api(world, docker, http):
    ada, eve, rae = http("Ada"), http("Eve"), http("Rae", "reader")
    asset = put(ada, tool(), "tool.zip")
    offered = ada.get(f"/api/assets/{asset}").json()["versions"][0]["rebuild"]
    assert offered == {"runner": "docker", "reason": None}
    asked = ada.post(f"/api/assets/{asset}/versions/1/rebuilds")
    assert asked.status_code == 202
    url = f"/api/rebuilds/{asked.json()['id']}"
    assert ada.get(url).json()["state"] == "queued"
    world.vault.rebuilds.work()
    report = ada.get(url).json()
    assert report["state"] == "reconstructed" and report["output"] == "hello\n"
    assert report["steps"][-1]["name"] == "output" and report["requested_by"] == "Ada"
    assert ada.get(f"/api/assets/{asset}/versions/1/rebuilds").json() == [report]
    assert "printed exactly what the record says" in ada.get(f"/api/assets/{asset}/report").text

    assert eve.get(url).status_code == eve.get("/api/rebuilds/0000-0000-0000-0000").status_code == 404
    ada.put(f"/api/assets/{asset}/readers/{rae.user.id}")
    assert rae.get(url).status_code == 200
    assert rae.post(f"/api/assets/{asset}/versions/1/rebuilds").status_code == 403

    note = put(ada, b"text", "a.txt")
    assert ada.get(f"/api/assets/{note}").json()["versions"][0]["rebuild"] is None
    refused = ada.post(f"/api/assets/{note}/versions/1/rebuilds")
    assert refused.status_code == 422 and "No software project" in refused.json()["detail"]


# --- comparing ------------------------------------------------------------------------------------------


def test_comparing_two_releases_of_a_project(http):
    ada = http("Ada")
    asset = put(ada, tool(), "tool-1.zip")
    newer = tool(
        {
            "tool/.python-version": "3.12",
            "tool/main.py": "print('bye')\n",
            "tool/requirements.txt": "foam==2.2\nextra==1.0\n",
            "tool/vendor/foam-2.1-py3-none-any.whl": None,
            "tool/docs.md": "new",
        }
    )
    with zipfile.ZipFile(io.BytesIO(newer)) as source:
        # Only the folder's name differs for most files, which is not a change worth reporting.
        renamed = {name.replace("tool/", "tool-2/", 1): source.read(name) for name in source.namelist()}
    put(ada, zipped(renamed), "tool-2.zip", f"/api/assets/{asset}/versions")
    found = ada.get(f"/api/assets/{asset}/compare", params={"old": 1, "new": 2}).json()
    assert found["file"]["name"] == ["tool-1.zip", "tool-2.zip"]
    assert found["environment"]["runtimes"] == [{"name": "python", "old": "3.11", "new": "3.12"}]
    assert found["environment"]["dependencies"] == [
        {"name": "python:extra", "old": None, "new": "1.0"},
        {"name": "python:foam", "old": "2.1", "new": "2.2"},
    ]
    files = found["files"]
    assert files["added"] == ["docs.md"] and files["removed"] == ["vendor/foam-2.1-py3-none-any.whl"]
    assert files["changed"] == [".python-version", "main.py", "requirements.txt"] and files["unchanged"] == 1
    assert found["text"] is None
    back = ada.get(f"/api/assets/{asset}/compare", params={"old": 2, "new": 1}).json()
    assert back["files"]["added"] == files["removed"]


def test_comparing_text_shows_the_lines(http):
    ada = http("Ada")
    asset = put(ada, b"one\n--two\nthree\n", "a.txt")
    put(ada, b"one\n2\nthree\n", "a.txt", f"/api/assets/{asset}/versions")
    put(ada, b"\x00\xff", "a.bin", f"/api/assets/{asset}/versions")
    url = f"/api/assets/{asset}/compare"
    found = ada.get(url, params={"old": 1, "new": 2}).json()
    lines = [(line["kind"], line["text"]) for line in found["text"]["lines"]]
    assert lines[0][0] == "@" and lines[1:] == [(" ", "one"), ("-", "--two"), ("+", "2"), (" ", "three")]
    assert found["environment"] is None and found["files"] is None and not found["identical"]
    assert ada.get(url, params={"old": 1, "new": 3}).json()["text"] is None
    same = ada.get(url, params={"old": 1, "new": 1}).json()
    assert same["identical"] and same["text"] is None and same["file"] == {}
    assert ada.get(url, params={"old": 1, "new": 9}).status_code == 404


def test_comparing_stays_cheap_on_awkward_text(tmp_path):
    lines = compare_module.MAX_LINES
    (tmp_path / "a").write_text("\n".join(f"{i % 7}" for i in range(lines)))
    (tmp_path / "b").write_text("\n".join(f"{i % 5}" for i in range(lines)))
    started = time.monotonic()
    found = compare_module._text(tmp_path / "a", tmp_path / "b")
    assert time.monotonic() - started < 10
    assert len(found["lines"]) <= compare_module.MAX_SHOWN
    (tmp_path / "a").write_text("\n" * (lines + 1))
    assert compare_module._text(tmp_path / "a", tmp_path / "b") is None
