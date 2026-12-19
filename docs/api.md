# API

The console uses nothing else. A machine-readable description is at `/api/openapi.json` on a running vault.

Sign in by sending an access key with each request. Browsers swap theirs for a cookie that scripts cannot read.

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
catalogue in the next few seconds could lose the record of it.

**Retrying is not safe yet.** If the connection breaks before the answer arrives, look for the file before sending it
again. A second upload of a new file makes a second asset.

## Files

| | |
| --- | --- |
| `GET /api/assets?q=&withdrawn=&limit=&offset=` | Search titles, descriptions, filenames and formats |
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
| `GET /api/overview`, `GET /api/nodes` | State of the vault and of each node |
| `POST /api/nodes/check` | Run a whole round of checks and repairs (admin). `unanswered` counts copies that could not be asked about |
| `POST /api/nodes/{name}/drill` | Break something on purpose (admin, only if drills are allowed) |

## Software

| | |
| --- | --- |
| `GET /api/assets/{id}/versions/{n}/sbom` | Dependencies as a CycloneDX bill of materials |
| `GET /api/assets/{id}/versions/{n}/containerfile` | A recipe to rebuild the environment |
| `POST /api/assets/{id}/versions/{n}/rebuilds` | Ask for a rebuild |
| `GET /api/rebuilds/{id}` | Follow it, stage by stage |

## Accounts

| | |
| --- | --- |
| `GET /api/people`, `POST /api/people` | Everyone with an account, add someone (admin) |
| `POST /api/people/{id}/key`, `PATCH /api/people/{id}` | Replace a key, suspend or restore (admin) |
| `POST /api/requests` | Ask for an account with a `name` and a `note`. No sign-in needed, if the vault allows it. Returns a key that opens nothing yet |
| `GET /api/requests` | Who is waiting (admin) |
| `POST /api/requests/{id}/approve` | Make the account, with a `role` and, if needed, another `name`. The key starts to work (admin) |
| `DELETE /api/requests/{id}` | Decline, and delete what they wrote (admin) |

## Ledger

| | |
| --- | --- |
| `GET /api/ledger` | Entries, newest first |
| `GET /api/ledger/checkpoint` | The newest signed tree head with its witnesses, and the keys to check them |
| `GET /api/ledger/{seq}/proof?size=` | Proof that an entry is in the tree, or in the tree as it was at an earlier size |
| `GET /api/ledger/consistency?since=` | Proof that an earlier tree is the beginning of this one |
| `POST /api/ledger/recheck` | Compare the whole history with what the nodes hold (admin) |
| `GET /api/stream` | Server-sent events that say which lists changed |
