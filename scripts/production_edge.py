from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
import urllib.error

from resize import request, run


HOST = "app.unfoldhq.dev"
ORIGIN = "http://unfold.unfold-production.svc.cluster.local:4080"
VAULT = "https://openbao.webgrip.dev/v1"
TUNNEL = "cloudflare_zero_trust_tunnel_cloudflared.production"
ROUTE = "cloudflare_zero_trust_tunnel_cloudflared_config.production"
POLICY = "cloudflare_zero_trust_access_policy.owner"
ACCESS = "cloudflare_zero_trust_access_application.production"
DNS = "cloudflare_dns_record.production"
RANDOM = "random_bytes.connector"
EXPECTED = {TUNNEL, ROUTE, POLICY, ACCESS, DNS, RANDOM}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def login():
    url = os.environ.pop("ACTIONS_ID_TOKEN_REQUEST_URL")
    bearer = os.environ.pop("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    jwt = request(url + "&audience=unfold-edge", {"Authorization": "Bearer " + bearer})["value"]
    result = request(VAULT + "/auth/unfold-edge/login", {"Content-Type": "application/json"},
                     {"jwt": jwt, "role": "edge"})
    return {"X-Vault-Token": result["auth"]["client_token"], "Content-Type": "application/json"}


def credentials():
    headers = login()

    def read(path):
        return request(VAULT + "/secret/data/" + path, headers)["data"]["data"]

    cloud = read("cloudflare/unfold-tunnel")
    state = read("unfold-cluster/tofu-state")
    settings = read("unfold-cluster/vars")
    require(settings["STATE_ENDPOINT"] == "https://s3-offsite.webgrip.dev", "Unexpected backend")
    os.environ.update(AWS_ACCESS_KEY_ID=state["STATE_S3_ACCESS_KEY"],
                      AWS_SECRET_ACCESS_KEY=state["STATE_S3_SECRET_KEY"],
                      TF_VAR_state_passphrase=state["STATE_PASSPHRASE"],
                      TF_VAR_cloudflare_api_token=cloud["api-token"],
                      TF_VAR_zone_id=cloud["zone-id"], TF_VAR_account_id=cloud["account-id"])
    return settings


def inventory(account, zone, token):
    prefix = "accounts/" + account + "/"

    def get(path):
        data = request("https://api.cloudflare.com/client/v4/" + path, {"Authorization": "Bearer " + token})
        require(data["success"], "Provider request failed")
        info = data.get("result_info") or {}
        require(info.get("total_pages", 1) <= 1 and not info.get("cursors", {}).get("after"),
                "Partial provider inventory")
        return data["result"]

    details = get("zones/" + zone)
    require(details["name"] == "unfoldhq.dev" and details["account"]["id"] == account, "Wrong zone")
    require(not get("zones/" + zone + "/dns_records?name=" + HOST), "Existing DNS record")
    require(not get(prefix + "cfd_tunnel?is_deleted=false&name=unfold-production"), "Existing tunnel")
    for app in get(prefix + "access/apps?per_page=100"):
        names = [app.get("domain"), *(app.get("self_hosted_domains") or [])]
        names.extend(dest.get("uri") for dest in app.get("destinations") or [])
        for name in filter(None, names):
            host = name.lower().split("://")[-1].split("/")[0].split(":")[0]
            require(host not in (HOST, "*.unfoldhq.dev", "*"), "Conflicting Access application")
    providers = get(prefix + "access/identity_providers")
    pin, = [item["id"] for item in providers if item["type"] == "onetimepin"]
    return pin


def check(plan, account, zone, owner, pin):
    require(not plan.get("resource_drift"), "Unexpected drift")
    changes = plan["resource_changes"]
    require(len(changes) == len(EXPECTED) and {r["address"] for r in changes} == EXPECTED, "Unexpected addresses")
    require(all(r["change"]["actions"] == ["create"] for r in changes), "Only creates allowed")
    values = {r["address"]: r["change"]["after"] for r in changes}
    require(all(values[k]["account_id"] == account for k in (ACCESS, POLICY, TUNNEL, ROUTE)), "Wrong account")
    dns = values[DNS]
    require(dns["zone_id"] == zone and dns["name"] == HOST and dns["type"] == "CNAME"
            and dns["proxied"] is True, "Wrong public record")
    app = values[ACCESS]
    require(app["type"] == "self_hosted" and app["domain"] == HOST and app["allowed_idps"] == [pin]
            and len(app["destinations"]) == 1 and app["destinations"][0]["uri"] == HOST
            and app["destinations"][0]["type"] == "public" and len(app["policies"]) == 1, "Wrong Access app")
    policy = values[POLICY]
    rule, = policy["include"]
    require(policy["decision"] == "allow" and rule["email"]["email"] == owner
            and not any(v for k, v in rule.items() if k != "email"), "Wrong owner")
    require(values[TUNNEL]["name"] == "unfold-production" and values[RANDOM]["length"] == 32, "Wrong tunnel")
    first, last = values[ROUTE]["config"]["ingress"]
    require(first["hostname"] == HOST and not first.get("path") and first["service"] == ORIGIN
            and not last.get("hostname") and not last.get("path") and last["service"] == "http_status:404",
            "Wrong origin")
    return sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def main():
    owner = os.environ.pop("EDGE_OWNER")
    require(owner and "@" in owner, "Missing owner")
    os.chdir(Path(__file__).resolve().parents[1] / "infra/production-edge")
    with tempfile.TemporaryDirectory() as work:
        os.environ.update(TF_INPUT="0", TF_DATA_DIR=work + "/data", TF_VAR_owner_email=owner)
        settings = credentials()
        print("Read isolated deployment settings", flush=True)
        account, zone = os.environ["TF_VAR_account_id"], os.environ["TF_VAR_zone_id"]
        pin = inventory(account, zone, os.environ["TF_VAR_cloudflare_api_token"])
        os.environ["TF_VAR_pin_provider_id"] = pin
        print("Verified zone, PIN provider and absence of conflicting routes", flush=True)
        run("tofu", "init", "-lockfile=readonly", "-backend-config=bucket=" + settings["STATE_BUCKET"],
            "-backend-config=region=" + settings["STATE_REGION"],
            '-backend-config=endpoints={s3="https://s3-offsite.webgrip.dev"}')
        plan = work + "/plan"
        run("tofu", "plan", "-out=" + plan)
        digest = check(json.loads(run("tofu", "show", "-json", plan)), account, zone, owner, pin)
        print("Only six creates for", HOST, "one mailbox, no bypass, digest", digest, flush=True)


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as error:
        print("HTTP failure", error.code, error.url.split("/")[2])
        raise SystemExit(1) from None
    except subprocess.CalledProcessError as error:
        print("Command failed", *error.cmd[:2])
        for category in ("permission denied", "failed to install provider", "failed to query", "accessdenied",
                         "no such host", "failed to read", "failed to lock", "unsupported", "timeout"):
            if category in error.stderr.decode(errors="ignore").lower():
                print("Category", category)
        raise SystemExit(1) from None
    except Exception as error:
        print("Stopped during", type(error).__name__)
        raise SystemExit(1) from None
