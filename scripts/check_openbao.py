"""Lint and render the dormant vault without contacting a cluster or reading secrets."""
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
unit = yaml.safe_load((app.parent / "ks.yaml").read_text())
assert release["spec"]["suspend"] and unit["spec"]["suspend"]
assert "../../platform/openbao" not in (root / "kubernetes/clusters/main/kustomization.yaml").read_text()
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
    assert workload["spec"]["replicas"] == 1
    assert pod["nodeSelector"] == {"node.webgrip.io/pool": "system"}
    assert pod["securityContext"]["runAsNonRoot"]
    assert not pod["automountServiceAccountToken"]
    container = pod["containers"][0]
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
subprocess.run(["kubectl", "kustomize", str(app)], stdout=subprocess.DEVNULL, check=True)
print("Kustomize passed. Component is dormant; bootstrap, unseal, auth and recovery remain unverified.")
