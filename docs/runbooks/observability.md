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
