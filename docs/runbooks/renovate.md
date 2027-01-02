# Renovate scans

[Flux](../../kubernetes/platform/renovate/ks.yaml) runs Renovate as the `unfold-hq-renovate` App. The [stack](../../kubernetes/platform/renovate/stack/kustomization.yaml) schedules scans hourly at minutes 07, 27 and 47 for [Unfold](https://github.com/unfold-hq/unfold), [the client](https://github.com/unfold-hq/unfold-client) and [this cluster](https://github.com/unfold-hq/unfold-cluster). The archived desktop is outside the installation. CI and releases can run without the scanner.

## How it writes

1. The private [organisation App](https://github.com/organizations/unfold-hq/settings/installations/200330633) has read and write for Contents, Issues, Pull requests and Workflows, and read for Checks, Commit statuses and Dependabot alerts. It is installed only on the three repositories above. The owner stores the PEM as `private_key` at `secret/unfold-main/ci/renovate` in OpenBao. Never put the key in Git or a job.
2. [The generator](../../kubernetes/platform/renovate/stack/app/base/token.yaml) requests those permissions for one repository per installation token. External Secrets refreshes it every ten minutes. Each pod reads only its own token at startup and stops within 30 minutes.
3. Check `kubectl -n renovate get externalsecrets,cronjobs,jobs`. Inspect each job with `kubectl -n renovate logs job/<job-name>`. Require a completed job, a repository completion record and no authentication, configuration or registry failures. Only [Unfold](https://github.com/unfold-hq/unfold/blob/development/.github/renovate-runner.json) permits post-upgrade commands. Keep its allowlist in sync.

## Upgrade the scanner

The [shared image pin](../../kubernetes/platform/renovate/stack/app/base/cronjob.yaml) applies to all three scans. Confirm that each CronJob uses the new image, then check its next job separately. For a schema migration, confirm that the affected repository’s CronJob uses the tested image, any older job has completed, and the new config passes validation in that image. Update the [Unfold validator](https://github.com/unfold-hq/unfold/blob/development/mise.toml) with the schema migration in one pull request. Renovate 44.264.1 accepts the legacy dashboard config at runtime and validates the nested dashboard object.

## Branches of earlier bots

The [job](../../kubernetes/platform/renovate/stack/app/base/cronjob.yaml) sets `RENOVATE_IGNORE_PR_AUTHOR` and `RENOVATE_GIT_IGNORED_AUTHORS`, so it adopts the pull requests and branches of the hosted app and the previous schedulers instead of opening duplicates or treating them as edited by a person. Remove both once no open `renovate/` branch has an earlier author.

## Stop it

Set each CronJob's `spec.suspend` to true through Git. Pausing Flux alone leaves existing CronJobs running. Suspend the [App installation](https://github.com/organizations/unfold-hq/settings/installations/200330633) for an immediate credential stop. Never run a second Renovate against these repositories.

## Private dependency metadata

The [cluster scanner](../../kubernetes/platform/renovate/stack/app/unfold-cluster/kustomization.yaml) uses its repository-scoped GitHub token and [JSON runner config](../../kubernetes/platform/renovate/stack/app/unfold-cluster/runner.json). It skips private lookups for the agent instructions, release toolchain image and both metal images. Review those pins manually and update image tags with their digests from their source releases.

When retiring the old catalog, check that Flux has pruned its ExternalSecret and that the cluster scanner completes a read-only job without the catalog mount.

## Observability updates

Approve each component separately in the [Dependency Dashboard](https://github.com/unfold-hq/unfold-cluster/issues/98).
Grafana's server, plugin installer, custom resource version and operator default use one image digest.
Grafana Operator, kube-state-metrics and node-exporter each move their chart and image together.
Alloy, Alertmanager, VictoriaMetrics, VictoriaLogs and the Trivy report shipper also move the test
binary version with the running images. Refresh the test archive checksums from the corresponding
upstream release and run [observability-check](../../.github/workflows/observability-check.yml)
or [supply-chain-check](../../.github/workflows/supply-chain-check.yml) before merging.
