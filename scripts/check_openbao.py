"""Check the storage bootstrap and render the private vault without contacting a cluster or reading secrets."""
from pathlib import Path
import argparse
import subprocess
import tempfile
import yaml

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--chart", type=Path, help="render an explicitly supplied local chart archive")
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
app = root / "kubernetes/platform/openbao/app"
release = yaml.safe_load((app / "helmrelease.yaml").read_text())
source = yaml.safe_load((app / "ocirepository.yaml").read_text())["spec"]
assert release["spec"]["suspend"] is False
assert release["spec"]["install"]["remediation"] == {"retries": 0, "remediateLastFailure": False}
assert release["spec"]["timeout"] == "50m"


def render(path):
    output = subprocess.check_output(["kubectl", "kustomize", str(path)], text=True)
    assert "openbao-homelab" not in output and "unfold-gateway" not in output
    objects = [item for item in yaml.safe_load_all(output) if item]
    assert not any(item["kind"] in {"Secret", "SecretStore", "ClusterSecretStore"} for item in objects)
    return objects


units = {item["metadata"]["name"]: item["spec"] for item in render(app.parent)}
window = "openbao-owner-window"
assert {name: spec["suspend"] for name, spec in units.items()} == {
    "openbao-bootstrap": False, "openbao": False,
}
access = yaml.safe_load((app.parent / "owner-window-ks.yaml").read_text())["spec"]
assert access["path"] == "./kubernetes/platform/openbao/owner-window"
assert access["prune"] and access["deletionPolicy"] == "Delete"
assert access["dependsOn"] == [{"name": "openbao-bootstrap"}]
assert access["sourceRef"] == {"kind": "GitRepository", "name": "flux-system"}
assert set(access) == {"suspend", "interval", "retryInterval", "timeout", "path", "prune",
                       "deletionPolicy", "sourceRef", "dependsOn", "wait"}
grants = render(root / access["path"])
assert sorted(item["kind"] for item in grants) == ["ClusterRole", "ClusterRoleBinding", "Role", "RoleBinding"]
group = "rbac.authorization.k8s.io"
for grant in grants:
    kind = grant["kind"]
    metadata = {"name": window}
    if not kind.startswith("Cluster"):
        metadata["namespace"] = "openbao"
    expected = {"apiVersion": group + "/v1", "metadata": metadata, "kind": kind}
    if kind.endswith("Binding"):
        expected["roleRef"] = {"apiGroup": group, "kind": kind.removesuffix("Binding"), "name": window}
        expected["subjects"] = [{"apiGroup": group, "kind": "User", "name": "oidc:ryangr0"}]
    elif kind == "Role":
        expected["rules"] = [{"apiGroups": [""], "resources": ["pods/portforward"],
                              "resourceNames": ["openbao-0"], "verbs": ["get", "create"]}]
    else:
        expected["rules"] = [{"nonResourceURLs": ["/.well-known/openid-configuration", "/openid/v1/jwks"],
                              "verbs": ["get"]}]
    assert grant == expected, kind
bootstrap = units["openbao-bootstrap"]
assert not bootstrap["prune"] and not bootstrap["wait"]
assert bootstrap["dependsOn"] == [{"name": "cert-manager"}]
assert units["openbao"]["timeout"] == "1h" and not units["openbao"]["prune"]
assert units["openbao"]["dependsOn"] == [{"name": "openbao-bootstrap"}]
assert (root / units["openbao"]["path"]).resolve() == app
seed = yaml.safe_load((app.parent / "volume-key-ks.yaml").read_text())["spec"]
assert seed["prune"] and seed["deletionPolicy"] == "Delete"
assert {item["name"] for item in seed["dependsOn"]} == {"openbao-bootstrap", "external-secrets"}
seed_objects = render(root / seed["path"])
assert sorted(item["kind"] for item in seed_objects) == ["ExternalSecret", "Password"]
assert all(item["metadata"]["namespace"] == "openbao" for item in seed_objects)
external = next(item for item in seed_objects if item["kind"] == "ExternalSecret")
assert external["metadata"].get("annotations", {}).get("kustomize.toolkit.fluxcd.io/prune") != "disabled"
key = external["spec"]
assert key["refreshPolicy"] == "CreatedOnce"
assert key["target"]["immutable"] and key["target"]["creationPolicy"] == "Orphan"
assert key["target"]["deletionPolicy"] == "Retain"
assert key["target"]["name"] == "openbao-volume-key"
assert key["target"]["template"]["data"] == {"encryption-passphrase": "{{ .password }}"}
assert "secretStoreRef" not in key and "data" not in key
generator = next(item for item in seed_objects if item["kind"] == "Password")
assert generator["spec"]["length"] >= 64
assert key["dataFrom"] == [{"sourceRef": {"generatorRef": {
    "apiVersion": generator["apiVersion"], "kind": generator["kind"], "name": generator["metadata"]["name"]
}}}]
resources = render(root / units["openbao-bootstrap"]["path"])
assert not any(item["kind"] in {"ExternalSecret", "Password"} for item in resources)
certificates = {item["metadata"]["name"]: item for item in resources if item["kind"] == "Certificate"}
assert set(certificates) == {"openbao-ca", "openbao-server"}
assert certificates["openbao-server"]["spec"]["secretName"] == "openbao-server-tls"
assert {(item["kind"], item["namespace"], item["name"]) for item in bootstrap["healthChecks"]} == {
    ("Certificate", "openbao", name) for name in certificates
}
storage = next(item for item in resources if item["kind"] == "StorageClass")
assert storage["metadata"]["name"] == "openbao-luks"
assert storage["provisioner"] == "csi.hetzner.cloud"
assert "storageclass.kubernetes.io/is-default-class" not in storage["metadata"].get("annotations", {})
assert storage["reclaimPolicy"] == "Retain" and storage["volumeBindingMode"] == "WaitForFirstConsumer"
assert storage["parameters"] == {"csi.storage.k8s.io/node-publish-secret-name": "openbao-volume-key",
                                "csi.storage.k8s.io/node-publish-secret-namespace": "openbao"}
claim = next(item for item in resources if item["kind"] == "PersistentVolumeClaim")
assert claim["metadata"]["namespace"] == "openbao" and claim["metadata"]["name"] == "openbao-data"
assert claim["spec"]["storageClassName"] == "openbao-luks"
assert claim["spec"]["accessModes"] == ["ReadWriteOnce"]
assert claim["spec"]["resources"]["requests"]["storage"] == "10Gi"
assert claim["metadata"]["annotations"]["kustomize.toolkit.fluxcd.io/prune"] == "disabled"
assert "volumeName" not in claim["spec"] and "selector" not in claim["spec"]
assert not any(item["kind"] in {"ExternalSecret", "Password"} for item in render(app))
cluster = root / "kubernetes/clusters/main"
assert "../../platform/openbao" in yaml.safe_load((cluster / "kustomization.yaml").read_text())["resources"]
rendered = subprocess.check_output(["kubectl", "kustomize", str(cluster)], text=True)
objects = [item for item in yaml.safe_load_all(rendered) if item]
assert {item["metadata"]["name"]: item["spec"] for item in objects
        if item["kind"] == "Kustomization" and item["metadata"]["name"] in units} == units
assert not any(item["metadata"].get("name") == window for item in objects)
assert not any(item["metadata"].get("namespace") == "openbao" for item in objects)
assert not any(item["kind"] == "Kustomization" and item["metadata"]["name"] == "openbao-volume-key" for item in objects)
assert sorted(item["kind"] for item in resources) == [
    "Certificate", "Certificate", "Issuer", "Issuer", "Namespace", "PersistentVolumeClaim", "StorageClass",
]
with tempfile.TemporaryDirectory(prefix="openbao-render-") as temporary:
    scratch = Path(temporary)
    chart = args.chart
    if chart is None:
        subprocess.run(["helm", "pull", source["url"] + "@" + source["ref"]["digest"],
                        "--destination", str(scratch)], check=True)
        chart = next(scratch.glob("*.tgz"))
    metadata = yaml.safe_load(subprocess.check_output(["helm", "show", "chart", str(chart)], text=True))
    assert metadata["name"] == "app-template" and metadata["version"] == source["ref"]["tag"]
    values = scratch / "values.yaml"
    values.write_text(yaml.safe_dump(release["spec"]["values"]))
    subprocess.run(["helm", "lint", str(chart), "--values", str(values)], check=True)
    output = subprocess.check_output(["helm", "template", "openbao", str(chart),
                                     "--namespace", "openbao", "--values", str(values)], text=True)
    objects = [item for item in yaml.safe_load_all(output) if item]
    workload = next(item for item in objects if item["kind"] == "StatefulSet")
    pod = workload["spec"]["template"]["spec"]
    assert workload["metadata"]["name"] == "openbao"
    assert workload["spec"]["replicas"] == 1
    assert pod["nodeSelector"] == {"node.webgrip.io/pool": "system"}
    assert pod["securityContext"]["runAsNonRoot"]
    assert not pod["automountServiceAccountToken"]
    container = pod["containers"][0]
    assert container["readinessProbe"]["httpGet"]["path"] == "/v1/sys/health"
    assert "@sha256:" in container["image"]
    assert not container["securityContext"]["allowPrivilegeEscalation"]
    assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]
    assert container["command"] == ["bao"] and "-dev" not in container.get("args", [])
    assert not any(item["kind"] == "Secret" for item in objects)
    volumes = {item["name"]: item for item in pod["volumes"]}
    assert volumes["data"]["persistentVolumeClaim"]["claimName"] == "openbao-data"
    assert volumes["seal"]["secret"]["secretName"] == "openbao-static-seal"
    assert volumes["tls"]["secret"]["secretName"] == "openbao-server-tls"
    print("Helm lint and render passed: one restricted vault replica, existing data claim, external seal and TLS references.")
print("Kustomize passed. The one-time key source can be removed independently of storage and server.")
