"""The `afterlife` command, for the person who runs the vault."""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import webbrowser
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stdout
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

import typer
import uvicorn
from pydantic import ValidationError

from . import __version__
from .core import canonical
from .environments.capture import capture
from .environments.rebuild import rebuild as run_rebuild
from .only_one import AlreadyRunning
from .vault import verify_capsule
from .vault.app import Topics, create_app
from .vault.config import Settings
from .vault.people import BadName
from .vault.service import Vault

app = typer.Typer(
    help="Run and look after a Digital Afterlife vault. Settings come from AFTERLIFE_* variables.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)

REPOSITORY = Path(__file__).resolve().parents[3]


def fail(message: str) -> typer.Exit:
    typer.secho(message, err=True, fg="red")
    return typer.Exit(1)


@contextmanager
def open_vault() -> Iterator[Vault]:
    try:
        vault = Vault(Settings())  # type: ignore[call-arg]
    except ValidationError as error:
        lines = [f"  AFTERLIFE_{'_'.join(map(str, e['loc'])).upper()}: {e['msg']}" for e in error.errors()]
        raise fail("\n".join(["The settings are not usable:", *lines])) from error
    except AlreadyRunning as error:
        raise fail(f"Stop the running vault first: {error}.") from error
    try:
        yield vault
    finally:
        vault.close()


def serve_app(settings: Settings, host: str, port: int) -> None:
    from .demo import seed, tide_table

    if settings.demo and (shipped := tide_table(settings.samples)):
        # The one program that comes with the demo may be run without a container, so that rebuilding can be
        # tried on a computer that has no Docker. It is recognised by its fingerprint.
        settings.trusted_rebuilds |= {hashlib.sha256(shipped).hexdigest()}
    topics = Topics()
    vault = Vault(settings, changed=topics.announce)
    if settings.demo:
        seed(vault, settings.samples)
    # Open event streams would otherwise hold up a shutdown for ever.
    uvicorn.run(
        create_app(vault, topics), host=host, port=port, log_level="info", timeout_graceful_shutdown=3
    )


@app.command()
def version() -> None:
    """Show the version."""
    typer.echo(__version__)


@app.command()
def init(name: Annotated[str, typer.Argument(help="Name of the first admin")]) -> None:
    """Create a vault and its first admin, whose key is shown once."""
    with open_vault() as vault:
        if vault.people.everyone():
            raise fail("This vault already has people. Use new-key if someone lost theirs.")
        try:
            _, key = vault.people.add(name, "admin")
        except BadName as error:
            raise fail(str(error)) from error
        typer.echo(f"Access key for {name}, shown only now:\n\n  {key}\n")
        typer.echo(
            f"Public key others can use to check this vault's work:\n\n  {vault.ledger.signer.verifier}\n"
        )
        typer.echo(
            f"Back up {vault.settings.data / 'vault-key.pem'} somewhere else. "
            "Without it, a lost catalogue cannot be rebuilt from the nodes."
        )


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Address to listen on")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on")] = 8400,
) -> None:
    """Run the API, the console and the background monitor."""
    try:
        serve_app(Settings(), host, port)  # type: ignore[call-arg]
    except AlreadyRunning as error:
        raise fail(f"Stop the running vault first: {error}.") from error


@app.command()
def demo(
    data: Annotated[Path, typer.Option(help="Where to keep the demo's data")] = REPOSITORY / "data" / "demo",
    port: Annotated[int, typer.Option(help="Port for the console. Nodes take the five after it")] = 8400,
    open_browser: Annotated[bool, typer.Option("--open/--no-open", help="Open the console")] = True,
    docker: Annotated[bool, typer.Option("--docker", help="Rebuild any project, in containers")] = False,
) -> None:
    """Run a vault and five real storage nodes on this computer, with sample content.

    Without --docker, the only software it will rebuild is the sample that comes with it.
    """
    from .local import CannotStart, Cluster

    site = REPOSITORY / "web" / "dist"
    if not (site / "index.html").is_file():
        raise fail("The console has not been built. Run `npm ci` and `npm run build` in the web folder.")
    try:
        cluster = Cluster(data / "nodes", first_port=port + 1)
    except CannotStart as error:
        raise fail(str(error)) from error
    try:
        address = f"http://localhost:{port}"
        typer.echo(f"The console will be at {address}. Press Ctrl+C to stop everything.")
        if open_browser:
            webbrowser.open(address)
        rebuilds: Literal["off", "docker"] = "docker" if docker else "off"
        settings = Settings(
            data=data / "vault",
            rebuilds=rebuilds,
            nodes=cluster.addresses,
            demo=True,
            account_requests=True,
            allow_faults=True,
            secure_cookies=False,
            tick_seconds=5,
            audit_every_seconds=60,
            relocate_after_seconds=120,
            web_root=site,
            samples=REPOSITORY / "samples",
            measurements=REPOSITORY / "docs" / "measurements.json",
        )
        serve_app(settings, "127.0.0.1", port)
    except AlreadyRunning as error:
        raise fail(f"Stop the other demo first: {error}.") from error
    finally:
        cluster.close()


@app.command()
def check() -> None:
    """Check every copy on every node once, repair what can be repaired, then exit."""
    with open_vault() as vault:
        result = vault.monitor.tick(check_everything=True)
        typer.echo(json.dumps(result, indent=2))
        if result["unrecoverable"]:
            raise fail(f"{result['unrecoverable']} objects cannot be read from the nodes that answer.")
        if result["unanswered"]:
            raise fail(f"{result['unanswered']} copies could not be checked, because their node failed to.")


@app.command("check-ledger")
def check_ledger() -> None:
    """Read the whole history back and compare it with what the nodes witnessed."""
    with open_vault() as vault:
        result = vault.ledger.recheck()
        typer.echo(json.dumps(result, indent=2))
        if not result["chain_intact"] or result["matches_witnesses"] is False:
            raise fail("The history in the catalogue is not the history that was witnessed.")
        if result["matches_witnesses"] is None:
            raise fail("Too few nodes answered to say whether this is the history that was witnessed.")
        if newer := result["entries"] - result["witnessed_size"]:
            typer.echo(f"This covers all but the newest {newer}, which have not been witnessed yet.")


@app.command("new-key")
def new_key(name: Annotated[str, typer.Argument(help="Who lost their key")]) -> None:
    """Replace someone's access key, ending their sessions."""
    with open_vault() as vault:
        person = vault.people.by_name(name)
        key = vault.people.replace_key(person.id, actor="vault") if person else None
        if key is None:
            raise fail(f"Nobody active here is called {name}.")
        typer.echo(f"New access key for {name}, shown only now:\n\n  {key}")


@app.command()
def resurrect(
    owner: Annotated[str, typer.Argument(help="Name of the admin who takes everything over")],
    accept_fewer: Annotated[
        bool,
        typer.Option("--accept-fewer", help="Go ahead even if recent uploads or withdrawals may be missing"),
    ] = False,
) -> None:
    """Rebuild a lost catalogue from the storage nodes. Needs an empty catalogue and the old vault-key.pem."""
    from .vault.resurrect import CannotResurrect
    from .vault.resurrect import resurrect as run

    with open_vault() as vault:
        try:
            report, key = run(vault, owner, accept_fewer=accept_fewer)
        except (CannotResurrect, BadName) as error:
            raise fail(f"Nothing was restored: {str(error).rstrip('.')}.") from error
        typer.echo(json.dumps(vars(report), indent=2))
        typer.echo(f"\nAccess key for {owner}, shown only now:\n\n  {key}")


class Runner(StrEnum):
    venv = "venv"
    docker = "docker"


@app.command()
def rebuild(
    archive: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="A project archive or capsule")
    ],
    runner: Annotated[
        Runner, typer.Option(help="docker isolates the program. venv does not")
    ] = Runner.docker,
    timeout: Annotated[int, typer.Option(help="Seconds before giving up")] = 300,
    trust: Annotated[bool, typer.Option("--trust", help="Run it without isolation")] = False,
    vault_key: Annotated[
        str | None, typer.Option(help="Accept only a capsule signed with this public key")
    ] = None,
) -> None:
    """Recreate an archived project's environment, run it, and compare what it prints with the record.

    A capsule is checked first, and nothing in it is run if any check fails.
    """
    if runner is Runner.venv and not trust:
        raise fail(
            "The venv runner runs the project's code as you, with no isolation. Add --trust if you do."
        )
    with tempfile.TemporaryDirectory(prefix="afterlife-") as folder:
        project, environment = _project_in(archive, Path(folder), vault_key)
        if environment is None:
            raise fail("No software project was found in this file.")
        result = run_rebuild(project, environment, runner=runner.value, timeout=timeout)
    typer.echo(result.stdout)
    if result.log:
        typer.echo(result.log, err=True)
    typer.echo(f"Expected {result.expected_sha256}\nPrinted  {result.stdout_sha256}")
    if not result.ok:
        raise fail("The output does not match the record.")
    typer.secho(f"The output matches. Python {result.python_version}, {result.duration_ms} ms.", fg="green")


def _project_in(archive: Path, folder: Path, vault_key: str | None) -> tuple[Path, dict | None]:
    """Find the newest version in a capsule, or treat the file as the project itself."""
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as bag:
            roots = [name.split("/")[0] for name in bag.namelist() if name.endswith("/proof/contents.txt")]
            if roots:
                bag.extractall(folder)
        if roots:
            capsule = folder / roots[0]
            with redirect_stdout(io.StringIO()) as said:
                failed = verify_capsule.examine(capsule, vault_key).failed
            if failed:
                problems = [line for line in said.getvalue().splitlines() if "FAIL" in line]
                raise fail(
                    "\n".join(["This capsule does not check out, so nothing in it was run:", *problems])
                )
            # Every version is there and proved, so the last of them is the newest.
            newest = f"v{len(list((capsule / 'data').iterdir()))}"
            manifest = canonical.decode((capsule / "proof" / newest / "manifest.json").read_bytes())
            (payload,) = (capsule / "data" / newest).iterdir()
            return payload, manifest["environment"]
    if vault_key:
        raise fail("This is not a capsule, so no vault has signed it.")
    return archive, capture(archive, archive.name)


@app.command()
def bench(
    output: Annotated[Path, typer.Option(help="Where to write the results")] = REPOSITORY
    / "docs"
    / "measurements.json",
) -> None:
    """Measure storage overhead and recovery time for each storage policy. Takes about a minute."""
    from .bench import run

    with tempfile.TemporaryDirectory(prefix="afterlife-bench-", ignore_cleanup_errors=True) as folder:
        results = run(Path(folder), typer.echo)
    output.write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8", newline="\n")
    typer.echo(f"Took {results['took_seconds']} s. Written to {output}")


if __name__ == "__main__":
    app()
