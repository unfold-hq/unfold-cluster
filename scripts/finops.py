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
object_storage = 6.49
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
total = f'({compute} + {storage} + {headscale} + {snapshot:.8f} + {object_storage})'
other = f'max by (node) ({cpu},node!~"{fixed}"}})'
active = f'kube_pod_status_phase{{{scope},phase=~"Running|Pending"}} == 1'
basis = "EUR excluding VAT per full month at current capacity. List prices reviewed 2027-01-01. No invoice or usage to date."
links = [("unfold-cost", "Monthly estimate"), ("unfold-allocation", "Allocation"), ("unfold-usage", "Variable costs"), ("ploeg-spend", "Agent spend · USD")]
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
                     tags=["unfold", "ops-consoles", "finops"], time={"from": "now/M" if uid == "unfold-usage" else "now-7d", "to": "now"},
                     refresh="5m", panels=panels,
                     links=[dict(type="link", url="/d/"+key, title=name, keepTime=key != "unfold-usage")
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


panel("Fixed footprint · EUR/month", (0, 0, 8, 5), total, basis + " Includes management, snapshot and one account-wide object storage allowance.")
panel("Kubernetes nodes + IPv4", (8, 0, 6, 5), compute, basis + " Fixed pools only.")
panel("Volumes · EUR/month", (14, 0, 5, 5), storage, basis + " Provisioned size including unbound volumes.")
panel("Above / below baseline", (19, 0, 5, 5), f"{compute} - {baseline}", basis + " Nodes and IPv4 only. Positive means above.", limit=0.005)
note(5, "What this estimate covers", f"**Net EUR · monthly run-rate, not a bill.** Fixed nodes and IPv4 compared with the original €{baseline:.2f} node baseline. Adds all cluster volumes, Headscale (€{headscale:.2f} including IPv4) and a 0.429 GB snapshot. Includes one shared object storage fee (€{object_storage:.2f}). Rates reviewed 1 January 2027.\n\n**Excluded** · autoscaled and deleted servers, traffic overages, credits, subscriptions and model charges. See Variable costs for temporary nodes and agent USD.")
panel("Fixed footprint over time · EUR/month", (0, 10, 16, 8), total, basis + " Historical capacity repriced at today's assumptions.", kind="timeseries", legend="Monthly estimate")
panel("Weekly delta · EUR/month", (16, 10, 8, 8), total + " - " + total.replace("}", "} offset 7d"), basis + " Same rates and fixed add-ons for both inventories. Changes outside Kubernetes are excluded from this delta.")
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

sql_source = dict(type="grafana-postgresql-datasource", uid="ploeg-staging")


def agent_panel(title, position, query, description, unit="short", decimals=0, kind="stat", datasource=sql_source):
    panel(title, position, "", description, unit, kind=kind)
    item = panels[-1]
    item["datasource"] = datasource
    item["fieldConfig"]["defaults"]["decimals"] = decimals
    item["targets"] = [dict(refId="A", datasource=datasource, editorMode="code",
                            rawQuery=True, rawSql=query, format="time_series" if kind == "timeseries" else "table")]


def run_stat(title, position, aggregate, description, unit="short", decimals=0):
    query = f'SELECT {aggregate} AS "Value" FROM run_facts WHERE $__timeFilter(started_at)'
    agent_panel(title, position, query, description, unit, decimals)


window = "[$__range]"
seconds = "$__range_s"
fixed_ci = f'kube_node_labels{{{scope},node="unfold-ci-1",label_node_webgrip_io_pool="ci"}}'
coverage = f'clamp_max(max(count_over_time({fixed_ci}{window})) * 30 / {seconds}, 1)'
month = 'month(vector($__from / 1000)) == month(vector($__to / 1000))'
eligible = f'(({coverage} >= 0.98) and on() ({month}) and on() (vector({seconds}) <= 2592000) and on() {health})'
pool = "label_node_webgrip_io_pool"
temporary = f'kube_node_labels{{{scope},{pool}=~"ci|runs",node!~"{fixed}"}}'
samples = f'max by (node,{pool}) (count_over_time({temporary}{window}))'
hours = f'ceil({samples} / 120)'
price = f'(clamp_max({hours} * 0.1114, 69.49) + clamp_max({hours} * 0.0008, 0.50))'
estimate = f'((sum({price}) or vector(0)) and on() {eligible})'
traffic = 'node_network_transmit_bytes_total{cluster="unfold",job="node-exporter",device=~"eth[0-9]+|en[a-z0-9]+"}'
outbound = f'sum by (node) (max by (node, device) (increase({traffic}{window})))'
run_stat("Recorded agent spend · USD", (0, 0, 6, 5), "sum(cost_usd)::float8",
         "Staging runs started in the selected window. Excludes holds. May omit provider charges.", "currencyUSD", 2)
run_stat("Runs with recorded cost", (6, 0, 5, 5), "count(cost_usd)",
         "Counts non-null cost records, including recorded zeroes.")
run_stat("Runs missing cost", (11, 0, 5, 5), "count(*) FILTER (WHERE cost_usd IS NULL)",
         "Unpriced runs are absent from spend and average.")
run_stat("USD per priced Run", (16, 0, 8, 5), "avg(cost_usd)::float8",
         "Recorded staging USD divided by priced runs. No data when none are priced.", "currencyUSD", 4)
note(5, "Selected period · UTC", "Agent costs come from Ploeg staging. Do not add a provider bill for the same calls. "
     "See **Agent spend** for teams and models. The default period starts on the first of this month.\n\n"
     "Temporary capacity is a separate net EUR estimate. Use a single calendar month, up to 30 days. "
     "A missing estimate can indicate incomplete monitoring. No exchange rate is assumed.")
panel("Temporary nodes · estimated EUR", (0, 10, 7, 5), estimate,
      "Observed CPX42 and IPv4. Round started hours per node within the selected period, then cap separately.")
panel("Estimated EUR by pool", (7, 10, 10, 5), f'sum by ({pool}) ({price}) and on() {eligible}',
      "Net EUR. Empty when no temporary nodes were observed or coverage is insufficient.",
      eur, "{{label_node_webgrip_io_pool}}", "bargauge")
panel("Inventory coverage", (17, 10, 7, 5), coverage,
      "Fixed CI pool label samples versus expected 30-second scrapes. At least 98% required.", "percentunit")
panel("Estimated started hours by temporary node", (0, 15, 12, 9), f'sort_desc({hours} and on() {eligible})',
      "CPX42 servers inferred from CI and Runs pool labels. Names must be unique. Boot and teardown can be missed.",
      "short", "{{node}}", "bargauge")
panel("Transmitted bytes by node", (12, 15, 12, 9), f'sort_desc({outbound})',
      "Includes private traffic on Ethernet interfaces. Kubernetes nodes only. Not a billable traffic counter.",
      "decbytes", "{{node}}", "bargauge")
note(24, "Check against the provider", "CPX42 plus IPv4 costs €0.1122 per started hour, up to €69.99 per server each UTC month. "
     "Unregistered servers and gaps in sampling can change the invoice. Do not sum overlapping windows.\n\n"
     "Only eligible outbound traffic above the provider allowance costs extra. Check the invoice for transfer, backups, "
     "detached volumes, discounts and credits. [Billing rules](https://docs.hetzner.com/cloud/billing/faq/)")
daily = """SELECT date_trunc('day', started_at, 'UTC') AS time, sum(cost_usd)::float8 AS "Recorded USD"
FROM run_facts WHERE $__timeFilter(started_at) GROUP BY 1 ORDER BY 1"""
agent_panel("Daily recorded agent costs", (0, 29, 14, 8), daily,
            "Staging USD by UTC start date. First and last days can be partial.", "currencyUSD", 2, "timeseries")
forecast = """WITH period AS (
    SELECT date_trunc('month', now() AT TIME ZONE 'UTC') AS first_day,
           date_trunc('day', now() AT TIME ZONE 'UTC') AS today
)
SELECT CASE WHEN today - first_day >= interval '3 days' AND count(*) = count(cost_usd)
    THEN sum(cost_usd)::float8 * extract(day FROM first_day + interval '1 month' - first_day)
         / nullif(extract(day FROM today - first_day), 0) END AS "Projected USD"
FROM period JOIN run_facts ON started_at >= first_day AT TIME ZONE 'UTC'
    AND started_at < today AT TIME ZONE 'UTC'
GROUP BY first_day, today"""
agent_panel("Current month forecast · agent USD", (14, 29, 10, 8), forecast,
            "Independent of picker. Average per elapsed UTC day times days this month. Requires three full days and no unpriced records. Compares with the last full UTC month. Assumes steady demand and complete history.",
            "currencyUSD", 2)
previous = """WITH period AS (SELECT date_trunc('month', now() AT TIME ZONE 'UTC') AS first_day)
SELECT CASE WHEN count(*) = count(cost_usd) THEN sum(cost_usd)::float8 END AS "Previous USD"
FROM period JOIN run_facts ON started_at >= (first_day - interval '1 month') AT TIME ZONE 'UTC'
    AND started_at < first_day AT TIME ZONE 'UTC'"""
panels[-1]["targets"].append(dict(panels[-1]["targets"][0], refId="B", rawSql=previous))
panels[-1]["options"]["textMode"] = "value_and_name"
note(37, "Object storage · account-wide", f"The monthly estimate allocates one €{object_storage:.2f} base fee to Unfold. "
     "Even empty buckets count at €0.0104 per started hour up to this cap. The allowance is shared across projects. "
     "Extra storage and traffic require provider usage. [Quota and billing](https://docs.hetzner.com/storage/object-storage/overview/)")
for item in panels:
    item["gridPos"]["y"] += 20

gateway = dict(sql_source, uid="litellm-staging")
selected = "FROM finops.hourly_spend WHERE $__timeFilter(bucket)"
for x, title, field, description, money in [
    (0, "LiteLLM · recorded USD", "sum(usd)", "Staging gateway estimate across all routes, including Fireworks.", True),
    (6, "Fireworks · included USD", "sum(usd) FILTER (WHERE provider = 'Fireworks')",
     "Subset of LiteLLM. Excludes direct API usage, credit purchases and account adjustments.", True),
    (12, "Gateway calls", "sum(calls)", "Spend records, including calls with no recorded charge.", False),
    (18, "Calls to review", "sum(review)", "Missing spend or tokens with zero spend. Check rates, caches and credits.", False),
]:
    agent_panel(title, (x, 0, 6, 5), f'SELECT {field} AS "Value" {selected}', description,
                "currencyUSD" if money else "short", 6 if money else 0, datasource=gateway)

agent_panel("Daily gateway spend by provider", (0, 5, 10, 10),
            f"""SELECT date_trunc('day', bucket, 'UTC') AS time, provider, sum(usd) AS "USD"
{selected} GROUP BY 1, 2 ORDER BY 1, 2""",
            "LiteLLM estimates per UTC day. Missing days have no records.", "currencyUSD", 6, "timeseries", gateway)
agent_panel("Gateway usage by model", (10, 5, 14, 10),
            f"""SELECT provider AS "Provider", route AS "Model", sum(calls) AS "Calls",
sum(input_tokens) AS "Input", sum(output_tokens) AS "Output", sum(review) AS "Review",
sum(usd) AS "USD", max(bucket) AS "Last hour"
{selected} GROUP BY 1, 2 ORDER BY 7 DESC NULLS LAST""",
            "Input and output in tokens. Review counts missing charges and zero-priced token usage. Latest UTC hour with data.",
            "none", 0, "table", gateway)
panels[-1]["options"] = dict(showHeader=True, cellHeight="sm")
panels[-1]["fieldConfig"]["overrides"] = [
    dict(matcher=dict(id="byName", options="USD"), properties=[dict(id="decimals", value=6)]),
    dict(matcher=dict(id="byName", options="Last hour"), properties=[dict(id="unit", value="dateTimeAsIso")]),
]
note(15, "Read before adding costs", "LiteLLM is the staging gateway. Fireworks is included. Ploeg below can record "
     "the same calls. Use one source per charge. The Hetzner route reports zero locally. Verify its invoice. "
     "Use whole UTC hours. Partial hours are selected by start time. Missing data is unknown.\n\n"
     "Reconcile Fireworks usage against credits and direct calls separately. A prepaid top-up funds future calls.")
note(62, "Costs outside the gateway", "See the monthly estimate for nodes, IPs, disks, snapshots, private access "
     "and object storage. Check provider invoices for storage overages, transfer and inference.\n\n"
     "Manual checks · domain renewals, DNS and tunnels, GitHub Actions and packages, shared state and backups, "
     "desktop AI subscriptions and direct API keys. Allocate only the Unfold share, once. No account feed means unknown.")
for item in panels:
    item["gridPos"]["y"] += 12

provider_period = """WITH period AS (
    SELECT date_trunc('month', now() AT TIME ZONE 'UTC')::date AS first_day,
           (now() AT TIME ZONE 'UTC')::date AS today
), gateway_days AS (
    SELECT DISTINCT (bucket AT TIME ZONE 'UTC')::date AS day
    FROM finops.hourly_spend, period
    WHERE provider = 'Fireworks' AND calls > 0
      AND bucket >= first_day::timestamp AT TIME ZONE 'UTC' AND bucket <= now()
), evidence AS (
    SELECT count(f.day) AS imported, max(synced_at) AS latest,
           bool_and(complete) AND count(f.day) = extract(day FROM max(today)) AS covered,
           sum(nanos) FILTER (WHERE observed) AS rated,
           bool_or(g.day IS NOT NULL AND observed IS NOT TRUE) AS gateway_only,
           bool_or(observed AND g.day IS NULL) AS key_only
    FROM finops.fireworks_daily f FULL JOIN gateway_days g USING (day)
    CROSS JOIN period WHERE day BETWEEN first_day AND today
)
"""
provider_month = provider_period + """SELECT CASE WHEN latest > now() - interval '3 hours'
    THEN (rated / 1000000000)::float8 END AS "Attributed USD" FROM evidence"""
agent_panel("Fireworks · staging key USD this month", (0, 0, 8, 5), provider_month,
            "UTC month to date. Reported serverless rows only. A partial subtotal excludes unmatched gateway estimates.",
            "currencyUSD", 9, datasource=gateway)
agent_panel("Staging key · days covered this month", (8, 0, 8, 5),
            """SELECT count(*) FILTER (WHERE complete AND synced_at > now() - interval '3 hours')::float8
/ extract(day FROM now() AT TIME ZONE 'UTC') AS "Coverage" FROM finops.fireworks_daily
WHERE day BETWEEN date_trunc('month', now() AT TIME ZONE 'UTC')::date AND (now() AT TIME ZONE 'UTC')::date
HAVING count(*) > 0""", "Includes today so far. Only days confirmed complete by the provider count.",
            "percentunit", 1, datasource=gateway)
agent_panel("Fireworks · last sync", (16, 0, 8, 5),
            'SELECT extract(epoch FROM now() - max(synced_at))::float8 AS "Age" FROM finops.fireworks_daily',
            "Hourly refresh. After three hours the month total expires.", "s", 0, datasource=gateway)
agent_panel("Fireworks · daily staging key USD", (0, 5, 14, 7),
            """SELECT day::timestamp AT TIME ZONE 'UTC' AS time,
CASE WHEN observed THEN (nanos / 1000000000)::float8 END AS "Rated USD"
FROM finops.fireworks_daily WHERE $__timeFilter(day::timestamp AT TIME ZONE 'UTC') ORDER BY day""",
            "Selected UTC day starts. Only reported rows have a price. Current day is partial.",
            "currencyUSD", 9, "timeseries", gateway)
agent_panel("Fireworks · attribution status", (14, 5, 10, 3),
            provider_period + """SELECT CASE
    WHEN latest <= now() - interval '3 hours' THEN 'Sync overdue'
    WHEN gateway_only AND key_only THEN 'Unmatched days on both sides'
    WHEN gateway_only THEN 'Gateway calls without staging key costs'
    WHEN imported = 0 THEN 'Waiting for first sync'
    WHEN rated IS NULL AND covered THEN 'No usage reported for staging key'
    WHEN rated IS NULL THEN 'No matching usage · coverage incomplete'
    WHEN NOT covered THEN 'Partial · known charges only'
    WHEN key_only THEN 'Staging key · no matching gateway calls'
    ELSE 'Staging key · matched by UTC day'
END AS "Status" FROM evidence""",
            "Compares daily presence through the current UTC month. Same-day activity cannot prove individual calls match.",
            "none", 0, datasource=gateway)
panels[-1]["options"]["reduceOptions"]["fields"] = "/^Status$/"
note(8, "What counts towards Unfold", "Dedicated staging key only. Check other keys in [Fireworks](https://app.fireworks.ai/account/usage/). "
     "Gateway and Ploeg estimates can overlap. Never add them to provider costs.")
panels[-1]["gridPos"].update(x=14, w=10, h=4)
for item in panels:
    if item["type"] == "text":
        continue
    label = "No samples in this period"
    if item["datasource"] == gateway:
        label = "No matching gateway usage"
        if "finops.fireworks_daily" in item["targets"][0]["rawSql"]:
            label = "No reported cost rows"
        if item["title"] in ("Fireworks · last sync", "Staging key · days covered this month"):
            label = "Waiting for first sync"
    elif item["datasource"] == sql_source:
        label = "No priced runs"
        if item["title"].startswith("Current month forecast"):
            label = "Insufficient history"
    item["fieldConfig"]["defaults"]["noValue"] = label
save("usage.yaml", "unfold-usage", "Variable costs")
