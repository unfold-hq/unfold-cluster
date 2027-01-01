import json
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
folder = root / "kubernetes/platform/ops-consoles/dashboards"
queries = {}
for filename in ("cost.yaml", "allocation.yaml"):
    dashboard = json.loads((folder / filename).read_text().split("  json: |\n")[1])
    for panel in dashboard["panels"]:
        for target in panel.get("targets", []):
            queries[panel["title"]] = target["expr"]


def sample(metric, value, labels=""):
    return dict(series=metric+'{cluster="unfold",job="kube-state-metrics"'+labels+'}', values=str(value))


def test(nodes, up=1, volumes=True, totals=None):
    data = [sample("up", up)]
    for node, cores in nodes.items():
        data.append(sample("kube_node_status_capacity", cores, f',node="unfold-{node}",resource="cpu"'))
    if volumes:
        for name in ("a", "b"):
            data.append(sample("kube_persistentvolume_info", 1, f',persistentvolume="{name}"'))
            data.append(sample("kube_persistentvolume_capacity_bytes", 10 * 2**30, f',persistentvolume="{name}"'))
        data.append(sample("kube_persistentvolumeclaim_info", 1, ',namespace="demo",volumename="a"'))
    tests = []
    for name, result in (totals or {"Fixed footprint · EUR/month": None}).items():
        expected = [] if result is None else [dict(labels="{}", value=result)]
        tests.append(dict(expr=queries[name], eval_time="0m", exp_samples=expected))
    return dict(interval="1m", input_series=data, promql_expr_test=tests)


fleet = {"cp-1": 2, "cp-2": 2, "cp-3": 4, "system-1": 4, "app-1": 4, "ci-1": 8, "burst": 8}
ok = test(fleet, totals={"Fixed footprint · EUR/month": 170.0801347, "Kubernetes nodes + IPv4": 162.94,
                         "Volumes · EUR/month": 1.144, "Above / below baseline": 30, "Unpriced fixed nodes": 0})
ok["promql_expr_test"].append(dict(expr=queries["Volume allocation · EUR/month"], eval_time="0m",
                                  exp_samples=[dict(labels='{namespace="'+ns+'"}', value=0.572)
                                               for ns in ("demo", "Unallocated")]))
for expr in queries.values():
    ok["promql_expr_test"].append(dict(expr=f"({expr}) unless on() vector(1)", eval_time="0m", exp_samples=[]))
partial = test(fleet)
partial["input_series"].append(sample("kube_persistentvolume_info", 1, ',persistentvolume="missing"'))
cases = [ok, partial, test(fleet, up=0), test(fleet, volumes=False), test(dict(fleet, **{"ci-1": 3})),
         test({n: v for n, v in fleet.items() if n != "cp-2"}),
         test(dict(fleet, **{"cp-3": 2}), totals={"Above / below baseline": 0})]
with tempfile.TemporaryDirectory() as work:
    path = Path(work) / "finops.test.yaml"
    path.write_text(json.dumps(dict(rule_files=[], fuzzy_compare=True, tests=cases)))
    subprocess.run(["promtool", "test", "rules", str(path)], check=True)
