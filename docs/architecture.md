# Architecture

Digital Afterlife Protocol keeps a file, its context and the environment it needs recoverable after individual
disks, machines, databases and even this software have gone. It makes specific, tested claims about which failures
it survives. It does not claim that anything lasts for ever.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/architecture-dark.svg">
  <img alt="People use the console, which calls the vault's HTTP API. The vault process, which also contains the monitor, keeps its catalogue in SQL, stores files on five storage nodes, runs archived software in a container without a network, and exports capsules." src="images/architecture-light.svg">
</picture>

| Part | Job |
| --- | --- |
| **Vault** (`server/src/afterlife/vault`) | Takes files in, decides who may read them, places copies, signs the ledger |
| **Monitor** (a thread in the vault) | Checks copies, repairs damage, carries out deletions, has the ledger witnessed |
| **Node** (`server/src/afterlife/node`) | Keeps files by SHA-256, refuses bytes that do not match, keeps its own copy of the ledger |
| **Catalogue** | PostgreSQL in containers, SQLite on one computer. One vault process owns it, enforced by a lock |
| **Console** (`web/`) | The website. Checks signatures and ledger proofs in the browser |

There is exactly one vault process. Nodes are separate HTTP services, each with its own disk and its own key.
[A proposal for several vaults](design/multi-vault.md) exists. It is not built.

## The ideas that shape it

### One storage path for copies and for coding

A storage policy is `(k, n)`: any `k` of `n` pieces rebuild the file.

- `k = 1` is plain copies. Every piece *is* the original file, byte for byte, so it can be read off a node's disk
  with no software of ours.
- `k > 1` is Reed–Solomon coding over GF(2⁸) with a Cauchy matrix. It survives as many losses as copies do with
  less disk. The price is that one piece is not readable on its own.

Placement, checking, reading, repair and measurement are the same code for both.

### The ledger has witnesses

Every change adds an entry to a ledger. Entries are canonical JSON. Each names the hash of the one before it, and
together they are the leaves of an [RFC 9162](https://www.rfc-editor.org/rfc/rfc9162.html) Merkle tree. The vault
signs the tree's root with Ed25519 in the [C2SP checkpoint format](https://c2sp.org/tlog-checkpoint).

A hash chain alone does not stop someone who controls the database. They can rewrite history and compute every
hash again, and the vault holds the signing key. So every node also receives the new entries, computes the root
from its *own* copy, and adds its signature only if the new tree extends the one it signed before.

**What that does and does not prove.** Accepting a history needs a quorum *q* of the *N* nodes. Two conflicting
histories can both be accepted only if at least 2*q* − *N* nodes sign both. With five nodes and a quorum of three
that is one dishonest node, so this is evidence against a tampered database and a
careless operator, not against an operator who also controls a node. Someone who keeps a checkpoint of their own,
as the console does and as a capsule holder can, will notice a history that does not extend it, whoever colludes.

**When nodes change.** The ledger has an entry, `witnesses.changed`, for each new set of nodes. Recovery asks enough of
the nodes in the newest one, besides those it is configured with, so that exchanging nodes cannot hide the last thing
the old ones signed. The console keeps its own list, and accepts a new set only if most of the old one signed too.

### The catalogue can be rebuilt

Every manifest is kept on every node beside the files, and every node holds the ledger. If the database is lost,
`afterlife resurrect` rebuilds assets, versions, placements, withdrawals and history from the nodes. It needs two
things: a backup of `vault-key.pem`, and enough nodes to be sure that the newest entries are among them (three of
five). Accounts are not stored on nodes, so everything comes back belonging to one new admin, shared with nobody.

### A capsule outlives the software

Any asset exports as a BagIt ([RFC 8493](https://www.rfc-editor.org/rfc/rfc8493.html)) zip holding the originals,
their manifests, the ledger entries with proofs, the signed checkpoint, a readable report and a `verify.py` that
needs nothing but Python 3.8 or later.

### Environments are rebuilt, not just described

For a software project the manifest records languages, dependencies, build steps and container definitions, and the
reasons it might *not* run later, such as a version that is not fixed. Dependencies archived with the source allow
a rebuild with no network.

## Data model

```mermaid
erDiagram
    users ||--o{ sessions : "signs in with"
    users ||--o{ assets : owns
    users ||--o{ grants : "may read"
    assets ||--o{ grants : "shared through"
    assets ||--|{ versions : "has, never changed"
    assets ||--o{ rebuilds : "was rebuilt in"
    objects ||--o{ versions : "holds the bytes of"
    objects ||--|{ fragments : "is kept as"
    objects ||--o{ checks : "was checked in"
    assets {
        string id PK
        string title
        string owner_id FK
        int k
        int n
        string withdrawn_at
    }
    versions {
        string asset_id PK
        int number PK
        string sha256 "of the original"
        string puid "PRONOM format"
        bytes manifest
        string manifest_sha256 UK
        string object_id FK
    }
    objects {
        string id PK
        string sha256
        int size
        int k
        int n
        bool committed
    }
    fragments {
        int id PK
        string object_id FK
        int position
        string sha256
        string node
        string state "pending, intact, corrupt, missing"
        int generation
        string checked_at
    }
    rebuilds {
        string id PK
        string state
        string expected_sha256
        string stdout_sha256
    }
    events {
        int seq PK
        bytes entry "canonical JSON"
        string leaf "Merkle leaf hash"
    }
```

`events` is the ledger. Database triggers refuse to update, delete or replace a row in it. These tables are not drawn:
`heads` (signed tree heads), `deletions` (a queue, so that a node that was away still gets the message),
`reservations` (copies promised to an upload or repair that is still running), `node_state` (last contact and
witnessed size) and `account_requests` (visitors waiting for an admin's answer).

- Two assets with identical content share one `objects` row. Nobody can tell from the outside that they do.
- A `generation` rises each time a copy is rewritten, so the verdict of a check that started earlier is ignored.
- Ledger entries hold no names, titles or filenames, because they can never be redacted. Each carries a random
  salt, so that a hidden entry cannot be guessed from its hash.

## What happens when

**Adding a file.** The upload is streamed to disk while it is counted and hashed. The format is identified by
PRONOM signatures, and a software project's environment is read without running anything. The pieces go to nodes in
different zones, and each node hashes what it received before it answers. A node handles requests for one file in the order they arrived, so
a deletion that was held up cannot undo a later upload. At least `min(n, k + 1)` must be
confirmed or the upload fails. Version, manifest and ledger entry are then committed in one transaction, the
manifest is sent to every node, and the ledger is witnessed. The answer says `recorded: true` only if enough nodes
have both, which is when losing the catalogue can no longer lose the upload.

**Reading.** The vault fetches any `k` pieces, checks each, rebuilds the file, checks that against the digest in the
version's manifest, and only then sends the first byte.

**Checking.** The monitor asks nodes to re-read and hash their files, the longest unchecked first. *Check every
copy* in the console is stronger: the vault fetches the bytes and hashes them itself.

**Repairing.** Any `k` good pieces rebuild the missing ones. A damaged file is moved to the node's quarantine folder
as evidence, not overwritten. If a node stays away too long, its pieces are rebuilt on another. The old ones are
deleted only when the node is back and the file is whole without them, which the vault finds out by fetching and
hashing what remains. It does not take a node's word for that.

**Withdrawing.** Reading stops at once. Files, manifests, notes and rebuild output are deleted from every node that
answers, and queued for those that do not. The ledger lists the digest of every piece, so the queue can be rebuilt even
if no manifest is left. It keeps the fact, not the content. A capsule someone has already
downloaded cannot be recalled.

**Comparing two versions.** Both are read through the checked path. The answer lists changes in format, runtimes,
dependencies, files inside archives, and lines of text.

**Rebuilding software.** Requests wait in a durable queue and run one at a time. Each stage is shown as it finishes.

| Result | Meaning |
| --- | --- |
| `reconstructed` | The program printed exactly what the record says |
| `partial` | Its environment came back, but the program failed or printed something else |
| `failed` | Its environment could not be recreated |
| `interrupted` | The vault stopped while it ran. It is not repeated unless someone asks |

Archived code is untrusted, so rebuilds are off by default. `AFTERLIFE_REBUILDS=docker` runs them in a container with
no network, no capabilities, a read-only root and limits on memory and processes. Without Docker, the vault runs only
archives whose exact SHA-256 the operator listed in `AFTERLIFE_TRUSTED_REBUILDS`. Those run as the vault's own
account, with no isolation. The demo trusts one, the sample it ships with. Only Python projects can be rebuilt so far.

## What is deliberately not here

- **No public assets.** Everything is private or shared with named people. Public storage that cannot be changed
  raises privacy and moderation problems this prototype does not solve.
- **No encryption at rest.** A lost key destroys an archive as surely as a lost disk. If you do not trust the people
  who run your nodes, encrypt files before adding them.
- **No more than one vault.** If it stops, files wait safely on the nodes, but nobody can read them through it until
  it is back.

See also: [threat model](threat-model.md), [running it](operations.md), [API](api.md),
[review findings](review.md), [sources and credits](references.md).
