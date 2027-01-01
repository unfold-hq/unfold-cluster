from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import tempfile

from resize import admin_inputs, credentials, request, run, vip_observation


NODE = "unfold-app-2"
IP = "10.64.0.22"
SERVER = f'hcloud_server.worker["{NODE}"]'


def prices(pricing):
    if pricing["currency"] != "EUR":
        raise ValueError("Expected EUR")
    def monthly(group, field, value):
        amount, = [Decimal(p["price_monthly"]["net"]) for item in pricing[group] if item[field] == value
                   for p in item["prices"] if p["location"] == "fsn1"]
        if not amount.is_finite() or amount < 0:
            raise ValueError("Invalid price")
        return amount
    return monthly("server_types", "name", "cx33") + monthly("primary_ips", "type", "ipv4")


def available(types):
    locations = [loc for item in types if item["name"] == "cx33"
                 for loc in item["locations"] if loc["name"] == "fsn1"]
    return len(locations) == 1 and locations[0].get("available") is True and not locations[0].get("deprecation")


def preflight():
    def get(path):
        return request("https://api.hetzner.cloud/v1/" + path,
                       {"Authorization": "Bearer " + os.environ["HCLOUD_TOKEN"]})

    price = prices(get("pricing")["pricing"])
    print("CX33 plus IPv4 fsn1 monthly EUR net", price, flush=True)
    stock = available(get("server_types?name=cx33")["server_types"])
    print("CX33 fsn1 available without deprecation", stock, flush=True)
    data = get("servers?per_page=50")
    if data["meta"]["pagination"]["next_page"] or not any(s["name"] == "unfold-app-1" for s in data["servers"]):
        raise ValueError("Incomplete or unexpected server inventory")
    for server in data["servers"]:
        if server["name"] == NODE or any(IP in [net["ip"], *net["alias_ips"]] for net in server["private_net"]):
            raise ValueError("Server name or address already taken")
    print("No matching name or private address on project servers", flush=True)
    return stock


def check(plan, network, firewall):
    expected = {SERVER}
    controls = {f'hcloud_server.control_plane["unfold-cp-{i}"]' for i in (1, 2, 3)}
    for entry in plan.get("resource_drift", []):
        if entry["address"] not in controls or not vip_observation(entry, entry["address"]):
            print("Drift", entry["address"], flush=True)
            raise ValueError("Review resource drift")
    changes = [r for r in plan["resource_changes"] if r["mode"] == "managed" and r["change"]["actions"] != ["no-op"]]
    for entry in changes:
        print("Planned", entry["address"], entry["change"]["actions"], flush=True)
    creates = [r for r in changes if r["change"]["actions"] == ["create"] and r["change"]["before"] is None
               and not r.get("previous_address") and not r["change"].get("importing")]
    if len(creates) != len(changes) or len(creates) != len(expected) or {r["address"] for r in creates} != expected:
        raise ValueError("Review actions outside single-worker creation")
    node, = [r["change"]["after"] for r in creates if r["address"] == SERVER]
    net, = node["network"]
    public, = node["public_net"]
    if (node["name"] != NODE or node["server_type"] != "cx33" or node["location"] != "fsn1"
            or not str(node["image"]).isdigit() or net["ip"] != IP or net["network_id"] != network
            or net.get("alias_ips") or node["firewall_ids"] != [firewall] or node.get("user_data")
            or node["labels"] != dict(pool="unfold", role="worker", cluster="unfold-main")
            or not all(flag is True for flag in [node["delete_protection"], node["rebuild_protection"],
                                                public["ipv4_enabled"], public["ipv6_enabled"]])):
        raise ValueError("Unexpected server configuration")


def main():
    secrets = credentials("hub")
    endpoint = os.environ["STATE_ENDPOINT"]
    if endpoint != "https://s3-offsite.webgrip.dev":
        raise ValueError("Unexpected state endpoint")
    os.chdir("infra")
    os.environ.update(secrets, TF_INPUT="0", UNFOLD_TAILNET_MINT="read-only", TF_VAR_talos_snapshot_required="true",
                      OPENBAO_KV=str(Path("../scripts/resize-kms.sh").resolve()))
    stock = preflight()
    with tempfile.TemporaryDirectory() as work:
        os.environ["TF_DATA_DIR"] = work + "/data"
        plan = work + "/plan"
        run("tofu", "init", "-lockfile=readonly", "-backend-config=bucket=" + os.environ["STATE_BUCKET"],
            "-backend-config=region=" + os.environ["STATE_REGION"], f'-backend-config=endpoints={{s3="{endpoint}"}}')
        state = json.loads(run("tofu", "show", "-json"))
        os.environ.update(admin_inputs(state))
        resources = {r["address"]: r["values"] for r in state["values"]["root_module"]["resources"]}
        if SERVER in resources:
            raise ValueError("Second worker already tracked")
        run("tofu", "plan", "-target=" + SERVER, "-out=" + plan)
        check(json.loads(run("tofu", "show", "-json", plan)), int(resources["hcloud_network.cluster"]["id"]),
              int(resources["hcloud_firewall.nodes"]["id"]))
        if not stock:
            raise ValueError("Check CX33 availability in fsn1 before approval")
        digest = run("../scripts/plan-digest.sh", data=run("tofu", "show", "-no-color", plan)).decode().strip()
        print(NODE, IP, "CX33 fsn1 server-only plan digest", digest)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        print("Failed command", *error.cmd[:2], flush=True)
        for word in ("snapshot", "failed to read", "failed to lock", "ssh", "invalid value", "unauthorized",
                     "timeout", "missing", "no available", "not found", "permission denied", "connection refused"):
            if word in error.stderr.decode(errors="replace").lower():
                print("Error category", word)
        raise SystemExit(1) from None
