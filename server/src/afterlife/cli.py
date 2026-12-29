"""The `afterlife` command, for the person who runs the vault."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import tempfile
import threading
import webbrowser
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stdout
from enum import StrEnum
from pathlib import Path
from types import FrameType
from typing import Annotated, Literal

import typer
import uvicorn
from pydantic import ValidationError

from . import __version__
from .core import canonical
from .core.checkpoint import SIGNATURE, Signer
from .environments.capture import capture
from .environments.rebuild import rebuild as run_rebuild
from .only_one import AlreadyRunning
from .vault import verify_capsule
from .vault.app import Topics, create_app
from .vault.config import PolicyOption, Settings
from .vault.db import FILLING, Unavailable
from .vault.kit import CannotRecover, KitTooLarge, key_from
from .vault.nodes import Nodes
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


def read_settings() -> Settings:
    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as error:
        lines = [f"  AFTERLIFE_{'_'.join(map(str, e['loc'])).upper()}: {e['msg']}" for e in error.errors()]
        raise fail("\n".join(["The settings are not usable:", *lines])) from error


@contextmanager
def open_vault(signer: Signer | None = None, *, alone: bool = False) -> Iterator[Vault]:
    """Vaults that share an archive can go on while this runs, unless it needs the archive for itself."""
    settings = read_settings()
    if settings.shared:
        # The folder may belong to a vault that is running. Except for the key, all that matters is elsewhere.
        with tempfile.TemporaryDirectory(prefix="afterlife-", ignore_cleanup_errors=True) as folder:
            apart = {
                "data": Path(folder),
                "key_file": settings.key_path,
                "instance": f"{settings.instance[:70]} (command)",
            }
            with _opened(settings.model_copy(update=apart), signer, alone) as vault:
                yield vault
    else:
        with _opened(settings, signer, alone) as vault:
            yield vault


@contextmanager
def _opened(settings: Settings, signer: Signer | None, alone: bool) -> Iterator[Vault]:
    try:
        vault = Vault(settings, signer=signer, alone=alone)
    except AlreadyRunning as error:
        raise fail(f"Stop the running vault first: {error}.") from error
    except Unavailable as error:
        raise fail(f"This cannot work: {error}.") from error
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
        # If several start together, the others wait here and then find it done.
        with vault.db.one_at_a_time(FILLING):
            seed(vault, settings.samples)
    config = uvicorn.Config(
        create_app(vault, topics),
        host=host,
        port=port,
        log_level="info",
        timeout_graceful_shutdown=settings.stop_seconds,
    )
    _Server(config, vault, topics).run()


class _Server(uvicorn.Server):
    """Leaves politely: first it says that it is leaving, and only then does it stop taking requests."""

    def __init__(self, config: uvicorn.Config, vault: Vault, topics: Topics) -> None:
        super().__init__(config)
        self._vault, self._topics = vault, topics

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        if self._vault.leaving.is_set():
            # Asked twice, so do not wait any longer.
            super().handle_exit(sig, frame)
            return
        self._vault.leaving.set()
        waiting = threading.Timer(self._vault.settings.drain_seconds, self._go, (sig, frame))
        waiting.daemon = True
        waiting.start()

    def _go(self, sig: int, frame: FrameType | None) -> None:
        # Open event streams would otherwise hold up a shutdown for as long as it may take.
        self._topics.close()
        super().handle_exit(sig, frame)


@app.command()
def version() -> None:
    """Show the version."""
    typer.echo(__version__)


def refuse_used_nodes(settings: Settings) -> None:
    """Stop someone who lost a vault from beginning a new one in its place, before that changes anything."""
    nodes = Nodes.connect(settings.nodes, settings.node_timeout)
    try:
        sizes = nodes.each(lambda node: node.health().ledger_size, list(nodes))
        used = [node.name for node, size in zip(nodes, sizes, strict=True) if type(size) is int and size]
    finally:
        nodes.close()
    if used:
        raise fail(
            f"{', '.join(used)} already hold the history of a vault. If that one is lost, bring it back with "
            "`afterlife recover`. A new vault needs nodes of its own. If nothing on these matters to anyone, "
            "empty their disks first."
        )


@app.command()
def init(name: Annotated[str, typer.Argument(help="Name of the first admin")]) -> None:
    """Create a vault and its first admin, whose key is shown once."""
    settings = read_settings()
    if not settings.key_path.exists():
        refuse_used_nodes(settings)
    with open_vault() as vault:
        make_recovery_key(vault, add_first_admin(vault, name))


def add_first_admin(vault: Vault, name: str) -> str:
    if vault.people.everyone():
        raise fail("This vault already has people. Use new-key if someone lost theirs.")
    # Nodes have to be known before they can be given anything to keep.
    vault.monitor.poll_nodes()
    try:
        person, key = vault.people.add(name, "admin")
    except BadName as error:
        raise fail(str(error)) from error
    typer.echo(f"Access key for {name}, shown only now:\n\n  {key}\n")
    typer.echo(f"Public key others can use to check this vault's work:\n\n  {vault.ledger.signer.verifier}\n")
    return person.id


def make_recovery_key(vault: Vault, actor: str) -> None:
    try:
        key = vault.kits.new_key(actor)
    except KitTooLarge as error:
        raise fail(str(error)) from error
    typer.echo(f"Recovery key, shown only now. Write it down and keep it elsewhere:\n\n  {key}\n")
    typer.echo(
        "If this vault is lost, `afterlife recover` brings everything back from the nodes with this key. "
        "Keep the settings in AFTERLIFE_NODES with it, because the nodes answer only to their secrets."
    )
    if sys.stdin.isatty():
        if not typer.confirm("\nHave you written it down?"):
            raise fail(
                "Then it does not count yet. If there was a recovery key before, that one still works."
            )
        vault.kits.confirm_key(key_from(key).recipient, actor)
    else:
        # What goes into a pipe may never reach anyone.
        typer.echo(
            "\nIt counts once you say that you have it, with `afterlife recovery-key --confirm` or on the "
            "Nodes page. If there was a recovery key before, that one works until then."
        )
    warn_of_too_few(vault)


def warn_of_too_few(vault: Vault) -> None:
    if not vault.kits.status()["enough"]:
        typer.echo(
            "\nToo few nodes have the recovery kit yet. The vault hands it out while it runs. If you have an "
            "older recovery key, keep it until the Nodes page says that enough of them do."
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
    except Unavailable as error:
        raise fail(f"This cannot work: {error}.") from error


@app.command()
def demo(
    data: Annotated[Path, typer.Option(help="Where to keep the demo's data")] = REPOSITORY / "data" / "demo",
    port: Annotated[int, typer.Option(help="Port for the console. Nodes take the five after it")] = 8400,
    open_browser: Annotated[bool, typer.Option("--open/--no-open", help="Open the console")] = True,
    docker: Annotated[bool, typer.Option("--docker", help="Rebuild any project, in containers")] = False,
    public: Annotated[
        bool, typer.Option("--public", help="Let visitors only look, and listen to other computers as well")
    ] = False,
    prepare: Annotated[
        bool, typer.Option("--prepare", help="Only make the sample content, then exit")
    ] = False,
) -> None:
    """Run a vault and five real storage nodes on this computer, with sample content.

    With --public it can go on the internet, behind something that speaks HTTPS. It then needs a data folder
    of its own, because the visitors' account is made together with the samples.

    Without --docker, the only software it will rebuild is the sample that comes with it.
    """
    from .demo import seed
    from .local import CannotStart, Cluster

    # In a container these are elsewhere, and its image says where.
    site = Path(os.environ.get("AFTERLIFE_WEB_ROOT", REPOSITORY / "web" / "dist"))
    if not (site / "index.html").is_file():
        raise fail("The console has not been built. Run `npm ci` and `npm run build` in the web folder.")
    try:
        cluster = Cluster(data / "nodes", first_port=port + 1, together=public)
    except CannotStart as error:
        raise fail(str(error)) from error
    try:
        address = f"http://localhost:{port}"
        typer.echo(f"The console will be at {address}. Press Ctrl+C to stop everything.")
        if open_browser and not prepare:
            webbrowser.open(address)
        rebuilds: Literal["off", "docker"] = "docker" if docker else "off"
        settings = Settings(
            data=data / "vault",
            rebuilds=rebuilds,
            nodes=cluster.addresses,
            demo=True,
            account_requests=not public,
            demo_read_only=public,
            allow_faults=True,
            secure_cookies=public,
            # Nobody breaks anything on the internet, so there it can take its time on a small computer.
            tick_seconds=60 if public else 5,
            audit_every_seconds=3600 if public else 60,
            relocate_after_seconds=120,
            web_root=site,
            samples=Path(os.environ.get("AFTERLIFE_SAMPLES", REPOSITORY / "samples")),
            measurements=Path(
                os.environ.get("AFTERLIFE_MEASUREMENTS", REPOSITORY / "docs" / "measurements.json")
            ),
        )
        if prepare:
            with _opened(settings, None, alone=True) as vault:
                seed(vault, settings.samples)
            return
        # Visitors of a public one can change nothing, so it may listen to everyone.
        serve_app(settings, "0.0.0.0" if public else "127.0.0.1", port)  # noqa: S104
    except AlreadyRunning as error:
        raise fail(f"Stop the other demo first: {error}.") from error
    finally:
        cluster.close()


SITE_KEY = "AFTERLIFE_SITE_KEY"
SITE_NOTICE = (
    "This is a small, free site. Everything is kept in one database, which protects against a damaged copy "
    "but not against losing the database itself. Files are encrypted, but whoever runs the site has the key "
    "and could read them. Do not put the only copy of anything here. The site sleeps when nobody visits, so "
    "passing files on after a silence can take much longer than you choose."
)


@app.command()
def site_key() -> None:
    """Make a signing key for `afterlife site` and print it. Keep it as a secret of the hosting service."""
    with tempfile.TemporaryDirectory(prefix="afterlife-") as folder:
        path = Path(folder) / "key.pem"
        Signer.load_or_create(path, "vault.afterlife.local", SIGNATURE)
        typer.echo(path.read_text(encoding="ascii"), nl=False)


@app.command()
def site(
    port: Annotated[int, typer.Option(help="Port for the site")] = 8400,
    data: Annotated[Path | None, typer.Option(help="For things that may be lost at any time")] = None,
    first_admin: Annotated[
        str | None, typer.Option(help="Only add the first admin, show their key once, then exit")
    ] = None,
    room: Annotated[int, typer.Option(help="How many MB the database may hold", min=50)] = 900,
    room_per_person: Annotated[
        int, typer.Option(help="How many MB the files of one person may have. 0 for no limit", min=0)
    ] = 50,
) -> None:
    """Run a site with real accounts where there is no lasting disk, such as on Vercel.

    Everything is in one PostgreSQL database, also what the five storage nodes keep, so several of these can
    run at once and be stopped at any time. It takes AFTERLIFE_DATABASE_URL, or DATABASE_URL_UNPOOLED as Neon
    calls it, and the signing key in AFTERLIFE_SITE_KEY. A pooled address does not work, because vaults that
    share a database hold locks in it.
    """
    from .local import CannotStart, Cluster

    address = os.environ.get("AFTERLIFE_DATABASE_URL") or os.environ.get("DATABASE_URL_UNPOOLED", "")
    pem = os.environ.get(SITE_KEY, "").replace("\\n", "\n")
    if not address or not pem:
        raise fail(f"Set {SITE_KEY}, and AFTERLIFE_DATABASE_URL or DATABASE_URL_UNPOOLED.")
    # Everyone but SQLAlchemy leaves the name of the driver out.
    address = re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", address)
    if not address.startswith("postgresql+psycopg://"):
        raise fail("This needs a PostgreSQL database.")
    with tempfile.TemporaryDirectory(prefix="afterlife-", ignore_cleanup_errors=True) as made:
        folder = data or Path(made)
        folder.mkdir(parents=True, exist_ok=True)
        key_file = folder / "key.pem"
        key_file.touch(mode=0o600)
        key_file.write_text(pem.strip() + "\n", encoding="ascii", newline="\n")
        try:
            cluster = Cluster(folder / "nodes", together=True, database=address, room=room << 20)
        except CannotStart as error:
            raise fail(str(error)) from error
        try:
            settings = Settings(
                data=folder / "vault",
                database_url=address,
                shared=True,
                key_file=key_file,
                nodes=cluster.addresses,
                policies=[
                    # Saving needs all five nodes. Here they share one database, so they come and go together,
                    # and a spare piece only helps if one is damaged. For losing more there are the backups.
                    PolicyOption(id="coded-4-5", label="Coded, any 4 of 5", k=4, n=5),
                    PolicyOption(id="coded-3-5", label="Coded, any 3 of 5", k=3, n=5),
                    PolicyOption(id="copies-3", label="Three copies", k=1, n=3),
                ],
                account_requests=True,
                notice=SITE_NOTICE,
                # Vercel takes no request above 4.5 MB.
                max_upload=4 << 20,
                room_per_person=room_per_person << 20,
                tick_seconds=60,
                audit_every_seconds=6 * 3600,
                web_root=os.environ.get("AFTERLIFE_WEB_ROOT", REPOSITORY / "web" / "dist"),
            )
            if first_admin:
                with _opened(settings, None, alone=False) as vault:
                    add_first_admin(vault, first_admin)
                # A recovery brings a vault back from its nodes. Here they would be lost together with it.
                typer.echo(
                    "Only backups of the database help if it is lost. There is no recovery key for that.\n"
                    f"Files are encrypted with a key that is worked out from {SITE_KEY}. Keep a copy of it "
                    "somewhere else: without it, nobody can open them, backups or not."
                )
                return
            serve_app(settings, "0.0.0.0", port)  # noqa: S104
        except (AlreadyRunning, Unavailable) as error:
            raise fail(f"This cannot work: {error}.") from error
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
        vault.kits.keep()
        if not vault.ledger.publish():
            typer.echo(
                "\nToo few nodes have this on record. If the vault were lost before they do, the old key "
                "would work again. Start the vault to let them know."
            )


KeyFile = Annotated[
    Path | None, typer.Option(exists=True, dir_okay=False, help="Read the recovery key from a file")
]


def typed_key(key_file: Path | None) -> str:
    if key_file:
        return key_file.read_text(encoding="utf-8")
    typer.echo("Type the recovery key. It does not appear, so that it does not stay on the screen.")
    return typer.prompt("Recovery key", hide_input=True)


@app.command("recovery-key")
def recovery_key(
    confirm: Annotated[
        bool, typer.Option("--confirm", help="Say that you have the newest one, by typing it")
    ] = False,
    key_file: KeyFile = None,
) -> None:
    """Make a new recovery key, for example because the old one was lost.

    The old one stops being useful once somebody has confirmed the new one.
    """
    if not confirm:
        with open_vault() as vault:
            make_recovery_key(vault, "vault")
        return
    try:
        recipient = key_from(typed_key(key_file)).recipient
    except CannotRecover as error:
        raise fail(f"{error}.") from error
    with open_vault() as vault:
        if not vault.kits.confirm_key(recipient):
            raise fail("This is not the newest recovery key, so nothing has changed.")
        typer.echo("This is the recovery key that counts from now on.")
        warn_of_too_few(vault)


@app.command()
def recover(
    key_file: KeyFile = None,
    accept_fewer: Annotated[
        bool,
        typer.Option("--accept-fewer", help="Go ahead even if recent uploads or withdrawals may be missing"),
    ] = False,
) -> None:
    """Bring back a lost vault, with its people and who shared what, from the nodes and the recovery key."""
    from .vault import recover as recovery
    from .vault.resurrect import CannotResurrect

    settings = read_settings()
    secret = typed_key(key_file)

    def tell(key: str) -> None:
        typer.echo(f"No admin has a key that still works. This one is for you, shown only now:\n\n  {key}\n")

    try:
        nodes = Nodes.connect(settings.nodes, settings.node_timeout)
        try:
            kit = recovery.find(nodes, secret)
        finally:
            nodes.close()
        signer = recovery.signer_from(kit, settings.key_path, settings.name)
        with open_vault(signer, alone=True) as vault:
            report, _ = recovery.recover(vault, kit, secret, accept_fewer=accept_fewer, tell=tell)
    except (CannotRecover, CannotResurrect) as error:
        raise fail(f"Nothing was recovered: {str(error).rstrip('.')}.") from error
    typer.echo(json.dumps(vars(report), indent=2))
    if report.accounts_were_reset:
        typer.echo(
            "\nThis vault was rebuilt without a kit before, so the people in this kit no longer count."
        )
    elif report.need_a_new_key:
        typer.echo(f"\nThese people need a new access key: {', '.join(report.need_a_new_key)}.")
    else:
        typer.echo("\nEveryone can sign in with the key they had.")
    if report.need_a_new_password:
        typer.echo(
            "\nThese people chose a password after the kit was made, so it is lost. They can sign in with "
            f"their key, or with a link from an admin: {', '.join(report.need_a_new_password)}."
        )
    if report.recovery_key_was_replaced:
        typer.echo(
            "\nThe recovery key you used had been replaced. Make a new one with `afterlife recovery-key`."
        )


@app.command()
def resurrect(
    owner: Annotated[str, typer.Argument(help="Name of the admin who takes everything over")],
    accept_fewer: Annotated[
        bool,
        typer.Option("--accept-fewer", help="Go ahead even if recent uploads or withdrawals may be missing"),
    ] = False,
) -> None:
    """Rebuild a lost catalogue without a recovery key. Needs vault-key.pem. Does not bring back people."""
    from .vault.resurrect import CannotResurrect
    from .vault.resurrect import resurrect as run

    def tell(key: str) -> None:
        typer.echo(f"Access key for {owner}, shown only now:\n\n  {key}\n")

    with open_vault(alone=True) as vault:
        try:
            report, _ = run(vault, owner, accept_fewer=accept_fewer, tell=tell)
        except (CannotResurrect, BadName) as error:
            raise fail(f"Nothing was restored: {str(error).rstrip('.')}.") from error
        typer.echo(json.dumps(vars(report), indent=2))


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
