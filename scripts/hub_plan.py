from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import tempfile

from resize import admin_inputs, credentials, request, run, vip_observation


APPROVED = "ac63365a5bed359b2a24f30e348cc028f6a6f962ed53c76d40fba2d4049934e5"
NODE = "unfold-app-2"
IP = "10.64.0.22"
SERVER = f'hcloud_server.worker["{NODE}"]'


def prices(pricing, name="cx33", location="fsn1"):
    if pricing["currency"] != "EUR":
        raise ValueError("Expected EUR")
    def monthly(group, field, value):
        amount, = [Decimal(p["price_monthly"]["net"]) for item in pricing[group] if item[field] == value
                   for p in item["prices"] if p["location"] == location]
        if not amount.is_finite() or amount < 0:
            raise ValueError("Invalid price")
        return amount
    return monthly("server_types", "name", name) + monthly("primary_ips", "type", "ipv4")


def inventory_cost(pricing, servers, volumes):
    compute = Decimal(0)
    for server in servers:
        location = server.get("location") or server["datacenter"]["location"]
        if not server["public_net"]["ipv4"]:
            raise ValueError("Check IPv4 billing")
        compute += prices(pricing, server["server_type"]["name"], location["name"])
    size = sum(volume["size"] for volume in volumes)
    return compute, size, size * Decimal(pricing["volume"]["price_per_gb_month"]["net"])


def stock_status(types, name):
    locations = [loc for item in types if item["name"] == name
                 for loc in item["locations"] if loc["name"] == "fsn1"]
    if not locations:
        return "not listed"
    if len(locations) != 1:
        return "unknown"
    if locations[0].get("deprecation"):
        return "deprecated"
    stock = locations[0].get("available")
    if type(stock) is not bool:
        return "unknown"
    return "available" if stock else "unavailable"


def preflight():
    def get(path):
        return request("https://api.hetzner.cloud/v1/" + path,
                       {"Authorization": "Bearer " + os.environ["HCLOUD_TOKEN"]})

    pricing = get("pricing")["pricing"]
    def report(name):
        types = get("server_types?name=" + name)["server_types"]
        status = stock_status(types, name)
        print(name.upper(), "fsn1 stock", status, flush=True)
        if name == "cpx32" or status == "available":
            print(name.upper(), "plus IPv4 fsn1 monthly EUR net", prices(pricing, name), flush=True)
        return status == "available"

    stock = report("cpx32")
    if not stock:
        for alternative in ("cx33", "cx43", "cpx42"):
            report(alternative)
    data = get("servers?per_page=50")
    if data["meta"]["pagination"]["next_page"] or not any(s["name"] == "unfold-app-1" for s in data["servers"]):
        raise ValueError("Incomplete or unexpected server inventory")
    for server in data["servers"]:
        if server["name"] == "unfold-app-1" and server["server_type"]["name"] != "cx33":
            raise ValueError("Unexpected first worker type")
        if server["name"] == NODE or any(IP in [net["ip"], *net["alias_ips"]] for net in server["private_net"]):
            raise ValueError("Server name or address already taken")
    print("No matching name or private address on project servers", flush=True)
    volumes = get("volumes?per_page=50")
    if volumes["meta"]["pagination"]["next_page"]:
        raise ValueError("Incomplete volume inventory")
    compute, size, storage = inventory_cost(pricing, data["servers"], volumes["volumes"])
    print("Inventory servers with IPv4", len(data["servers"]), "monthly EUR net", compute, flush=True)
    print("Inventory volumes GB", size, "monthly EUR net", storage, flush=True)
    print("Volume GB monthly EUR net", pricing["volume"]["price_per_gb_month"]["net"], flush=True)
    return stock, prices(pricing, "cpx32")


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
    if (node["name"] != NODE or node["server_type"] != "cpx32" or node["location"] != "fsn1"
            or not str(node["image"]).isdigit() or net["ip"] != IP or net["network_id"] != network
            or net.get("alias_ips") or node["firewall_ids"] != [firewall] or node.get("user_data")
            or node["labels"] != dict(pool="unfold", role="worker", cluster="unfold-main")
            or not all(flag is True for flag in [node["delete_protection"], node["rebuild_protection"],
                                                public["ipv4_enabled"], public["ipv6_enabled"]])):
        raise ValueError("Unexpected server configuration")


def order_allowed(requested, actual, monthly):
    if not requested:
        return False
    if requested != APPROVED or actual != APPROVED or monthly != Decimal("35.99"):
        raise ValueError("Unapproved digest or price")
    return True


def main():
    secrets = credentials("hub")
    endpoint = os.environ["STATE_ENDPOINT"]
    if endpoint != "https://s3-offsite.webgrip.dev":
        raise ValueError("Unexpected state endpoint")
    os.chdir("infra")
    os.environ.update(secrets, TF_INPUT="0", UNFOLD_TAILNET_MINT="read-only", TF_VAR_talos_snapshot_required="true",
                      OPENBAO_KV=str(Path("../scripts/resize-kms.sh").resolve()))
    stock, monthly = preflight()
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
        run("tofu", "plan", "-var=second_hub_cpx32=true", "-target=" + SERVER, "-out=" + plan)
        check(json.loads(run("tofu", "show", "-json", plan)), int(resources["hcloud_network.cluster"]["id"]),
              int(resources["hcloud_firewall.nodes"]["id"]))
        if not stock:
            raise ValueError("Check CPX32 availability in fsn1 before approval")
        digest = run("../scripts/plan-digest.sh", data=run("tofu", "show", "-no-color", plan)).decode().strip()
        print(NODE, IP, "CPX32 fsn1 server-only plan digest", digest, flush=True)
        if order_allowed(os.environ.get("ORDER_DIGEST", ""), digest, monthly):
            run("tofu", "apply", plan)
            saved = json.loads(run("tofu", "show", "-json"))
            node, = [r["values"] for r in saved["values"]["root_module"]["resources"] if r["address"] == SERVER]
            live = request("https://api.hetzner.cloud/v1/servers/" + str(int(node["id"])),
                           {"Authorization": "Bearer " + os.environ["HCLOUD_TOKEN"]})["server"]
            if (live["name"] != NODE or live["server_type"]["name"] != "cpx32"
                    or live["status"] != "running" or not live["public_net"]["ipv4"]
                    or not live["protection"]["delete"] or not live["protection"]["rebuild"]
                    or [net["ip"] for net in live["private_net"]] != [IP]):
                raise ValueError("Inspect created host before bootstrap")
            print("Confirmed CPX32 running in provider and encrypted state. Bootstrap pending.")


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
