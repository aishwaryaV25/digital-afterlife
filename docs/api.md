# API

The console uses nothing else. A machine-readable description is at `/api/openapi.json` on a running vault.

Sign in by sending an access key with each request. Browsers swap theirs, or an email address and a
password, for a cookie that scripts cannot read. Programs should use a key.

```sh
export VAULT=http://localhost:8400
export KEY=...   # printed by `afterlife init`, or shown once when an admin adds a person

# Add a file. The vault refuses it if it does not arrive with this SHA-256.
curl -H "Authorization: Bearer $KEY" "$VAULT/api/assets" \
  -F file=@letter.pdf -F title="Letter, 1911" -F policy=copies-3 \
  -F sha256="$(sha256sum letter.pdf | cut -d' ' -f1)"
# {"id": "k3x9-...", "version": 1, "sha256": "...", "recorded": true}

curl -H "Authorization: Bearer $KEY" "$VAULT/api/assets?q=letter"
curl -H "Authorization: Bearer $KEY" -OJ "$VAULT/api/assets/k3x9-.../versions/1/content"
```

`recorded` is false if too few nodes have the manifest and the ledger entry yet. The file is stored, but losing the
catalogue in the next few seconds could lose the record of it. Taking a right away answers with `recorded` too.

**Retrying.** Send a header such as `Idempotency-Key: 5f1c...` with each upload, new for each file. If the connection
breaks before the answer arrives, or the answer is 502, 503 or 504, send the same request again with the same key. If the
first one had worked, you get its result and no second asset, even from another vault or after a restart. The key is
remembered for 7 days. Using it for another file, or with other details, is refused with 422.

## Files

| | |
| --- | --- |
| `GET /api/assets?q=&sha256=&withdrawn=&mine=&limit=&offset=` | Search titles, descriptions, filenames and formats, or find exactly one content. `mine` leaves out what others own |
| `GET /api/assets?kind=&by=&added_from=&added_before=` | Narrow the same search down. `kind` is `photo`, `video`, `sound`, `document` or `table`, `by` the name of an owner, and the times need a time zone |
| `GET /api/owners` | The names of everyone whose files you can see |
| `POST /api/ask` | `{"question", "today", "groq"}` in, a filled-in search out. Only with `"groq": true` may the question go to Groq. It searches nothing itself. `reader` says whether the `model` or the `rules` read it |
| `POST /api/assets` | Add a file |
| `POST /api/assets/{id}/versions` | Add a version. Earlier ones stay as they were |
| `GET /api/assets/{id}` | Everything about an asset: versions, formats, where each copy is |
| `GET /api/assets/{id}/history` | Its ledger entries |
| `GET /api/assets/{id}/versions/{n}/content` | The original bytes. `X-Served-From` names the nodes |
| `GET /api/assets/{id}/versions/{n}/manifest` | The preservation manifest |
| `GET /api/assets/{id}/compare?old=&new=` | What changed between two versions |
| `GET /api/assets/{id}/report` | Preservation report, one HTML file |
| `GET /api/assets/{id}/capsule` | Capsule, a BagIt zip |
| `PUT`, `DELETE /api/assets/{id}/readers/{person}` | Share, stop sharing |
| `POST /api/assets/{id}/withdraw` | Delete the content, keep the record |

## Safety

| | |
| --- | --- |
| `POST /api/assets/{id}/versions/{n}/verify` | Fetch and hash every copy now |
| `POST /api/assets/{id}/versions/{n}/repair` | Repair now |
| `GET /api/overview`, `GET /api/nodes` | State of the vault and of each node. `missing` counts versions that a recovery has not found yet |
| `POST /api/nodes/check` | Run a whole round of checks and repairs (admin). `unanswered` counts copies that could not be asked about |
| `GET /api/placement` | Which node holds which piece, for the newest 1000 assets you can read |
| `GET /api/recovery` | Whether there is a recovery key, whether a new one waits to be confirmed, and which nodes hold the newest kit (admin) |
| `POST /api/recovery/key` | Make a recovery key. `key` in the answer is the only time it is shown, and `issued` is its public half. An earlier one works until this one is confirmed (admin) |
| `POST /api/recovery/key/confirm` | `{"recipient": "age1..."}` says that the key with this public half is safely kept, and retires the earlier one (admin). Work the public half out from the key itself, not from `waiting`, which may belong to a newer one |
| `GET /api/recovery/kit` | The newest kit, encrypted to the recovery key (admin). With `?recipient=age1...`, the one for a key that is not confirmed yet |
| `POST /api/nodes/{name}/drill` | Break something on purpose (admin, only if drills are allowed) |

## People

Only for admins, except where it says otherwise.

| | |
| --- | --- |
| `GET /api/me` | Who you are (everyone) |
| `GET /api/me/room` | How many bytes your files have, as `used`, and may have, as `room`. 0 is no limit (everyone) |
| `GET /api/me/login` | The email address you sign in with, or null (everyone) |
| `PUT /api/me/login` | Set your `email` and `password` (everyone). The `proof` is the password or access key you have now. Ends your other sessions |
| `POST /api/me/login/remove` | Delete both (everyone). Takes your access key as `key`, the only way in afterwards |
| `POST /api/session/password` | Sign a browser in with `email` and `password` (anyone). 429 after ten wrong tries for that address in 15 minutes |
| `POST /api/session/link` | Choose an `email` and a `password` with the `token` of a link from an admin (anyone who has it). `/api/session/link/look` says whose it is |
| `GET /api/people` | Everyone. Archivists get names only. `locked_out` means that a recovery left this person without any way in, and `passed_on_at` is when their files go to their people unless they sign in |
| `POST /api/people` | Add a person. Their access key is in the answer, and nowhere else |
| `PATCH /api/people/{id}` | `{"active": false}` suspends, `true` lets back in |
| `POST /api/people/{id}/key` | Give them a new access key. A password they chose goes on working |
| `POST /api/people/{id}/link` | A `token` that lets them choose a new password once, within 24 hours. The page for it is `/new-password#TOKEN` |
| `POST /api/requests` | Ask for an account with a `name`, a `note`, and if they like an `email` and a `password` (anyone, if the vault allows it). Returns a `key` that opens nothing yet, and a `code` to tell the request by |
| `GET /api/requests` | Who is waiting for an answer, each with their `code`. Anyone can give any name, so check the code with them |
| `POST /api/requests/{id}/approve` | Make the account, with a `role` and, if needed, another `name`. The key and the password start to work |
| `DELETE /api/requests/{id}` | Decline, and delete what they wrote |

## Passing files on

| | |
| --- | --- |
| `GET /api/plan` | Your plan, or null |
| `PUT /api/plan` | Make or replace it, and get the new `revision`. Needs the `revision` of the plan it replaces (null if there is none, otherwise 409), `silent_days` (30 to 1825), `grace_days` (7 to 180), `helpers` (people who may say that you are gone), `needed` (how many of them have to), and `gifts`, each with a `person`, an `asset` or null for everything, and `opens_on` as `YYYY-MM-DD` in UTC or null for when you are gone |
| `DELETE /api/plan?revision=` | Give it up. What was passed on stays shared |
| `POST /api/plan/here` | Say that you are still there. Signing in does so too. Using an access key directly does not, because a program may go on doing that for years |
| `POST /api/plan/told` | The note that a handover was stopped (`stopped_at`) has been read |
| `GET /api/trusted-by` | Who named you as someone who may say that they are gone |
| `PUT`, `DELETE /api/trusted-by/{person}` | Say that they are gone, take it back |
| `POST /api/plan/drill` | `{"days": 30}` lets that much time pass for your own plan (only if drills are allowed) |

## Software

| | |
| --- | --- |
| `GET /api/assets/{id}/versions/{n}/sbom` | Dependencies as a CycloneDX bill of materials |
| `GET /api/assets/{id}/versions/{n}/containerfile` | A recipe to rebuild the environment |
| `POST /api/assets/{id}/versions/{n}/rebuilds` | Ask for a rebuild |
| `GET /api/rebuilds/{id}` | Follow it, stage by stage |

## Ledger

| | |
| --- | --- |
| `GET /api/ledger` | Entries, newest first |
| `GET /api/ledger/checkpoint` | The newest signed tree head with its witnesses, and the keys to check them |
| `GET /api/ledger/{seq}/proof?size=` | Proof that an entry is in the tree, or in the tree as it was at an earlier size |
| `GET /api/ledger/consistency?since=` | Proof that an earlier tree is the beginning of this one |
| `POST /api/ledger/recheck` | Compare the whole history with what the nodes hold (admin) |
| `GET /api/stream` | Server-sent events that say which lists changed |

## Monitoring

| | |
| --- | --- |
| `GET /healthz` | `{"status": "ok"}` while the vault can read its catalogue. Needs no key |
| `GET /readyz` | Whether a balancer should send people to this vault. 503 while it is stopping or cannot write. Needs no key |
| `GET /api/vaults` | The vaults that share this archive, which of them leads, and which one answered. Empty if there is only one |
| `GET /metrics` | Numbers for Prometheus. Needs `AFTERLIFE_METRICS_TOKEN` as the bearer token, not an access key |
