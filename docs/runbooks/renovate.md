# Renovate scans

[Flux](../../kubernetes/platform/renovate/ks.yaml) schedules read-only validation. The [stack](../../kubernetes/platform/renovate/stack/kustomization.yaml) schedules scans hourly at minutes 07, 27 and 47 for [Unfold](https://github.com/unfold-hq/unfold), [the client](https://github.com/unfold-hq/unfold-client) and [this cluster](https://github.com/unfold-hq/unfold-cluster). The archived desktop is outside the installation. CI and releases can run without the scanner.

## Start read-only

1. An owner creates a private [organisation App](https://github.com/organizations/unfold-hq/settings/apps/new) with webhooks disabled. Grant read and write for Contents, Issues, Pull requests and Workflows, and read for Checks, Commit statuses and Dependabot alerts. Install only on the three repositories above. The owner stores the PEM as `private_key` at `secret/unfold-main/ci/renovate` in OpenBao. Never put the key in Git or a job.
2. In a reviewed change set both IDs in [the generator](../../kubernetes/platform/renovate/stack/app/base/token.yaml) with the public App ID and installation ID. Keep read permissions and [full dry run](../../kubernetes/platform/renovate/stack/app/base/cronjob.yaml). The [generator](https://external-secrets.io/latest/api/generator/github/) selects one repository per installation token. External Secrets refreshes it every ten minutes. Each pod reads only its own token at startup and stops within 30 minutes.
3. Check `kubectl -n renovate get externalsecrets,cronjobs,jobs`. Inspect each job with `kubectl -n renovate logs job/<job-name>`. Require a completed job, dependency extraction and lookup for the intended repository, no authentication, configuration or registry failures, and a repository completion record. A skipped fork or empty scan does not count. Confirm client proposals target development. Only [Unfold](https://github.com/unfold-hq/unfold/blob/development/.github/renovate-runner.json) permits post-upgrade commands. Keep its allowlist in sync.

## Upgrade the scanner

The [shared image pin](../../kubernetes/platform/renovate/stack/app/base/cronjob.yaml) applies to all three scans. Confirm that each CronJob uses the new image, then qualify its next read-only job separately. For a schema migration, confirm that the affected repository’s CronJob uses the tested image, any older job has completed, and the new config passes validation in that image. Update the [Unfold validator](https://github.com/unfold-hq/unfold/blob/development/mise.toml) with the schema migration in one pull request. Renovate 44.264.1 accepts the legacy dashboard config at runtime and validates the nested dashboard object.

## Switch writers

Only after all three scans pass, retire the hosted installation and previous scheduler with its token refresh. Preserve credentials used by other services. In a follow-up change grant the generator write access to contents, issues, pull_requests and workflows, retain the read permissions and remove RENOVATE_DRY_RUN. Verify the new bot owns proposals and CI starts. Review existing bot branches before allowing duplicate proposals.

For rollback set each CronJob's spec.suspend to true through Git. Pausing Flux alone leaves existing CronJobs running. Revoke the dedicated installation for an immediate credential stop. Check for active jobs and restore one scheduler at a time.

## Private dependency metadata

Only the [cluster job](../../kubernetes/platform/renovate/stack/app/unfold-cluster/kustomization.yaml) mounts the [catalog](../../kubernetes/platform/renovate/stack/app/unfold-cluster/catalog.yaml) from OpenBao. The [runner](../../kubernetes/platform/renovate/stack/app/unfold-cluster/runner.cjs) serves version records to its own Renovate process on loopback. Registry credentials and repository contents stay on the publishing side. No network service is exposed.

Check the ExternalSecret with `kubectl -n renovate get externalsecret unfold-cluster-catalog`. A missing catalog prevents the pod from starting. A missing source returns 404 and must be investigated in the publisher logs. Verify all four sources before retiring the previous scanners. This feed covers agent-instructions tags, the release toolchain image and the two metal images. It does not apply updates or change nodes.

## Observability updates

Approve each component separately in the [Dependency Dashboard](https://github.com/unfold-hq/unfold-cluster/issues/98).
Grafana's server, plugin installer, custom resource version and operator default use one image digest.
Grafana Operator, kube-state-metrics and node-exporter each move their chart and image together.
Alloy, Alertmanager, VictoriaMetrics, VictoriaLogs and the Trivy report shipper also move the test
binary version with the running images. Refresh the test archive checksums from the corresponding
upstream release and run [observability-check](../../.github/workflows/observability-check.yml)
or [supply-chain-check](../../.github/workflows/supply-chain-check.yml) before merging.
