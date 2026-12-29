"""Install the Helm chart into a throwaway Kubernetes cluster, and check what it promises there.

    python deploy/smoke_cluster.py

Needs Docker and only standard Python. The cluster is one container (k3s), removed when this is done.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import ssl
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from smoke import PORT, ROOT, Browser, until, upload

K3S = "rancher/k3s:v1.34.1-k3s1@sha256:5e0707cfd1239b358ef73f3254bc3eadc027dd30cd5ec6ca41e29e47652a1b8c"
HELM = "alpine/helm:4.3.3@sha256:7a67b35df96f2ebc295072d4748a82853224c8ea70eed5aaddc107482d0589ba"
CLUSTER = f"afterlife-cluster-{os.getpid()}"
IMAGES = {"vault": f"{CLUSTER}/vault", "node": f"{CLUSTER}/node"}
SPACE = "vault"


def run(*command: str, typed: str | None = None, fails: bool = False) -> str:
    result = subprocess.run(
        # Nothing typed means nothing, and not what the person running this types.
        command,
        cwd=ROOT,
        check=False,
        input=typed or "",
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if bool(result.returncode) is not fails:
        raise SystemExit(f"{' '.join(command)} said:\n{result.stdout[-3000:]}\n{result.stderr[-3000:]}")
    return result.stdout + (result.stderr if fails else "")


def kubectl(*args: str, typed: str | None = None) -> str:
    return run("docker", "exec", "-i", CLUSTER, "kubectl", "-n", SPACE, *args, typed=typed)


def in_vault(*command: str, typed: str | None = None) -> str:
    return kubectl("exec", "-i", "afterlife-0", "--", *command, typed=typed)


def helm(config: Path, *args: str, fails: bool = False) -> str:
    mounts = ("-v", f"{ROOT / 'deploy' / 'chart'}:/chart:ro", "-v", f"{config}:/kube:ro")
    return run(
        *(
            "docker",
            "run",
            "--rm",
            "--network",
            f"container:{CLUSTER}",
            *mounts,
            "-e",
            "KUBECONFIG=/kube/config",
        ),
        *(HELM, *args),
        fails=fails,
    )


CERTIFICATES = """
import datetime as d, json
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as s
from cryptography.hazmat.primitives.asymmetric import ec

def make(name, issuer=None, signer=None, host=None):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now, ours = d.datetime.now(d.UTC), (signer or key).public_key()
    draft = x509.CertificateBuilder(issuer or subject, subject, key.public_key(), x509.random_serial_number())
    draft = draft.not_valid_before(now - d.timedelta(hours=1)).not_valid_after(now + d.timedelta(days=1))
    draft = draft.add_extension(x509.BasicConstraints(host is None, None), True)
    draft = draft.add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
    draft = draft.add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ours), False)
    if host:
        draft = draft.add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), False)
    else:
        usage = dict.fromkeys(["digital_signature", "content_commitment", "key_encipherment", "key_agreement",
            "data_encipherment", "encipher_only", "decipher_only"], False)
        draft = draft.add_extension(x509.KeyUsage(key_cert_sign=True, crl_sign=True, **usage), True)
    made = draft.sign(signer or key, hashes.SHA256())
    secret = key.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()).decode()
    return made, key, {"crt": made.public_bytes(s.Encoding.PEM).decode(), "key": secret}

root, root_key, shown = make("Only for this test")
_, _, site = make("The vault", root.subject, root_key, "localhost")
print(json.dumps({"root": shown["crt"], **site}))
"""


def ready(name: str) -> None:
    kubectl("rollout", "status", f"statefulset/{name}", "--timeout=180s")


def main(config: Path) -> None:
    for target, image in IMAGES.items():
        run(
            "docker", "build", "-q", "-f", "deploy/Dockerfile", "--target", target, "-t", f"{image}:test", "."
        )
    run(
        *(
            "docker",
            "run",
            "--detach",
            "--privileged",
            "--name",
            CLUSTER,
            "--tmpfs",
            "/run",
            "--tmpfs",
            "/var/run",
        ),
        *("-p", f"127.0.0.1:{PORT}:443", K3S, "server", "--disable=metrics-server"),
    )
    until(
        "the cluster is up",
        lambda: "serviceaccount/default" in quietly("get", "sa", "default", "-o", "name"),
        180,
    )
    images = [f"{image}:test" for image in IMAGES.values()]
    with subprocess.Popen(["docker", "save", *images], stdout=subprocess.PIPE) as saved:
        subprocess.run(
            ["docker", "exec", "-i", CLUSTER, "ctr", "images", "import", "-"],
            check=True,
            stdin=saved.stdout,
            stdout=subprocess.DEVNULL,
        )
    (config / "config").write_text(
        run("docker", "exec", CLUSTER, "cat", "/etc/rancher/k3s/k3s.yaml"), encoding="utf-8"
    )
    run("docker", "exec", CLUSTER, "kubectl", "create", "namespace", SPACE)
    # The cluster itself refuses anything that asks for more rights than it needs.
    strict = "pod-security.kubernetes.io/enforce=restricted"
    run("docker", "exec", CLUSTER, "kubectl", "label", "namespace", SPACE, strict)
    made = json.loads(run("docker", "run", "--rm", f"{IMAGES['vault']}:test", "python", "-c", CERTIFICATES))
    certificate = {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "kubernetes.io/tls",
        "metadata": {"name": "afterlife-tls"},
        "stringData": {"tls.crt": made["crt"], "tls.key": made["key"]},
    }
    kubectl("apply", "-f", "-", typed=json.dumps(certificate))
    # With everything in it that could go wrong on its way through YAML, JSON and a shell.
    token = secrets.token_urlsafe(24) + "\"\\$(HOME) 'x'"
    kubectl("create", "secret", "generic", "only-for-prometheus", f"--from-literal=token={token}")

    chosen = {
        "images.vault": IMAGES["vault"],
        "images.node": IMAGES["node"],
        "images.tag": "test",
        "images.pullPolicy": "Never",
        "ingress.enabled": "true",
        "ingress.host": "localhost",
        "metrics.enabled": "true",
        "metrics.tokenSecret": "only-for-prometheus",
        "node.size": "1Gi",
        "vault.size": "1Gi",
        "vault.env.AFTERLIFE_TICK_SECONDS": "2",
    }
    install = ["upgrade", "--install", "afterlife", "/chart", "-n", SPACE]
    install += [
        part
        for key, value in chosen.items()
        for part in ("--set-string" if ".env." in key else "--set", f"{key}={value}")
    ]

    helm(config, *install, "--set", "paused=true")
    for number in range(1, 6):
        ready(f"afterlife--node-{number}")
    ready("afterlife")
    access, paper = re.findall(
        r"^  (dap_\S+|AGE-SECRET-KEY-PQ-1\S+)\s*$", in_vault("afterlife", "init", "Ada"), re.M
    )
    assert "counts from now on" in in_vault("afterlife", "recovery-key", "--confirm", typed=f"{paper}\n")
    kept = node_secrets()
    assert len(set(kept.values())) == 5
    helm(config, *install)
    ready("afterlife")
    assert node_secrets() == kept
    print(
        "  ok  installed under the strictest rules, and a second install kept the nodes' secrets", flush=True
    )

    # Only the certificate that was handed in is trusted, and not the one that Traefik makes up without it.
    ask = Browser(f"https://localhost:{PORT}", ssl.create_default_context(cadata=made["root"]))
    until("people can sign in", lambda: ask("POST", "/api/session", {"key": access})["name"] == "Ada", 120)
    letter = secrets.token_bytes(3_000_000)
    asset = upload(ask, letter)

    def safe() -> bool:
        return ask("GET", "/api/overview")["states"]["safe"] == 1

    def letter_is_there() -> bool:
        content, _ = ask("GET", f"/api/assets/{asset}/versions/1/content")
        return content == letter

    until("the letter is safe", safe)
    assert letter_is_there()

    def reaches(pod: str, host: str, port: int) -> bool:
        code = f"import socket; socket.create_connection(({host!r}, {port}), 4)"
        tried = subprocess.run(
            ["docker", "exec", CLUSTER, "kubectl", "-n", SPACE, "exec", pod, "--", "python", "-c", code],
            check=False,
            capture_output=True,
        )
        return tried.returncode == 0

    # Someone else's program in the same cluster, which nothing keeps from trying.
    stranger = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": "stranger"},
        "spec": {
            "terminationGracePeriodSeconds": 0,
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": 10001,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [
                {
                    "name": "stranger",
                    "image": f"{IMAGES['vault']}:test",
                    "imagePullPolicy": "Never",
                    "command": ["sleep", "infinity"],
                    "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}},
                }
            ],
        },
    }
    kubectl("apply", "-f", "-", typed=json.dumps(stranger))
    kubectl("wait", "--for=condition=Ready", "pod/stranger", "--timeout=60s")

    # By address, so that a name which cannot be looked up does not pass for a closed door.
    places = json.loads(kubectl("get", "services", "-o", "json"))["items"]
    at = {place["metadata"]["name"]: place["spec"]["clusterIP"] for place in places}
    assert reaches("afterlife-0", at["afterlife--node-2"], 8500)
    assert not reaches("afterlife-0", "1.1.1.1", 443)
    assert not reaches("afterlife--node-1-0", at["afterlife--node-2"], 8500)
    assert not reaches("afterlife--node-1-0", at["afterlife"], 80)
    assert not reaches("afterlife--node-1-0", "1.1.1.1", 443)
    assert reaches("stranger", at["afterlife"], 80), "or the next line would prove nothing"
    assert not reaches("stranger", at["afterlife--node-2"], 8500)
    print("  ok  the vault reaches its nodes and nothing else, and nobody else reaches them", flush=True)

    for number in (1, 2):
        kubectl("scale", f"statefulset/afterlife--node-{number}", "--replicas=0")
    until("two nodes are gone", lambda: ask("GET", "/api/overview")["nodes_up"] == 3)
    assert letter_is_there()
    for number in (1, 2):
        kubectl("scale", f"statefulset/afterlife--node-{number}", "--replicas=1")
    until("they came back with what they had", lambda: ask("GET", "/api/overview")["nodes_up"] == 5, 120)
    until("the letter is safe again", safe)
    until("every node has the recovery kit", lambda: len(ask("GET", "/api/recovery")["nodes"]) == 5)

    # The disk of the vault is destroyed, with the catalogue on it.
    helm(config, *install, "--set", "paused=true")
    kubectl("scale", "statefulset/afterlife", "--replicas=0")
    kubectl("wait", "--for=delete", "pod/afterlife-0", "--timeout=60s")
    kubectl("delete", "pvc", "data-afterlife-0")
    kubectl("scale", "statefulset/afterlife", "--replicas=1")
    ready("afterlife")
    assert "Everyone can sign in with the key they had" in in_vault(
        "afterlife", "recover", typed=f"{paper}\n"
    )
    helm(config, *install)
    ready("afterlife")
    until(
        "Ada can sign in as before",
        lambda: ask("POST", "/api/session", {"key": access})["name"] == "Ada",
        120,
    )
    assert letter_is_there()
    print("  ok  the key on paper brought the vault back after its disk was destroyed", flush=True)

    helm(config, "uninstall", "afterlife", "-n", SPACE)
    assert node_secrets() == kept
    assert kubectl("get", "pvc", "-o", "name").count("data-afterlife--node-") == 5
    print("  ok  uninstalling leaves the nodes' disks and secrets", flush=True)


def quietly(*args: str) -> str:
    """For questions that the cluster cannot answer yet."""
    command = ["docker", "exec", CLUSTER, "kubectl", *args]
    return subprocess.run(command, check=False, capture_output=True, text=True).stdout


def node_secrets() -> dict[str, Any]:
    return json.loads(kubectl("get", "secret", "afterlife-nodes", "-o", "json"))["data"]


if __name__ == "__main__":
    try:
        with tempfile.TemporaryDirectory(prefix="afterlife-") as folder:
            main(Path(folder))
        print("The chart keeps its promises")
    except BaseException:
        print(quietly("get", "pods,events", "-A")[-6000:], file=sys.stderr)
        print(quietly("logs", "-n", SPACE, "afterlife-0", "--tail=40"), file=sys.stderr)
        raise
    finally:
        # Its anonymous volumes go with it.
        subprocess.run(["docker", "rm", "--force", "--volumes", CLUSTER], check=False, capture_output=True)
        subprocess.run(
            ["docker", "rmi", *(f"{image}:test" for image in IMAGES.values())],
            check=False,
            capture_output=True,
        )
