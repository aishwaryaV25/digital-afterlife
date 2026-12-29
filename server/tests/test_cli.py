"""The `afterlife` command, against storage nodes that are real processes and are really killed."""

from __future__ import annotations

import hashlib
import json
import random
import re
import shutil
import subprocess
import sys
import zipfile

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from afterlife import __version__, cli
from afterlife.demo import tide_table
from afterlife.local import Cluster
from afterlife.vault.archive import Submission
from afterlife.vault.capsule import build
from afterlife.vault.config import Settings
from afterlife.vault.service import Vault

# The sample asks for Python 3.11. Any other refuses it, which has a test of its own in test_environments.py.
on_the_samples_python = pytest.mark.skipif(
    sys.version_info[:2] != (3, 11), reason="the sample needs Python 3.11"
)

DATA = random.Random(3).randbytes(200_000)
PROJECT = tide_table(cli.REPOSITORY / "samples")


def run(*args):
    return CliRunner().invoke(cli.app, [str(arg) for arg in args])


def key_in(result):
    (key,) = re.findall(r"^  (dap_\S+)$", result.output, re.M)
    return key


def printed_json(result):
    return json.loads(result.output[result.output.index("{") : result.output.rindex("}") + 1])


def submission(folder, data, filename):
    path = folder / filename
    path.write_bytes(data)
    return Submission(path=path, filename=filename, sha256=hashlib.sha256(data).hexdigest(), size=len(data))


@pytest.fixture
def cluster(tmp_path, monkeypatch):
    cluster = Cluster(tmp_path / "nodes")
    nodes = [
        {"name": n.name, "url": str(n.url), "zone": n.zone, "secret": n.secret.get_secret_value()}
        for n in cluster.addresses
    ]
    monkeypatch.setenv("AFTERLIFE_NODES", json.dumps(nodes))
    monkeypatch.setenv("AFTERLIFE_DATA", str(tmp_path / "vault"))
    yield cluster
    cluster.close()


@pytest.mark.cluster
def test_a_vault_from_its_first_day_to_its_worst(cluster, tmp_path):
    key = key_in(run("init", "Ada"))
    assert "already has people" in run("init", "Eve").output

    vault = Vault(Settings())
    vault.monitor.tick()
    ada = vault.people.by_key(key)
    asset_id = vault.archive.ingest(ada, submission(tmp_path, DATA, "log.bin"), None)[0]
    vault.monitor.tick()
    refused = run("check")
    assert refused.exit_code == 1 and "Stop the running vault first" in refused.output

    def read(vault, user):
        with vault.db.read() as session:
            version = vault.archive.version(vault.archive.get(session, user, asset_id), 1)
        vault.objects.read(version.object_id, version.sha256, tmp_path / "out")
        return (tmp_path / "out").read_bytes()

    with vault.db.read() as session:
        version = vault.archive.version(vault.archive.get(session, ada, asset_id), 1)
        homes = [fragment.node for fragment in version.object.fragments]
    cluster.stop(homes[0])
    cluster.stop(homes[1])
    assert read(vault, ada) == DATA
    vault.close()

    # One node comes back with an empty disk, the other as it was.
    shutil.rmtree(cluster.folder(homes[0]) / "blobs")
    cluster.start(homes[0], homes[1])
    checked = run("check")
    assert checked.exit_code == 0, checked.output
    assert printed_json(checked)["repaired"] >= 1
    assert printed_json(run("check"))["repaired"] == 0
    assert printed_json(run("check-ledger"))["matches_witnesses"] is True

    newer = key_in(run("new-key", "Ada"))
    assert newer != key
    assert "Nobody active here is called Bob" in run("new-key", "Bob").output

    # The worst day: the vault's computer is gone, and only its key was backed up.
    backup = (tmp_path / "vault/vault-key.pem").read_bytes()
    shutil.rmtree(tmp_path / "vault")
    (tmp_path / "vault").mkdir()
    (tmp_path / "vault/vault-key.pem").write_bytes(backup)
    restored = run("resurrect", "Ada")
    assert restored.exit_code == 0, restored.output
    vault = Vault(Settings())
    assert read(vault, vault.people.by_key(key_in(restored))) == DATA
    vault.close()
    assert printed_json(run("check-ledger"))["matches_witnesses"] is True


@pytest.mark.cluster
def test_a_lost_vault_comes_back_from_a_key_on_paper(cluster, tmp_path, monkeypatch):
    first = run("init", "Ada")
    key = key_in(first)
    (paper,) = re.findall(r"^  (AGE-SECRET-KEY-PQ-1\S+)$", first.output, re.M)
    vault = Vault(Settings())
    vault.monitor.tick()
    ada = vault.people.by_key(key)
    asset_id = vault.archive.ingest(ada, submission(tmp_path, DATA, "log.bin"), None)[0]
    vault.monitor.tick()
    vault.close()

    shutil.rmtree(tmp_path / "vault")
    monkeypatch.setenv("AFTERLIFE_NAME", "another.name")
    assert "Set AFTERLIFE_NAME to that first" in run("recover", "--key-file", written(tmp_path, paper)).output
    monkeypatch.delenv("AFTERLIFE_NAME")
    assert "Nothing was recovered" in run("recover", "--key-file", written(tmp_path, "a guess")).output
    assert not (tmp_path / "vault").exists()
    recovered = CliRunner().invoke(cli.app, ["recover"], input=paper.lower() + "\n")
    assert recovered.exit_code == 0, recovered.output
    assert paper.lower() not in recovered.output, "what is typed must not stay on the screen"
    assert "Everyone can sign in with the key they had" in recovered.output
    assert printed_json(recovered)["people"] == 1
    assert "already has a history" in run("recover", "--key-file", written(tmp_path, paper)).output

    vault = Vault(Settings())
    ada = vault.people.by_key(key)
    with vault.db.read() as session:
        asset = vault.archive.get(session, ada, asset_id, manage=True)
        assert asset.owner_id == ada.id
    vault.close()
    assert printed_json(run("check-ledger"))["matches_witnesses"] is True

    (newer,) = re.findall(r"^  (AGE-SECRET-KEY-PQ-1\S+)$", run("recovery-key").output, re.M)
    assert run("recovery-key", "--confirm", "--key-file", written(tmp_path, newer)).exit_code == 0
    shutil.rmtree(tmp_path / "vault")
    assert "none that this key opens" in run("recover", "--key-file", written(tmp_path, paper)).output
    assert run("recover", "--key-file", written(tmp_path, newer)).exit_code == 0


@pytest.mark.cluster
def test_a_key_replaced_by_command_is_on_record_at_once(cluster, tmp_path):
    first = run("init", "Ada")
    (paper,) = re.findall(r"^  (AGE-SECRET-KEY-PQ-1\S+)$", first.output, re.M)
    run("check")
    replaced = run("new-key", "Ada")
    assert "Too few nodes" not in replaced.output
    shutil.rmtree(tmp_path / "vault")
    assert run("recover", "--key-file", written(tmp_path, paper)).exit_code == 0
    vault = Vault(Settings())
    assert vault.people.by_key(key_in(first)) is None
    assert vault.people.by_key(key_in(replaced)).name == "Ada", "also the kit was renewed"
    vault.close()


@pytest.mark.cluster
def test_a_recovery_key_counts_once_it_was_typed(cluster, tmp_path):
    def paper(result):
        (secret,) = re.findall(r"^  (AGE-SECRET-KEY-PQ-1\S+)$", result.output, re.M)
        return secret

    def in_use():
        vault = Vault(Settings())
        try:
            return vault.kits.status()
        finally:
            vault.close()

    first = run("init", "Ada")
    assert "Too few nodes" not in first.output and in_use()["recipient"] is None
    confirmed = CliRunner().invoke(cli.app, ["recovery-key", "--confirm"], input=paper(first).lower() + "\n")
    assert confirmed.exit_code == 0 and "counts from now on" in confirmed.output
    recipient = in_use()["recipient"]
    assert recipient
    second = run("recovery-key")
    assert in_use()["recipient"] == recipient, "nobody has said that they have the new one"
    wrong = run("recovery-key", "--confirm", "--key-file", written(tmp_path, paper(first)))
    assert wrong.exit_code == 1 and "not the newest" in wrong.output
    assert run("recovery-key", "--confirm", "--key-file", written(tmp_path, "a guess")).exit_code == 1
    assert run("recovery-key", "--confirm", "--key-file", written(tmp_path, paper(second))).exit_code == 0
    assert in_use()["recipient"] not in {None, recipient}


@pytest.mark.cluster
def test_a_new_vault_does_not_begin_on_the_nodes_of_a_lost_one(cluster, tmp_path):
    """Whoever is in a panic may well try this first."""
    first = run("init", "Ada")
    (secret,) = re.findall(r"^  (AGE-SECRET-KEY-PQ-1\S+)$", first.output, re.M)
    shutil.rmtree(tmp_path / "vault")
    refused = run("init", "Ada")
    assert refused.exit_code == 1 and "already hold the history of a vault" in refused.output
    assert not (tmp_path / "vault").exists()
    recovered = run("recover", "--key-file", written(tmp_path, secret))
    assert recovered.exit_code == 0, recovered.output


def written(folder, text):
    path = folder / "paper.txt"
    path.write_text(text)
    return path


@pytest.mark.cluster
def test_the_ledger_check_will_not_vouch_for_what_it_cannot_see(cluster):
    run("init", "Ada")
    run("check")
    for name in ("node-1", "node-2", "node-3"):
        cluster.stop(name)
    result = run("check-ledger")
    assert result.exit_code == 1 and "Too few nodes answered" in result.output


def test_unusable_settings_are_named(monkeypatch, tmp_path):
    monkeypatch.setenv("AFTERLIFE_DATA", str(tmp_path))
    monkeypatch.setenv("AFTERLIFE_NODES", "[]")
    monkeypatch.setenv("AFTERLIFE_MAX_UPLOAD", "a lot")
    result = run("check")
    assert result.exit_code == 1
    assert "AFTERLIFE_MAX_UPLOAD" in result.output and "Traceback" not in result.output


def test_a_secret_can_come_from_its_own_variable(monkeypatch):
    """Nothing has to be escaped there, which a secret inside of JSON would need."""
    secret = 'quote " backslash \\ and $(more)'
    node = {"name": "node-1", "zone": "a", "url": "http://node"}
    nodes = [node | {"name": f"node-{number}", "secret_env": "ONE_SECRET"} for number in (1, 2, 3)]
    monkeypatch.setenv("AFTERLIFE_NODES", json.dumps(nodes))
    with pytest.raises(ValidationError, match="ONE_SECRET, which should hold the secret, is not set"):
        Settings()
    monkeypatch.setenv("ONE_SECRET", secret)
    assert {one.secret.get_secret_value() for one in Settings().nodes} == {secret}


def test_version():
    assert run("version").output.strip() == __version__


@on_the_samples_python
def test_a_project_is_rebuilt_from_a_capsule(world, tmp_path):
    """Everything needed is in the capsule. The vault that made it is not asked."""
    ada = world.person()
    asset_id = world.add(ada, PROJECT, "tide-table.zip")[0]
    world.vault.ledger.publish()
    capsule, scratch = tmp_path / "capsule.zip", tmp_path / "scratch"
    scratch.mkdir()
    with world.vault.db.read() as session:
        build(world.vault, world.vault.archive.get(session, ada, asset_id), ada, capsule, scratch)

    assert "no isolation" in run("rebuild", capsule, "--runner", "venv").output
    result = run("rebuild", capsule, "--runner", "venv", "--trust")
    assert result.exit_code == 0, result.output
    assert "The output matches" in result.output and "Lantern Harbour" in result.output
    trusted = ("rebuild", capsule, "--runner", "venv", "--trust", "--vault-key")
    assert run(*trusted, str(world.vault.ledger.signer.verifier)).exit_code == 0
    refused = run(*trusted, str(world.vault.ledger.signer.verifier)[:-4] + "AAA=")
    assert refused.exit_code == 1 and "nothing in it was run" in refused.output

    altered = tmp_path / "altered.zip"
    with zipfile.ZipFile(capsule) as source, zipfile.ZipFile(altered, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            target.writestr(name, data.replace(b"tide", b"t1de") if "/data/" in name else data)
    refused = run("rebuild", altered, "--runner", "venv", "--trust")
    assert refused.exit_code == 1 and "nothing in it was run" in refused.output


def test_a_file_that_is_no_project_is_not_run(tmp_path):
    (tmp_path / "note.txt").write_text("hello")
    result = run("rebuild", tmp_path / "note.txt")
    assert result.exit_code == 1 and "No software project" in result.output


def docker_ready():
    docker = shutil.which("docker")
    inspect = [docker, "image", "inspect", "python:3.11-slim"]
    return docker and subprocess.run(inspect, capture_output=True, check=False).returncode == 0


@pytest.mark.skipif(not docker_ready(), reason="needs Docker and the image python:3.11-slim")
def test_a_project_is_rebuilt_in_a_container_with_no_network(tmp_path):
    (tmp_path / "tide-table.zip").write_bytes(PROJECT)
    result = run("rebuild", tmp_path / "tide-table.zip")
    assert result.exit_code == 0, result.output
    assert "The output matches" in result.output
    leftovers = ["docker", "ps", "-aq", "--filter", "name=afterlife-rebuild-"]
    assert subprocess.run(leftovers, capture_output=True, check=True).stdout == b""
