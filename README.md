# Digital Afterlife Protocol

Keeps files, what is known about them, and the software they need recoverable after the disks, machines and databases
that held them have gone.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/vault-dark.png">
  <img alt="Six files, each shown by what is in it: a picture, a page of a log, a waveform, a curve, and two fingerprints" src="docs/images/vault-light.png">
</picture>

It stores every file on several independent nodes, checks them, repairs what goes bad, and writes down everything that
happens in a history that the nodes themselves vouch for. It is a working prototype with tested claims about which
failures it survives. It does not claim that anything lasts for ever.

## Try it

You need Python 3.11 or later and Node 22 or later. One sample, *Tide table program*, can be rebuilt only with Python
3.11, because that is what its record asks for.

```sh
cd web
npm ci
npm run build
cd ../server
python -m venv .venv
.venv/bin/pip install -e .       # on Windows: .venv\Scripts\pip install -e .
.venv/bin/afterlife demo         # on Windows: .venv\Scripts\afterlife demo
```

This starts a vault and five real storage nodes on your computer, with sample content, at <http://localhost:8400>.
Choose *Look inside the demo* on the home page.
It is also online, to look at but not to change: <https://digital-afterlife-azure.vercel.app>. The front page has a one-minute
video, and [a page to try the idea with a file of your own](https://digital-afterlife-azure.vercel.app/try), which stays in the browser.
To use Docker instead, copy `.env.example` to `.env`, fill in its two values, and run
`docker compose -f compose.yaml -f compose.demo.yaml up --build`.

### Ten minutes of breaking things

1. **Open a file and damage a copy.** On *Lighthouse at dusk*, choose *Copies*, open the menu beside
   a copy and choose *Change one bit of this copy*. Press *Check every copy*. The damaged one stands out, and the vault
   repairs it from the others.
2. **Take nodes offline.** On *Computers*, take two down. Every file still opens. Bring them back and watch them catch up.
3. **Bring software back to life.** On *Tide table program*, open *Environment* and press *Rebuild it*. The vault
   recreates its Python environment from what was archived, runs it, and compares the output with the record.
4. **Check the history yourself.** On *History*, your browser verifies the signatures. Open any entry and press
   *Prove it is in the history*.
5. **Let years pass.** On *Pass on*, press *Play* and watch the envelopes open. Then press *Test: let 30 days really pass*
   until the archive asks whether you are still there.
6. **Lock a letter.** On *Lock a file*, use the sample letter, and pick up cards until it opens.
7. **Find anything.** Press Ctrl+K or ⌘K and type. *What if* shows which files survive when computers break.
8. **Take a file with you.** Under *Export*, choose *Everything, as one zip*, unpack it, and run
   `python verify.py`. It needs none of this software.

![A damaged copy stands out beside two intact ones](docs/images/damage-light.png)

## What it does

| | |
| --- | --- |
| **Keeps copies** | Three copies, five copies, or five coded pieces of which any three are enough. Copies go to different zones |
| **Checks and repairs** | Every copy is re-read and hashed on a schedule. Damage is repaired and recorded. A read never returns bytes that do not match |
| **Keeps every version** | Originals are never overwritten. Two versions can be compared by format, dependencies, files and lines |
| **Remembers honestly** | A hash chain and Merkle tree, signed by the vault and by the nodes, which refuse to sign a rewritten past |
| **Knows formats** | Identified with PRONOM signatures. Formats at risk of becoming unreadable are marked |
| **Rebuilds software** | Records what a project needs, says what may stop it running later, and proves that it still runs |
| **Survives losing itself** | Files, people, sharing and history come back from the nodes and a key on paper |
| **Shows and tells** | A live map of every copy, previews checked against their fingerprints, and alerts that say what to do |
| **Understands questions** | Ask for "Sana's videos from last month". A model at [Groq](https://groq.com) reads the question, or fixed rules do if you have no key for it. It never gets a file. [How it is measured](ask/README.md) |
| **Passes files on** | Choose who gets what, on a date or once you have been silent for months. Signing in stops it, and a slider shows beforehand what would happen |
| **Locks files with cards** | The browser locks a file and prints cards with 20 words each. Any three of five people open it together, and whoever runs the archive cannot. They can save a page that opens it without internet, and without this project |
| **Lets people in** | A public home page. Visitors can ask for an account and choose a password, which works once an admin approves. Each person is an admin, an archivist or a reader |
| **Stays private** | Private by default, shared person by person. Withdrawing deletes content everywhere and keeps the fact |

![The home page, where visitors knock over computers in 3D and watch a new copy fly to another one](docs/images/home-light.png)

![The page What if: three computers have fallen over, and one file could not be read](docs/images/map-light.png)

![The page Pass on: who gets what, and a slider that shows what would happen. One envelope is open](docs/images/pass-on-light.png)

![Three of five people have put their cards together, and the locked letter is open](docs/images/lock.png)

## How it fits together

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-dark.svg">
  <img alt="Architecture: console, vault with monitor, catalogue, five storage nodes, rebuild container and capsule" src="docs/images/architecture-light.svg">
</picture>

[Architecture and data model](docs/architecture.md) explains why it is built this way.

## What it costs

| Policy | Storage used | Lost nodes it survives | Store | Read | Replace a lost copy | Repair a damaged copy |
| --- | --- | --- | --- | --- | --- | --- |
| Three copies | 3.00× | two | 46 ms | 29 ms | 70 ms | 65 ms |
| Five copies | 5.00× | four | 60 ms | 30 ms | 61 ms | 64 ms |
| Coded, any 3 of 5 | 1.67× | two | 66 ms | 37 ms | 79 ms | 76 ms |

A 2 MB file, medians of five runs, with five nodes as processes on one Windows laptop. Coding survives as
many losses as three copies do, on a little over half the disk, and takes more time for a file of this size. Other
sizes are in [`docs/measurements.json`](docs/measurements.json). Times swing with whatever else the computer is doing.
This is the middle one of three measurements. In the slowest, storing five copies took 177 ms, so small differences mean
little.

Run it on your own computer with `afterlife bench`. It takes a minute or two, and the console shows the results.

## Where things are

```
server/    the vault, the storage node and the `afterlife` command (Python, FastAPI)
web/       the console (React, TypeScript)
deploy/    Docker images, HTTPS, monitoring, a Helm chart, and tests that break real containers
ask/       how well questions are understood: test questions, results, and a small model trained for it
samples/   the software project that the demo preserves and rebuilds
docs/      architecture, threat model, API, operations, review, credits
```

| Read | For |
| --- | --- |
| [Running it](docs/operations.md) | Docker, HTTPS, monitoring, Kubernetes, separate machines, recovery, settings |
| [Threat model](docs/threat-model.md) | What it protects against, what it does not, and which test shows it |
| [API](docs/api.md) | Using it from scripts |
| [Review findings](docs/review.md) | The defects that eight independent reviews found, and what became of them |
| [Sources and credits](docs/references.md) | Standards, libraries and projects it learned from |
| [Several vaults](docs/design/multi-vault.md) | How three vaults share one archive, and why nothing depends on who leads |

## Tests

```sh
cd server && .venv/bin/pip install -e ".[dev]" && .venv/bin/python -m pytest -n auto
cd web && npm run check && npm test && npm run e2e
python deploy/smoke.py           # starts the containers, stops a node, damages a disk, checks nothing is lost
python deploy/smoke.py public    # HTTPS and monitoring, then loses the vault and recovers it with the paper key
python deploy/smoke_shared.py    # kills, freezes and replaces three vaults while people store files
python deploy/smoke_site.py      # the public demonstration, with as little memory and processor as a free plan
cd web && npm run film            # films the demo video again, after the console has changed (needs Edge)
python deploy/smoke_cluster.py   # installs the Helm chart in a throwaway Kubernetes cluster
```

The server tests include property-based tests of the coding and the Merkle tree, nodes killed without warning, and
nearly every defect the reviews found. With `AFTERLIFE_TEST_POSTGRES` set to the address of a PostgreSQL server, they
run on that instead of SQLite. The browser tests drive every screen in light and dark, check each for accessibility, and
fail on any error in the console. `test_fleet.py` runs several vaults as real processes on PostgreSQL, and kills and
freezes them at chosen moments and at random.

## Known limits

- One database. Several vaults can share an archive, so that one may stop, but all of them need the same PostgreSQL
  server. If that is down, files are safe on the nodes but cannot be read until it is back.
- Whoever runs the vault can read every file, except one that was locked with cards before it was added. Whoever runs a
  node cannot, but sees names, titles, descriptions and fingerprints. Files from before encryption are still plain there.
- It cannot know that someone has died. Passing files on relies on silence, or on people who say so, and it cannot send
  an e-mail to warn the owner.
- Only Python projects can be rebuilt and run. Dependencies of other languages are recorded, not rebuilt.
- Tested on one computer, with nodes as separate processes and as containers. Not yet across real machines.

## Licence

[MIT](LICENSE). The libraries, typefaces and tools it uses keep their own licences, listed in
[sources and credits](docs/references.md).
