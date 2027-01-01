import json
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
folder = root / "kubernetes/platform/ops-consoles/dashboards"
queries = {}
for filename in ("cost.yaml", "allocation.yaml", "usage.yaml"):
    dashboard = json.loads((folder / filename).read_text().split("  json: |\n")[1])
    for panel in dashboard["panels"]:
        for target in panel.get("targets", []):
            if "expr" in target:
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
ok = test(fleet, totals={"Fixed footprint · EUR/month": 176.5701347, "Kubernetes nodes + IPv4": 162.94,
                         "Volumes · EUR/month": 1.144, "Above / below baseline": 30, "Unpriced fixed nodes": 0})
ok["promql_expr_test"].append(dict(expr=queries["Volume allocation · EUR/month"], eval_time="0m",
                                  exp_samples=[dict(labels='{namespace="'+ns+'"}', value=0.572)
                                               for ns in ("demo", "Unallocated")]))
for expr in queries.values():
    expr = expr.replace("$__from", "0").replace("$__to", "3600000")
    expr = expr.replace("$__range_s", "3600").replace("$__range", "1h")
    ok["promql_expr_test"].append(dict(expr=f"({expr}) unless on() vector(1)", eval_time="0m", exp_samples=[]))
partial = test(fleet)
partial["input_series"].append(sample("kube_persistentvolume_info", 1, ',persistentvolume="missing"'))
two_hubs = test(dict(fleet, **{"app-2": 4}), totals={"Kubernetes nodes + IPv4": 198.93, "Unpriced fixed nodes": 0})
unknown_hub = test(dict(fleet, **{"app-3": 4}))
cases = [ok, two_hubs, unknown_hub, partial, test(fleet, up=0), test(fleet, volumes=False), test(dict(fleet, **{"ci-1": 3})),
         test({n: v for n, v in fleet.items() if n != "cp-2"}),
         test(dict(fleet, **{"cp-3": 2}), totals={"Above / below baseline": 0})]


def usage(minutes, observed, reference=None, expected=None, skew=0, start=0):
    interval = f"{minutes}m"
    duration = minutes * 60
    selector = ',node="unfold-ci-1",label_node_webgrip_io_pool="ci"'
    step = 3600 if minutes > 1440 else 30
    intervals = duration // step
    complete = f"1x{intervals}"
    data = [sample("up", complete), sample("kube_node_labels", reference or complete, selector)]
    for name, pool, count in observed:
        data.append(sample("kube_node_labels", f"1x{count - 1}",
                           f',node="{name}",label_node_webgrip_io_pool="{pool}"'))
    expr = queries["Temporary nodes · estimated EUR"].replace("$__range_s", str(duration + skew)).replace("$__range", interval)
    expr = expr.replace("$__from", str(start * 1000)).replace("$__to", str((start + duration + skew) * 1000))
    if step == 3600:
        expr = expr.replace(" / 120)", " / 1)").replace(" * 30 / ", " * 3600 / ")
    result = [] if expected is None else [dict(labels="{}", value=expected)]
    return dict(interval=f"{step}s", input_series=data,
                promql_expr_test=[dict(expr=expr, eval_time=interval, exp_samples=result)])


burst = [("worker-a", "ci", 122), ("worker-b", "runs", 3), ("ignore", "system", 3)]
cases.extend([usage(90, burst, expected=0.3366), usage(90, [], expected=0),
              usage(90, burst, expected=0.3366, skew=1), usage(90, burst, start=31 * 86400 - 1800),
              usage(90, burst, reference="1x10"), usage(90, [], reference="1x10"),
              usage(28 * 1440, [("long", "ci", 673)], expected=69.99),
              usage(31 * 1440, burst)])
with tempfile.TemporaryDirectory() as work:
    path = Path(work) / "finops.test.yaml"
    path.write_text(json.dumps(dict(rule_files=[], fuzzy_compare=True, tests=cases)))
    subprocess.run(["promtool", "test", "rules", str(path)], check=True)
