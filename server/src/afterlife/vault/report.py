"""The preservation report: one self-contained HTML page, made to be read, printed or filed."""

from __future__ import annotations

from html import escape
from typing import Any

from sqlalchemy import select

from afterlife.core import canonical

from .archive import health
from .db import Asset, Fragment, NodeState, User, Version, now
from .service import Vault
from .views import last_check

STYLE = """
:root{color-scheme:light}
body{font:15px/1.55 "Segoe UI",system-ui,sans-serif;color:#13232b}
body{max-width:46rem;margin:3rem auto;padding:0 1.5rem}
h1{font-size:1.9rem;line-height:1.15;margin:0 0 .4rem;text-wrap:balance}
h2{font-size:1.15rem;margin:2.4rem 0 .6rem}
h3{font-size:1rem;margin:1.8rem 0 .4rem}
p{max-width:65ch}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{text-align:left;vertical-align:top;padding:.4rem .8rem .4rem 0;border-bottom:1px solid #cfd9dc}
thead th{color:#476069;font-weight:600}
tbody th{width:11rem;color:#476069;font-weight:400}
code{font:13px/1.5 ui-monospace,Consolas,monospace;overflow-wrap:anywhere}
footer{margin-top:3rem;color:#476069}
@media print{body{margin:0;max-width:none}tr,h2,h3{break-inside:avoid;break-after:avoid}}
"""

SENTENCES = {
    "asset.created": "Asset created",
    "asset.withdrawn": "Asset withdrawn and its content deleted",
    "access.granted": "Access given to another person",
    "access.removed": "Access removed from a person",
    "capsule.exported": "Capsule exported",
}


def describe(kind: str, data: dict[str, Any]) -> str:
    """One plain sentence for one ledger entry."""
    if kind == "version.added":
        return f"Version {data['version']} preserved on {', '.join(data['nodes'])}"
    if kind == "fragment.damaged":
        problem = "no longer matched its checksum" if data["found"] == "corrupt" else "was missing"
        return f"The copy on {data['node']} {problem}"
    if kind == "fragment.repaired":
        source = (
            "the original, uploaded again" if data["sources"] == ["upload"] else ", ".join(data["sources"])
        )
        return f"The copy on {data['node']} was restored from {source}"
    if kind == "fragment.moved":
        return f"The copy on {data['previous_node']} was rebuilt on {data['node']}"
    if kind == "rebuild.finished":
        endings = {
            "reconstructed": "rebuilt from the archive, and it printed exactly what the record says",
            "partial": "partly rebuilt: its environment came back, but its output did not match the record",
            "failed": "could not be rebuilt",
            "interrupted": "was being rebuilt when the vault stopped",
        }
        return f"Version {data['version']} {endings[data['outcome']]}"
    if kind == "manifest.repaired":
        return f"The manifest on {data['node']} had changed and was replaced"
    if kind == "drill.run":
        return f"Damaged on purpose, as a drill, on {data['node']}"
    return SENTENCES.get(kind, kind)


def size_text(size: int) -> str:
    amount = float(size)
    for unit in ("bytes", "KB", "MB", "GB"):
        if amount < 1024 or unit == "GB":
            return f"{amount:,.0f} {unit}" if unit == "bytes" else f"{amount:,.1f} {unit}"
        amount /= 1024
    raise AssertionError


def _rows(pairs: list[tuple[str, str]]) -> str:
    return (
        "<table><tbody>"
        + "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in pairs)
        + "</tbody></table>"
    )


def _version(version: Version, up: set[str]) -> str:
    manifest = canonical.decode(version.manifest)
    described, risk = manifest["format"], manifest["format"]["risk"]
    state = health(version, up)
    pairs = [
        ("File", escape(version.filename)),
        ("Size", f"{size_text(version.size)} ({version.size:,} bytes)"),
        ("SHA-256", f"<code>{version.sha256}</code>"),
        ("Preserved", version.created_at),
        (
            "Format",
            escape(" ".join(filter(None, [described["name"], described["version"]])))
            + (
                f", {escape(described['puid'])} in {escape(described['registry'])}"
                if described["puid"]
                else ""
            ),
        ),
    ]
    if risk:
        advice = "" if risk["plan"] == "Retain" else f" Suggested action: {escape(risk['plan'])}."
        pairs.append(
            ("Format risk", f"{risk['level'].capitalize()}, according to {escape(risk['source'])}.{advice}")
        )
    if version.note:
        pairs.append(("Note", escape(version.note)))
    if manifest["provenance"]["source"]:
        pairs.append(("Source", escape(manifest["provenance"]["source"])))
    pairs.append(
        ("Copies", f"{state['good']} of {state['n']} intact and reachable. Any {state['k']} are enough.")
    )
    pairs.append(("Manifest", f"<code>{version.manifest_sha256}</code>"))

    fragments: list[Fragment] = version.object.fragments if version.object else []
    copies = "".join(
        f"<tr><td>{escape(f.node)}</td><td>{f.state if f.node in up else 'unreachable'}</td>"
        f"<td>{last_check(f, version) or 'not yet'}</td></tr>"
        for f in fragments
    )
    return (
        f"<h3>Version {version.number}</h3>{_rows(pairs)}"
        f"<table><thead><tr><th>Node</th><th>State</th><th>Last checked</th></tr></thead>"
        f"<tbody>{copies}</tbody></table>"
    )


def render(vault: Vault, asset: Asset, reader: User) -> str:
    head = vault.ledger.witnessed_head()
    with vault.db.read() as session:
        up = set(session.scalars(select(NodeState.name).where(NodeState.up)))
        history = vault.archive.history(session, reader, asset)
        names = {user.id: user.name for user in session.scalars(select(User))}
    events = "".join(
        f"<tr><td>{event.at}</td>"
        f"<td>{escape(describe(event.type, canonical.decode(event.entry)['data']))}</td>"
        f"<td>{event.seq}</td></tr>"
        for event in history
    )
    policy = vault.settings.describe(asset.k, asset.n)
    about = _rows(
        [
            ("Asset", f"<code>{asset.id}</code>"),
            ("Owner", escape(names.get(asset.owner_id, "unknown"))),
            ("Created", asset.created_at),
            ("Storage", f"{escape(policy['label'])}. Survives losing {policy['tolerates']} nodes."),
        ]
    )
    witnessed = (
        f"Entries up to {head.size - 1} are covered by a checkpoint cosigned by "
        f"{len(vault.ledger.witnesses(head))} storage nodes."
        if head
        else "No checkpoint has been witnessed yet."
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Preservation report: {escape(asset.title)}</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>{STYLE}</style></head><body>
<h1>{escape(asset.title)}</h1><p>{escape(asset.description)}</p>{about}
<h2>Versions</h2>{"".join(_version(version, up) for version in reversed(asset.versions))}
<h2>History</h2><p>{witnessed}</p>
<table><thead><tr><th>When</th><th>What happened</th><th>Entry</th></tr></thead>
<tbody>{events}</tbody></table>
<footer><p>Produced by {escape(vault.settings.name)} at {now()}. This describes the state at that moment.
It is evidence of care taken, not a guarantee that the content will last.</p></footer></body></html>"""
