from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tempfile
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
import yaml

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "kubernetes/apps/zitadel-lab/openbao"
ISSUER = "https://issuer.example.invalid"
AUTH = "auth/jwt-zitadel-lab"
APP = "zitadel-lab"
STORAGE = "zitadel-lab-storage"
PREFIX = "secret/data/identity/lab/zitadel/"
VOLUME = "secret/data/storage/lab/zitadel"


def request(port, path, body=None, token=None, expected=(200, 204), binary=False):
    headers = {"X-Vault-Token": token} if token else {}
    if body is not None and not isinstance(body, bytes):
        body = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    conn = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.request("GET" if body is None else "POST", "/v1/" + path, body, headers)
        response = conn.getresponse()
        payload = response.read()
        if response.status not in expected:
            raise RuntimeError(f"{path} returned {response.status}, expected {expected}")
        if binary:
            return payload
        if payload and response.status == 200:
            return json.loads(payload)
    finally:
        conn.close()


def wait_for(port, initialized, process, marker=None):
    for _ in range(400):
        if process.poll() is not None:
            raise RuntimeError("Disposable server exited")
        try:
            status = request(port, "sys/seal-status")
            if status["initialized"] == initialized and (not initialized or not status["sealed"]):
                if initialized and not request(port, "sys/health", expected=(200, 429, 503)):
                    time.sleep(0.1)
                    continue
                if not marker or request(port, PREFIX + "bootstrap", token=marker, expected=(200, 403, 500, 503)):
                    return
        except OSError:
            pass
        time.sleep(0.1)
    raise RuntimeError("Server did not reach expected state")


@contextmanager
def server(folder, seal, initialized):
    folder.mkdir(exist_ok=True)
    with socket.socket() as a, socket.socket() as b:
        a.bind(("127.0.0.1", 0))
        b.bind(("127.0.0.1", 0))
        port, peer = a.getsockname()[1], b.getsockname()[1]
    config = folder / "test.hcl"
    config_source = (ROOT / "kubernetes/platform/openbao/app/openbao.hcl").read_text()
    audit = config_source[config_source.index('audit "file" "operator"'):].split("\n}", 1)[0] + "\n}"
    config.write_text(f'''
{audit}
disable_mlock = true
api_addr = "http://127.0.0.1:{port}"
cluster_addr = "https://127.0.0.1:{peer}"
storage "raft" {{
  path = "{folder}"
  node_id = "rehearsal"
}}
listener "tcp" {{
  address = "127.0.0.1:{port}"
  cluster_address = "127.0.0.1:{peer}"
  tls_disable = true
}}
seal "static" {{
  current_key_id = "disposable"
  current_key = "env://TEST_SEAL"
}}
''')
    env = {"HOME": str(folder), "PATH": os.environ["PATH"], "TEST_SEAL": seal, "BAO_LOG_LEVEL": "error"}
    proc = subprocess.Popen([shutil.which("bao"), "server", "-config=" + str(config)], cwd=folder,
                            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_for(port, initialized, proc)
        yield port, proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def initialize(port, proc):
    data = request(port, "sys/init", {"recovery_shares": 1, "recovery_threshold": 1})
    wait_for(port, True, proc)
    devices = request(port, "sys/audit", token=data["root_token"])["data"]
    if set(devices) != {"operator/"} or devices["operator/"]["type"] != "file" or devices["operator/"]["options"] != {
        "file_path": "stdout", "log_raw": "false", "hmac_accessor": "true"
    }:
        raise RuntimeError("Expected only the redacted stdout audit device")
    return data["root_token"]


def configure(port, root, signing_key):
    public_key = signing_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    request(port, "sys/mounts/secret", {"type": "kv", "options": {"version": "2"}}, root)
    request(port, "sys/auth/jwt-zitadel-lab", {"type": "jwt"}, root)
    request(port, AUTH + "/config", {"bound_issuer": ISSUER, "jwt_validation_pubkeys": [public_key]}, root)
    for name, prefix in [(APP, ""), (STORAGE, "storage-")]:
        policy = (LAB / (prefix + "policy.hcl")).read_text()
        role = json.loads((LAB / (prefix + "role.json")).read_text())
        request(port, "sys/policies/acl/" + name, {"policy": policy}, root)
        request(port, AUTH + "/role/" + name, role, root)
    for path in [PREFIX + x for x in ("bootstrap", "backup-reader", "backup-writer")] + [VOLUME]:
        request(port, path, {"data": {"fixture": "before-snapshot"}}, root)


def verify(port, signing_key):
    identities = [(APP, "system:serviceaccount:zitadel-lab:zitadel-lab-reader", "openbao-zitadel-lab"),
                  (STORAGE, "system:serviceaccount:zitadel-lab-storage:volume-reader", "openbao-zitadel-lab-storage")]
    for role, subject, audience in identities:
        def login(sub, aud, expected):
            now = int(time.time())
            claims = {"iss": ISSUER, "sub": sub, "aud": aud, "iat": now, "exp": now + 120}
            signed = jwt.encode(claims, signing_key, algorithm="RS256")
            return request(port, AUTH + "/login", {"role": role, "jwt": signed}, expected=expected)

        login(subject + "-other", audience, (400, 403))
        login(subject, audience + "-other", (400, 403))
        token = login(subject, audience, (200,))["auth"]["client_token"]
        app_paths = [PREFIX + x for x in ("bootstrap", "backup-reader", "backup-writer")]
        allowed, denied = (app_paths, [VOLUME]) if role == APP else ([VOLUME], app_paths)
        for path in allowed:
            data = request(port, path, token=token)["data"]["data"]
            if data != {"fixture": "before-snapshot"}:
                raise RuntimeError("Snapshot marker differs")
            request(port, path, {"data": {"fixture": "wrong"}}, token, expected=(403,))
        for path in denied + ["secret/data/identity/stable/zitadel/bootstrap", PREFIX + "other",
                              "secret/metadata/identity/lab/zitadel"]:
            request(port, path, token=token, expected=(403,))
        request(port, "auth/token/revoke-self", {}, token)
        request(port, allowed[0], token=token, expected=(403,))


def main():
    release = yaml.safe_load((ROOT / "kubernetes/platform/openbao/app/helmrelease.yaml").read_text())
    tag = release["spec"]["values"]["controllers"]["openbao"]["containers"]["app"]["image"]["tag"]
    version = subprocess.check_output(["bao", "version"], text=True).split()[1]
    if version != "v" + tag.split("@")[0]:
        raise RuntimeError("Run the version pinned in the OpenBao workload")
    seal = secrets.token_hex(16)
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with tempfile.TemporaryDirectory() as work:
        source, target = Path(work) / "source", Path(work) / "target"
        with server(source, seal, False) as (port, proc):
            root = initialize(port, proc)
            configure(port, root, signing_key)
            verify(port, signing_key)
            print("Source role boundaries passed", flush=True)
            snapshot = request(port, "sys/storage/raft/snapshot", token=root, binary=True)
        with server(target, seal, False) as (port, proc):
            temporary_root = initialize(port, proc)
            request(port, "sys/storage/raft/snapshot", snapshot, temporary_root)
            wait_for(port, True, proc, root)
            verify(port, signing_key)
            print("Independent snapshot restore passed", flush=True)
        with server(target, seal, True) as (port, proc):
            verify(port, signing_key)
            print("Restart, automatic unseal and role boundaries passed")


if __name__ == "__main__":
    main()
