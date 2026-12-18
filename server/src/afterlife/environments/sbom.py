"""Export the captured package inventory as a reproducible CycloneDX 1.6 BOM."""

from __future__ import annotations

import hashlib
import uuid

from afterlife.core.canonical import encode


def cyclonedx(environment: dict, *, name: str, version: str, sha256: str) -> dict:
    identity = hashlib.sha256(encode([environment, name, version, sha256])).hexdigest()
    serial = uuid.uuid5(uuid.NAMESPACE_URL, "urn:afterlife:sbom:" + identity)
    components = []
    for index, dep in enumerate(sorted(environment["dependencies"], key=encode), 1):
        component = {"type": "library", "bom-ref": f"dep-{index}", "name": dep["name"], "purl": dep["purl"]}
        if dep.get("pinned") and dep.get("version"):
            component["version"] = dep["version"]
        if hashes := dep.get("sha256"):
            component["hashes"] = [{"alg": "SHA-256", "content": h} for h in sorted(set(hashes))]
        components.append(component)
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "version": 1,
        "serialNumber": serial.urn,
        "metadata": {
            "component": {
                "type": "application",
                "bom-ref": "project",
                "name": name,
                "version": version,
                "hashes": [{"alg": "SHA-256", "content": sha256}],
            }
        },
        "components": components,
    }
