# Architecture decisions

## Records

| ADR | Decision | Status | Last updated |
| --- | --- | --- | --- |
| [0001](0001-kata-4-on-the-metal-node.md) | ADR 0001: The metal node runs our own Kata 4.3.1 build, installed from rescue | accepted | 2026-10-25 |
| [0002](0002-ci-under-gvisor-on-the-metal-node.md) | ADR 0002: CI runs under gVisor on the metal node, agent Runs under Kata | accepted | 2026-10-25 |
| [0003](0003-disk-encryption-key-source.md) | ADR 0003: Disk keys come from a KMS on unfold-headscale, for cloud and metal nodes alike | accepted | 2026-10-25 |
| [0004](0004-ci-baseline-on-the-hub-and-autoscaled-overflow.md) | ADR 0004: CI runs on the hub worker, and overflows to an autoscaled CPX42 | accepted | 2026-10-25 |
| [0005](0005-unfold-and-ploeg-move-in-one-cutover-after-the-run-gates.md) | ADR 0005: Unfold and Ploeg move in one cutover, after the Run gates are on | proposed | 2026-10-25 |
| [0006](0006-production-reaches-the-homelab-from-the-hub-pool-only.md) | ADR 0006: Production reaches the homelab from the hub pool only | proposed | 2026-10-25 |
| [0007](0007-production-runs-its-own-litellm.md) | ADR 0007: Production runs its own LiteLLM, with its own provider keys | proposed | 2026-10-25 |
| [0008](0008-ploeg-and-unfold-data-move-as-encrypted-files.md) | ADR 0008: Ploeg's and Unfold's data move as two encrypted files, verified on both sides | proposed | 2026-10-25 |
| [0009](0009-the-metal-node-is-an-ex44.md) | ADR 0009: The metal node is an EX44, because the AX41 is no longer sold | proposed | 2026-10-25 |
| [0010](0010-trivy-operator-scans-in-the-cluster.md) | ADR 0010: Trivy Operator scans every running image in the cluster, with its database from Zot | accepted | 2026-10-25 |
| [0011](0011-kyverno-checks-webgrip-image-signatures.md) | ADR 0011: Kyverno, and nothing else of it, checks the cosign signature of webgrip images at admission | accepted | 2026-10-25 |
| [0012](0012-runtime-detection-with-tetragon-alone.md) | ADR 0012: Tetragon alone detects at runtime, on every node, in monitor mode first | accepted | 2026-10-25 |
| [0013](0013-control-planes-stay-small-and-a-system-pool-carries-the-platform.md) | ADR 0013: The control planes stay small, a system pool carries the platform, and the hub grows before the control planes do | proposed | 2026-10-26 |
| [0014](0014-operators-sign-in-to-production-through-google-directly.md) | ADR 0014: Operators sign in to production through Google Workspace directly; the homelab Authentik leaves the production login path | superseded by [ADR 0021](0021-unfold-owns-delivery-secrets-and-identity.md) | 2026-12-31 |
| [0015](0015-production-stays-operable-without-the-homelab.md) | ADR 0015: Production stays operable without the homelab | proposed | 2026-10-26 |
| [0016](0016-unfold-observes-itself.md) | ADR 0016: Unfold observes itself: Alloy collects, VictoriaMetrics and VictoriaLogs store, vmalert and Alertmanager page, Grafana shows, and the homelab only reads | proposed | 2026-10-26 |
| [0017](0017-staging-runs-here-with-agents-under-gvisor-on-the-hub.md) | ADR 0017: Unfold staging runs here at `staging.app.unfoldhq.dev`, public through a Cloudflare Tunnel, with its agents under gVisor on the hub | accepted | 2026-10-28 |
| [0018](0018-talos-verifies-webgrip-image-signatures-at-pull.md) | ADR 0018: Talos verifies webgrip image signatures when a node pulls them, and Kyverno leaves after it | accepted | 2026-11-01 |
| [0019](0019-production-agents-run-on-their-own-pool.md) | ADR 0019: Production agents run on their own server pool, which a RuntimeClass of its own opens to them alone | proposed | 2026-12-24 |
| [0020](0020-github-actions-jobs-run-on-the-ci-pool-through-arc.md) | ADR 0020: GitHub Actions jobs run on the CI pool through the Actions Runner Controller | proposed | 2026-12-28 |
| [0021](0021-unfold-owns-delivery-secrets-and-identity.md) | Unfold owns delivery, secrets and identity | accepted | 2026-12-31 |
