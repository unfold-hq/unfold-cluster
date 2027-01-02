---
status: accepted
date: 2026-12-31
---

# Unfold owns delivery, secrets and identity

## Context and Problem Statement

The owner requires a hard cut from the homelab and Forgejo, including source ownership,
CI/CD, secrets, identity and observability. The existing
[dependency inventory](../architecture/external-dependencies.md) and
[migration register](../architecture/namespace-boundaries.md) enumerate the dependencies.
The decisions below are accepted; their production rollout has not been approved or verified.

## Considered Options

* GitHub under unfold-hq, OpenBao initially in the Unfold cluster, and ZITADEL for both customers and operators.
* An independent Forgejo and OpenBao outside the workload cluster, with Google Workspace for operators.
* Retain the homelab services with emergency bypasses.

## Decision Outcome

Chosen option: "GitHub under unfold-hq, OpenBao initially in the Unfold cluster, and ZITADEL for both customers and operators",
because the owner chose product ownership and a complete Forgejo exit while avoiding another server for now.

The existing [Unfold organisation](https://github.com/unfold-hq) owns Unfold repositories,
including unfold-cluster and the private unfold-desktop. Ploeg stays outside this migration.
Repository history and visibility must survive. Existing mirrors, branch protections, packages,
signing identities, application installations and repository references require an explicit cutover.
Never leave Forgejo's mirror token able to overwrite the new canonical repository after the cutover.

The initial GitHub verification workflows run on hosted Ubuntu runners with contents:read,
no infrastructure credentials and no dependency on the homelab runner queue or toolchain images.
Credentialed plan/apply and backup drills are separate protected workflows, to be migrated after
independent authentication and recovery exist. Adding verification workflows does not migrate deployment.

OpenBao runs in the Unfold cluster initially. A static seal key is a new bootstrap-floor item:
inject it independently of ESO, preserve its identifier and recover it outside the cluster.
Never generate a replacement seal key during an ordinary restart or restore. Provider-issued
credentials are seeded by the owner; existing disk and database encryption keys are preserved.
The current hcloud-luks provisioning path still obtains its key from the homelab, so a rendered
OpenBao workload alone does not provide an independent bootstrap or rebuild.

ZITADEL becomes the issuer for applications and operators. The lab remains separate from the
stable issuer and cannot grant operator access. Kubernetes, Headscale, Grafana and consoles
move only after claim mapping, MFA, revocation and issuer-outage recovery are exercised.
Owner-held Kubernetes and Talos recovery credentials remain usable without ZITADEL, DNS,
OpenBao or the workload cluster. This supersedes the proposed direct-Google operator choice in
[ADR 0014](0014-operators-sign-in-to-production-through-google-directly.md).

Local telemetry remains in Unfold. Alert delivery, external dead-man checks and backups need
destinations outside both the homelab and the cluster. Retiring the duplicate telemetry export
does not by itself migrate ntfy, query credentials or Grafana authentication.

### Consequences

* Good, because canonical source and CI can remain available during a homelab outage.
* Good, because the initial vault requires no additional compute host.
* Bad, because in-cluster identity and secrets increase the importance of independent recovery.
* Bad, because restoring source, seal, storage, identity and signing trust must be rehearsed together.

### Confirmation

1. A pull request is checked, approved, signed and reconciled from GitHub without Forgejo.
2. No active Unfold credential role trusts a Forgejo issuer or the homelab vault.
3. A lab secret syncs from the independent store and its role cannot read stable paths.
4. OpenBao restarts and restores a snapshot using only independently held bootstrap material.
5. A new operator login, revocation and issuer-outage recovery work without Authentik.
6. A local test alert and an external dead-man alert reach the owner without homelab ntfy.
7. With homelab endpoints unavailable, a node can boot, a test database can restore and a reviewed deploy can complete.

## More Information

* Technical story: [infrastructure independence cutover](../runbooks/infrastructure-independence.md).
* 2026-12-31 — Owner selected GitHub under unfold-hq, an initially in-cluster OpenBao and ZITADEL for both operator and customer identity. No infrastructure merge or cutover was authorised by this decision.
* 2027-01-02 — Owner decided that production accepts federated sign-in through ZITADEL only. The local administrator is closed, and Cloudflare Access comes off afterwards so that people can register themselves. The order and the checks are in [Unfold production](../runbooks/unfold-production.md#going-live-in-this-order).
* Refines [ADR 0015](0015-production-stays-operable-without-the-homelab.md): its homelab Forgejo and direct-Google choices no longer describe the target; its recovery concerns remain applicable.
* Refines [ADR 0020](0020-github-actions-jobs-run-on-the-ci-pool-through-arc.md): public infrastructure verification starts on hosted runners; any future Unfold scale set needs an Unfold-owned App and registration.
