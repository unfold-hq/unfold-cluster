import json
import sys
from pathlib import Path
from textwrap import indent

root = Path(__file__).resolve().parents[1]
folder = root / "kubernetes/platform/ops-consoles/dashboards"
source = dict(type="prometheus", uid="unfold-prometheus")
eur = "currency:financial:€"
scope = 'cluster="unfold",job="kube-state-metrics"'
cpu = 'kube_node_status_capacity{' + scope + ',resource="cpu"'
fixed = 'unfold-(cp-[123]|system-1|app-[0-9]+|ci-1)'
nodes = f'max by (node) ({cpu},node=~"{fixed}"}})'
prices = [
    ("cp-[123]", 2, 5.49),
    ("cp-[123]|system-1", 4, 35.49),
    ("app-[0-9]+", 4, 8.49),
    ("ci-1", 8, 69.49),
    ("ci-1", 16, 29.49),
]
ipv4 = 0.50
volume_rate = 0.0572
headscale = 5.49 + ipv4
snapshot = 0.429 * 0.0143
baseline = 132.94
servers = " or ".join(
    f'(max by (node) ({cpu},node=~"unfold-({pattern})"}} == {cores}) * 0 + {price} + {ipv4})'
    for pattern, cores, price in prices
)
health = f'(min(up{{{scope}}}) == 1)'
required = f'max by (node) ({cpu},node=~"unfold-(cp-[123]|system-1|app-1|ci-1)"}})'
complete = f'({health} and on() (count({servers}) == count({nodes})) and on() (count({required}) == 6))'
compute = f'(sum({servers}) and on() {complete})'
pvs = f'max by (persistentvolume) (kube_persistentvolume_capacity_bytes{{{scope}}})'
info = f'max by (persistentvolume,namespace) (label_replace(kube_persistentvolumeclaim_info{{{scope},volumename!=""}}, "persistentvolume", "$1", "volumename", "(.+)"))'
sizes = f'({pvs} / 2^30 * {volume_rate})'
inventory = f'max by (persistentvolume) (kube_persistentvolume_info{{{scope}}})'
storage = f'(sum({sizes}) and on() {health} and on() (count({inventory} and on(persistentvolume) {pvs}) == count({inventory})))'
total = f'({compute} + {storage} + {headscale} + {snapshot:.8f})'
other = f'max by (node) ({cpu},node!~"{fixed}"}})'
active = f'kube_pod_status_phase{{{scope},phase=~"Running|Pending"}} == 1'
basis = "EUR excluding VAT per full month at current capacity. List prices reviewed 2027-01-01. No invoice or usage to date."
links = [("unfold-cost", "Monthly estimate"), ("unfold-allocation", "Allocation"), ("ploeg-spend", "Agent spend · USD")]
panels = []


def panel(title, position, expr, description, unit=eur, legend="", kind="stat", limit=None):
    x, y, w, h = position
    single = kind != "timeseries"
    defaults = dict(unit=unit, decimals=2, noValue="Unavailable", color=dict(mode="palette-classic"))
    if limit is not None:
        defaults.update(color=dict(mode="thresholds"), thresholds=dict(mode="absolute", steps=[
            dict(value=None, color="green"), dict(value=limit, color="red")]))
    if kind == "stat":
        options = dict(graphMode="none", colorMode="value", reduceOptions=dict(calcs=["lastNotNull"]))
    elif kind == "bargauge":
        options = dict(orientation="horizontal", displayMode="basic", reduceOptions=dict(calcs=["lastNotNull"]))
        defaults["min"] = 0
    else:
        options = dict(legend=dict(displayMode="list", placement="bottom"), tooltip=dict(mode="multi"))
    panels.append(dict(id=len(panels)+1, title=title, description=description, type=kind,
                       gridPos=dict(x=x, y=y, w=w, h=h), datasource=source, options=options,
                       fieldConfig=dict(defaults=defaults, overrides=[]),
                       targets=[dict(refId="A", datasource=source, expr=expr, instant=single,
                                     range=not single, legendFormat=legend or title)]))


def note(y, title, content):
    panels.append(dict(id=len(panels)+1, type="text", title=title, gridPos=dict(x=0, y=y, w=24, h=5),
                       options=dict(mode="markdown", content=content)))


def save(filename, uid, title):
    dashboard = dict(uid=uid, title="Unfold / FinOps / " + title, schemaVersion=41, timezone="utc",
                     tags=["unfold", "ops-consoles", "finops"], time={"from": "now-7d", "to": "now"},
                     refresh="5m", panels=panels,
                     links=[dict(type="link", url="/d/"+key, title=name, keepTime=True)
                            for key, name in links if key != uid])
    manifest = f"""---
apiVersion: grafana.integreatly.org/v1beta1
kind: GrafanaDashboard
metadata:
  name: {uid}
spec:
  allowCrossNamespaceImport: true
  folderRef: unfold
  instanceSelector:
    matchLabels:
      grafana.webgrip.io/instance: unfold
  json: |
"""
    path = folder / filename
    content = manifest + indent(json.dumps(dashboard, ensure_ascii=False, indent=2), "    ") + "\n"
    if "--check" in sys.argv:
        if path.read_text() != content:
            sys.exit(f"Regenerate {filename} with scripts/finops.py")
    else:
        path.write_text(content)
    panels.clear()


panel("Fixed footprint · EUR/month", (0, 0, 8, 5), total, basis + " Includes separate management and snapshot estimates.")
panel("Kubernetes nodes + IPv4", (8, 0, 6, 5), compute, basis + " Fixed pools only.")
panel("Volumes · EUR/month", (14, 0, 5, 5), storage, basis + " Provisioned size including unbound volumes.")
panel("Above / below baseline", (19, 0, 5, 5), f"{compute} - {baseline}", basis + " Nodes and IPv4 only. Positive means above.", limit=0.005)
note(5, "What this estimate covers", f"**Net EUR · monthly run-rate, not a bill.** Fixed nodes and IPv4 compared with the original €{baseline:.2f} node baseline. Adds all cluster volumes, Headscale (€{headscale:.2f} including IPv4) and an assumed 0.429 GB snapshot. Rates reviewed 1 January 2027.\n\n**Excluded** · autoscaled and deleted servers, traffic overages, credits, subscriptions and model charges. See Allocation for other nodes and Agent spend for recorded staging USD.")
panel("Fixed footprint over time · EUR/month", (0, 10, 16, 8), total, basis + " Historical capacity repriced at today's assumptions.", kind="timeseries", legend="Monthly estimate")
panel("Weekly delta · EUR/month", (16, 10, 8, 8), total + " - " + total.replace("}", "} offset 7d"), basis + " Same rates for both inventories.")
panel("Unpriced fixed nodes", (0, 18, 8, 4), f"count({nodes}) - count({servers})", "Unexpected CPU count for the configured pool. Investigate before relying on totals.", "short", limit=1)
panel("Last inventory sample · age", (8, 18, 8, 4), f"time() - min(timestamp({cpu}}}))", "Seconds since the oldest node capacity sample.", "s", limit=150)
panel("Provisioned volumes", (16, 18, 8, 4), f"count({pvs})", "Kubernetes persistent volumes, including shared services.", "short")
save("cost.yaml", "unfold-cost", "Monthly estimate")

panel("Fixed nodes · EUR/month with IPv4", (0, 0, 12, 10), f"sort_desc({servers})", basis + " Pool and CPU identify the assumed tariff.", legend="{{node}}", kind="bargauge")
allocation = f'({sizes} * on(persistentvolume) group_left(namespace) {info}) or label_replace(({sizes} unless on(persistentvolume) {info}), "namespace", "Unallocated", "persistentvolume", ".+")'
panel("Volume allocation · EUR/month", (12, 0, 12, 10), f"sort_desc(sum by (namespace) ({allocation}))", basis + " Claim namespace or Unallocated. Included in the monthly estimate.", legend="{{namespace}}", kind="bargauge")
for i, (resource, factor, unit) in enumerate([("cpu", "", "short"), ("memory", " / 2^30", "gbytes")]):
    expr = f'sum by (namespace) (kube_pod_container_resource_requests{{{scope},resource="{resource}"}} and on(cluster,namespace,pod,uid) ({active})){factor}'
    panel(["CPU requested · cores", "Memory requested · GiB"][i], (12*i, 10, 12, 9), f"sort_desc({expr})", "Regular containers in Running or Pending pods. Not billed usage.", unit, "{{namespace}}", "bargauge")
panel("CPU used by node", (0, 19, 12, 8), '1 - avg by (node) (rate(node_cpu_seconds_total{cluster="unfold",mode="idle"}[5m]))', "Five-minute CPU use. Check peaks before reducing capacity.", "percentunit", "{{node}}", "timeseries")
panel("Other nodes · vCPU outside estimate", (12, 19, 12, 8), other, "Includes overflow and unknown names. Empty when none observed or metrics missing.", "short", "{{node}}", "timeseries")
note(27, "Allocation boundaries", "Shared nodes are priced once. Namespace requests indicate demand and do not add to the bill. Unattached provider disks are invisible to Kubernetes. Check overflow separately. CPX42 with IPv4 costs €0.1122 per started hour, capped at €69.99 per server each UTC month. [Billing rules](https://docs.hetzner.com/cloud/billing/faq/)")
save("allocation.yaml", "unfold-allocation", "Allocation")
