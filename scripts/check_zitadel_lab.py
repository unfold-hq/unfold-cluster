"""Render locally. Never print generated secrets or contact a Kubernetes API."""
import subprocess
from pathlib import Path
import sys
import yaml

root = Path(__file__).resolve().parents[1]
lab = root / "kubernetes/apps/zitadel-lab"
subprocess.run([sys.executable, "-B", str(root / "scripts/test_zitadel_lab.py")], check=True)
for path in [".", "namespace", "store", "storage", "db", "secrets", "app"]:
    subprocess.run(["kubectl", "kustomize", str(lab / path)], stdout=subprocess.DEVNULL, check=True)
print("Kustomize OK", flush=True)
spec = yaml.safe_load((lab / "app/helmrelease.yaml").read_text())["spec"]
repo = yaml.safe_load((lab / "app/repository.yaml").read_text())["spec"]["url"]
out = subprocess.check_output(
    ["helm", "template", "zitadel", "zitadel", "--repo", repo,
     "--version", spec["chart"]["spec"]["version"], "--namespace", "zitadel-lab",
     "--kube-version", "1.34.0", "--values", "-"],
    text=True, input=yaml.safe_dump(spec["values"]))
objects = [o for o in yaml.safe_load_all(out) if o]
services = {o["metadata"]["name"]: [p["port"] for p in o["spec"]["ports"]]
            for o in objects if o["kind"] == "Service"}
print("Services", services)
for name, port in [("zitadel", 8080), ("zitadel-login", 3000)]:
    if port not in services.get(name, []):
        sys.exit("Unexpected service or port: " + name)
if "iam-admin" in out or any(o["kind"] == "Secret" for o in objects):
    sys.exit("Review generated secrets or default machine owner locally. Do not share rendered YAML.")
for kind, part in [("Deployment", "api"), ("Deployment", "login"), ("Job", "setup")]:
    if not any(o["kind"] == kind and o["spec"]["template"]["metadata"].get("labels", {}).get(
            "identity.unfoldhq.dev/part") == part for o in objects):
        sys.exit("Missing network policy selector for " + part)
print("Helm render OK. Check the first owner, hooks and permissions before enabling the app.")
