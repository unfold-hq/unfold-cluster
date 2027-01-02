import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from hub_plan import IP, NODE, SERVER
from resize import admin_inputs, credentials, request, run, unknown, vip_observation


FIREWALL = "hcloud_firewall.disk_kms"
NODES = "hcloud_firewall.nodes"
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


def node_servers(resources):
    firewall_id = int(resources[NODES]["id"])
    return {int(values["id"]) for address, values in resources.items()
            if address.startswith(("hcloud_server.control_plane[", "hcloud_server.worker["))
            and firewall_id in values["firewall_ids"]}


def membership_observation(entry, tracked):
    if entry["address"] != NODES or entry["change"]["actions"] != ["update"]:
        return False
    delta = entry["change"]
    before, after = delta["before"], delta["after"]
    if before != dict(after, apply_to=before["apply_to"]):
        return False
    if any(target.get("label_selector") or not target.get("server") for target in before["apply_to"] + after["apply_to"]):
        return False
    old, new = ({target["server"] for target in side["apply_to"]} for side in (before, after))
    if not tracked or not tracked <= new:
        return False
    print("Nodes firewall covers all", len(tracked), "tracked servers. Newly observed", len(new - old),
          "no longer observed", len(old - new), flush=True)
    return True


def check(plan, ip, tracked):
    controls = {f'hcloud_server.control_plane["unfold-cp-{i}"]' for i in (1, 2, 3)}
    unexpected = [entry for entry in plan.get("resource_drift", [])
                  if not membership_observation(entry, tracked)
                  and (entry["address"] not in controls or not vip_observation(entry, entry["address"]))]
    for entry in unexpected:
        before, after = entry["change"]["before"] or {}, entry["change"]["after"] or {}
        print("Drift", entry["address"], sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k)), flush=True)
    changes = [r for r in plan["resource_changes"] if r["mode"] == "managed" and r["change"]["actions"] != ["no-op"]]
    for r in changes:
        print("Planned", r["address"], r["change"]["actions"], flush=True)
    if unexpected:
        raise ValueError("Review resource drift")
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


def approved(requested, digest):
    if not requested:
        return False
    if requested != digest:
        raise ValueError("Plan differs from the approved digest")
    return True


def planned(path, ip, tracked):
    run("tofu", "plan", "-target=" + FIREWALL, "-target=" + MACHINE, "-out=" + path)
    check(json.loads(run("tofu", "show", "-json", path)), ip, tracked)
    return run("../scripts/plan-digest.sh", data=run("tofu", "show", "-no-color", path)).decode().strip()


def encrypted(ip, attempts=60, pause=15):
    for _ in range(attempts):
        status = subprocess.run(["../scripts/encrypt-node.sh", "status", ip], capture_output=True)
        if status.returncode == 0 and b"encrypted: STATE and EPHEMERAL are LUKS2" in status.stdout:
            return True
        time.sleep(pause)
    return False


def join(path, ip, tracked, digest):
    os.environ["UNFOLD_TAILNET_MINT"] = "allowed"
    if planned(path, ip, tracked) != digest:
        raise ValueError("Plan changed after the worker key was made")
    run("tofu", "apply", path)
    print("Configuration sent to the new worker", flush=True)
    config = Path(path).with_name("talosconfig")
    config.touch(mode=0o600)
    config.write_bytes(run("tofu", "output", "-raw", "talosconfig"))
    os.environ["TALOSCONFIG"] = str(config)
    if not encrypted(ip):
        raise ValueError("Inspect the new worker, its volumes did not report encryption in time")
    print("Both volumes of the new worker are encrypted", flush=True)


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
        selected = encrypted_nodes(resources)
        os.environ["TF_VAR_disk_encryption_nodes"] = json.dumps(selected)
        print("Encrypted nodes after this change", *selected, flush=True)
        tracked = node_servers(resources)
        digest = planned(plan, ip, tracked)
        print("Encrypted first installation requested. Worker plan digest", digest, flush=True)
        if approved(os.environ.get("JOIN_DIGEST", ""), digest):
            join(plan, ip, tracked, digest)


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
