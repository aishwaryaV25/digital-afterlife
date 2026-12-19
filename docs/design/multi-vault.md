# Design: several vaults, one archive

**Status: steps 1 to 5 of 6 are built. Step 6, surviving the loss of the database, is a proposal.** Where the result
differs from the plan, [What turned out differently](#what-turned-out-differently) says so. Figures marked
*measured* come from experiments described under [Evidence](#evidence). Figures marked *target* are goals nobody has
tested.

## The goal

Run three vaults behind a load balancer, so that losing any one of them is something users hardly notice and the
archive never notices.

| Promise | Meaning |
| --- | --- |
| No acknowledged upload is lost | If the vault said yes, the file can be read back, whichever vault dies next |
| No upload happens twice | A client that retries after a broken connection gets the first result, not a second asset |
| No live copy is deleted | Not even by a vault that froze for an hour and then carried on |
| One history | The ledger never forks, and the witnesses never raise a false alarm |
| Upgrades without an outage | Vaults are replaced one at a time |

**Not goals.** Several regions, more write throughput than one PostgreSQL server gives, and surviving a vault that
has been taken over by an attacker. PostgreSQL stays the one source of truth. If it is down, so is the
archive, because even a read has to check who is asking. [Step 6](#order-of-work) deals with that separately.

## The idea in one paragraph

Any vault can do anything. One of them is elected leader and does the background work, but **leadership only
avoids duplicated effort. Nothing is safe because of it.** No election can guarantee one leader: a process can
freeze just after checking that it leads, and wake up after someone else has taken over. So every action must be
harmless when two vaults do it at once. Catalogue changes get that from a database lock. Deletions, the only
irreversible act, get it from a check the storage node makes itself.

```
                        ┌── vault A (leader: monitor, deletions) ──┐
 clients ── balancer ───┼── vault B ───────────────────────────────┼── PostgreSQL
                        └── vault C ───────────────────────────────┘
                              every vault also talks to nodes 1 to 5
```

## What assumed one vault

| Before, inside one process | With several vaults |
| --- | --- |
| `Database.claim` refuses a second vault | Membership: each vault holds the same lock in shared mode |
| `Database._writer`, a thread lock | A PostgreSQL lock held for the length of each write transaction |
| `Objects._gate`, storing or deleting but never both (**gone since step 2**) | Reservations in the catalogue and conditional deletes on nodes |
| `Objects.locked`, one job per piece of content | Reservations and the existing `Fragment.generation` check. The lock stays as a way to avoid repeated work |
| `Objects._active`: a reservation whose job this process does not know belongs to a dead one | Reservations name their vault, and are dropped when that vault is declared dead |
| `Rebuilds._close_interrupted` closes every running row at start | Each row names its vault. The leader closes rows of dead vaults |
| `Rebuilds.work` takes the oldest queued row | The same, inside the shared write lock, and only a vault allowed to run it takes it |
| `Ledger.publish` treats any refusal as tampering | A node can also answer "I already have more than that" |
| `Signer.load_or_create` makes a key if there is none | Every vault is given the same key and checks it against the catalogue |
| `Topics`, browser updates within the process | `LISTEN` / `NOTIFY` between vaults |
| `Once`, the answers to repeated uploads in memory | The catalogue remembers them. `Once` stays, so that one vault does not store the same file twice at the same time |
| `Kits`, with its files in the vault's folder and locks in one process | Kits are in the catalogue before any node gets them, and the leader hands them out |
| `Monitor.last_run` and `nudge` in memory | A row in the catalogue, and a notification |
| `db.migrate()` at every start | A separate command. A vault refuses to start on a schema it does not know |
| `Objects` empties its scratch folder at start | Unchanged. Each vault has its own data folder, and `vault.lock` still protects it |

Accounts and sign-in sessions are already in the catalogue, so a cookie works on every vault.

## 1. Writing: one lock, held by the database

`Database.write()` keeps its meaning, which is one writer at a time. Only the lock moves:

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
SELECT pg_advisory_xact_lock(:writer);   -- released by COMMIT or ROLLBACK, never by us
-- whatever the caller does, including ledger.append
COMMIT;
```

This is deliberately blunt. Every method that reads something and then writes was written for a single writer,
and stays correct with no changes: the ledger's "last entry plus one", version numbers, unique names, the
check for an existing rebuild. Finer locks would mean proving each of those again.

**It has to be `READ COMMITTED`.** Under `REPEATABLE READ` the snapshot is taken before the wait for the lock, so
the writer wakes up holding an old view. *Measured:* that loses as many writes as having no lock at all.

**A frozen writer must not block everyone.** Each write connection sets
`idle_in_transaction_session_timeout = 10s`, and the server ends the transaction itself. `lock_timeout = 15s`
turns a long queue into a 503 with `Retry-After`.

**What it costs.** Writes queue behind each other's disk flush. An upload makes 9 write transactions and the test
machine commits about 100 per second (*both measured*), which suggests a ceiling near 11 uploads per second
there. That is arithmetic, not a benchmark. If it ever matters, join those transactions together first, then
stop waiting for the disk on routine "still intact" results, which can safely be lost.

**Several statements are not one look.** Under `READ COMMITTED` each statement sees a newer state. Code that uses
`db.read()` and compares two queries must use one statement or run inside `write()`. Deletion is
[where it matters](#2-deleting-the-dangerous-part).

## 2. Deleting: the dangerous part

Content is shared, so a withdrawn file's bytes may be wanted again by someone else's upload moments later. Before
step 2 an in-process `Gate` kept those apart. Across vaults that cannot work, and this could happen:

1. The leader sees that nothing uses copy X on node 3, then freezes.
2. Another vault takes an upload with the same bytes. Node 3 says "I have that", and the upload is acknowledged.
3. The old leader wakes up and deletes X.

A fencing number, where nodes refuse anyone older than the newest leader, does not solve this on its own. The
upload came from a vault that was never leader, and step 3 can come from the *current* leader being slow.

### The protocol

A table, `reservations (job, node, sha256, object_id)`, and a tag for each file name on each node. A job is one
upload or one repair. Step 4 adds the vault that runs it.

**Storing** (uploads, and repairs that write or move a copy)

1. In the transaction that already saves the placement plan, reserve every node and digest about to be written.
2. Send the bytes. The node gives the file a **new tag**, even if it already had those bytes.
3. In every transaction that records a result, check the reservations still exist. The last one removes them. If
   they are gone, this job was taken for dead: start again from 1, once, and then answer 503.

A reserved copy that no record names when its job ends is queued for deletion. An example is one that a node
stored although its answer was lost.

**Deleting**

1. Ask the node for the file's current tag.
2. In **one statement**, check that no fragment row and no reservation names this node and digest. The
   existing rule also stays: wait if other live copies of the same content are not whole.
3. `DELETE` with `If-Match: <tag>`. The node compares and deletes under the lock it already has, and answers
   412 if the tag has changed. The request stays in the queue and is judged afresh next round.

If bytes arrived after step 1, the tag no longer matches. If they have not arrived yet, or arrived before step 1,
the reservation or the record is visible in step 2. There is no third case.

**Every rule is needed.** [deletion_model.py](deletion_model.py) tries every order of events for two uploads and two
leaders that may each freeze anywhere and be wrongly declared dead. With all five rules the promise holds in all
7,186 states. Without any one of them, it prints the sequence that loses data.

It models one copy on one node. It does not cover the rule about other copies being whole, a database that
loses commits, or a node restored from a backup. Tests have to cover those.

### Tags need no disk space

A tag is the node's start-up ID plus a number that rises with every upload. The node remembers the last 100,000
names written, so memory stays bounded. All other names share one tag, which changes whenever a name is
forgotten. A restart changes every tag. Both can refuse a deletion that would have been fine, which is then tried
again, and neither can allow one that is not.

This sits beside `Turns`, which nodes already have. Turns stops a request that waited inside the node from undoing
one that arrived later. Tags stop a request that arrives late because the vault that sent it was slow.

The two meet when a deletion that was decided before a reservation reaches the node while it is still receiving the
upload. The node then refuses the upload with 409, and the vault sends it again, up to three times in all. A random
test found this. Several queued requests about the same copy go to the node as one, so that they cannot use up those
attempts together.

### Withdrawing while someone uploads the same file

`release()` finds a live reservation on the object. It marks the object uncommitted and leaves the copies. If the
upload succeeds, the bytes belong to it. If not, the next cleanup removes them.

### Manifests need less

Each manifest names its own asset and version, so once withdrawn its bytes are never wanted again and no new upload
can race with its deletion. Manifests need no reservations. A late one is cleared out by the sweep that
`spread_manifests` already does.

### Bytes that arrive too late

A frozen vault can deliver a file after it was deleted and nobody wants it. No live data is at risk, but withdrawn
content would be back on a disk. So finished rows in `deletions` are kept and marked done. Once per audit interval
the leader compares them with each node's inventory, and reopens any whose file is present and unused. This also
catches a node restored from an old backup. Files with no such evidence are still left alone, as today, because
one might be the last trace of something the catalogue lost.

## 3. Who is alive, and who leads

Each vault keeps one extra connection to PostgreSQL for all three jobs below.

**Membership.** At start a vault inserts a row in `vaults` with a fresh ID, and updates `seen_at` every 5 seconds
using the database's clock. The leader removes rows that have been silent for 30 seconds. In that same transaction
it drops their reservations, queues those copies for deletion, and marks their rebuilds `interrupted`. Declaring
a live vault dead is safe. It only costs that vault some repeated work.

Every vault also holds the existing `CLAIM` lock in shared mode. A vault from before this design asks for it
exclusively, so the two versions refuse to run together, in either order (*measured*).

**Leadership.** Every 2 seconds a follower tries `pg_try_advisory_lock(:leader)`. Whoever gets it runs the monitor.
The connection sets `idle_session_timeout = 10s` and the leader sends something every 2 seconds. This matters
because a frozen process still has a working TCP connection. The operating system keeps answering for it, so
without the timeout it would hold the lock indefinitely.

| The leader | Lock is free | A follower leads (*target*) |
| --- | --- | --- |
| Is killed | within 0.05 s (*measured, same machine*) | about 2 s |
| Freezes, or loses its network | after the timeout: 3.07 s with it set to 3 s (*measured for a silent connection*) | about 12 s |

**What if two lead for a moment?** Each duty was checked:

| Duty | Two at once |
| --- | --- |
| Polling nodes | Compared and written in one transaction, so one `node.lost` entry |
| Auditing | Wasted reads. `generation` already stops a slow check from condemning a newer copy |
| Repairing | Both write correct bytes. One record wins, and the loser queues its extra copy for deletion |
| Deleting | Section 2 |
| Publishing | Section 4 |

So "Check now" can simply run on whichever vault receives the request.

## 4. The ledger

Section 1 already gives one order of entries. Three things remain.

**Publishing from several vaults.** Vault A publishes 10 entries, then vault B's older offer of 8 arrives. Both are
honest, yet when this design was written the node answered 422, and the vault recorded a complaint against the node
(*measured*). A false tamper alarm is serious in a system whose point is that the alarm means something. The node
now answers:

- The shorter tree matches what it holds at that size: `409`, with the size it holds. Not an offence.
- It does not match: `422`. The vault signed two different histories.

The vault still records a complaint on that `409`, which is right while it is alone. With several, it looks at the
catalogue again. If it now holds that many entries, this was only a race. If not, the catalogue has lost history, and
that is a real complaint. `NodeState.witnessed` may only be raised by a publisher, never lowered by a late reply.

**One signing key.** Two keys would make nodes refuse one of the vaults. The key arrives as a mounted secret. The
catalogue stores its public half, a vault whose key differs refuses to start, and a key is only ever created
together with an empty catalogue. Three copies of a key are three chances to leak it, so a signing service that
never releases it is the next improvement.

**If the database splits in two.** Both halves could sign different histories. A node never cosigns both, and any
two majorities of five nodes share a member, so at most one history can ever be witnessed.

## 5. Uploads that survive their vault

The client sends an `Idempotency-Key`, a random value made when the person presses the button and reused for every
retry. The final ingest transaction stores it in `requests (user_id, key, fingerprint, asset_id, number)`, where
the fingerprint covers the file's digest and every form field.

| What happened | A retry at another vault |
| --- | --- |
| Vault died before the final commit | Uploads normally. The leader cleans up the first attempt |
| Vault died after it, before answering | Returns the asset and version already made |
| Connection broke during the commit, so nobody knows | One of the two above. The catalogue decides |
| First attempt is still running, frozen | Both run. The second to commit finds the key and returns the first's result |
| Same key, different file or fields | 422 |

This fixes something that is already wrong with one vault. A retried upload today creates a second asset, or for a
new version reports that the file is identical and nothing was added, although the first attempt had worked.

The bytes are sent again in full. Resumable uploads are separate work.

## 6. Everything else

**Browser updates.** `pg_notify` is called inside the transaction, so nothing is announced that did not happen
(*measured*). Notifications are lost while a vault is disconnected, so on reconnecting it tells every browser to
refresh everything, as it does for a new one.

**Rebuilds.** Claiming a row writes the vault's ID into it. Finishing one requires that the row is still `running`
and still ours. Only vaults that can run that kind of rebuild claim it, so one machine with Docker can serve all
three. An interrupted rebuild is still never repeated without being asked for.

**Ready and alive are different questions.** `/healthz` stays "this process works". A new `/readyz` is what the
balancer asks. It says no when the vault is stopping, cannot reach a writable database, or finds an unknown
schema.

**Stopping.** On `SIGTERM`, `/readyz` fails first. The vault then waits for the balancer to notice, closes browser
streams, finishes its uploads, releases the lead and removes its row. `cli.py` allows 3 seconds for this today,
too little for a 512 MB upload, so it becomes a setting.

**Clocks.** Leases use the database's clock. Ledger timestamps still come from each vault, so neighbouring entries may
run slightly backwards. The order is `seq`, never the time. A vault more than 2 seconds from the database's
clock is not ready.

**Upgrades.** `afterlife migrate` runs once, before the new version starts. Each migration must leave the previous
version working: add in one release, remove in a later one.

**One vault on SQLite keeps working.** Everything above sits behind one small interface with two versions: `Alone`
(today's locks, always leader) and `Shared` (PostgreSQL). `AFTERLIFE_SHARED=true` selects the second, and is
refused with SQLite. Conditional deletes and reservations are used in both, so the demo and the tests run the
same code.

## 7. When PostgreSQL itself fails over

Three vaults on one database survive losing a vault, not losing the database. A standby fixes that and brings its
own risk: if it lacks the last few commits, acknowledged uploads vanish.

1. **Replication must be synchronous.** Otherwise the first promise at the top is not true, and the documentation must
   say so.
2. **Notice the change.** The catalogue records the server's system identifier and timeline. `write()` compares them
   after taking the lock. A promoted standby shows a new timeline at once, to an ordinary database user
   (*measured*).
3. **Stop writing and ask the witnesses.** On a mismatch every vault becomes read-only and drops its cached ledger. The
   leader collects signed checkpoints from at least `nodes - quorum + 1` nodes, enough to include one that saw
   the newest witnessed head.
4. **Continue only if nothing is missing.** If the catalogue extends them all, it records the new timeline and writing
   resumes. If any node has seen more, the archive stays read-only and tells the operator. The nodes hold the missing
   entries and manifests, and `afterlife resurrect` can rebuild from them, though it resets who may see what.

Most systems cannot tell that a failover lost data. This one can, because the witnesses remember.

## How it will be proved

Tests run real processes: three vaults, five nodes, PostgreSQL and the balancer.

**Always checked afterwards, once things settle**

1. Every acknowledged upload reads back with the right digest.
2. Each idempotency key produced at most one version.
3. Every copy the catalogue calls intact is intact on its node.
4. `recheck()` finds the chain whole, every node agreeing and no complaints.
5. Withdrawn content is on no node, unless someone else uploaded it.
6. No reservation or running rebuild belongs to a vault that is gone.

**Deliberate failures.** A test-only setting kills or freezes a vault at a named point: after reserving, after the
first node has the bytes, after all of them, before the final commit, after it but before the answer, between a
deletion's check and its request, and half way through publishing.

| Scenario | Passes when (*target*) |
| --- | --- |
| Kill the vault receiving an upload, at each point | The client's retry succeeds with exactly one version |
| Kill the leader | Another leads within 5 s |
| Freeze the leader for 60 s, then wake it | Another leads within 15 s, and the old one does no harm |
| Freeze a leader between check and delete, upload the same bytes elsewhere, wake it | The node answers 412 and the file survives |
| Freeze a vault during an upload until it is declared dead | It starts again or answers 503, and never claims success falsely |
| Cut one vault off from the database, and another from the nodes | The balancer avoids the first. The second refuses uploads |
| Replace all three vaults during steady uploads | No client sees an error that its retries do not hide |
| Promote a standby that lacks the last commits | Writing stops, and the report names the missing entries |
| Random failures from a printed seed | The six checks hold. A short run in CI, a long one nightly |

Keep one test that removes `If-Match` and must fail. A safety test that cannot fail proves nothing.

Publish measured times for takeover and upload success in `docs/measurements.json`, with the machine described,
and change the targets in this document to those results.

## Order of work

Each step can be merged alone and leaves a working system.

| Step | Contents | Finished when |
| --- | --- | --- |
| 1. Nodes (**built**) | Tags, `If-Match`, the "I have more" answer. `/health` lists what a node supports | Old vaults still work with new nodes |
| 2. Safe deletion (**built**) | Reservations, the new store and delete steps, sweeping late arrivals | All current tests pass with the `Gate` removed |
| 3. Retries (**built**) | `Idempotency-Key` in the API, the command line and the console | A vault killed after its commit yields one asset |
| 4. Sharing (**built**) | Write lock, membership with a row per running vault, the vault's ID on reservations, leadership, rebuild ownership, `NOTIFY`, a second look after "I have more", key check, `/readyz`, draining, `migrate` | The kill and freeze scenarios pass |
| 5. Deployment (**built**) | `compose.shared.yaml` with three vaults and a balancer, the random test in CI, published results | The rolling replacement scenario passes |
| 6. Database failover | Synchronous standby, timeline check, read-only mode | The lost commits scenario passes |

Steps 1 to 3 improve the single vault too, so stopping after any of them is not wasted work.

## What turned out differently

| Plan | Built | Why |
| --- | --- | --- |
| `afterlife migrate` runs once before a new version | Each vault migrates when it starts, one after the other under the write lock | Nothing to forget. A vault that finds a newer database refuses to start |
| The table of retries is called `requests` | `attempts` | Visitors' requests for an account took the name |
| A vault whose clock is 2 seconds off is not ready | Not checked | Nothing relies on it. Who is alive is judged by the database's clock |
| Notifications are sent inside the transaction | Sent right after it | The code that announces changes already ran there. One that gets lost is made up for by the next look |
| Recovery kits were not mentioned | Kept in the catalogue, with the recovery key sealed by a key made from the signing key | Any vault can be asked for a new recovery key, and the one that leads hands the kits out |
| The balancer asks `/readyz`, which writes | It asks whether a write would be allowed, without waiting for a turn | One vault that froze while writing would have made all of them look unready for 10 seconds |
| Commands run in the vault's folder | In a temporary one | The folder belongs to the running vault |

Not done: cutting one vault off from the nodes only, a long nightly run of the random test, and the Helm chart.

## Other ways considered

| Option | Why not |
| --- | --- |
| **A hot standby**: the second vault waits for the claim instead of refusing to start | A real alternative, and far less work. It survives a crash in seconds. But all traffic moves at once, upgrades still interrupt, and the frozen vault problem stays, so steps 1 to 3 are needed anyway. It is the right place to stop if time runs out |
| Redis or etcd for locks | Another system to keep alive, when the catalogue is needed for every request already. A frozen holder is just as dangerous |
| Consensus (Raft) among vaults | It would replicate state that PostgreSQL already holds |
| `SERIALIZABLE` transactions | Every write touches the end of the ledger, so they would all conflict and retry |
| A lock on each piece of content, held during the upload | One idle database connection per upload, and the protection disappears silently if that connection drops |
| Fencing numbers on nodes | They stop old leaders, not a slow current one. Tags cover both |

## Evidence

Run on 18 December 2026 on one Windows laptop with 8 logical processors and PostgreSQL 18 in Docker Desktop. The
rates show how the options compare on this machine. They say nothing about a server.

**Ledger entries added by separate processes**, 5 seconds each, one run per row. A bare one-row commit managed 104
per second.

| Processes | Lock | Entries per second | Writes refused |
| --- | --- | --- | --- |
| 1 | none | 48 | 0% |
| 3 | none | 54 | 66% |
| 3 | yes, `REPEATABLE READ` | 50 | 66% |
| 1 | yes, `READ COMMITTED` | 85 | 0% |
| 3 | yes, `READ COMMITTED` | 118 | 0% |
| 6 | yes, `READ COMMITTED` | 88 | 0% |

The disk is the limit and varies: the two single-process rows do the same work at 48 and 85. The refusal column
is the result that matters. Without the lock the chain still stayed whole, because `seq` is a primary key and
the losers failed.

**Other checks**

| Question | Result |
| --- | --- |
| Leader killed, ten times: how long until its lock is free? | 9 to 45 ms |
| Leader silent on an open connection, timeout 3 s | Freed after 3.07 s. Its next statement fails, so it finds out |
| Writer silent inside a transaction, timeout 3 s | Freed after 3.02 s |
| Shared members beside one exclusive vault | Refused in both directions |
| Notification from a transaction that rolled back | Not delivered |
| Promoted standby | Timeline went from 1 to 2 at once, with the same system identifier |
| An older honest offer reaching a node second | `422 the checkpoint does not match the entries`. Since then changed to `409` |
| Write transactions per upload, three copies on five nodes | 9 |

Not tested: losing a whole machine or its network, PostgreSQL services that hide timelines (the check needs
`pg_walfile_name`), connection poolers, or anything at the size of a real archive. A pooler in transaction mode
would break the leader and membership connection, so that one must connect directly.
