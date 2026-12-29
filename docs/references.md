# Sources and credits

Star counts are from 18 and 19 December 2026 and only show how widely something is used.

## Standards followed

| Standard | Used for |
| --- | --- |
| [RFC 9162](https://www.rfc-editor.org/rfc/rfc9162.html), Certificate Transparency 2.0 | Merkle tree, inclusion and consistency proofs |
| [C2SP](https://c2sp.org) `tlog-checkpoint`, `signed-note`, `tlog-cosignature` | Signed tree heads and witness signatures |
| [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785.html), JSON Canonicalization | Manifests and ledger entries (a subset: no floating-point numbers) |
| [RFC 8493](https://www.rfc-editor.org/rfc/rfc8493.html), BagIt | Capsules |
| [PRONOM](https://www.nationalarchives.gov.uk/PRONOM/), The National Archives | Format identifiers |
| [CycloneDX](https://cyclonedx.org) | Bill of materials for archived software |
| [age](https://age-encryption.org/v1), file encryption | Recovery kits |
| [NDSA Levels of Digital Preservation](https://www.ndsa.org/publications/levels-of-digital-preservation/) | Checklist for storage, integrity, security and metadata |

## Built in

| Project | Stars | Licence | Used for |
| --- | --- | --- | --- |
| [openpreserve/fido](https://github.com/openpreserve/fido) | 161 | Apache-2.0 | Identifying formats, with PRONOM signatures |
| [usnationalarchives/digital-preservation](https://github.com/usnationalarchives/digital-preservation) | 245 | CC0 | How likely a format is to become unreadable |
| [fastapi/fastapi](https://github.com/fastapi/fastapi) | 105,521 | MIT | API of the vault and the nodes |
| [pyca/cryptography](https://github.com/pyca/cryptography) | 7,884 | Apache-2.0 or BSD | Signatures, the encryption of files, and ML-KEM with X25519 for recovery kits |
| [mui/base-ui](https://github.com/mui/base-ui) | 11,678 | MIT | Accessible dialogs, menus, tabs and tooltips |
| [TanStack/router](https://github.com/TanStack/router), [query](https://github.com/TanStack/query) | 15,469, 50,749 | MIT | Pages and data in the console |
| [phosphor-icons/react](https://github.com/phosphor-icons/react) | | MIT | Icons |
| [mrdoob/three.js](https://github.com/mrdoob/three.js) | | MIT | The 3D picture on the front page |
| [Omnibus-Type/Archivo](https://github.com/Omnibus-Type/Archivo) | 168 | OFL-1.1 | Text typeface |
| [eigilnikolajsen/commit-mono](https://github.com/eigilnikolajsen/commit-mono) | | OFL-1.1 | Typeface for digests and code |
| [paulmillr/noble-ed25519](https://github.com/paulmillr/noble-ed25519), [noble-hashes](https://github.com/paulmillr/noble-hashes) | | MIT | Checking signatures in the browser |
| [FiloSottile/age](https://github.com/FiloSottile/age), through [pyrage](https://github.com/woodruffw/pyrage) and [typage](https://github.com/FiloSottile/typage) | 24,972, 97, 516 | BSD-3-Clause, MIT, BSD-3-Clause | Encrypting recovery kits, and opening them in the browser |
| [mozilla/pdf.js](https://github.com/mozilla/pdf.js) | 54,299 | Apache-2.0 | Showing PDF files without giving them to the browser |
| [prometheus/client_python](https://github.com/prometheus/client_python) | 4,395 | Apache-2.0 | The vault's numbers for monitoring |
| [HypothesisWorks/hypothesis](https://github.com/HypothesisWorks/hypothesis) | 9,423 | MPL-2.0 | Property-based tests |
| [microsoft/playwright](https://github.com/microsoft/playwright), [dequelabs/axe-core](https://github.com/dequelabs/axe-core) | 102,816, 8,040 | Apache-2.0, MPL-2.0 | Browser and accessibility tests |
| [astanin/python-tabulate](https://github.com/astanin/python-tabulate) | | MIT | Dependency of the sample project, archived with it |

## Run beside it

None of these is part of this repository. The setup files name exact versions of them, and Docker fetches those.

| Project | Stars | Licence | Used for |
| --- | --- | --- | --- |
| [caddyserver/caddy](https://github.com/caddyserver/caddy) | 80,219 | Apache-2.0 | HTTPS |
| [prometheus/prometheus](https://github.com/prometheus/prometheus), [alertmanager](https://github.com/prometheus/alertmanager) | 68,427, 8,752 | Apache-2.0 | Measuring, and telling someone |
| [grafana/grafana](https://github.com/grafana/grafana) | 78,608 | AGPL-3.0 | The dashboard |
| [helm/helm](https://github.com/helm/helm), [k3s-io/k3s](https://github.com/k3s-io/k3s) | 30,796, 34,743 | Apache-2.0 | Installing in Kubernetes, and a small cluster to test that |
| [anchore/grype](https://github.com/anchore/grype) | 13,492 | Apache-2.0 | Searching images for known holes |
| [yannh/kubeconform](https://github.com/yannh/kubeconform), [rhysd/actionlint](https://github.com/rhysd/actionlint) | 3,288, 4,495 | Apache-2.0, MIT | Checking the chart and the workflows |

## Learned from, not copied

| Project | Stars | What it taught |
| --- | --- | --- |
| [sigstore/rekor](https://github.com/sigstore/rekor), [google/trillian](https://github.com/google/trillian), [transparency-dev/tessera](https://github.com/transparency-dev/tessera) | 1,252, 3,770, 273 | Witnessed logs, and why a hash chain on its own is not evidence |
| [artefactual/archivematica](https://github.com/artefactual/archivematica) | 535 | What archives record about a file. AGPL, so nothing was taken from it |
| [lockss](https://github.com/lockss) | 72 | Many independent copies that check each other |
| [OCFL/spec](https://github.com/OCFL/spec), [LibraryOfCongress/bagit-python](https://github.com/LibraryOfCongress/bagit-python) | 71, 280 | Layouts that can be read without the software that wrote them |
| [tahoe-lafs/zfec](https://github.com/tahoe-lafs/zfec) | 428 | Erasure coding. GPL, so the code here was written from the mathematics instead |
| [seaweedfs/seaweedfs](https://github.com/seaweedfs/seaweedfs), [garage](https://garagehq.deuxfleurs.fr) | 36,661, 5,053 | Placement across zones |
| [jupyterhub/repo2docker](https://github.com/jupyterhub/repo2docker), [anchore/syft](https://github.com/anchore/syft) | 1,741, 10,091 | Reading a project's environment from its own files |
| [Shopify/toxiproxy](https://github.com/Shopify/toxiproxy) | 12,614 | Breaking things on purpose, in tests |
| [shadcn-ui/ui](https://github.com/shadcn-ui/ui), [satnaing/shadcn-admin](https://github.com/satnaing/shadcn-admin) | 130,939, 17,376 | How good admin consoles are laid out. The look here is its own |

Cards for locked files follow [SLIP-39](https://github.com/satoshilabs/slips/blob/master/slip-0039.md) by SatoshiLabs. Its
list of 1024 words is used as published (MIT), and
[python-shamir-mnemonic](https://github.com/trezor/python-shamir-mnemonic) made the cards that the tests compare with.

The project brief suggests Apache Tika or DROID for identifying formats. FIDO uses the same PRONOM signatures as DROID
and needs no Java.

The architecture diagram was made with Archify (Apache-2.0). Its source is
[`architecture.archify.json`](images/architecture.archify.json).
