from copy import deepcopy
from pathlib import Path
import subprocess
import yaml

root = Path(__file__).resolve().parents[1] / "kubernetes"


def manifests(path):
    rendered = subprocess.check_output(["kubectl", "kustomize", str(root / path)], text=True)
    return [item for item in yaml.safe_load_all(rendered) if item]


def labels(name):
    return {"app.kubernetes.io/name": name}


def route_is_scoped(policy):
    return policy == {
        "endpointSelector": {"matchLabels": labels("external-secrets")},
        "egress": [{
            "toEndpoints": [{"matchLabels": {"k8s:io.kubernetes.pod.namespace": "openbao", **labels("openbao")}}],
            "toPorts": [{"ports": [{"port": "8200", "protocol": "TCP"}]}],
        }],
    }


policies = manifests("platform/external-secrets/app")
outbound, = [item["spec"] for item in policies if item["kind"] == "CiliumNetworkPolicy"
             and item["metadata"]["namespace"] == "external-secrets"
             and item["metadata"]["name"] == "external-secrets-openbao-local"]
assert route_is_scoped(outbound)
for missing in ("k8s:io.kubernetes.pod.namespace", "app.kubernetes.io/name"):
    broad = deepcopy(outbound)
    del broad["egress"][0]["toEndpoints"][0]["matchLabels"][missing]
    assert not route_is_scoped(broad)
raft = deepcopy(outbound)
raft["egress"][0]["toPorts"][0]["ports"][0]["port"] = "8201"
assert not route_is_scoped(raft)
assert not route_is_scoped({**outbound, "endpointSelector": {}})

vault = manifests("platform/openbao/app")
inbound, = [item["spec"] for item in vault if item["kind"] == "NetworkPolicy"
            and item["metadata"]["namespace"] == "openbao" and item["metadata"]["name"] == "openbao"]
assert inbound["podSelector"] == {"matchLabels": labels("openbao")}
assert {
    "from": [{
        "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "external-secrets"}},
        "podSelector": {"matchLabels": labels("external-secrets")},
    }],
    "ports": [{"port": 8200, "protocol": "TCP"}],
} in inbound["ingress"]
store = yaml.safe_load((root / "apps/zitadel-lab/store/store.yaml").read_text())
assert store["spec"]["provider"]["vault"]["server"] == "https://openbao.openbao.svc.cluster.local:8200"
print("The controller and vault policies agree on the lab store HTTPS port.")
