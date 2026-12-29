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
| **Catalogue** | PostgreSQL in containers, SQLite on one computer. One vault owns it, or several that share it, enforced by a lock |
| **Console** (`web/`) | The website. Checks signatures and ledger proofs in the browser |

Nodes are separate HTTP services, each with its own disk and its own key. There is one vault, or
[several that share an archive](#several-vaults-can-share-an-archive).

## The ideas that shape it

### One storage path for copies and for coding

A storage policy is `(k, n)`: any `k` of `n` pieces rebuild the file.

- `k = 1` is copies. Every piece is the whole file, [encrypted](#files-are-encrypted-before-they-leave-the-vault). With
  `AFTERLIFE_ENCRYPT=false` it is the original, byte for byte, and can be read off a node's disk with no software of ours.
- `k > 1` is Reed–Solomon coding over GF(2⁸) with a Cauchy matrix. It survives as many losses as copies do with
  less disk. The price is that one piece is not readable on its own.

Placement, checking, reading, repair and measurement are the same code for both.

### Files are encrypted before they leave the vault

A new file is compressed if that makes it smaller, encrypted, and only then cut into pieces. So the order is

    file → zlib → AES-256-GCM → Reed–Solomon → nodes

- **Each file has a random key of its own.** That key is locked with one that the vault works out from its signing key
  (HKDF-SHA256), and is kept in the catalogue and in the manifest. The recovery kit holds the signing key, so there is
  no further secret to lose, and what brings back the history also opens the files.
- **Nothing here was invented.** The chunks of 1 MiB follow the STREAM construction, which age uses too. A chunk that
  was changed, moved, repeated or cut off does not open. [`sealed.py`](../server/src/afterlife/core/sealed.py) describes
  every byte, and a test opens a file from that description alone.
- **No key and nonce are used for two contents.** The key for the chunks depends on the file's key, on what is encrypted,
  and on whether it was compressed.
- **Checking and repairing need no key.** The catalogue has the digest of the encrypted form as well. Only reading opens
  it, and then checks the original's digest too. A new file is opened once before an upload is acknowledged.
- **One person's identical files are stored once, but not those of different people.** Pieces shared between people
  would show each of them that somebody else has the same file. That costs room, and privacy is worth it.

Files that were stored before this stay as they are. They can be read, checked, repaired and recovered as before.
Adding one again stores it encrypted, and withdrawing the old one deletes its plain pieces.

**What it does not hide.** The vault holds the key, so whoever runs it can read every file. For what they must not read
there is [*Lock a file*](#a-file-can-be-locked-with-cards). Nodes still see manifests: names, titles, descriptions and
the SHA-256 of the original, which confirms a guess at what a file is. They also see how large its encrypted form is.
A locked key lies in the same backups as its file, so deleting it does not reach into a backup made earlier.

### A new version is stored as what changed

If less than half of a new version is new, only the changes are stored: "copy these bytes from the earlier version,
then add these". They are compressed, encrypted and cut into pieces like any file.

To find them, both versions are cut into parts where their *content* says so, from about 256 bytes each in a small
file to 4 KB in a large one. Fixed places would not do, because one added letter moves everything after it. [`changes.py`](../server/src/afterlife/core/changes.py) looks for
the cuts with a polynomial fingerprint over GF(2⁸), the field that the Reed–Solomon code works in.

- **Changes never build on changes**, always on a version that is stored whole. So reading takes two objects at most.
  When too much has changed since the last whole one, the new version is stored whole and the next ones build on it.
- **Only versions of one asset build on each other.** Otherwise a withdrawn file could live on inside another one.
- **An upload is put together again and compared before it is acknowledged.** So a mistake in finding the changes could
  make an upload fail, but not store something wrong.
- **A version is shown to be only as safe as the one it builds on.** The two have the same policy, and are checked and
  repaired together. A new version never builds on one that cannot be read at that moment.
- **Its manifest describes both**, so it can be recovered even if every manifest of the earlier version is lost.

The price is that two versions can now be lost together: if more pieces of a whole version are lost than the policy
allows, those built on it go too. Files that are compressed already, such as photos, films and most archives, change
completely when they are saved again. They gain nothing, and are stored whole.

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
five). Accounts are not among what nodes hold, so everything comes back belonging to one new admin, shared with nobody.

### The rest fits in a recovery kit

The ledger says who added and shared what, but by number, because names could never be taken out of it again. So
only two small things are missing on the nodes: who those people are, and the key that the vault signs with. They go into
a **recovery kit**, encrypted with [age](https://age-encryption.org) to a key that is shown once, for paper. Each node
holds a copy. `afterlife recover` opens the newest, does what `resurrect` does, and then gives everything back to the
people it belonged to, with the keys they had.

- **Someone could copy a kit today and open it when quantum computers can.** So it is locked with ML-KEM-768, a
  [standard](https://csrc.nist.gov/pubs/fips/203/final) made to withstand them, and with X25519, which is older and well tried. Both would have to be
  broken. This is age's own format for such keys, so `age` 1.3 or later opens a kit too. Keys from before this go on
  working, and the console suggests replacing them.
- The vault can make new kits without the recovery key, because it needs only its public half.
- A public half is no secret, so a node could encrypt a kit of its own. Each kit therefore ends in an HMAC, with a key
  that can be derived only from the recovery key. The vault keeps that derived key beside its signing key.
- A kit that is older than the last change to the people still works. Who may read what comes from the ledger, so nothing
  that was unshared comes back. Assets of people whom the kit does not know go to an admin.
- A kit says how long the ledger was when it was made, and with which root. A history that is shorter, or another one, is
  refused. The vault makes sure that the nodes have the ledger before it hands out the kit that mentions it.
- A new recovery key waits until somebody confirms having it. Until then every kit opens with either, so an answer that
  got lost on its way costs nothing. Having it is shown by typing it, not by pressing a button.
- A kit goes to the nodes that signed the history it belongs to, and counts as held there once the node has handed it
  back, byte for byte. Old kits go when most nodes hold the new one and have the confirmation on record. They are deleted
  only on nodes that have signed for this vault. On others they may be all that is left of another one.
- A recovery writes everything in one transaction, after all its checks. If it is refused or interrupted, nothing has
  changed, and it can be run again.

### Several vaults can share an archive

Any of them can do anything, and one leads, which means that it does the monitor's work. **Nothing is safe because of
that.** A vault can freeze just after checking that it leads, and go on after another has taken over. So everything has to
be harmless when two do it at once:

- **Writing.** Each write to the catalogue waits for a lock in PostgreSQL, so there is one history. A vault that freezes
  while it holds the lock loses it after 10 seconds, with all it had not finished.
- **Storing and deleting.** Copies are reserved before they are written, and deleted only for the tag that was seen. See
  [below](#what-happens-when).
- **Uploading.** The sender's `Idempotency-Key` is stored in the same transaction as the version. Whoever dies, a retry at
  another vault finds either the finished upload or nothing.
- **Witnessing.** A node that has already signed more than it is offered says so. The vault then looks at the catalogue
  again before it calls that tampering.

Each vault keeps one connection open, which says that it is alive, carries what the others announce, and holds the lead.
[The design](design/multi-vault.md) has the reasons and the measurements behind this.

### Files can be passed on

Someone can say who gets which files: on a date, or once they are gone. Nobody can know that a person has died, so a plan
([`handover.py`](../server/src/afterlife/vault/handover.py)) only looks at two things. The owner has not signed in for as
long as they said, or enough of the people they trust say that they are gone. Either starts a waiting time, and signing in
during that time stops it. After it, the heirs can read what they were left. Nothing changes owner.

- **Doubt goes the owner's way.** Time in which they could not have signed in is not silence. Each plan says up to when its
  time was counted, whichever vault did that. A gap of more than ten minutes means that the vault was off, or that its clock
  jumped. It counts for ten minutes, and the plan moves along by the rest. All of the time counts for the owner in which they
  were suspended, or without the key that they lost in a recovery. Vaults that share a catalogue go by its clock.
- **Signing in is a sign of life, using an access key is not.** A backup script may run for years after its owner.
- **A plan consists of ids and numbers**, so all of it goes into the ledger. A recovery reads it there and begins the silence
  anew.
- **Every file is given once** to each person, and the ledger is the proof, not who can read the file now. So what an owner
  takes back stays so, and a file that was missing on the day is given when it turns up.
- **Large gifts are given in parts**, 500 files at a time, because everyone else waits while one is being written. An owner
  who comes back halfway stops the rest, and is told so.
- **There is no e-mail.** The archive cannot reach someone who does not look at it. The console offers a calendar file that
  reminds them three times within the silence they chose.

### A file can be locked with cards

The page *Lock a file* encrypts a file in the browser and splits the key among people, so that any few of them can open it
together. Fewer learn nothing. The vault only ever gets the locked file, and only if somebody adds it.

It uses two published standards, and nothing of its own, because it has to work when this project is forgotten. The cards
are [SLIP-39](https://github.com/satoshilabs/slips/blob/master/slip-0039.md): 128 random bits, split with Shamir's scheme
into cards of 20 words, with a checksum that finds any three wrong words. The file is [age](https://age-encryption.org) with a
passphrase, which is the secret on the cards in hexadecimal. So this opens it too:

```sh
pip install shamir-mnemonic
shamir recover                   # asks for the cards, and prints 32 letters and numbers
age --decrypt letter.txt.age     # asks for them
```

The browser's code for the cards is new, so it is tested against cards from the reference program, and the file against
one that another implementation of age made. Before a page shows any cards, it opens the locked file with them.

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
`heads` (signed tree heads), `reservations` (copies that an upload or a repair is about to write), `deletions` (copies
that should not exist), `node_state` (last contact and witnessed size), `account_requests` (visitors waiting for an
admin's answer), `attempts` (uploads that may be sent again), and `plans`, `helpers` and `gifts` (who gets what, one
day). Vaults that share an archive also use `vaults` (who is running), `facts` (what they have to agree on) and `kits`
(recovery kits, sealed).

- Two assets with identical content share one `objects` row. Nobody can tell from the outside that they do.
- A `generation` rises each time a copy is rewritten, so the verdict of a check that started earlier is ignored.
- Ledger entries hold no names, titles or filenames, because they can never be redacted. Each carries a random
  salt, so that a hidden entry cannot be guessed from its hash.

## What happens when

**Adding a file.** The upload is streamed to disk while it is counted and hashed. The format is identified by
PRONOM signatures, and a software project's environment is read without running anything. The pieces go to nodes in
different zones, and each node hashes what it received before it answers. At least `min(n, k + 1)` must be confirmed or
the upload fails. Version, manifest and ledger entry are then committed in one transaction, the manifest is sent to every
node, and the ledger is witnessed. The answer says `recorded: true` only if enough nodes have both, which is when losing
the catalogue can no longer lose the upload.

**Not deleting what is being written.** Two files with the same content share their copies, so one can be withdrawn while
the other is arriving. An upload or a repair therefore reserves its copies before any bytes move, and nothing that is
reserved is deleted. A node gives every copy a new tag each time it is stored, and deletes one only for the tag that the
vault saw when it decided. A request that was held up on its way finds another tag, and does nothing. Finished deletions
stay on record, so that a copy that comes back, from a backup for example, is deleted again.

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

**Watching.** With a token set, `/metrics` shows Prometheus the state of files, nodes, checks, witnesses and the
recovery kit, and how long answers take. It names nodes, but no people and no files.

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
- **No second database.** Several vaults can share an archive, but not outlive its PostgreSQL server. If that stops,
  files wait safely on the nodes, but nobody can read them through a vault until it is back.

See also: [threat model](threat-model.md), [running it](operations.md), [API](api.md),
[review findings](review.md), [sources and credits](references.md).
