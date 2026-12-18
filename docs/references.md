# Sources and credits

Star counts are from 18 December 2026 and only show how widely something is used.

## Standards followed

| Standard | Used for |
| --- | --- |
| [RFC 9162](https://www.rfc-editor.org/rfc/rfc9162.html), Certificate Transparency 2.0 | Merkle tree, inclusion and consistency proofs |
| [C2SP](https://c2sp.org) `tlog-checkpoint`, `signed-note`, `tlog-cosignature` | Signed tree heads and witness signatures |
| [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785.html), JSON Canonicalization | Manifests and ledger entries (a subset: no floating-point numbers) |
| [RFC 8493](https://www.rfc-editor.org/rfc/rfc8493.html), BagIt | Capsules |
| [PRONOM](https://www.nationalarchives.gov.uk/PRONOM/), The National Archives | Format identifiers |
| [CycloneDX](https://cyclonedx.org) | Bill of materials for archived software |
| [NDSA Levels of Digital Preservation](https://www.ndsa.org/publications/levels-of-digital-preservation/) | Checklist for storage, integrity, security and metadata |

## Built in

| Project | Stars | Licence | Used for |
| --- | --- | --- | --- |
| [openpreserve/fido](https://github.com/openpreserve/fido) | 161 | Apache-2.0 | Identifying formats, with PRONOM signatures |
| [usnationalarchives/digital-preservation](https://github.com/usnationalarchives/digital-preservation) | 245 | CC0 | How likely a format is to become unreadable |
| [fastapi/fastapi](https://github.com/fastapi/fastapi) | 105,521 | MIT | API of the vault and the nodes |
| [pyca/cryptography](https://github.com/pyca/cryptography) | 7,884 | Apache-2.0 or BSD | Ed25519 signatures |
| [mui/base-ui](https://github.com/mui/base-ui) | 11,678 | MIT | Accessible dialogs, menus, tabs and tooltips |
| [TanStack/router](https://github.com/TanStack/router), [query](https://github.com/TanStack/query) | 15,469, 50,749 | MIT | Pages and data in the console |
| [phosphor-icons/react](https://github.com/phosphor-icons/react) | | MIT | Icons |
| [Omnibus-Type/Archivo](https://github.com/Omnibus-Type/Archivo) | 168 | OFL-1.1 | Text typeface |
| [eigilnikolajsen/commit-mono](https://github.com/eigilnikolajsen/commit-mono) | | OFL-1.1 | Typeface for digests and code |
| [paulmillr/noble-ed25519](https://github.com/paulmillr/noble-ed25519), [noble-hashes](https://github.com/paulmillr/noble-hashes) | | MIT | Checking signatures in the browser |
| [HypothesisWorks/hypothesis](https://github.com/HypothesisWorks/hypothesis) | 9,423 | MPL-2.0 | Property-based tests |
| [microsoft/playwright](https://github.com/microsoft/playwright), [dequelabs/axe-core](https://github.com/dequelabs/axe-core) | 102,816, 8,040 | Apache-2.0, MPL-2.0 | Browser and accessibility tests |
| [astanin/python-tabulate](https://github.com/astanin/python-tabulate) | | MIT | Dependency of the sample project, archived with it |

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

The project brief suggests Apache Tika or DROID for identifying formats. FIDO uses the same PRONOM signatures as DROID
and needs no Java.

The architecture diagram was made with Archify (Apache-2.0). Its source is
[`architecture.archify.json`](images/architecture.archify.json).
