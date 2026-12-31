#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
tool="${1:-amtool}"
overlay=kubernetes/platform/observability/independent
config="$overlay/alertmanager.yml"

check_route() {
  local destination="$1"
  shift
  "$tool" config routes test --config.file="$config" --verify.receivers="$destination" "$@"
}

"$tool" check-config "$config"
check_route heartbeat alertname=Watchdog severity=none
check_route incidents alertname=UnfoldEtcdBackupStale severity=critical
check_route incidents alertname=UnfoldAlertNotificationsFailing severity=warning
check_route incidents alertname=UnfoldNodeNotReady severity=critical namespace=unfold-staging-workers
check_route audit alertname=UnfoldBreakGlassCertificateUsed severity=critical
check_route audit alertname=UnfoldHostShell severity=warning service=runtime-security
check_route execution alertname=UnfoldContainerRestarting severity=warning namespace=litellm-staging
check_route releases alertname=Progressing rollout=unfold-staging severity=info
check_route warnings alertname=UnfoldCertificateExpiring severity=warning
check_route null alertname=INotice severity=info

render="$(kubectl kustomize "$overlay" | yq -o=json -I=0 | jq -s .)"
destinations="$(kubectl kustomize "$overlay/destinations" | yq -o=json)"
jq -e '.[] | select(.kind == "Deployment" and .metadata.name == "alertmanager") |
  .spec.template.spec.volumes[] | select(.name == "destinations") |
  .secret.secretName == "alertmanager-destinations" and .secret.optional != true' <<<"$render" >/dev/null
jq -e '.[] | select(.kind == "CiliumNetworkPolicy" and .metadata.name == "alertmanager") |
  [.spec.egress[].toFQDNs[]?.matchName] == ["hooks.slack.com", "ping.ohdear.app"]' <<<"$render" >/dev/null
jq -e '.spec.secretStoreRef.kind == "SecretStore" and .spec.secretStoreRef.name == "observability-alerts"' <<<"$destinations" >/dev/null
diff -u <(yq -r '.receivers[] | (.slack_configs[]?.api_url_file, .webhook_configs[]?.url_file) | select(. != null)' "$config" | awk -F/ '{print $NF}' | sort) \
  <(jq -r '.spec.data[].secretKey' <<<"$destinations" | sort)
active="$(kubectl kustomize kubernetes/clusters/main)"
if grep -F 'alertmanager-destinations' <<<"$active" >/dev/null; then
  echo 'Registering new notification destinations requires the operator cutover.' >&2
  exit 1
fi
