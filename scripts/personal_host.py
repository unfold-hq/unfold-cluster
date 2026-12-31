import hashlib
import json
import re
import sys
import time


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def identity(spec):
    return "personal-" + digest([spec["owner"], spec["project"]])[:32]


def require(condition):
    if not condition:
        raise ValueError("Invalid host policy, state or request")


def validate(spec):
    for field in ("owner", "project"):
        require(isinstance(spec[field], str) and 0 < len(spec[field]) <= 160)
    require(re.fullmatch(r"[a-z0-9./_-]+:[A-Za-z0-9_.-]+@sha256:[0-9a-f]{64}", spec["image"]))
    for field, low, high in (("idleSeconds", 60, 86400), ("cpu", 1, 4), ("memoryGiB", 1, 16),
                             ("storageGiB", 10, 100), ("storageCentsPerMonth", 0, 10000)):
        require(type(spec[field]) is int and low <= spec[field] <= high)


def resources(spec, receipt):
    name = identity(spec)
    labels = {"unfold.dev/personal-host": name}
    selector = {"matchLabels": labels}
    storage = str(spec["storageGiB"]) + "Gi"
    memory = str(spec["memoryGiB"]) + "Gi"
    cpu = str(spec["cpu"])

    def resource(kind, body, api="v1"):
        return dict(apiVersion=api, kind=kind, metadata=dict(namespace=name, name=name, labels=labels), spec=body)

    namespace = dict(apiVersion="v1", kind="Namespace", metadata=dict(
        name=name, labels=labels | {"pod-security.kubernetes.io/enforce": "restricted"},
        annotations={"kustomize.toolkit.fluxcd.io/prune": "disabled"}))
    quota = resource("ResourceQuota", dict(hard={
        "pods": "1", "persistentvolumeclaims": "1", "requests.storage": storage,
        "requests.cpu": cpu, "limits.cpu": cpu, "requests.memory": memory, "limits.memory": memory}))
    peer = dict(namespaceSelector={"matchLabels": {"kubernetes.io/metadata.name": "unfold-staging"}},
                podSelector={"matchLabels": labels | {"app.kubernetes.io/name": "personal-host-gateway"}})
    policy = resource("NetworkPolicy", dict(
        podSelector={}, policyTypes=["Ingress", "Egress"], egress=[],
        ingress=[{"from": [peer], "ports": [dict(protocol="TCP", port=6770)]}]), "networking.k8s.io/v1")
    claim = resource("PersistentVolumeClaim", dict(
        accessModes=["ReadWriteOnce"], storageClassName="hcloud-luks", resources=dict(requests=dict(storage=storage))))
    claim["metadata"]["annotations"] = {"kustomize.toolkit.fluxcd.io/prune": "disabled"}
    service = resource("Service", dict(type="ClusterIP", clusterIP="None", selector=labels,
                                       ports=[dict(name="pair", port=6770, targetPort=6770)]))
    limits = dict(cpu=cpu, memory=memory, **{"ephemeral-storage": "1Gi"})
    container = dict(
        name="companion", image=spec["image"], imagePullPolicy="IfNotPresent",
        readinessProbe=dict(tcpSocket=dict(port=6770)),
        ports=[dict(containerPort=6770, name="pair")],
        env=[dict(name="HOME", value="/workspace"), dict(name="ORCA_INSTANCE_ID", value=name)],
        workingDir="/workspace", resources=dict(requests=limits, limits=limits),
        securityContext=dict(allowPrivilegeEscalation=False, readOnlyRootFilesystem=True, capabilities=dict(drop=["ALL"])),
        volumeMounts=[dict(name="home", mountPath="/workspace"), dict(name="tmp", mountPath="/tmp")])
    pod = dict(
        runtimeClassName="gvisor-runs", nodeSelector={"node.webgrip.io/pool": "runs"},
        automountServiceAccountToken=False, enableServiceLinks=False, terminationGracePeriodSeconds=60,
        securityContext=dict(runAsNonRoot=True, runAsUser=1000, runAsGroup=1000, fsGroup=1000,
                             seccompProfile=dict(type="RuntimeDefault")),
        containers=[container], volumes=[dict(name="home", persistentVolumeClaim=dict(claimName=name)),
                                         dict(name="tmp", emptyDir=dict(sizeLimit="1Gi"))])
    workload = resource("StatefulSet", dict(serviceName=name, replicas=1, selector=selector,
                                            template=dict(metadata=dict(labels=labels), spec=pod)), "apps/v1")
    workload["metadata"]["annotations"] = receipt
    return [namespace, quota, policy, claim, service, workload]


def idle(spec, activity, generation, now):
    if not activity or type(activity.get("generation")) is not int or activity.get("host") != identity(spec) or activity.get("generation") != generation:
        return False
    if activity.get("drained") is not True:
        return False
    for field in ("observed", "lastInteraction", "calls", "transfers", "writes", "connections"):
        if type(activity.get(field)) is not int or activity[field] < 0:
            return False
    return (0 <= now - activity["observed"] <= 15
            and activity["observed"] - activity["lastInteraction"] >= spec["idleSeconds"]
            and not any(activity[field] for field in ("calls", "transfers", "writes", "connections")))


def reconcile(spec, actor, request, current=None, activity=None, now=None):
    validate(spec)
    if not actor or actor != spec["owner"]:
        raise PermissionError("Owner mismatch")
    now = int(time.time()) if now is None else now
    name = identity(spec)
    action = request["action"]
    require(action in ("wake", "idle", "status"))
    annotations = {}
    generation = replicas = 0
    if current is not None:
        meta = current["metadata"]
        require(current["kind"] == "StatefulSet" and meta["namespace"] == meta["name"] == name)
        require(not meta.get("deletionTimestamp") and meta["labels"]["unfold.dev/personal-host"] == name)
        annotations = meta["annotations"]
        require(annotations["unfold.dev/policy"] == digest(spec))
        generation = int(annotations["unfold.dev/generation"])
        replicas = current["spec"]["replicas"]
        require(generation > 0 and replicas in (0, 1))
    create, patch = [], []
    if action != "status":
        require(type(request["generation"]) is int and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", request["operation"]))
        if action == "wake":
            require(request.get("approved") is True)
        replay = annotations.get("unfold.dev/receipt") == digest(request)
        require(replay or request["generation"] == generation)
        desired = int(action == "wake")
        if not replay and replicas != desired and (desired or idle(spec, activity, generation, now)):
            generation += 1
            replicas = desired
            receipt = annotations | {"unfold.dev/policy": digest(spec), "unfold.dev/generation": str(generation),
                                     "unfold.dev/receipt": digest(request)}
            if current is None:
                create = resources(spec, receipt)
            else:
                patch = [dict(op="test", path="/metadata/resourceVersion", value=current["metadata"]["resourceVersion"]),
                         dict(op="replace", path="/metadata/annotations", value=receipt),
                         dict(op="replace", path="/spec/replicas", value=desired)]
    storage = spec["storageGiB"] if current or create else 0
    usage = dict(cpu=spec["cpu"] * replicas, memoryGiB=spec["memoryGiB"] * replicas, storageGiB=storage,
                 storageCentsPerMonth=spec["storageCentsPerMonth"] * storage)
    return dict(host=name, generation=generation, requestedReplicas=replicas, idleSeconds=spec["idleSeconds"],
                usage=usage, create=create, patch=patch)


if __name__ == "__main__":
    data = json.load(sys.stdin)
    json.dump(reconcile(data["policy"], data["actor"], data["request"], data.get("current"), data.get("activity")),
              sys.stdout, indent=2)
