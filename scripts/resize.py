import json
import os
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path


def check(plan, node):
    address = f'hcloud_server.control_plane["{node}"]'
    changes = [r for r in plan["resource_changes"] if r["change"]["actions"] != ["no-op"] and r["mode"] == "managed"]
    for resource in changes + plan.get("resource_drift", []):
        if "change" not in resource:
            raise ValueError("Missing change details")
        delta = resource["change"]
        before = delta.get("before") or {}
        after = delta.get("after") or {}
        fields = sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))
        category = "drift" if resource in plan.get("resource_drift", []) else "planned"
        print(category, resource["address"], delta["actions"], fields, flush=True)
    if len(changes) != 1 or changes[0]["address"] != address or plan.get("resource_drift"):
        raise ValueError("Unexpected drift or resource selection")
    change = changes[0]["change"]
    before, after = change["before"], change["after"]
    if change["actions"] != ["update"] or changes[0].get("previous_address"):
        raise ValueError("Expected an in-place update")
    if before["name"] != node or before["server_type"] != "cx23" or after["keep_disk"] is not True:
        raise ValueError("Unexpected source or disk settings")
    if after != dict(before, server_type="cpx32", keep_disk=True):
        raise ValueError("Unexpected attribute change")
    if any(v is not False and v != [] and v != {} for v in change.get("after_unknown", {}).values()):
        raise ValueError("Unknown attributes")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(url, headers, body=None):
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data, headers)
    with urllib.request.build_opener(NoRedirect).open(req, timeout=15) as response:
        return json.load(response)


def credentials():
    base = os.environ["OPENBAO_ADDR"]
    if not base.startswith("https://"):
        raise ValueError("Require TLS")
    url = os.environ.pop("ACTIONS_ID_TOKEN_REQUEST_URL")
    bearer = os.environ.pop("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    jwt = request(url + "&audience=unfold-resize", {"Authorization": "Bearer " + bearer})["value"]
    auth = request(base + "/v1/auth/unfold-resize/login", {"Content-Type": "application/json"}, {"role": "resize", "jwt": jwt})

    def read(path):
        return request(base + "/v1/secret/data/" + path, {"X-Vault-Token": auth["auth"]["client_token"]})["data"]["data"]

    settings = read("unfold-cluster/vars")
    for key in ("ADMIN_CIDRS", "ADMIN_SSH_PUBLIC_KEY", "STATE_BUCKET", "STATE_REGION", "STATE_ENDPOINT"):
        os.environ["TF_VAR_" + key.lower() if key.startswith("ADMIN_") else key] = settings[key]
    state = read("unfold-cluster/tofu-state")
    return dict(HCLOUD_TOKEN=read("hetzner/unfold-tofu")["HCLOUD_TOKEN"],
                AWS_ACCESS_KEY_ID=state["STATE_S3_ACCESS_KEY"],
                AWS_SECRET_ACCESS_KEY=state["STATE_S3_SECRET_KEY"],
                TF_VAR_state_passphrase=state["STATE_PASSPHRASE"],
                RESIZE_KMS=read("unfold-cluster/disk-kms")["master_key"])


def run(*args, data=None):
    return subprocess.run(args, input=data, capture_output=True, check=True).stdout


def resize():
    node = os.environ["NODE"]
    digest = os.environ["DIGEST"]
    if not re.fullmatch("unfold-cp-[123]", node) or not re.fullmatch("([a-f0-9]{64})?", digest):
        raise ValueError("Invalid input")
    secrets = credentials()
    for name in ("STATE_ENDPOINT", "STATE_BUCKET", "STATE_REGION", "TF_VAR_admin_cidrs", "TF_VAR_admin_ssh_public_key"):
        if not os.environ.get(name):
            raise ValueError("Missing " + name)
    endpoint = os.environ["STATE_ENDPOINT"]
    if endpoint != "https://s3-offsite.webgrip.dev":
        raise ValueError("Unexpected state endpoint")
    os.chdir("infra")
    os.environ.update(secrets, TF_INPUT="0", UNFOLD_TAILNET_MINT="read-only",
                      OPENBAO_KV=str(Path("../scripts/resize-kms.sh").resolve()))
    with tempfile.TemporaryDirectory() as work:
        os.environ["TF_DATA_DIR"] = work + "/data"
        plan = work + "/plan"
        run("tofu", "init", "-lockfile=readonly", "-backend-config=bucket=" + os.environ["STATE_BUCKET"],
            "-backend-config=region=" + os.environ["STATE_REGION"], f'-backend-config=endpoints={{s3="{endpoint}"}}')
        run("tofu", "plan", f'-target=hcloud_server.control_plane["{node}"]', "-out=" + plan)
        check(json.loads(run("tofu", "show", "-json", plan)), node)
        actual = run("../scripts/plan-digest.sh", data=run("tofu", "show", "-no-color", plan)).decode().strip()
        print(f"{node} in-place cx23 to cpx32, keep disk, digest {actual}", flush=True)
        if digest:
            if digest != actual:
                raise ValueError("Plan changed")
            run("tofu", "apply", plan)


if __name__ == "__main__":
    try:
        resize()
    except subprocess.CalledProcessError as error:
        raise SystemExit("Failed command: " + error.cmd[0] + " " + error.cmd[1]) from None
