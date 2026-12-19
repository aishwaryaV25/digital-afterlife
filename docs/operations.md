# Running it

Three ways, from lightest to most serious.

| | Needs | Good for |
| --- | --- | --- |
| [Demo](#the-demo) | Python 3.11 and Node 22, or Docker | Seeing what it does |
| [Docker Compose](#docker-compose) | Docker | One computer, real use of the API and console |
| [Separate machines](#separate-machines) | Several computers | Surviving the loss of a computer |

## The demo

Without Docker, it runs a vault and five storage nodes as separate processes, with sample content:

```sh
cd web && npm ci && npm run build && cd ../server
python -m venv .venv
.venv/bin/pip install -e .          # Windows: .venv\Scripts\pip
.venv/bin/afterlife demo            # Windows: .venv\Scripts\afterlife
```

With Docker:

```sh
cp .env.example .env                # and fill in both values
docker compose -f compose.yaml -f compose.demo.yaml up --build
```

Both open at <http://localhost:8400>. Anyone who can reach a demo can sign in as its admin, so both listen on this
computer only.

## Docker Compose

```sh
cp .env.example .env                                   # and fill in both values
docker compose build
docker compose run --rm vault afterlife init "Your name"   # prints your access key, once
docker compose up --detach --wait
docker compose cp vault:/data/vault-key.pem .          # back this up somewhere else, then delete it here
```

The console is at <http://localhost:8400>. Its sign-in cookie needs HTTPS or `localhost`, and Safari insists on
HTTPS even there. Before anyone else uses it, put a server that speaks HTTPS in front, such as Caddy.

Containers run without root, with a read-only file system and no extra privileges. Nodes and database have no route
to the internet and no port on your computer. Rebuilding archived software is off in this setup: the vault has no
access to Docker, because whoever controls the Docker socket controls the computer. Use `afterlife rebuild` on an
exported capsule instead.

## Separate machines

Five containers on one computer share one disk. To survive losing a computer, run each node somewhere else:

```sh
docker run -d --restart unless-stopped --name node-1 -p 8500:8500 -v afterlife-node:/data \
  -e AFTERLIFE_NODE_NAME=node-1 -e AFTERLIFE_NODE_SECRET=... afterlife-node
```

Then list them for the vault, with a zone for each place that could fail as a whole:

```sh
AFTERLIFE_NODES='[{"name": "node-1", "zone": "office", "url": "https://node-1.example.org", "secret": "..."}, ...]'
```

Give every node a different secret. The Docker setup above shares one, and keeps its nodes on separate networks instead.

Traffic between vault and nodes is plain HTTP with a secret in the header. Across an open network, put it behind
HTTPS or inside a private network such as WireGuard. This setup has not been tested across real machines, only
across processes and containers on one.

## Looking after it

Each of these needs the vault stopped, because only one process may own the catalogue.

| Command | Does |
| --- | --- |
| `afterlife check` | Checks every copy on every node, repairs what it can. Fails if anything is unreadable, or if a copy could not be asked about |
| `afterlife check-ledger` | Compares the whole history with what the nodes witnessed |
| `afterlife new-key NAME` | Replaces a lost access key |
| `afterlife resurrect NAME` | Rebuilds a lost catalogue from the nodes |

In Docker: `docker compose stop vault`, then `docker compose run --rm vault afterlife check`, then
`docker compose start vault`. The running vault does the first two itself, and an admin can press the same buttons in
the console.

### What to back up

`vault-key.pem`. With it and three of the five nodes, everything can be rebuilt except accounts, who a file was
shared with, and results of rebuilds. Backing up the database as well saves those.

### If the database is lost

1. Start with an empty database and an empty data folder.
2. Put the backup of `vault-key.pem` in the data folder. In Docker: `docker compose create vault`, then
   `docker compose cp vault-key.pem vault:/data/vault-key.pem`.
3. Run `afterlife resurrect "Your name"`. It prints what it found and a new access key.
4. Start the vault. Add people again and share again.

It stops, and changes nothing, if too few nodes answer to be sure that the newest entries are among them. Nodes that
were exchanged count as well, so list any that still exist. If some versions could not be found, they are added when
the nodes that hold them are back, and deletions that might affect them wait until then.

### If a node is lost

Do nothing. After `AFTERLIFE_RELOCATE_AFTER_SECONDS` its pieces are rebuilt on other nodes, as far as there are
nodes to spare. To replace it, give the new one a **new name**. A node that comes back under an old name with a new
key is not trusted.

Change nodes **one at a time**, and let the vault run in between until *Nodes* shows that all of them have the newest
history. The nodes are the memory that a recovery relies on. The vault logs a warning if several are removed at once,
and the console warns returning visitors if most of them were replaced.

### Checking a capsule on another computer

`python verify.py` inside a capsule checks it against the key that came with it. To be sure whose it is, get the
vault's key from its owner, as shown under *Ledger*, and check with that. `afterlife rebuild` does the same before it
runs anything:

```sh
afterlife rebuild capsule.zip --vault-key "vault.afterlife.local+..."
```

## Settings

Set as environment variables. A list or an object is written as JSON.

| Vault | Default | |
| --- | --- | --- |
| `AFTERLIFE_NODES` | required | Names, addresses, zones and secrets of the nodes |
| `AFTERLIFE_DATA` | `data/vault` | The vault's key and scratch space |
| `AFTERLIFE_DATABASE_URL` | SQLite in the data folder | `postgresql+psycopg://user:password@host/name` |
| `AFTERLIFE_NAME` | `vault.afterlife.local` | Name in signatures. Do not change it later |
| `AFTERLIFE_POLICIES` | three | Storage policies to offer: `[{"id", "label", "k", "n"}]` |
| `AFTERLIFE_MAX_UPLOAD` | 512 MB | In bytes |
| `AFTERLIFE_TICK_SECONDS` | 15 | How often the monitor wakes |
| `AFTERLIFE_AUDIT_EVERY_SECONDS` | 300 | How often each copy is checked |
| `AFTERLIFE_RELOCATE_AFTER_SECONDS` | 900 | How long a node may be away before its pieces move |
| `AFTERLIFE_REBUILDS` | `off` | `docker` lets owners rebuild software. [Read this first](threat-model.md#running-archived-software) |
| `AFTERLIFE_TRUSTED_REBUILDS` | none | SHA-256 digests that may run without a container |
| `AFTERLIFE_SESSION_HOURS` | 12 | How long a browser stays signed in |
| `AFTERLIFE_ACCOUNT_REQUESTS` | false | Lets visitors ask for an account on the website. An admin approves or declines under *People* |
| `AFTERLIFE_SECURE_COOKIES` | true | Turn off only for plain HTTP on your own computer |
| `AFTERLIFE_ALLOW_FAULTS` | false | Lets admins break things on purpose |

| Node | Default | |
| --- | --- | --- |
| `AFTERLIFE_NODE_NAME` | required | As the vault knows it |
| `AFTERLIFE_NODE_SECRET` | required | At least 24 characters |
| `AFTERLIFE_NODE_DATA` | required | Where its files go |
| `AFTERLIFE_NODE_FAULTS` | false | Lets the vault damage this node for drills |

Checking every copy every five minutes suits a small archive. For a large one raise `AFTERLIFE_AUDIT_EVERY_SECONDS`,
or the nodes will do little else than read their disks.
