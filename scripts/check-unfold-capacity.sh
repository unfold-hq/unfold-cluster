#!/usr/bin/env bash
set -euo pipefail

read_cluster() {
  kubectl --context unfold-oidc --request-timeout=15s "$@" < /dev/null
}

nodes=$(read_cluster get nodes -o json)
apis=$(read_cluster api-resources -o name)
status=0
read_cluster top nodes
read_cluster describe nodes | awk '/^Name: / || /^  (cpu|memory) +[^ ]+ \(/'
read_cluster -n unfold-staging get deployment unfold -o 'custom-columns=NAME:.metadata.name,STRATEGY:.spec.strategy.type,READY:.status.readyReplicas'
read_cluster -n unfold-staging get pvc
read_cluster get storageclasses
volumes=$(read_cluster get pv -o json | jq '[.items[] | select(.status.phase == "Available")] | length')
echo "Unclaimed volumes: $volumes (need at least 3 suitable volumes without provisioning)"
if ((volumes < 3)); then status=1; fi

jq -r '
  .items[] | .metadata.name as $node | .status.conditions[]
  | select(.type == "MemoryPressure" and .status == "True")
  | "MemoryPressure on \($node) since \(.lastTransitionTime)"
' <<<"$nodes"
if ! jq -e 'all(.items[]; any(.status.conditions[]; .type == "MemoryPressure" and .status == "False"))' <<<"$nodes" >/dev/null; then
  status=1
fi

hosts=$(jq '
  [.items[]
   | select(.metadata.labels["node.webgrip.io/pool"] == "unfold")
   | select(.spec.unschedulable != true)
   | select(any(.status.conditions[]; .type == "Ready" and .status == "True"))
   | select(all(.spec.taints[]?;
       .effect == "PreferNoSchedule" or
       (.effect == "NoSchedule" and .key == "node.webgrip.io/pool" and .value == "unfold")))
   | .metadata.labels["kubernetes.io/hostname"] | select(. != null)]
  | unique | length
' <<<"$nodes")
echo "Eligible Unfold hostnames: $hosts (minimum 3)"
if ((hosts < 3)); then status=1; fi

for api in clusters.postgresql.cnpg.io canaries.flagger.app metrictemplates.flagger.app httproutes.gateway.networking.k8s.io podmonitors.monitoring.coreos.com; do
  if ! grep -Fxq "$api" <<<"$apis"; then
    echo "Missing API: $api"
    status=1
  fi
done
echo "Check requests, storage funding, network policy and recovery separately. This check never authorizes a rollout."
exit "$status"
