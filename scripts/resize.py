from collections import Counter
import json
import os
import re
import ssl
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path


def admin_inputs(state):
    resources = {r["address"]: r["values"] for r in state["values"]["root_module"]["resources"]}
    rules = resources["hcloud_firewall.nodes"]["rule"]
    ranges = [sorted(r["source_ips"]) for r in rules if r["direction"] == "in" and r["protocol"] == "tcp" and r["port"] in ("50000", "6443")]
    key = resources["hcloud_ssh_key.admin"]["public_key"]
    if len(ranges) != 2 or not ranges[0] or ranges[0] != ranges[1] or not key.strip():
        raise ValueError("Inconsistent applied admin settings")
    direct = any(r["direction"] == "in" and r["protocol"] == "udp" and r["port"] == "41641" for r in rules)
    return {"TF_VAR_admin_cidrs": json.dumps(ranges[0]), "TF_VAR_admin_ssh_public_key": key,
            "TF_VAR_enable_direct_tailnet_ingress": json.dumps(direct)}


def vip_observation(resource, address):
    delta = resource["change"]
    if resource["address"] != address or delta["actions"] != ["update"]:
        return False
    before, after = delta["before"], delta["after"]
    if len(before["network"]) != 1 or len(after["network"]) != 1:
        return False
    old, new = before["network"][0], after["network"][0]
    if before != dict(after, network=before["network"]) or old != dict(new, alias_ips=old["alias_ips"]):
        return False
    return (old["alias_ips"], new["alias_ips"]) in [([], ["10.64.0.10"]), (["10.64.0.10"], [])]


def unknown(value):
    if isinstance(value, dict):
        return any(map(unknown, value.values()))
    if isinstance(value, list):
        return any(map(unknown, value))
    return value is not False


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
        if resource["address"] == "hcloud_firewall.nodes":
            for side, rules in (("current", before["rule"]), ("desired", after["rule"])):
                for rule in rules:
                    peer = next((r for r in (after if side == "current" else before)["rule"]
                                 if all(r.get(k) == rule.get(k) for k in ("direction", "port", "protocol"))), None)
                    if peer != rule:
                        keys = [k for k in rule if not peer or rule[k] != peer.get(k)]
                        print(side, rule["direction"], rule["protocol"], rule.get("port"), keys,
                              "source count", len(rule.get("source_ips") or []),
                              "empty fields", [k for k in keys if not rule[k]], flush=True)
        if "network" in fields and resource["address"] == address and resource in plan.get("resource_drift", []):
            for old, new in zip(before["network"], after["network"]):
                print("network fields", [k for k in old if old[k] != new.get(k)], flush=True)
            print("API VIP movement only", vip_observation(resource, address), flush=True)
        category = "drift" if resource in plan.get("resource_drift", []) else "planned"
        print(category, resource["address"], delta["actions"], fields, flush=True)
    if len(changes) != 1 or changes[0]["address"] != address or any(not vip_observation(r, address) for r in plan.get("resource_drift", [])):
        raise ValueError("Unexpected drift or resource selection")
    change = changes[0]["change"]
    before, after = change["before"], change["after"]
    if change["actions"] != ["update"] or changes[0].get("previous_address"):
        raise ValueError("Expected an in-place update")
    if before["name"] != node or before["server_type"] != "cx23" or after["keep_disk"] is not True:
        raise ValueError("Unexpected source or disk settings")
    if after != dict(before, server_type="cpx32", keep_disk=True):
        raise ValueError("Unexpected attribute change")
    if unknown(change.get("after_unknown", {})):
        raise ValueError("Unknown attributes")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def vault_context(base):
    if base not in ("https://openbao.openbao.svc.cluster.local:8200",
                    "https://openbao.openbao.svc.cluster.local:18200"):
        raise ValueError("Require the private Unfold vault")
    ca = Path(__file__).resolve().parents[1] / "kubernetes/apps/zitadel-lab/trust/ca.crt"
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile=str(ca))
    return ctx


def request(url, headers, body=None, context=None):
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data, headers)
    handlers = [NoRedirect]
    if context is not None:
        handlers.extend([urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context)])
    with urllib.request.build_opener(*handlers).open(req, timeout=15) as response:
        return json.load(response)


def credentials(role="resize"):
    if role not in ("resize", "hub"):
        raise ValueError("Invalid role")
    base = os.environ["OPENBAO_ADDR"]
    context = vault_context(base)
    url = os.environ.pop("ACTIONS_ID_TOKEN_REQUEST_URL")
    bearer = os.environ.pop("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    jwt = request(url + "&audience=unfold-" + role, {"Authorization": "Bearer " + bearer})["value"]
    auth = request(base + f"/v1/auth/unfold-{role}/login", {"Content-Type": "application/json"}, {"role": role, "jwt": jwt}, context=context)

    def read(path):
        return request(base + "/v1/secret/data/" + path, {"X-Vault-Token": auth["auth"]["client_token"]}, context=context)["data"]["data"]

    settings = read("unfold-cluster/vars")
    for key in ("ADMIN_CIDRS", "ADMIN_SSH_PUBLIC_KEY", "STATE_BUCKET", "STATE_REGION", "STATE_ENDPOINT"):
        os.environ["TF_VAR_" + key.lower() if key.startswith("ADMIN_") else key] = settings[key]
    state = read("unfold-cluster/tofu-state")
    result = dict(
                AWS_ACCESS_KEY_ID=state["STATE_S3_ACCESS_KEY"],
                AWS_SECRET_ACCESS_KEY=state["STATE_S3_SECRET_KEY"],
                TF_VAR_state_passphrase=state["STATE_PASSPHRASE"])
    if os.environ.get("DIAGNOSE") != "true":
        result.update(HCLOUD_TOKEN=read("hetzner/unfold-tofu")["HCLOUD_TOKEN"],
                      RESIZE_KMS=read("unfold-cluster/disk-kms")["master_key"])
    return result


def run(*args, data=None):
    return subprocess.run(args, input=data, capture_output=True, check=True).stdout


def summarize_etcd(data):
    counts = Counter()
    reasons = ("no route to host", "connection refused", "deadline exceeded", "request timed out",
               "i/o timeout", "connection reset", "bad certificate", "expired", "not yet valid",
               "certificate is valid for", "unknown authority", "cluster id mismatch", "unhealthy",
               "snapshot", "no space", "permission denied", "unreachable", "slow", "broken pipe",
               "hash mismatch", "larger than", "eof", "too many open files", "no leader", "wal",
               "not a member", "permanently removed", "out of range", "compacted", "diverged",
               "lost the tcp streaming connection", "failed to dial", "lost leader", "tls handshake")
    for line in data.splitlines():
        try:
            event, _ = json.JSONDecoder().raw_decode(line[line.index("{"):])
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        message = event.get("msg", "")
        if "address already in use" in line:
            for address, port in re.findall(r"listen tcp (.*?):([0-9]+): bind", str(event.get("error", ""))):
                print("bind conflict", port, address_type(address), flush=True)
        if event.get("level") in ("error", "fatal", "panic") or message in ("discovery failed", "failed to process raft message", "rejected connection on peer endpoint", "setting up serving from embedded etcd failed."):
            allowed = set(("etcd etcdserver raft rafthttp error failed to start server member cluster remote local peer "
                           "has been permanently removed from the not found id mismatch different already exists "
                           "initial corruption check data inconsistency detected corrupt alarm hash kv hashkv compacted "
                           "database snapshot backend wal log index revision is higher than lower out of range "
                           "request timed timeout context deadline exceeded canceled stopped closed connection reset by "
                           "broken pipe tls certificate expired invalid name ip address does match no route host "
                           "bind cannot assign requested listen tcp transport use network unavailable stream "
                           "reader writer sending receiving too large too many open files permission denied "
                           "leader lost election term unable publish through discovery bootstrap configuration "
                           "eof unexpected size limit exceeded quota space left on device checksum crc conflict "
                           "unhealthy response client endpoint http bad status code forbidden rejected unauthenticated "
                           "could get read write directory missing old new version downgrade unsupported "
                           "recovered restore file path unable refused learner operation canceled behind").split())
            terms = re.findall(r"[a-z]+", str(event.get("error", event.get("err", ""))))
            print("failure detail", event.get("level") if event.get("level") in ("fatal", "panic") else "error",
                  " ".join(w for w in terms if w in allowed)[:160], flush=True)
        if not re.fullmatch(r"[a-z .,-]{1,140}", message) or re.search(r"[a-z]{20}", message):
            message = "other"
        peers = [str(i) for i in (1, 2, 3) if f"10.64.0.1{i}:" in line]
        counts[(message, tuple(r for r in reasons if r in line), tuple(peers))] += 1
    print("etcd records", sum(counts.values()))
    for key, count in counts.most_common(35):
        print(count, *key)


def talos(config, index, *args):
    ip = f"10.64.0.1{index}"
    result = subprocess.run(["talosctl", "--talosconfig", "/dev/stdin", "-e", ip, "-n", ip, *args],
                            input=config, capture_output=True, timeout=60, check=True,
                            env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]})
    return result.stdout.decode()


def etcd_pid(config):
    for line in talos(config, 3, "containers").splitlines():
        fields = line.lower().replace("└─ ", "").split()
        if len(fields) >= 6 and fields[2] == "etcd" and fields[4].isdigit() and fields[5] == "running":
            return int(fields[4])
    return None


def check_survivors(config, target=3):
    expected = {"unfold-cp-1", "unfold-cp-2", "unfold-cp-3"}
    for index in sorted({1, 2, 3} - {target}):
        members = talos(config, index, "etcd", "members").splitlines()[1:]
        if len(members) != 3 or {row.split()[2] for row in members} != expected:
            raise ValueError("Unexpected etcd membership")
        talos(config, index, "etcd", "status")
        if not re.search(r"\betcd\s+Running\s+OK\b", talos(config, index, "service")):
            raise ValueError("Surviving member unhealthy")
        print(index, "healthy with three members", flush=True)


def remove_listener(body):
    if not isinstance(body, str) or "version: v1alpha1" not in body or body.count("listen-metrics-urls:") != 1:
        raise ValueError("Expected one metrics override in the complete machine configuration")
    lines = body.splitlines(keepends=True)
    parents = []
    for pos, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        while parents and parents[-1][0] >= indent:
            parents.pop()
        if line.strip().startswith("listen-metrics-urls:"):
            if [key for _, key in parents] != ["cluster", "etcd", "extraArgs"]:
                raise ValueError("Unexpected listener location")
            value = line.split(":", 1)[1].strip()
            if value.strip(chr(34) + chr(39)) != "http://0.0.0.0:2383":
                raise ValueError("Unexpected listener value")
            return "".join(lines[:pos] + lines[pos + 1:])
        parents.append((indent, line.strip().split(":")[0]))
    raise ValueError("Missing listener")


def machine_body(config, index):
    return json.loads(talos(config, index, "get", "machineconfig", "v1alpha1", "-o", "json"))["spec"]


def correct_listener(config, index):
    check_survivors(config, index)
    body = machine_body(config, index)
    if isinstance(body, str) and "version: v1alpha1" in body and "listen-metrics-urls" not in body:
        print("No override present", index, flush=True)
        return
    corrected = remove_listener(body)
    ip = f"10.64.0.1{index}"
    for phase in ("preview", "apply"):
        if phase == "apply":
            check_survivors(config, index)
            if machine_body(config, index) != body:
                raise ValueError("Machine configuration changed during preview")
        reader, writer = os.pipe()
        try:
            if len(config) > 4096 or os.write(writer, config) != len(config):
                raise ValueError("Invalid Talos identity size")
        finally:
            os.close(writer)
        try:
            args = ["talosctl", "--talosconfig", f"/dev/fd/{reader}", "-e", ip, "-n", ip,
                    "apply-config", "--mode=no-reboot", "--file=/dev/stdin"]
            if phase == "preview":
                args.append("--dry-run")
            result = subprocess.run(args, input=corrected.encode(), capture_output=True, timeout=60,
                                    pass_fds=(reader,), env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]})
            if result.returncode:
                for word in ("reboot", "invalid", "permission denied", "timeout", "unsupported", "unmarshal", "unknown", "not found"):
                    if word in result.stderr.decode(errors="replace").lower():
                        print("Configuration error category", word)
                raise ValueError("Talos rejected " + phase)
            print("Listener correction", index, phase, "accepted", flush=True)
        finally:
            os.close(reader)
    if "listen-metrics-urls" in machine_body(config, index):
        raise ValueError("Override still present")
    print("Verified override absent", index, flush=True)
    time.sleep(45)


def reboot_cp3(config):
    body = machine_body(config, 3)
    if not isinstance(body, str) or "version: v1alpha1" not in body or "listen-metrics-urls" in body:
        raise ValueError("Missing listener correction")
    if talos(config, 3, "read", "/proc/sys/kernel/random/boot_id").strip() != "34cc020e-231b-49f1-8d90-3eef02266427":
        raise ValueError("Unexpected cp-3 boot")
    if not re.search(r"\betcd\s+(Waiting|Failed|Running)\s+Fail\b", talos(config, 3, "service")):
        raise ValueError("No confirmed cp-3 etcd failure")
    check_survivors(config)
    print("Requesting one controlled cp-3 reboot", flush=True)
    talos(config, 3, "reboot", "--wait=false")


def restart_cp3(config):
    check_survivors(config)
    for _ in range(10):
        services = talos(config, 3, "service")
        if re.search(r"\betcd\s+Running\s+Fail\b", services):
            break
        if not re.search(r"\betcd\s+(Waiting|Failed)\s+Fail\b", services):
            raise ValueError("No confirmed cp-3 etcd failure")
        time.sleep(2)
    else:
        raise ValueError("No running etcd process on cp-3")
    for _ in range(60):
        pid = etcd_pid(config)
        if pid:
            break
        time.sleep(2)
    if not pid:
        raise ValueError("No matching live system container")
    check_survivors(config)
    if pid != etcd_pid(config) or not re.search(r"\betcd\s+Running\s+Fail\b", talos(config, 3, "service")):
        raise ValueError("Target state changed")
    print("Requesting one cp-3 etcd restart", flush=True)
    try:
        talos(config, 3, "restart", "--namespace", "system", "etcd")
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode(errors="replace").lower()
        for reason in ("not found", "permission denied", "not permitted", "unsupported", "not running",
                       "no such process", "unavailable", "unknown", "deadline exceeded", "not supported",
                       "invalid", "denied", "refused", "not allowed", "unauthenticated", "internal",
                       "failed precondition", "unimplemented", "transport", "connection", "not implemented"):
            if reason in detail:
                print("Restart error category", reason, flush=True)
        raise
    print("Restart request completed", flush=True)
    for _ in range(12):
        time.sleep(10)
        current = etcd_pid(config)
        if current and current != pid:
            print("Replacement etcd process observed", flush=True)
        if current and current != pid and re.search(r"\betcd\s+Running\s+OK\b", talos(config, 3, "service")):
            return


def address_type(address):
    if address in ("0.0.0.0", "[::]", "::", "*"):
        return "wildcard"
    if address.startswith("127.") or address == "[::1]":
        return "loopback"
    if address == "10.64.0.10":
        return "api-vip"
    return "private" if address.startswith("10.64.") else "other"


def listeners(config):
    for index in (1, 2, 3):
        sockets = talos(config, index, "netstat", "--listening", "--tcp", "--programs")
        for line in sockets.splitlines():
            match = re.search(r"(\S+):(2379|2380|2381|2383)\s", line)
            if match:
                owner = re.search(r"\b[0-9]+/([A-Za-z0-9_.-]{1,32})", line)
                print("listener", index, match[2], address_type(match[1]), owner[1] if owner else "unknown", flush=True)


def system_health(config):
    ip = "10.64.0.51"
    for query in ("service", "logs kubelet --tail 200", "logs controller-runtime --tail 100", "dmesg"):
        try:
            result = subprocess.run(["talosctl", "--talosconfig", "/dev/stdin", "-e", ip, "-n", ip, *query.split()],
                                    input=config, capture_output=True, timeout=15)
        except subprocess.TimeoutExpired:
            print("system-1 timeout", query)
            continue
        print("system-1", query, result.returncode)
        lines = result.stdout.decode(errors="replace").lower().splitlines()[-200:]
        if query == "service":
            for line in lines:
                match = re.search(r"\b(kubelet|apid|containerd|machined|trustd)\s+(running|waiting|failed|stopped)\s+(ok|fail|unknown|\?)", line)
                if match:
                    print("system-1", *match.groups())
        for term in ("timeout", "deadline exceeded", "lease", "refused", "no route", "unreachable", "certificate", "unauthorized", "out of memory", "blocked for more", "i/o error", "no space", "10.64.0.10:", "10.64.0.11:", "10.64.0.12:", "10.64.0.13:"):
            count = sum(term in line for line in lines)
            if count:
                print("system-1", term, count)


def diagnose(config):
    system_health(config)
    listeners(config)
    for namespace in ("system", "cri"):
        rows = talos(config, 3, "containers", "--namespace", namespace).splitlines()[1:]
        print(namespace, "container count", len(rows))
        for line in rows:
            if "etcd" in line.lower():
                fields = line.replace("└─ ", "").split()
                print(namespace, "etcd fields", len(fields), "status", fields[-1] in ("RUNNING", "Running"))
                for item in fields:
                    if re.fullmatch(r"[a-z0-9._/-]{0,40}etcd[a-z0-9._:-]{0,35}", item):
                        print("etcd identifier", item)
    print("Live cp-3 etcd process", bool(etcd_pid(config)), flush=True)
    for line in talos(config, 3, "service", "etcd").splitlines():
        terms = [term for term in ("exit code", "restart", "failed", "error", "timeout", "refused", "running", "waiting", "health", "starting", "finished", "signal", "terminated", "killed") if term in line.lower()]
        if terms:
            print("service event", *terms)
    failures = 0
    for index in (1, 2, 3):
        ip = f"10.64.0.1{index}"
        for query in ("service", "etcd members", "etcd status", "get staticpods", "get machinestatus", "logs etcd --tail 300", "logs controller-runtime --tail 100"):
            try:
                result = subprocess.run(["talosctl", "--talosconfig", "/dev/stdin", "-e", ip, "-n", ip, *query.split()],
                                        input=config, capture_output=True, timeout=12, env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]})
            except subprocess.TimeoutExpired:
                print(index, query, "timeout", flush=True)
                failures += 1
                continue
            print(index, query, result.returncode, flush=True)
            if result.returncode and query in ("service", "etcd members", "etcd status"):
                failures += 1
            if result.returncode or query.startswith("logs"):
                data = (result.stdout + result.stderr).decode(errors="replace").lower()
                if query.startswith("logs etcd"):
                    summarize_etcd(data)
                for term in ("timeout", "unauthorized", "permission denied", "certificate", "refused", "no such file", "unavailable", "unknown", "deadline exceeded", "not found", "corrupt", "failed", "error", "learner", "leader", "peer", "mismatch", "space", "not healthy", "connection reset", "not ready", "quorum", "staticpod", "slow", "removed", "panic"):
                    if term in data:
                        print(term, data.count(term))
            else:
                for line in result.stdout.decode().splitlines():
                    fields = line.split()
                    if query == "service" and not any(x in fields for x in ("etcd", "kubelet", "apid", "machined", "containerd", "trustd")):
                        continue
                    safe = [x for x in fields[1:5] if re.fullmatch(r"[a-zA-Z0-9._-]{1,28}", x) and not re.fullmatch(r"[0-9.]+", x)]
                    print(*safe)
    if failures:
        raise SystemExit("Incomplete Talos health checks")


def resize():
    node = os.environ["NODE"]
    digest = os.environ["DIGEST"]
    if not re.fullmatch("unfold-cp-[123]", node) or not re.fullmatch("([a-f0-9]{64})?", digest):
        raise ValueError("Invalid input")
    correct = os.environ.get("REMOVE_DUPLICATE") == "true"
    restart = os.environ.get("RESTART_CP3") == "true"
    reboot = os.environ.get("REBOOT_CP3") == "true"
    if reboot and (node != "unfold-cp-3" or digest or restart or correct or os.environ.get("DIAGNOSE") != "true"):
        raise ValueError("Reboot requires isolated cp-3 diagnostics")
    if correct and (restart or digest or os.environ.get("DIAGNOSE") != "true"):
        raise ValueError("Listener correction requires diagnostics only")
    if restart and (node != "unfold-cp-3" or digest or os.environ.get("DIAGNOSE") != "true"):
        raise ValueError("Restart requires cp-3 diagnostics without a digest")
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
        if os.environ.get("DIAGNOSE") == "true":
            config = run("tofu", "output", "-raw", "talosconfig")
            if correct:
                correct_listener(config, int(node[-1]))
            if reboot:
                reboot_cp3(config)
                time.sleep(150)
            if restart:
                restart_cp3(config)
            diagnose(config)
            return
        applied = admin_inputs(json.loads(run("tofu", "show", "-json")))
        for key, value in applied.items():
            if key not in os.environ:
                continue
            previous = os.environ[key]
            same = sorted(json.loads(previous)) == json.loads(value) if key.endswith("cidrs") else previous == value
            print(key, "matches state" if same else "differs from state", flush=True)
        os.environ.update(applied)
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
