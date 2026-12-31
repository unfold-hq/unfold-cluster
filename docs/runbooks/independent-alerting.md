# Independent alert delivery

This is a proposed cutover. The [overlay](../../kubernetes/platform/observability/independent/kustomization.yaml)
is outside the running cluster root. Until activation the existing ntfy delivery and remote watchdog remain in place.

## What gets attention

Only the incidents channel should interrupt a person. Assign a different Slack incoming webhook to each
destination, all in the Unfold workspace. Each webhook is bound to its destination in Slack. No bot token
or message history access is needed. The [routing table](../../kubernetes/platform/observability/independent/alertmanager.yml)
uses the first matching route. It sends a separate recovery notification when a group clears.
It does not edit an existing Slack message or require a relay.

| Destination | Owner and action | Repeat |
| --- | --- | --- |
| heartbeat | External cron monitor only. Alert the on-call person through an independent route if absent for five minutes. | 1 min |
| incidents | On-call operator. Protect data, restore a failed notification path or handle a critical outage. | 4 h |
| audit | Security owner. Check administrative access against approved changes and investigate runtime warnings. Critical runtime detections still interrupt on-call. | 24 h |
| releases | Release owner. Check staging rollout events against the expected revision. | 12 h |
| execution | Workload owner. Inspect worker, workspace or inference warnings. | 24 h |
| warnings | Platform owner. Triage other warnings and unclassified alerts. | 12 h |

A delivery failure can affect Slack itself. Configure the external monitor's own contact and an independent
outage probe outside both the cluster and the homelab. Watchdog proves the rule-to-HTTP path only.
Unrelated informational alerts stay silent. Slack receives the alert name, count, namespace and service,
with a link to Grafana. Raw audit details and log lines stay inside the cluster.

## Before changing delivery

1. Register the incoming webhooks and an Oh Dear cron monitor accepting HTTP POST at
   `ping.ohdear.app`. Confirm one minute between pings and test the monitor's own outage contact separately.
2. Follow [Connect the independent store](#connect-the-independent-store) below. The owner
   provisions the six properties listed in
   [the ExternalSecret](../../kubernetes/platform/observability/independent/destinations/external.yaml).
   Keep the values outside Git and command history.
3. Reconcile only the [destinations directory](../../kubernetes/platform/observability/independent/destinations/kustomization.yaml)
   through a reviewed change. Check the ExternalSecret is Ready and its six properties pass the format check.
   Confirm that the five Slack webhooks point to five different destinations.
4. Run `mise exec -- ./scripts/test-alert-routing.sh` with amtool on PATH. The metrics CI job runs
   this check using its pinned tool. This tests matching and rendering without sending a notification.
5. In a separate reviewed change, replace the `app` resource in
   [the observability root](../../kubernetes/platform/observability/kustomization.yaml) with `independent`.
   Update the test that currently enforces dormancy to require the overlay instead. Inspect the render.
   Only the Alertmanager configuration, its mount and its outbound destinations should change.
   Keep the old credential and external check available for rollback.

## Connect the independent store

The [store](../../kubernetes/platform/observability/independent/store/kustomization.yaml)
and destinations are separate from the running configuration. Complete the
[vault recovery checks](openbao-bootstrap.md#required-before-the-first-mount) and verify
audit delivery before granting access. Use an authenticated owner session with the independent
vault. The repository's default Wellhead task targets the old gateway.

1. Verify the cluster issuer and its public signing keys using the
   [service account procedure](zitadel-lab-store.md#establish-trust). Set up a dedicated JWT
   mount named `jwt-observability-alerts` with that issuer and those verified keys.
   Install the [policy](../../kubernetes/platform/observability/independent/openbao/policy.hcl)
   and [role](../../kubernetes/platform/observability/independent/openbao/role.json), both named
   `observability-alerts`. Compare any existing configuration before updating it.
2. Verify the vault CA fingerprint independently. Publish only the public CA certificate as
   `ca.crt` in ConfigMap `observability/openbao-ca`. Reconcile the store directory in its
   own reviewed change. Preserve the network policy's `external-secrets` namespace.
   Update the dormancy test for this stage. Keep the destinations and delivery overlay disabled.
3. Check that the namespaced SecretStore is Ready. In an isolated owner session verify that only
   `observability/observability-alerts-reader` with audience `openbao-observability-alerts`
   can log in to this role. Confirm that the token can only read
   `secret/data/observability/alertmanager/destinations` in KV v2. Test denial for neighbouring
   paths, metadata listing, a different service account and a different audience. Confirm the
   audit events without printing tokens or destination URLs. Stop on any unexpected access.

To withdraw access, first restore the previous delivery route. Revoke issued tokens, disable the
dedicated role and remove the store and its binding through review. Check for any retained
destination Secret and rotate the external credentials if compromised.

## Verification and rollback

Verify the applied Flux revision, the running Alertmanager digest, readiness, successful notification
counters and the timestamp of the last external heartbeat. The owner verifies one controlled firing and
recovery per destination and a missed heartbeat with the external operator. Only then retire the previous
route and duplicate exports in a separate review. If a check fails, revert the activation change, reconcile
the previous revision and confirm the original receiver is delivering again.
