# Running it

From lightest to most serious. The last three can be combined: a vault in Docker or Kubernetes, with some nodes
elsewhere.

| | Needs | Good for |
| --- | --- | --- |
| [Demo](#the-demo) | Python 3.11 and Node 22, or Docker | Seeing what it does |
| [Public demonstration](#put-the-demonstration-online) | A hosting service that runs containers | Showing it to anyone |
| [Docker Compose](#docker-compose) | Docker | One computer. Add [HTTPS](#open-it-to-others) and [monitoring](#watch-over-it) for real use |
| [Three vaults](#three-vaults-that-share-the-archive) | Docker | Going on while one vault is down or being replaced |
| [Kubernetes](#kubernetes) | A cluster and Helm | A cluster you already have |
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

### Put the demonstration online

For this there is an image of its own, with the website, the vault and five nodes in one container. Visitors open the
samples, the map and the history, and can change nothing. Try it here first, at <http://localhost:8400>:

```sh
docker build --tag afterlife-site --file deploy/Dockerfile .
docker run --rm --publish 127.0.0.1:8400:8400 afterlife-site
```

[`vercel.json`](../vercel.json) puts the same image on [Vercel](https://vercel.com). Its containers are in beta there:

```sh
npm install --global vercel
vercel link
echo 8400 | vercel env add PORT production     # where the container listens
vercel deploy --prod
```

Other services that build a Dockerfile work much the same way. They set `PORT`, and must put HTTPS in front, because
browsers send the sign-in cookie nowhere else.

- **It sleeps** when nobody visits, and the next visitor waits while it starts.
- **It forgets.** The samples are made while the image is built, and every copy of it starts from them. The key it signs
  with is in the image too. Never put real files in it. For browsers that saw the one before, the history starts
  over without an alarm. Only this demonstration does that.
- **Its nodes share one process,** so that it fits in little memory. The other demos stop nodes for real.

For an archive that keeps things, use [Docker Compose with HTTPS](#open-it-to-others) on a server with a disk.

### Put a site with accounts online

The same image can also run with real accounts on a service that has no lasting disk. Everything is then in one
PostgreSQL database: the catalogue, the accounts, and what the five storage nodes keep. Any copy of the container can be
paused or stopped at any time. This is how to do it on Vercel with a free database from [Neon](https://neon.com):

```sh
vercel install neon                            # adds DATABASE_URL_UNPOOLED, among others
afterlife site-key | vercel env add AFTERLIFE_SITE_KEY production --no-sensitive
vercel env run -e production -- afterlife site --first-admin "Your name"
vercel deploy --prod
```

`AFTERLIFE_SITE_KEY` is the switch. Without it the container is the read-only demonstration. The third command shows the
first admin's access key once. Run it in a terminal of your own, because whoever has that key can do everything.
`--no-sensitive` lets that command read the signing key back. People then ask for an account on the site, and an admin
approves them on the *People* page.

Know what this is not:

- **The nodes are not independent.** All of them are in one database. A copy that goes bad is found and repaired, but if the
  database is lost, everything is. There is no recovery key for that, so make backups with `pg_dump` and keep them elsewhere,
  together with `AFTERLIFE_SITE_KEY`.
- **Without `AFTERLIFE_SITE_KEY` nobody can open the files.** They are encrypted with keys that depend on it, and the
  database does not have it. Vercel would otherwise hold the only copy, so keep one somewhere else too.
- **It is small.** A file can have 4 MB, because Vercel accepts no larger request. By default a file is cut into pieces that
  need 1.7 times its size, or less if it can be compressed. New files are refused once the database holds 900 MB, which `--room` changes.
  One person can store 50 MB, which `--room-per-person` changes.
- **It is only looked after while it runs.** Between visits the container is paused, and so are the checks and repairs.
- **"Pass on" is slow there.** Time in which the site is paused counts for ten minutes at most, so that nobody is taken for
  gone because of it. On a site with few visitors, ninety days of silence can take years.
- **It takes a direct address of the database.** One that goes through a pooler does not keep the locks that vaults need.
- **You are responsible for what people keep there**, and could read it.

## Docker Compose

```sh
cp .env.example .env                                       # and fill in both values
docker compose build
docker compose run --rm vault afterlife init "Your name"   # prints two keys, once
docker compose up --detach --wait
```

`init` prints your **access key**, which signs you in, and a **recovery key**, which brings everything back if this
computer is lost. Write the recovery key down and keep it somewhere else, with a copy of `.env`.

The console is at <http://localhost:8400>. Its sign-in cookie needs HTTPS or `localhost`, and Safari insists on
HTTPS even there.

Containers run without root, with a read-only file system and no extra privileges. Nodes and database have no route
to the internet and no port on your computer. Rebuilding archived software is off in this setup: the vault has no
access to Docker, because whoever controls the Docker socket controls the computer. Use `afterlife rebuild` on an
exported capsule instead.

### Open it to others

You need a name that points at this computer, and ports 80 and 443 open to the internet. Set `AFTERLIFE_DOMAIN` in
`.env`, then:

```sh
docker compose -f compose.yaml -f compose.public.yaml up --detach --wait
```

If those ports are taken, `AFTERLIFE_HTTP_PORT` and `AFTERLIFE_HTTPS_PORT` choose others. Getting a certificate still
needs one of the usual two to lead here from outside.

[Caddy](https://caddyserver.com) gets a certificate, renews it, and sends plain HTTP to HTTPS. The vault itself has no
port any more and cannot reach the internet. Keep the volume `proxy`, or each new container asks for new certificates
until the authority refuses.

### Watch over it

Fill in the part about monitoring in `.env`, then add `-f compose.monitoring.yaml` to the command. It starts
[Prometheus](https://prometheus.io), Alertmanager and [Grafana](https://grafana.com), with a dashboard at
<http://localhost:3000>, on this computer only.

![The dashboard with one node down: an alert about it, some files weakened, none unreadable](images/dashboard.png)

Sixteen alerts come with it. *Critical* means that a file, or the way back to it, is in danger now. *Warning* can wait
until morning. Each says what to do. With `AFTERLIFE_ALERT_WEBHOOK` set they are sent as JSON to that address, such
as one that your chat or pager gave you.

If the whole computer stops, so does its monitoring. Have something elsewhere check `https://your-domain/healthz`.

To use a Prometheus of your own, set `AFTERLIFE_METRICS_TOKEN` and let it read `/metrics` with that as the bearer token.
The rules and the dashboard are in [`deploy/chart/files`](../deploy/chart/files).

### Three vaults that share the archive

```sh
docker compose -f compose.yaml -f compose.shared.yaml up --build --detach --wait
```

This runs three vaults behind a balancer, at the same address as before. Any of them can do anything. One leads, which
means that it checks and repairs the copies. If it stops, another takes over. *Computers* in the console shows all three.

If the archive had one vault until now, give the others its key first. Stop it, copy the key, then start all three:

```sh
docker compose stop vault
docker compose -f compose.yaml -f compose.shared.yaml run --rm --no-deps vault cp /data/vault-key.pem /keys/
```

To bring in a new version, replace one at a time. Each says that it is leaving, finishes what it was doing, and then
stops:

```sh
docker compose -f compose.yaml -f compose.shared.yaml up --detach --wait --no-deps vault      # then vault-2, vault-3
```

- **This is about the vaults only.** The PostgreSQL server is still one, and if it is down, so is the archive. Here
  everything also still shares one computer.
- **On separate machines**, give every vault the same `AFTERLIFE_DATABASE_URL`, `AFTERLIFE_NODES` and key file, a data
  folder of its own, and a balancer that asks `/readyz`. They need a direct connection to PostgreSQL, because a pooler
  in transaction mode would lose the locks they rely on.
- **Commands** such as `afterlife new-key` work while the vaults run. `recover` and `resurrect` need all of them stopped.
- **Going back to an older version** is refused once a newer one has changed the database.
- It has not been tried together with `compose.public.yaml` or `compose.monitoring.yaml`, and the Helm chart still runs
  one vault.

## Kubernetes

The [Helm](https://helm.sh) chart in [`deploy/chart`](../deploy/chart) runs one vault and five nodes, each node with
its own disk and its own secret. Put both images where your cluster can fetch them. Then, with your own values:

```yaml
# my-values.yaml
images: { vault: registry.example.org/afterlife-vault, node: registry.example.org/afterlife-node }
ingress: { enabled: true, className: traefik, host: vault.example.org, tlsSecret: vault-tls }
```

```sh
helm upgrade --install afterlife deploy/chart -n afterlife --create-namespace -f my-values.yaml --set paused=true
kubectl -n afterlife exec -it afterlife-0 -- afterlife init "Your name"    # prints two keys, once
helm upgrade --install afterlife deploy/chart -n afterlife -f my-values.yaml
```

`paused=true` starts the vault's container without the vault. Use it for every command that needs the vault stopped.
All settings are explained in [`values.yaml`](../deploy/chart/values.yaml). What matters most:

- **Zones.** Copies go to different zones, but the chart cannot know where your computers are. Give each node a
  `nodeSelector`, or its zone is only a name. One cluster is still one place, so run some nodes elsewhere.
- **Secrets.** The chart makes them at the first install and never changes them. Keep a copy with your recovery key.
  Argo CD, and anything else that only renders the chart, would make new ones each time. Make them yourself there, and
  name them in `nodeSecrets` and, if you use metrics, `metrics.tokenSecret`.
- **Several archives** in one cluster work, each as a release with a name of its own. Alerts tell them apart. The node
  `node-1` of the release `archive` is called `archive--node-1`.
- **Network.** Nodes may answer the vault and nothing else. The vault may reach its nodes and nothing else. If you use
  PostgreSQL or have nodes elsewhere, allow the way there in `networkPolicy.egress`. Your cluster's network has to
  enforce policies, which not every one does.
- **Uninstalling** leaves the disks of the vault and the nodes, and the nodes' secrets.

Everything here was tested on k3s in one container, by [`smoke_cluster.py`](../deploy/smoke_cluster.py), and not yet on
a cluster with more than one computer.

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

Give every node a different secret. With `"secret_env": "NODE_1_SECRET"` in place of `"secret"`, the vault takes it from
the variable of that name, so the list itself holds no secrets. The Docker setup above shares one, and keeps its nodes
on separate networks instead.

Traffic between vault and nodes is plain HTTP with a secret in the header. Across an open network, put it behind
HTTPS or inside a private network such as WireGuard. This setup has not been tested across real machines, only
across processes and containers on one.

## Looking after it

Each of these needs the vault stopped, because only one process may own the catalogue.

| Command | Does |
| --- | --- |
| `afterlife check` | Checks every copy on every node, repairs what it can. Fails if anything is unreadable, or if a copy could not be asked about |
| `afterlife check-ledger` | Compares the whole history with what the nodes witnessed |
| `afterlife new-key NAME` | Replaces a lost access key. For a forgotten password, sign in with the key, or let an admin make a link under *People* |
| `afterlife recovery-key` | Makes a new recovery key. The old one works until you say that you have the new one, when asked or later with `--confirm` |
| `afterlife recover` | Brings back a lost vault with the recovery key |
| `afterlife resurrect NAME` | Rebuilds a lost catalogue without a recovery key |

In Docker: `docker compose stop vault`, then `docker compose run --rm vault afterlife check`, then
`docker compose start vault`. The running vault does the first two itself, and an admin can press the same buttons in
the console. The recovery key can be replaced there too. Wherever it is done, the old key goes on working until
somebody confirms having the new one. If nobody can be asked, as in a script, or if the question was missed, type the
new key into `afterlife recovery-key --confirm` or into *Try my recovery key* on the page *Computers*.

### Backups

There is no backup to schedule. Nodes already hold every file and the whole history. What they lack, the people and the
vault's signing key, is in a small **recovery kit**. The vault puts an encrypted copy on every node whenever something
about the people changes, and every hour reads it back from each of them. Only your recovery key opens it.

Keep two things away from the vault:

1. The **recovery key**. On *Computers*, *Try my recovery key* tells you whether the one on your paper works, without
   sending it anywhere. Try it once a year.
2. The **secrets of the nodes** (`.env`, or the Secret in Kubernetes). The nodes answer to nothing else.

### When files are about to be passed on

The archive sends no e-mail, so someone who has a [plan](architecture.md#files-can-be-passed-on) and has stopped signing in
does not hear that their waiting time has begun. You do: the alert `SomeoneMayBeGone` goes off, and *People* says who it is
and until when. Ask them. If they are there, signing in is all it takes.

Keep the vault's clock right, with NTP for instance. If it jumps, plans wait longer, but a gift for a date opens when the
clock says so.

### If the vault is lost

Make sure that the old vault is really off and stays off. Two vaults with the same key would write two histories, and
the old one may still be deleting something that the new one relies on.

1. Set up a vault on another computer with the same `AFTERLIFE_NAME`, the same `AFTERLIFE_NODES`, an empty database and
   an empty data folder.
2. Before starting it, run `afterlife recover` and type the recovery key, which does not show on the screen. In Docker:
   `docker compose run --rm vault afterlife recover`. In Kubernetes: with `paused=true`, as above.
3. Start the vault.

Everyone signs in with the key or the password they had, and sees what they saw. Only sessions, the results of rebuilds
and unanswered requests for an account are gone. Whoever got a new access key or chose a password in the last moments
before the loss may need another. The command names them, and the *People* page shows who needs a new key. Somebody who
was added or approved in those moments has to be added again. If no admin has a key that still works, the command prints
one. Should it get lost, `afterlife new-key NAME` makes another.

Do not run `afterlife init` on these nodes. It refuses anyway, because a new vault needs nodes of its own.

It stops, and changes nothing, if too few nodes answer to be sure that the newest entries are among them. Nodes that
were exchanged count as well, so list any that still exist. If some versions could not be found, the console says so
and an alert goes off. They are added when the nodes that hold them are back, and deletions that might affect them wait
until then.

**Without a recovery key**, a copy of `vault-key.pem` from the old data folder also works. Put it in the new data folder
and run `afterlife resurrect "Your name"`. All files come back as yours. Add people and share again.

### If a node is lost

Do nothing. After `AFTERLIFE_RELOCATE_AFTER_SECONDS` its pieces are rebuilt on other nodes, as far as there are
nodes to spare. To replace it, give the new one a **new name**. A node that comes back under an old name with a new
key is not trusted.

Change nodes **one at a time**, and let the vault run in between until *Computers* shows that all of them have the newest
history. The nodes are the memory that a recovery relies on. The vault logs a warning if several are removed at once,
and the console warns returning visitors if most of them were replaced.

### Checking a capsule on another computer

`python verify.py` inside a capsule checks it against the key that came with it. To be sure whose it is, get the
vault's key from its owner, as shown under *History*, and check with that. `afterlife rebuild` does the same before it
runs anything:

```sh
afterlife rebuild capsule.zip --vault-key "vault.afterlife.local+..."
```

## Releases

Pushing a tag such as `v1.2.0` starts [`release.yml`](../.github/workflows/release.yml). It repeats all checks, builds
the images for Intel and ARM, and puts them with the chart into the packages of your GitHub repository. An image gets
its version number only after both kinds were searched for serious holes that an update would close. It leaves a draft
release for you to publish. Each part comes with a signed statement of which commit and workflow made it. To check one:

```sh
gh attestation verify oci://ghcr.io/OWNER/REPOSITORY/vault:1.2.0 --repo OWNER/REPOSITORY
```

This project has not been on GitHub yet. The workflows have been checked by an analyser, and the steps that build, search
and name an image were tried on a local registry, but the workflows themselves have never run. The images for ARM have
never been started.

## Questions in plain words

The search box also takes questions such as *Sana's videos from last month*. Fixed rules for English read them, unless you
give the vault a key for [Groq](https://groq.com). A language model there understands more, and other languages too:
[how it is measured](../ask/README.md). Everyone who may use the vault can then ask, with nothing to install.

1. Make a key at [console.groq.com/keys](https://console.groq.com/keys).
2. Give it to the vault as `AFTERLIFE_GROQ_KEY`. With Docker Compose, put it into `.env`. On Vercel:
   `vercel env add AFTERLIFE_GROQ_KEY production`, and then deploy again.

Know this before you do:

- **Questions and names go to Groq,** mostly first names. The page says so beside the search box.
  [What that means](threat-model.md#what-it-does-not-protect-against).
- **The free plan takes 100 questions a day** for each model, and 10 a minute, from all your visitors together (December
  2026). One person gets 20 of them. In a public demonstration everyone is the same visitor, so there one can use them all
  up. After that, or if Groq is slow, gone or wrong, the rules answer. The vault leaves Groq alone for as long as it asks
  for, but for an hour at most.
- **It can be wrong.** People see how their question was understood, and can change it.

## Settings

Set as environment variables. A list or an object is written as JSON.

| Vault | Default | |
| --- | --- | --- |
| `AFTERLIFE_NODES` | required | Names, addresses, zones and secrets of the nodes, as under [Separate machines](#separate-machines) |
| `AFTERLIFE_DATA` | `data/vault` | The vault's key and scratch space |
| `AFTERLIFE_DATABASE_URL` | SQLite in the data folder | `postgresql+psycopg://user:password@host/name` |
| `AFTERLIFE_SHARED` | false | Lets [several vaults](#three-vaults-that-share-the-archive) use the same PostgreSQL database |
| `AFTERLIFE_INSTANCE` | the computer's name | What to call this vault among those that share |
| `AFTERLIFE_KEY_FILE` | in the data folder | Where the signing key is. Vaults that share need the same one |
| `AFTERLIFE_SILENT_AFTER_SECONDS` | 30 | How long a vault may be silent before the others clean up after it. At least 12 |
| `AFTERLIFE_DRAIN_SECONDS` | 0 | How long to go on after being told to stop, so that a balancer can notice |
| `AFTERLIFE_STOP_SECONDS` | 3 | How long requests may take to finish after that |
| `AFTERLIFE_NAME` | `vault.afterlife.local` | Name in signatures. Do not change it later |
| `AFTERLIFE_POLICIES` | three | Storage policies to offer: `[{"id", "label", "k", "n"}]` |
| `AFTERLIFE_MAX_UPLOAD` | 512 MB | In bytes |
| `AFTERLIFE_ENCRYPT` | `true` | Whether new files are encrypted before they go to the nodes |
| `AFTERLIFE_ROOM_PER_PERSON` | 0 | How many bytes the files of one person may have, all versions counted. 0 is no limit |
| `AFTERLIFE_TICK_SECONDS` | 15 | How often the monitor wakes |
| `AFTERLIFE_AUDIT_EVERY_SECONDS` | 300 | How often each copy is checked |
| `AFTERLIFE_RELOCATE_AFTER_SECONDS` | 900 | How long a node may be away before its pieces move |
| `AFTERLIFE_METRICS_TOKEN` | none | At least 24 characters. Whoever sends it may read `/metrics`. Without it there are none |
| `AFTERLIFE_REBUILDS` | `off` | `docker` lets owners rebuild software. [Read this first](threat-model.md#running-archived-software) |
| `AFTERLIFE_TRUSTED_REBUILDS` | none | SHA-256 digests that may run without a container |
| `AFTERLIFE_GROQ_KEY` | none | Lets a model at [Groq](#questions-in-plain-words) read questions. Without it, fixed rules for English do |
| `AFTERLIFE_ASK_MODEL` | `openai/gpt-oss-120b` | Which of Groq's models. It has to accept a strict JSON schema |
| `AFTERLIFE_ASK_SECONDS` | 10 | How long to wait for it before the rules step in |
| `AFTERLIFE_ASK_PER_PERSON` | 20 | How many questions of one person go to Groq in a day, counted by each running vault. 0 for no limit |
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
