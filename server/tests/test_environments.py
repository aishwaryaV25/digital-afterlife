"""Project capture, reproducible SBOMs and operator rebuilds."""

from __future__ import annotations

import hashlib
import io
import json
import os
import socket
import stat
import struct
import subprocess
import sys
import tarfile
import time
import uuid
import zipfile
from collections.abc import Mapping
from pathlib import Path

import pytest
from cyclonedx.schema import SchemaVersion
from cyclonedx.validation.json import JsonStrictValidator
from hypothesis import given, settings
from hypothesis import strategies as st

from afterlife.core import canonical
from afterlife.environments import _archive, _model, _process
from afterlife.environments import capture as capture_module
from afterlife.environments import rebuild as rebuild_module
from afterlife.environments.capture import capture
from afterlife.environments.rebuild import plan, rebuild
from afterlife.environments.sbom import cyclonedx

DIGEST = "ab" * 32
SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "tide-table"
DECLARATION = f'[rebuild]\ncommand = ["python", "main.py"]\nexpected_stdout_sha256 = "{DIGEST}"'
PROJECT = {
    ".python-version": "3.11",
    "afterlife.toml": DECLARATION,
    "requirements.txt": "",
    "vendor/example.whl": b"wheel",
}


def write_zip(path: Path, files: Mapping[str, bytes | str]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in files.items():
            archive.writestr(name, value)
    return path


def inspect(path: Path) -> dict | None:
    environment = capture(path, path.name)
    assert canonical.decode(canonical.encode(environment)) == environment
    return environment


def project(path: Path, files: Mapping[str, bytes | str]) -> dict:
    environment = inspect(write_zip(path, files))
    assert environment is not None
    return environment


def codes(environment: dict) -> set[str]:
    return {f["code"] for f in environment["findings"]}


def test_python_sources_and_lock_precedence(tmp_path: Path) -> None:
    files = {
        "requirements-dev.txt": f"Other==2.0 \\\n   --hash=sha256:{DIGEST}\nonly-range>=1\n",
        "pyproject.toml": (
            '[project]\nrequires-python = ">=3.11"\ndependencies = ["Puff_in[cli]>=2"]\n'
            '[project.scripts]\ninspect-tide = "tides:main"\n'
            '[tool.poetry.dependencies]\nfoam = "^1.0"\n'
        ),
        "uv.lock": f'[[package]]\nname = "puff-in"\nversion = "2.1.0"\nwheels = [{{hash="sha256:{DIGEST}"}}]',
        "poetry.lock": f'[[package]]\nname="foam"\nversion="1.2"\nfiles=[{{hash="sha256:{DIGEST}"}}]',
        "Pipfile.lock": json.dumps(
            {"default": {"beacon": {"version": "==1", "hashes": ["sha256:" + DIGEST]}}}
        ),
        "runtime.txt": "python-3.11.9",
    }
    env = project(tmp_path / "p.zip", files)
    deps = {d["name"]: d for d in env["dependencies"]}
    assert deps["puff-in"] == {
        "name": "puff-in",
        "version": "2.1.0",
        "purl": "pkg:pypi/puff-in@2.1.0",
        "sha256": [DIGEST],
        "pinned": True,
        "ecosystem": "python",
        "source": "uv.lock",
    }
    assert deps["foam"]["source"] == "poetry.lock"
    assert deps["beacon"]["sha256"] == deps["other"]["sha256"] == [DIGEST]
    assert len(deps) == len(env["dependencies"]) == 5
    assert not deps["only-range"]["pinned"]
    assert "unpinned-dependency" in codes(env)
    assert {"command": "inspect-tide", "source": "pyproject.toml"} in env["build"]
    assert {"name": "python", "version": "3.11.9", "source": "runtime.txt"} in env["runtimes"]
    assert project(tmp_path / "reordered.zip", dict(reversed(files.items()))) == env


def test_node_including_nested_lock_versions(tmp_path: Path) -> None:
    env = project(
        tmp_path / "node.zip",
        {
            "package.json": json.dumps(
                {
                    "dependencies": {"@sea/tide": "~1"},
                    "scripts": {"build": "tsc"},
                    "engines": {"node": ">=20"},
                }
            ),
            "package-lock.json": json.dumps(
                {
                    "packages": {
                        "": {"name": "project"},
                        "node_modules/@sea/tide": {"version": "1.0.2"},
                        "node_modules/ferry/node_modules/@sea/tide": {"version": "2.0.0"},
                    }
                }
            ),
            ".nvmrc": "20",
            ".node-version": "20.1",
            "pnpm-lock.yaml": "lockfileVersion: '9'",
            "yarn.lock": "# yarn lockfile",
        },
    )
    assert env["ecosystems"] == ["node"]
    assert [d["purl"] for d in env["dependencies"]] == [
        "pkg:npm/%40sea/tide@1.0.2",
        "pkg:npm/%40sea/tide@2.0.0",
    ]
    assert all(d["source"] == "package-lock.json" for d in env["dependencies"])
    assert env["build"] == [{"command": "tsc", "source": "package.json"}]
    assert {r["source"] for r in env["runtimes"]} == {".nvmrc", ".node-version", "package.json"}
    assert len([f for f in env["findings"] if f["code"] == "lockfile-recorded"]) == 2
    older = project(
        tmp_path / "v1.zip",
        {
            "package-lock.json": json.dumps(
                {"dependencies": {"a": {"version": "1.0.0", "dependencies": {"b": {"version": "2.0.0"}}}}}
            )
        },
    )
    assert [d["name"] for d in older["dependencies"]] == ["a", "b"]


def test_go_cargo_and_declarations(tmp_path: Path) -> None:
    pinned = "image@sha256:" + DIGEST
    env = project(
        tmp_path / "app.zip",
        {
            "go.mod": "module example.org/sea\ngo 1.22\nrequire (\n example.org/a v1.2.3 // indirect\n)\n",
            "Cargo.toml": '[package]\nrust-version="1.78"\n[dependencies]\nocean="1.1.0"\n',
            "Cargo.lock": f'[[package]]\nname="ocean"\nversion="1.4.0"\nchecksum="{DIGEST}"',
            ".tool-versions": "golang 1.22\nrust 1.78\nnodejs 20\n",
            "Containerfile": f'FROM --platform=linux/amd64 {pinned} AS tools\nFROM tools\nENTRYPOINT ["a"]',
            "Dockerfile": 'FROM scratch AS empty\nFROM python:3.11-slim\nCMD ["python", "main.py"]',
            "Makefile": ".PHONY: build\nbuild test: setup\n\t@echo done\n",
            "afterlife.toml": DECLARATION,
            "README.md": "Run make launch.",
        },
    )
    assert env["ecosystems"] == ["docker", "go", "node", "rust"]
    go, rust = env["dependencies"]
    assert (go["purl"], rust["purl"]) == ("pkg:golang/example.org/a@v1.2.3", "pkg:cargo/ocean@1.4.0")
    assert rust["sha256"] == [DIGEST]
    assert env["containers"] == [
        {"path": "Containerfile", "base_images": [pinned], "pinned": True},
        {"path": "Dockerfile", "base_images": ["python:3.11-slim"], "pinned": False},
    ]
    assert "unpinned-base-image" in codes(env)
    assert {b["command"] for b in env["build"]} == {
        "make build",
        "make test",
        'ENTRYPOINT ["a"]',
        'CMD ["python", "main.py"]',
        "python main.py",
    }
    assert env["rebuild"] == {"command": ["python", "main.py"], "expected_stdout_sha256": DIGEST}


def test_root_depth_ignored_paths_and_plain_prose(tmp_path: Path) -> None:
    env = project(
        tmp_path / "wrapped.zip",
        {
            "src/requirements.txt": "free",
            "src/sub/.python-version": "3.11",
            "src/vendor/a.tgz": b"abc",
            "src/sub/too/deep/runtime.txt": "ignored",
            "node_modules/package.json": "{}",
            "src/.git/package.json": "{}",
            "src/venv/package.json": "{}",
            "unrelated/deeper/Cargo.toml": "",
            "README.md": "make all",
        },
    )
    assert env["project_files"] == ["requirements.txt", "sub/.python-version"]
    assert env["vendored"] == [{"path": "vendor/a.tgz", "size": 3}]
    assert env["build"] == []
    assert {"missing-lockfile", "unpinned-dependency"} <= codes(env)
    assert inspect(write_zip(tmp_path / "prose.zip", {"README.md": "python program.py"})) is None
    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"PK\x03\x04incomplete")
    assert inspect(broken) is None


@pytest.mark.parametrize("extension,mode", [("tar", "w"), ("tgz", "w:gz"), ("tar.gz", "w:gz")])
def test_tar_formats_and_links(tmp_path: Path, extension: str, mode: str) -> None:
    path = tmp_path / ("app." + extension)
    with tarfile.open(path, mode) as archive:
        contents = b"python-3.11"
        info = tarfile.TarInfo("./app/runtime.txt")
        info.size = len(contents)
        archive.addfile(info, io.BytesIO(contents))
        for name, kind in (
            ("requirements.txt", tarfile.SYMTYPE),
            ("Cargo.toml", tarfile.LNKTYPE),
            ("package.json", tarfile.CHRTYPE),
        ):
            special = tarfile.TarInfo("app/" + name)
            special.type = kind
            special.linkname = "runtime.txt"
            archive.addfile(special)
    env = inspect(path)
    assert env and env["project_files"] == ["runtime.txt"]
    assert "unsafe-member" in codes(env)
    baseline = project(tmp_path / "normal.zip", PROJECT)
    result = rebuild(path, baseline, runner="venv")
    assert not result.ok and "regular" in result.log


@pytest.mark.parametrize(
    "name",
    [
        "../requirements.txt",
        "/requirements.txt",
        "C:/requirements.txt",
        "x\\..\\requirements.txt",
        "aux.txt",
        "dir/con .txt",
        "NUL",
        "COM1.bin",
        "script.py:extra",
        "x./requirements.txt",
    ],
)
def test_unsafe_names(tmp_path: Path, name: str) -> None:
    path = tmp_path / "unsafe.zip"
    env = project(path, PROJECT | {name: "bad"})
    assert "unsafe-member" in codes(env)
    assert name not in env["project_files"]
    result = rebuild(path, env, runner="venv")
    assert not result.ok and "Unsafe archive path" in result.log


def test_zip_symlink_and_encryption(tmp_path: Path) -> None:
    path = write_zip(tmp_path / "unsafe.zip", {".python-version": "3.11"})
    with zipfile.ZipFile(path, "a") as archive:
        link = zipfile.ZipInfo("requirements.txt")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, "secret")
        archive.writestr("package.json", "{}")
    raw = bytearray(path.read_bytes())
    for signature, flag in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        offset = raw.rindex(signature) + flag
        struct.pack_into("<H", raw, offset, struct.unpack_from("<H", raw, offset)[0] | 1)
    path.write_bytes(raw)
    env = inspect(path)
    assert env and env["project_files"] == [".python-version", "package.json"]
    assert {"unsafe-member", "encrypted-member"} <= codes(env)


def test_zip_bomb_and_total_read_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(capture_module, "MAX_TOTAL", 24)
    path = tmp_path / "bomb.zip"
    env = project(
        path,
        {
            ".python-version": "3.11",
            "requirements.txt": b"A" * 4_000_000,
            "requirements1.txt": "first-package==1",
            "requirements2.txt": "another-package==2",
        },
    )
    assert path.stat().st_size < 10_000
    assert env["truncated"] and "capture-limit" in codes(env)
    assert [d["name"] for d in env["dependencies"]] == ["first-package"]


@pytest.mark.parametrize(
    "method",
    [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA],
)
def test_decoder_enforces_actual_byte_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    method: int,
) -> None:
    path = tmp_path / "understated.zip"
    with zipfile.ZipFile(path, "w", compression=method) as archive:
        archive.writestr("requirements.txt", b"sea==1\n" * 1000)
    original = inspect(path)
    assert original and original["dependencies"][0]["name"] == "sea"
    raw = bytearray(path.read_bytes())
    struct.pack_into("<I", raw, raw.index(b"PK\x03\x04") + 22, 7)
    struct.pack_into("<I", raw, raw.rindex(b"PK\x01\x02") + 24, 7)
    path.write_bytes(raw)
    monkeypatch.setattr(capture_module, "MAX_FILE", 40)
    env = inspect(path)
    assert env and env["truncated"] and not env["dependencies"]


def test_independent_budgets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_archive, "MAX_MEMBERS", 2)
    env = project(tmp_path / "members.zip", {".python-version": "3.11", "a": "", "b": ""})
    assert env["truncated"]
    monkeypatch.setattr(_model, "MAX_DEPENDENCIES", 2)
    env = project(tmp_path / "deps.zip", {"requirements.txt": "a==1\nb==1\nc==1"})
    assert env["truncated"] and len(env["dependencies"]) == 2
    for name, data in (
        ("package.json", '{"data":' + "[" * 80 + "]" * 80 + "}"),
        ("pyproject.toml", "x=" + "[" * 80 + "]" * 80),
        ("pyproject.toml", "[" + ".".join(["x"] * 80) + "]"),
    ):
        assert project(tmp_path / "nested.zip", {name: data})["truncated"]
    monkeypatch.setattr(capture_module, "CAPTURE_STREAM", 4096)
    tar = tmp_path / "large.tgz"
    with tarfile.open(tar, "w:gz") as archive:
        for name, size in ((".python-version", 4), ("padding", 32768)):
            member = tarfile.TarInfo(name)
            member.size = size
            archive.addfile(member, io.BytesIO(b"3.11" if size == 4 else bytes(size)))
    env = inspect(tar)
    assert env and env["truncated"] and env["runtimes"][0]["version"] == "3.11"


@pytest.mark.parametrize(
    "name,body",
    [
        ("package.json", b'{"dependencies":{"bad":[]}}'),
        ("package.json", b'{"scripts":{"x":"\\ud800"}}'),
        ("pyproject.toml", b"[project"),
        ("uv.lock", b"package = 5"),
        ("poetry.lock", b"\xff"),
        ("Pipfile.lock", b'{"default":null}'),
        ("Cargo.lock", b'package=[{name="a"}]'),
        ("go.mod", b"require only"),
        ("requirements.txt", b"--?\n===wrong"),
        ("Dockerfile", b"FROM"),
        ("afterlife.toml", b"[rebuild]\ncommand=3"),
    ],
)
def test_malformed_project_file(tmp_path: Path, name: str, body: bytes) -> None:
    env = project(tmp_path / "bad.zip", {name: body})
    assert "malformed-file" in codes(env)
    assert env["rebuild"] is None


@settings(max_examples=60, deadline=None, database=None)
@given(st.binary(max_size=1024), st.sampled_from([".zip", ".tar", ".tgz"]))
def test_arbitrary_bytes(tmp_path_factory: pytest.TempPathFactory, data: bytes, suffix: str) -> None:
    path = tmp_path_factory.getbasetemp() / ("random" + suffix)
    path.write_bytes(data)
    inspect(path)


@settings(max_examples=70, deadline=None, database=None)
@given(
    st.dictionaries(
        st.sampled_from(sorted(_archive.FILES | {"requirements-extra.txt"})),
        st.binary(max_size=300) | st.text(max_size=120).map(str.encode),
        min_size=1,
        max_size=6,
    )
)
def test_arbitrary_project_files(tmp_path_factory: pytest.TempPathFactory, files: dict[str, bytes]) -> None:
    project(tmp_path_factory.getbasetemp() / "random-files.zip", files)


def test_real_sbom_validator(tmp_path: Path) -> None:
    env = project(
        tmp_path / "app.zip",
        {
            "requirements.txt": f"drift\nwheel==1 --hash=sha256:{DIGEST}",
            "package.json": '{"dependencies":{"@app/lib":"2.3.4"}}',
        },
    )
    bom = cyclonedx(env, name="tides", version="1", sha256=DIGEST)
    assert bom == cyclonedx(env, name="tides", version="1", sha256=DIGEST)
    assert bom["serialNumber"] != cyclonedx(env, name="tides", version="2", sha256=DIGEST)["serialNumber"]
    assert uuid.UUID(bom["serialNumber"]).version == 5
    assert "timestamp" not in bom["metadata"]
    assert len(bom["components"]) == 3
    assert canonical.decode(canonical.encode(bom)) == bom
    validator = JsonStrictValidator(SchemaVersion.V1_6)
    assert validator.validate_str(json.dumps(bom)) is None


def test_rebuild_limits_and_offline_requirements(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from afterlife.environments import _extract

    path = tmp_path / "project.zip"
    env = project(path, PROJECT | {"requirements.txt": "example @ https://example.invalid/wheel.whl"})
    result = rebuild(path, env, runner="venv")
    assert not result.ok and "pin local packages" in result.log
    monkeypatch.setattr(_extract, "MAX_EXTRACTED", 5)
    assert "byte limit" in rebuild(path, env, runner="venv").log
    monkeypatch.setenv("PRIVATE_EXAMPLE_VALUE", "keep-private")
    local = rebuild_module._local_env(tmp_path)
    assert "PRIVATE_EXAMPLE_VALUE" not in local
    assert local["PIP_CONFIG_FILE"] == os.devnull


def test_plan_from_hashed_lock(tmp_path: Path) -> None:
    files = PROJECT.copy()
    del files["requirements.txt"]
    files["poetry.lock"] = f'[[package]]\nname="foam"\nversion="2.1"\nfiles=[{{hash="sha256:{DIGEST}"}}]'
    recipe = plan(project(tmp_path / "locked.zip", files))
    assert f"foam==2.1 --hash=sha256:{DIGEST}" in recipe
    assert "--require-hashes" in recipe and "-r /dev/stdin" in recipe


@pytest.mark.parametrize("exit_code", [0, 1])
def test_docker_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exit_code: int) -> None:
    path = tmp_path / "project.zip"
    digest = hashlib.sha256(b"one\ntwo\n").hexdigest()
    env = project(path, PROJECT | {"afterlife.toml": DECLARATION.replace(DIGEST, digest)})
    recipe = plan(env)
    assert recipe.startswith("FROM python:3.11-slim\n")
    assert "--no-index --find-links vendor --require-hashes" in recipe
    assert 'USER 65532:65532\nCMD ["python", "main.py"]' in recipe
    calls: list[list[str]] = []
    printed = b"one\ntwo\n"

    def docker(
        args: list[str],
        *,
        cwd: Path,
        env: dict[str, str],
        deadline: float,
        stop: object = None,
    ) -> tuple[int, bytes, bytes]:
        calls.append(args)
        if args[1] == "build":
            file, context = Path(args[args.index("-f") + 1]), Path(args[-1])
            assert (context / "afterlife.toml").is_file()
            # What is installed is the list that was checked, whatever the project's own file says.
            (checked,) = context.glob("afterlife-*.txt")
            assert "example.invalid" not in checked.read_text(encoding="utf-8")
            assert f"-r {checked.name} && rm {checked.name}" in file.read_text(encoding="utf-8")
            assert file.with_name(file.name + ".dockerignore").read_text(encoding="utf-8").strip()
        if args[1] == "run":
            flags = {
                "--pull=never",
                "--network=none",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--memory=512m",
                "--pids-limit=128",
            }
            assert flags <= set(args)
            if "--version" in args:
                return 0, b"Python 3.11.9\r\n", b""
            return exit_code, printed, b"diagnostic only"
        return 0, b"", b""

    monkeypatch.setattr(rebuild_module.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(rebuild_module, "run", docker)
    result = rebuild(path, env, runner="docker")
    assert result.ok == (exit_code == 0)
    assert result.stdout_sha256 == result.expected_sha256 == digest
    assert result.stdout == "one\ntwo\n" and result.python_version == "3.11.9"
    assert result.runner == "docker" and "diagnostic only" in result.log
    assert calls[0][1:3] == ["image", "inspect"]
    assert "--network=none" in calls[1] and "--pull=false" in calls[1]
    assert calls[-1][1:3] == ["image", "rm"]
    # In a container every byte counts.
    printed = b"one\r\ntwo\r\n"
    changed = rebuild(path, env, runner="docker", name="a-job")
    assert not changed.ok and changed.stdout_sha256 == hashlib.sha256(printed).hexdigest()
    calls.clear()
    rebuild_module.clean_up("a-job")
    assert [call[-1] for call in calls] == ["afterlife-rebuild-a-job"] * 2


def test_timeout_releases_grandchild(tmp_path: Path) -> None:
    # A listening socket remains bound until the last process holding it exits.
    marker = tmp_path / "port"
    grandchild = (
        "import pathlib,socket,sys,time\n"
        "s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen()\n"
        "pathlib.Path(sys.argv[1]).write_text(str(s.getsockname()[1])); time.sleep(60)"
    )
    child = (
        "import subprocess,sys,time\n"
        "subprocess.Popen([sys.executable,'-I','-c',sys.argv[1],sys.argv[2]]); time.sleep(60)"
    )
    # Long enough for two interpreters to start on a busy computer.
    for allowed in (2, 8, 30):
        with pytest.raises(TimeoutError, match="timed out"):
            _process.run(
                [sys.executable, "-I", "-c", child, grandchild, str(marker)],
                cwd=tmp_path,
                env=rebuild_module._local_env(tmp_path),
                deadline=time.monotonic() + allowed,
            )
        if marker.exists() and marker.read_text():
            break
    port = int(marker.read_text())
    until = time.monotonic() + 2
    with socket.socket() as probe:
        while True:
            try:
                probe.bind(("127.0.0.1", port))
                break
            except OSError:
                if time.monotonic() >= until:
                    raise
                time.sleep(0.02)


def test_another_python_than_the_one_asked_for_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "old.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for file in SAMPLE.rglob("*"):
            if file.is_file():
                content = b"3.6" if file.name == ".python-version" else file.read_bytes()
                archive.writestr((Path("old") / file.relative_to(SAMPLE)).as_posix(), content)
    result = rebuild(path, inspect(path), runner="venv", timeout=120)
    assert not result.ok and result.stdout_sha256 is None
    assert "does not match the requested 3.6" in result.log


@pytest.mark.skipif(sys.version_info[:2] != (3, 11), reason="the sample needs Python 3.11")
def test_real_venv_rebuild_of_archived_sample(tmp_path: Path) -> None:
    path = tmp_path / "tide-table.zip"
    files = [
        SAMPLE / name
        for name in (
            "tides.py",
            "README.md",
            "requirements.txt",
            ".python-version",
            "Dockerfile",
            "afterlife.toml",
        )
    ]
    files.extend(sorted((SAMPLE / "vendor").glob("*.whl")))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in files:
            archive.write(file, (Path("tide-table") / file.relative_to(SAMPLE)).as_posix())
    env = inspect(path)
    assert env and env["rebuild"], "Replace COMPUTE_ME in the sample with its measured stdout SHA-256."
    assert len(env["vendored"]) == 1
    wheel = env["vendored"][0]["path"]
    assert hashlib.sha256((SAMPLE / wheel).read_bytes()).hexdigest() == env["dependencies"][0]["sha256"][0]
    result = rebuild(path, env, runner="venv", timeout=120)
    if not result.ok and result.python_version is None:
        probe = subprocess.run(
            [sys.executable, "-I", "-m", "venv", str(tmp_path / "probe")],
            capture_output=True,
            check=False,
            timeout=120,
        )
        if probe.returncode:
            pytest.skip("Cannot create a venv: " + probe.stderr.decode("utf-8", "replace"))
    assert result.ok, result.log
    assert result.stdout_sha256 == env["rebuild"]["expected_stdout_sha256"]
    assert result.stdout.startswith("Lantern Harbour | Example day\n")
    assert all(f"{hour:02d}:00" in result.stdout for hour in range(24))
    assert "\r" not in result.stdout and result.python_version.startswith("3.11.")
