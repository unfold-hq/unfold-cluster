import json
import subprocess
import sys

from personal_host import digest, reconcile, require


class Cluster:
    def __init__(self, context):
        require(bool(context))
        self.command = ["kubectl", "--context=" + context, "--request-timeout=15s"]

    def invoke(self, args, body=None):
        result = subprocess.run(self.command + args, input=json.dumps(body) if body else "",
                                text=True, capture_output=True)
        if result.returncode:
            raise RuntimeError("Cluster operation failed. Check status before retrying.")
        return json.loads(result.stdout) if result.stdout.strip() else None

    def get(self, name):
        return self.invoke(["get", "statefulset", name, "-n", name, "--ignore-not-found", "-o", "json"])

    def create(self, resource):
        self.invoke(["create", "-f", "-", "-o", "json"], resource)

    def patch(self, name, changes):
        self.invoke(["patch", "statefulset", name, "-n", name, "--type=json", "-p", json.dumps(changes), "-o", "json"])


def run(cluster, policy, actor, request, activity=None, now=None):
    status = dict(action="status")
    name = reconcile(policy, actor, status)["host"]
    current = cluster.get(name)
    plan = reconcile(policy, actor, request, current, activity, now)
    if plan["create"] or plan["patch"]:
        try:
            for resource in plan["create"]:
                cluster.create(resource)
            if plan["patch"]:
                cluster.patch(name, plan["patch"])
        except RuntimeError:
            winner = cluster.get(name)
            if not winner or winner["metadata"]["annotations"].get("unfold.dev/receipt") != digest(request):
                raise
        current = cluster.get(name)
        require(current is not None)
    result = reconcile(policy, actor, status, current)
    result["readyReplicas"] = (current or {}).get("status", {}).get("readyReplicas", 0)
    return result


if __name__ == "__main__":
    context, actor = sys.argv[1:]
    data = json.load(sys.stdin)
    json.dump(run(Cluster(context), data["policy"], actor, data["request"], data.get("activity")), sys.stdout, indent=2)
