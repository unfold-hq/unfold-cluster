from pathlib import Path
import subprocess

import yaml


root = Path(__file__).resolve().parents[1]
rendered = subprocess.check_output(
    ["kubectl", "kustomize", str(root / "kubernetes/platform/human-access")], text=True
)
roles = {
    item["metadata"]["name"]: item
    for item in yaml.safe_load_all(rendered)
    if item and item["kind"] == "ClusterRole"
}
for name in ("unfold-viewer", "unfold-operator"):
    if not roles[name].get("aggregationRule", {}).get("clusterRoleSelectors"):
        raise SystemExit(f"{name} must select the roles to aggregate")
for name, role in roles.items():
    if "aggregationRule" in role and "rules" in role:
        raise SystemExit(f"{name} must leave rules to the Kubernetes aggregation controller")
print("Aggregated human roles leave their rules to Kubernetes.")
