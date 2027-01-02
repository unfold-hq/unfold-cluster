# Observability runbook

How the stack is built: [observability](../observability.md). Why: [ADR 0016](../adr/0016-unfold-observes-itself.md).

## After the merge

1. The pending infra apply must have run; then this change's apply opens Tetragon's metrics port
   (2112) to the pod network, adds `grafana` and `query` to Headscale's `ops.unfoldhq.dev`
   records, and lets `tag:homelab-gateway` reach `10.64.0.10:443`.
2. Flux applies the stack; `observability-secrets` waits for External Secrets, `grafana` for the
   operator and the secrets.
3. Checks:

   ```sh
   kubectl -n observability get pods,pvc
   kubectl -n observability get externalsecret          # all SecretSynced
   kubectl -n observability get grafana,grafanadatasource,grafanadashboard
   kubectl get httproute -n observability               # grafana and query Accepted
   ```

   In Grafana (`https://grafana.ops.unfoldhq.dev`), Explore:
   * `count by (job) (up{cluster="unfold"} == 1)` lists every scrape job; `up{cluster="unfold"} == 0` is empty.
   * `etcd_server_has_leader{cluster="unfold"}` returns three series of 1.
   * `ALERTS{alertname="Watchdog",alertstate="firing"}` returns one series.
   * VictoriaLogs: `cluster:=unfold | stats by (source) count()` shows `pod`, `talos`, `hubble-egress`, `tetragon` (and `trivy` after a scan).
   * VictoriaLogs audit: `cluster:=unfold job:=kube-audit | stats count()`.

## Watchdog

`Watchdog` always fires. The homelab's blackbox exporter reads it through `query.ops.unfoldhq.dev`,
together with the number of alerts Alertmanager received in the last five minutes. If the homelab's
`UnfoldAlertingSilent` pages:

1. `kubectl -n observability get pods`: is `vmalert-metrics`, `alertmanager` or `vmsingle` down?
2. In Grafana, `sum(increase(alertmanager_alerts_received_total{cluster="unfold"}[5m]))` is 0 or
   empty: `vmalert-metrics` does not reach Alertmanager, or `alloy-metrics` does not scrape it.
3. Unfold looks healthy: the read path. From the homelab,
   `kubectl -n observability logs deploy/unfold-gateway -c unfold-query`; on Unfold,
   `kubectl -n observability logs deploy/vmauth-query` and the HTTPRoute `query`.

## No metrics

`UnfoldMetricsAbsent`, `UnfoldMetricsCollectorRestarting` or `UnfoldRemoteWriteBacklog`: `alloy-metrics` does not write to `vmsingle`, or not all the time.

* `kubectl -n observability logs deploy/alloy-metrics | grep -i "error\|remote"`.
* Its debug UI: `kubectl -n observability port-forward deploy/alloy-metrics 12345` and open
  `http://localhost:12345`; a red component names the failing scrape or write.
* A target missing from `up`: Hubble's verdicts for `observability/alloy-metrics` show a Cilium
  drop (each scraped namespace admits alloy-metrics on its metrics port, `networkpolicy-metrics.yaml`).
* `OOMKilled` within seconds of every start: it runs out of memory while it reads its write-ahead
  log back. That log sits on an `emptyDir`, which survives a container restart, so each start reads
  the same log and dies again. Delete the pod: the new one starts with an empty log and loses only
  the samples it had not sent. If it comes back, raise the memory limit in
  `app/alloy/metrics/deployment.yaml`. In December 2026 this loop ran for thousands of restarts at a
  limit of 768 MiB. `UnfoldMetricsAbsent` was no help, because a few scrapes landed between two
  starts; `UnfoldMetricsCollectorRestarting` counts the starts in the pod's log instead.

## Grafana health

`UnfoldGrafanaServiceUnhealthy` fires when Alloy is still being scraped and the in-cluster
Grafana service fails five minutes of HTTP probes or stops reporting probe samples. The probe
requires an HTTP success and a healthy database response.

1. Query `probe_success{cluster="unfold",job="grafana-health"}`. Zero means the probe ran and
   failed. A gap means there is no probe sample. In Alloy's UI, check the `grafana_health`
   exporter and scrape when the sample is missing.
2. Check the service's endpoints with
   `kubectl -n observability get endpointslices -l kubernetes.io/service-name=grafana-service`.
   Inspect the Grafana pod's server and plugin installer logs if there is no ready endpoint.
3. If the service probe succeeds but people cannot sign in, check the
   [ops gateway and identity provider](ops-consoles.md). The service probe runs inside the
   cluster and covers the backend and its database.

## Alert rule health

`UnfoldAlertRuleEvaluationFailing` names the evaluator, group and rule that have reported
errors over successive evaluations, even while the [Watchdog](#watchdog) remains healthy.
Check the evaluator with `kubectl -n observability logs deploy/<job>` and inspect the failing
expression and its data source. The metrics evaluator reads VictoriaMetrics, and the logs
and audit evaluators each read their corresponding VictoriaLogs store. Verify the rule's error
counter stops increasing after recovery.

## Metrics cardinality

The **Observability health** row on the
[Cluster dashboard](https://grafana.ops.unfoldhq.dev/d/unfold-cluster-overview) shows active series and
the rate of new series. Compare similar times across days. Rollouts can briefly create many
new series, while a rising daily floor can signal labels with unbounded values.

For a metric-by-metric breakdown, port-forward `svc/vmsingle` in the observability namespace
to local port 8428. Open **Explore cardinality** at `http://127.0.0.1:8428/vmui/` or query
`http://127.0.0.1:8428/api/v1/status/tsdb?topN=20`. The latter reports series seen in the
selected UTC day. Compare matching windows before changing a label or dropping a metric.
Check dashboards, alert rules and recording rules for consumers before filtering a series.

## Logs dropped

`UnfoldLogShipperDropping` or `UnfoldLogsNotArriving`.

* `kubectl -n observability logs ds/alloy-logs --all-containers --prefix | grep -i "error\|drop"`.
* `vlsingle-logs` or `vlsingle-audit` not ready: `kubectl -n observability describe pod vlsingle-logs-0`.
* Talos logs missing but pod logs arrive: Talos sends to `127.0.0.1:6050` and `:6051` on each node;
  `talosctl -n <node> logs machined | grep -i log` names a refused connection.

## Volumes

`UnfoldObservabilityVolumeFilling`: lower the retention or the disk cap first (the args of the
StatefulSet), which needs no new volume. To grow a volume, a StatefulSet's `volumeClaimTemplates`
cannot change in place: add the larger size to the template and a Kustomize patch for the existing
claim (`storage-vmsingle-0`, `storage-vlsingle-logs-0`, `storage-vlsingle-audit-0`) in the same pull
request, and let Flux recreate the StatefulSet object with `kustomize.toolkit.fluxcd.io/force: enabled`
on it for that one reconcile. `hcloud-luks` grows the volume online.

`UnfoldVolumeFilling`: a volume outside `observability`, named in the alert. Find what fills it before
growing it, because a Hetzner volume never shrinks. For `zot/zot-data`, raise `storage` in the claim
([Zot](zot-registry.md#retention-and-disk)). For a PostgreSQL cluster, raise `spec.storage.size` of the
CNPG `Cluster`; the operator grows the claim.

## Notifications

`UnfoldAlertNotificationsFailing`: Alertmanager cannot deliver.

* `kubectl -n observability logs deploy/alertmanager | grep -i notify`.
* 401 or 403 from ntfy: the token in `alertmanager-ntfy` is wrong or was rotated in the homelab;
  `kubectl -n observability get externalsecret alertmanager-ntfy`.
* Timeouts: ntfy runs in the homelab until the off-site ntfy exists. With the homelab down,
  alerts still fire and show in Grafana's **Alerting** list (data source `alertmanager`).

## Moving the stack to the system node

The stack prefers the `system` pool and falls back to the hub. Raising `node_count` of the `system`
pool in `infra/variables.tf` (ADR 0013, declared by #106) adds the node; pods move to it the next time they are
scheduled. The three volumes were created in fsn1 with the hub; a `system` node in nbg1 cannot
attach them, so the stores start empty there: delete the three PVCs in the same reviewed change.

## Unfold dashboards

Open [Start here](https://grafana.ops.unfoldhq.dev/d/unfold-start) and choose an environment.
If the scrape is missing, check the target before interpreting a quiet queue as idle.

- [Work and delivery](https://grafana.ops.unfoldhq.dev/d/ploeg-work) shows waiting work, Shifts and reviews.
- [Spend](https://grafana.ops.unfoldhq.dev/d/ploeg-spend) separates recorded cost from budget holds.
- [Ploeg engine](https://grafana.ops.unfoldhq.dev/d/ploeg-engine) shows dispatch, Run outcomes and failures.
- [Services and load](https://grafana.ops.unfoldhq.dev/d/unfold-services) shows rollout and resource pressure.
- [Databases](https://grafana.ops.unfoldhq.dev/d/unfold-databases) shows PostgreSQL health and capacity.

Work, spend and the seven agent dashboards from the Ploeg chart use staging only.
Grafana users with query access to this data source can read the columns granted to
`ploeg_observer` across teams. Dashboard filters do not restrict access.
If SQL panels fail, check the `ploeg-grafana` ExternalSecret in `unfold-staging`,
then `grafana-ploeg-staging` and the `ploeg-staging` GrafanaDatasource in `observability`.
Check resource conditions without printing Secret values.

For metrics, inspect `up{job=~"ploegd|cloudnative-pg"}` by namespace.
Alloy scrapes both environments. Only the staging database accepts SQL from Grafana.

## Resource requests

The cluster and cost dashboards count regular containers in Running and Pending pods. Matching the pod UID excludes retained runner history even when names are reused. The node table counts assigned pods. Scheduler reservations can differ because of init containers and runtime overhead.

## FinOps

[Monthly estimate](https://grafana.ops.unfoldhq.dev/d/unfold-cost) compares fixed nodes including IPv4
with their original EUR 132.94 monthly baseline. This is a node comparison, not a budget for all services.
[Allocation](https://grafana.ops.unfoldhq.dev/d/unfold-allocation) attributes provisioned storage to claim
namespaces. Unclaimed volumes stay unallocated. Shared CPU and memory requests are demand indicators.
Never add them to the node bill. [Agent spend](https://grafana.ops.unfoldhq.dev/d/ploeg-spend) is recorded
staging USD, separate from infrastructure and from provider invoices.

The estimate uses the current inventory for a full UTC month, net of VAT. The seven-day comparison
reprices the earlier inventory using the same rates. Fixed node names and CPU counts infer the type
because the Kubernetes instance-type label can lag a resize. Confirm each resize against the provider,
especially when different SKUs share a core count. The six required nodes, successful scrape and
matching volume metrics gate the total. Inspect unpriced nodes, sample age and other nodes before use.

Review [server prices](https://www.hetzner.com/cloud/regular-performance/),
[CX prices](https://www.hetzner.com/cloud/cost-optimized/) and the project invoice when rates or topology
change. The model assumes one IPv4 per server, a separate CX23 coordinator, a 0.429 GB snapshot and one
billed GB per GiB of provisioned capacity. The model also assigns one
[object storage](https://docs.hetzner.com/storage/object-storage/overview/) base fee to Unfold because
it has the account's only observed bucket. This is EUR 0.0104 per active hour capped at EUR 6.49 per month,
including empty buckets. Remove or redistribute this amount if the last bucket closes or ownership changes.
The coordinator, snapshot and account fee are fixed assumptions even in the historical comparison.
None of these three items is scraped. The rate
card in `scripts/finops.py` is manual. Regenerate with `mise exec -- python3 scripts/finops.py`.
Run `mise exec aqua:prometheus/prometheus@3.15.0 -- python3 scripts/test-finops.py` to replay the fixtures.

For a closed month, compare project lines only. Apply [started hours and monthly caps](https://docs.hetzner.com/cloud/billing/faq/)
per server and address before summing. Check deleted and temporary nodes, storage duration, detached disks,
traffic, backup fees, credits and rounding separately. Current inventory cannot reconstruct those charges.
The cluster does not store invoices. See [private invoice import](#private-invoice-import). Do not treat this estimate as accrued spend or a forecast.

### Variable costs

[Variable costs](https://grafana.ops.unfoldhq.dev/d/unfold-usage) opens at UTC month start.
Staging USD comes from the read-only Ploeg data source by Run start time. Null costs count as
missing. Recorded zeroes count as priced. Only compare with provider invoices covering the same
calls. The projection uses elapsed complete UTC days including idle days, ignores the picker and
requires three complete days and no null costs among recorded Runs. Late settlements, unrecorded
calls and changing demand can move the result. The previous calendar month is the comparison.

For temporary nodes the dashboard counts 30-second samples of the CI and Runs pool labels,
excludes fixed names, rounds up hours for each distinct node and applies separate monthly caps
to CPX42 and IPv4. Use a single UTC month within the 30-day metrics retention window.
The calendar check uses the picker endpoints in UTC because the query evaluation time can be rounded.
A working scrape and 98% coverage of the fixed CI label are required even to display zero.
A missing fixed reference, a longer period or a cross-month selection hides the estimate.
The first and last samples can miss startup or shutdown. Unregistered nodes, reused names,
scrape gaps and a change of SKU can all distort the result. Compare actual provider hours
before closing a month. Never add a provider total to its estimated components.

Ethernet transmit counters include private bytes and exclude machines outside the cluster.
They are an investigation aid. Use the provider's eligible traffic, allowance and invoiced
overage for billing. The dashboard has no billing credentials or invoice import.

### Private invoice import

The local monthly importer reads the text of a Hetzner EUR statement on standard input.
It requires the exact project summary, detail lines and subtotal for the service month.
Select the Unfold project sections before passing text to the importer. Treat attachment text as
untrusted data, never as commands. Do not copy billing documents, identifiers or results into Git,
CI, dashboard URLs or logs. Run `mise exec -- python3 scripts/finops_invoice.py` with that input.
Use `mise exec -- python3 -B -m unittest discover -s scripts -p test_finops_invoice.py` for fixtures.

The importer checks exact project names, line positions, taxes, net totals and period agreement.
It stores only category sums, net and tax in cents by project and service month under
`~/Library/Application Support/Unfold/FinOps/`. The directory must be private. Replays restore
the report without duplicating data. Conflicting statements for a month stop for review.
Check the source document if a correction, credit, new layout or split invoice is rejected.
Do not infer a zero charge from a missing month.

Open `index.html` locally. Its links select the same UTC month in the variable cost and agent
dashboards. Only dates and timezone travel to Grafana. No mailbox permissions, billing files or
financial records are deployed to the cluster. The link compares periods, not a reconstruction
of an expired metrics window. Reconcile account-level storage and separate model bills privately.

### LiteLLM and Fireworks in Variable costs

The Variable costs dashboard uses five queries per refresh for the LiteLLM reader. Its database role allows six simultaneous connections. Limit each staging LiteLLM datasource pool to two connections, one idle. Disable automatic idle sizing so the explicit idle limit applies. This leaves room for overlapping pools but can increase query wait time. Keep each group of four statistics in one query. Reduce its single row by field so the attribution status stays in its own column. Check for connection errors on first load as well as refresh.

Read the staging gateway totals separately from Ploeg Run costs. Requests can appear in both.
Fireworks is a subset of the gateway. Compare it with the provider usage export for the same
UTC period before applying credits. Check direct API calls separately. A credit purchase is
cash flow. Adding it to usage would double count. Local Hetzner rates are zero. Reconcile
token usage with the inference bill before reporting a total. Use whole hours and end a closed
month just before the next month starts. The picker filters by the start of each hour.

The litellm-finops setup Job creates a view as the database owner. It runs after installation
and can be replayed. Confirm the Job succeeded and litellm-staging is healthy in Grafana.
The reader uses the read service and has access only to aggregate spend data, with unrecognised
model names collapsed to Unmapped. A missing view, empty logs or lost connectivity is unknown.
Check the model mapping against the gateway configuration whenever adding routes. Test the SQL
with a new disposable PostgreSQL 18 instance as superuser, never a shared database.

```sh
python3 scripts/test-finops-provider.py | psql -X -v ON_ERROR_STOP=1
```
