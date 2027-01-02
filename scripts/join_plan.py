import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from hub_plan import IP, NODE, SERVER
from resize import admin_inputs, credentials, request, run, unknown, vip_observation


FIREWALL = "hcloud_firewall.disk_kms"
MACHINE = f'talos_machine_configuration_apply.worker["{NODE}"]'
REINSTALL = f'terraform_data.disk_encryption_reinstall["{NODE}"]'
TAILNET = f'terraform_data.worker_tailnet_key["{NODE}"]'


def encrypted_nodes(resources):
    if any(key in resources for key in (MACHINE, REINSTALL, TAILNET)):
        raise ValueError("Worker bootstrap already started")
    names = [NODE]
    for address, values in resources.items():
        match = re.fullmatch(r'terraform_data\.disk_encryption_reinstall\["([^"]+)"\]', address)
        if match:
            enabled, = values["triggers_replace"]
            if not isinstance(enabled, bool):
                raise ValueError("Unknown disk state")
            if enabled:
                names.append(match[1])
    return sorted(names)


def firewall(delta, ip):
    old, new = delta["before"], delta["after"]
    if unknown(delta.get("after_unknown", {})) or old != dict(new, rule=old["rule"]):
        raise ValueError("Unknown or unrelated firewall changes")
    before, = old["rule"]
    after, = new["rule"]
    added = str(ipaddress.IPv4Address(ip)) + "/32"
    sources = set(before["source_ips"])
    if (old["name"] != "unfold-disk-kms" or before["direction"] != "in" or before["port"] != "4050"
            or before["protocol"] != "tcp" or before != dict(after, source_ips=before["source_ips"])
            or not sources or added in sources or sorted(after["source_ips"]) != sorted(sources | {added})):
        raise ValueError("Review KMS rule")
    print("Only KMS difference: add second worker IPv4 /32 on inbound TCP 4050", flush=True)


def check(plan, ip):
    controls = {f'hcloud_server.control_plane["unfold-cp-{i}"]' for i in (1, 2, 3)}
    for entry in plan.get("resource_drift", []):
        if entry["address"] not in controls or not vip_observation(entry, entry["address"]):
            print("Drift", entry["address"], flush=True)
            raise ValueError("Review resource drift")
    changes = [r for r in plan["resource_changes"] if r["mode"] == "managed" and r["change"]["actions"] != ["no-op"]]
    for r in changes:
        print("Planned", r["address"], r["change"]["actions"], flush=True)
    expected = {FIREWALL, MACHINE, REINSTALL, TAILNET}
    if len(changes) != len(expected) or {r["address"] for r in changes} != expected:
        raise ValueError("Unexpected bootstrap scope")
    for r in changes:
        address, delta = r["address"], r["change"]
        if r.get("previous_address") or delta.get("importing"):
            raise ValueError("Unexpected move or import")
        if address == FIREWALL:
            if delta["actions"] != ["update"]:
                raise ValueError("Unexpected firewall action")
            firewall(delta, ip)
        elif delta["actions"] != ["create"] or delta["before"] is not None:
            raise ValueError("Existing resource change")
        elif address == REINSTALL and delta["after"]["triggers_replace"] != [True]:
            raise ValueError("First installation must be encrypted")
        elif address == MACHINE and any(delta["after"][k] != ip for k in ("node", "endpoint")):
            raise ValueError("Unexpected machine target")


def verify_server(resources):
    node = resources[SERVER]
    if node["name"] != NODE or node["server_type"] != "cpx32" or node["location"] != "fsn1":
        raise ValueError("Unexpected state target")
    live = request("https://api.hetzner.cloud/v1/servers/" + str(int(node["id"])),
                   {"Authorization": "Bearer " + os.environ["HCLOUD_TOKEN"]})["server"]
    if (live["name"] != NODE or live["server_type"]["name"] != "cpx32" or live["status"] != "running"
            or live["public_net"]["ipv4"]["ip"] != node["ipv4_address"]
            or [net["ip"] for net in live["private_net"]] != [IP]
            or not live["protection"]["delete"] or not live["protection"]["rebuild"]):
        raise ValueError("Provider and state mismatch")
    print("Verified protected CPX32 with matching addresses", flush=True)
    return node["ipv4_address"]


def main():
    secrets = credentials("hub")
    endpoint = os.environ["STATE_ENDPOINT"]
    if endpoint != "https://s3-offsite.webgrip.dev":
        raise ValueError("Unexpected state endpoint")
    os.chdir("infra")
    os.environ.update(secrets, TF_INPUT="0", UNFOLD_TAILNET_MINT="read-only", TF_VAR_talos_snapshot_required="true",
                      OPENBAO_KV=str(Path("../scripts/resize-kms.sh").resolve()))
    with tempfile.TemporaryDirectory() as work:
        os.environ["TF_DATA_DIR"] = work + "/data"
        plan = work + "/plan"
        run("tofu", "init", "-lockfile=readonly", "-backend-config=bucket=" + os.environ["STATE_BUCKET"],
            "-backend-config=region=" + os.environ["STATE_REGION"], f'-backend-config=endpoints={{s3="{endpoint}"}}')
        state = json.loads(run("tofu", "show", "-json"))
        os.environ.update(admin_inputs(state))
        resources = {r["address"]: r["values"] for r in state["values"]["root_module"]["resources"]}
        ip = verify_server(resources)
        os.environ["TF_VAR_disk_encryption_nodes"] = json.dumps(encrypted_nodes(resources))
        run("tofu", "plan", "-target=" + FIREWALL, "-target=" + MACHINE, "-out=" + plan)
        check(json.loads(run("tofu", "show", "-json", plan)), ip)
        digest = run("../scripts/plan-digest.sh", data=run("tofu", "show", "-no-color", plan)).decode().strip()
        print("Encrypted first installation requested. Read-only worker plan digest", digest)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        print("Failed command", *error.cmd[:2], flush=True)
        for word in ("snapshot", "failed to read", "failed to lock", "ssh", "invalid value", "unauthorized",
                     "timeout", "missing", "no available", "not found", "permission denied", "connection refused",
                     "inconsistent", "precondition", "postcondition", "invalid index", "cycle", "sensitive"):
            if word in error.stderr.decode(errors="replace").lower():
                print("Error category", word)
        raise SystemExit(1) from None
