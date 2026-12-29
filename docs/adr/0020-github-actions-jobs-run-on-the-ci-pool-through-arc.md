---
status: proposed
date: 2026-12-28
---

# ADR 0020: GitHub Actions jobs run on the CI pool through the Actions Runner Controller

## Context and problem statement

Some private repositories of the `webgrip` organisation live on GitHub and use GitHub Actions. GitHub bills its own runners per minute for private repositories and starts no job once a payment fails. Self-hosted runners are [free](https://docs.github.com/en/billing/concepts/product-billing/github-actions); the charge of $0.002 a minute announced for March 2026 is [postponed without a date](https://github.com/resources/insights/2026-pricing-changes-for-github-actions). This cluster already has a CI pool that runs untrusted jobs under gVisor.

The homelab ran the Actions Runner Controller (ARC) until 2026-09-27 and retired it because no repository used it. That reason is gone. Its privileged Docker sidecar does not come back.

## Decision

* **ARC, one scale set, `unfold-github`.** The controller and its listener run in `arc-systems` on the system pool. Runner pods run in `github-runners`, from zero to four.
* **The same cage as the Forgejo runners.** Each job gets its own pod under gVisor on the `ci` pool, with the `ci-runner` seccomp profile and PriorityClass, no service account token, a read-only root and named egress only. There is no Docker daemon, so a job cannot use `container:`, `services:` or a Docker action.
* **Its own namespace, not `ci`.** The controller may read and write Secrets where its runners live. `ci` holds the Forgejo registration token and Zot's push credential, which it has no use for.
* **The controller watches one namespace.** It gets Roles in `arc-systems` and `github-runners` and no ClusterRole.
* **A GitHub App that can only manage runners.** The organisation permission *Self-hosted runners* is all it holds. It registers at the organisation, because a repository address would need *Administration* on that repository.
* **The runner starts inside Playwright's image.** Browser tests need Chromium's system libraries and nobody can install packages in the pod. An init container copies GitHub's runner into it, as the Forgejo pools copy theirs, so there is no image of our own to maintain.

## Consequences

* GitHub and Forgejo jobs share the CI pool. A GitHub runner asks 3 CPU and 3 GiB, so two fit on an otherwise empty node. With 2 CPU, a browser suite that takes 6 minutes on a quiet node took 17 next to five Forgejo jobs, and tests with a time limit failed. With 4 CPU only one fits on a node, and two jobs would fill the pool. When `unfold-ci-1` is full, the autoscaler adds its one overflow node, at €0,1122 an hour.
* Jobs that need KVM (Android emulators), a Mac or Docker stay on GitHub's runners.
* If GitHub introduces the postponed charge, the same jobs can move to the Forgejo pools.
* Whether GitHub starts self-hosted jobs while a payment is overdue is reported by users, not documented.
