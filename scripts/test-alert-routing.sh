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
jq -e '.metadata.namespace == "observability" and
  .spec.secretStoreRef == {"kind":"SecretStore","name":"observability-alerts"} and
  .spec.target.name == "alertmanager-destinations" and
  (.spec.dataFrom // []) == [] and (.spec.data | length == 6) and
  all(.spec.data[]; .remoteRef.key == "observability/alertmanager/destinations" and
    .remoteRef.property == .secretKey and .sourceRef == null)' <<<"$destinations" >/dev/null
store="$(kubectl kustomize "$overlay/store" | yq -o=json -I=0 | jq -s .)"
jq -e --slurpfile roles "$overlay/openbao/role.json" '
  def object($kind): [.[] | select(.kind == $kind)] | if length == 1 then .[0] else error($kind) end;
  object("SecretStore") as $store | $store.spec.provider.vault as $vault |
  object("ServiceAccount") as $sa | object("Role") as $role | object("RoleBinding") as $binding |
  object("CiliumNetworkPolicy") as $net | $roles[0] as $jwt |
  length == 5 and all(.[] | select(.kind != "CiliumNetworkPolicy"); .metadata.namespace == "observability") and
  $store.metadata.name == "observability-alerts" and
  $vault.server == "https://openbao.openbao.svc.cluster.local:8200" and
  $vault.path == "secret" and $vault.version == "v2" and
  $vault.caProvider == {"type":"ConfigMap","name":"openbao-ca","key":"ca.crt"} and
  $vault.auth == {"jwt":{"path":"jwt-observability-alerts","role":"observability-alerts",
    "kubernetesServiceAccountToken":{"serviceAccountRef":{"name":$sa.metadata.name,
    "audiences":["openbao-observability-alerts"]},"audiences":[],"expirationSeconds":600}}} and
  $sa.metadata.name == "observability-alerts-reader" and $sa.automountServiceAccountToken == false and
  $role.rules == [{"apiGroups":[""],"resources":["serviceaccounts/token"],
    "resourceNames":[$sa.metadata.name],"verbs":["create"]}] and
  $binding.roleRef.kind == "Role" and $binding.roleRef.name == $role.metadata.name and
  $binding.subjects == [{"kind":"ServiceAccount","name":"external-secrets","namespace":"external-secrets"}] and
  $jwt.bound_subject == ("system:serviceaccount:observability:" + $sa.metadata.name) and
  $jwt.bound_audiences == ["openbao-observability-alerts"] and $jwt.token_no_default_policy == true and
  $jwt.token_policies == ["observability-alerts"] and $jwt.token_explicit_max_ttl == "5m" and
  $net.metadata.namespace == "external-secrets" and
  $net.spec.endpointSelector.matchLabels == {"app.kubernetes.io/name":"external-secrets"} and
  [$net.spec.egress[].toPorts[].rules.dns[]?.matchName] == ["openbao.openbao.svc.cluster.local"] and
  [$net.spec.egress[].toPorts[].ports[].port] == ["53","53","8200"]
' <<<"$store" >/dev/null
diff -u <(awk '!/^$/ { print }' "$overlay/openbao/policy.hcl") <(printf '%s\n' \
  'path "secret/data/observability/alertmanager/destinations" {' '  capabilities = ["read"]' '}' \
  'path "auth/token/lookup-self" {' '  capabilities = ["read"]' '}' \
  'path "auth/token/revoke-self" {' '  capabilities = ["update"]' '}')
diff -u <(yq -r '.receivers[] | (.slack_configs[]?.api_url_file, .webhook_configs[]?.url_file) | select(. != null)' "$config" | awk -F/ '{print $NF}' | sort) \
  <(jq -r '.spec.data[].secretKey' <<<"$destinations" | sort)
active="$(kubectl kustomize kubernetes/clusters/main)"
if grep -E 'alertmanager-destinations|observability-alerts|observability/independent' <<<"$active" >/dev/null; then
  echo 'Registering new notification destinations requires the operator cutover.' >&2
  exit 1
fi
