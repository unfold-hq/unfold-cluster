#!/usr/bin/env bash
set -euo pipefail

kubectl kustomize kubernetes/apps/unfold-staging/edge |
  yq -o=json -I=0 'select(.metadata.name == "cloudflared")' |
  jq -se '
    def one($kind): map(select(.kind == $kind)) | if length == 1 then .[0].spec else error($kind) end;
    one("Deployment") as $deploy |
    one("PodDisruptionBudget") as $budget |
    $deploy.template.spec as $pod |
    $pod.affinity.podAntiAffinity.requiredDuringSchedulingIgnoredDuringExecution[0] as $spread |
    $deploy.replicas == 2 and
    $deploy.strategy.type == "RollingUpdate" and
    $deploy.strategy.rollingUpdate == {maxSurge: 1, maxUnavailable: 0} and
    $deploy.minReadySeconds >= 10 and
    $budget.minAvailable == 1 and $budget.selector == $deploy.selector and
    $spread.topologyKey == "kubernetes.io/hostname" and
    $spread.matchLabelKeys == ["pod-template-hash"] and
    $spread.labelSelector == $deploy.selector and
    $pod.nodeSelector == null and
    $pod.affinity.nodeAffinity.requiredDuringSchedulingIgnoredDuringExecution.nodeSelectorTerms ==
      [{matchExpressions: [{key: "node.webgrip.io/pool", operator: "In", values: ["unfold", "system"]}]}] and
    ($pod.tolerations | sort_by(.value)) == (["system","unfold"] | map({key: "node.webgrip.io/pool", operator: "Equal", value: ., effect: "NoSchedule"})) and
    $pod.containers[0].readinessProbe.httpGet.path == "/ready" and
    $pod.terminationGracePeriodSeconds > 30
  '
