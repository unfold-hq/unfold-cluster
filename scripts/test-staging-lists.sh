#!/usr/bin/env bash
set -euo pipefail

root=kubernetes/apps/unfold-staging
fixture=$(yq -N '.spec.postBuild.substitute.UNFOLD_STAGING_CLICKUP_LIST_ID | select(. != null)' "$root/ks.yaml" | tr -d '"')
check() {
  jq -e --arg fixture "$fixture" '
    .config.taskSources as $sources |
    .ploeg.config as $engine |
    ($sources | map(select(.repositoryId != "ploeg-bench-world"))) as $product |
    ($fixture == "1500520000176822") and
    (.config.reports == false) and
    (($engine.targets | keys) == ["ploeg-bench-world"]) and
    ([$engine.trackers.clickup.projects[].id] == [$fixture]) and
    ([$sources[] | select(.executionOwner == "ploeg") | .project] == [$fixture]) and
    ([$sources[].project] | length == (unique | length)) and
    ([$sources[].id] | length == (unique | length)) and
    ([$sources[] | select(.repositoryId == "ploeg-bench-world") | .project] == [$fixture]) and
    ([$product[].repositoryId] | sort == (["unfold-desktop"] + [range(9) | "unfold-server"] + ["unfold-vscode"])) and
    (all($product[]; .executionOwner == "interactive" and (has("ploeg") | not) and
      .tokenEnv == "UNFOLD_TASK_CLICKUP_TOKEN" and .provider == "clickup" and
      .baseUrl == "https://api.clickup.com/api/v2" and (.project | test("^[0-9]+$"))))
  ' >/dev/null
}
values=$(UNFOLD_STAGING_CLICKUP_LIST_ID="$fixture" yq -o=json '.spec.values | (.. | select(tag == "!!str" and . == "${UNFOLD_STAGING_CLICKUP_LIST_ID}")) = strenv(UNFOLD_STAGING_CLICKUP_LIST_ID)' "$root/unfold/helmrelease.yaml")
check <<<"$values"
for mutation in '.config.reports = null' '.config.taskSources[1].executionOwner = "ploeg"' '.ploeg.config.trackers.clickup.projects += [.config.taskSources[1]]' '.config.taskSources[2].project = .config.taskSources[1].project'; do
  if jq "$mutation" <<<"$values" | check; then
    echo "Missed unsafe staging change: $mutation" >&2
    exit 1
  fi
done
echo "Only the staging fixture dispatches. Eleven product Lists stay interactive."
