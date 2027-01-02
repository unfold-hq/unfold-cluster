# Infrastructure independence cutover

The owner decisions are in [ADR 0021](../adr/0021-unfold-owns-delivery-secrets-and-identity.md).
This procedure is not a report of a completed migration. Infrastructure merges and cutovers need owner approval.

## Verified source recovery, 2026-12-31

Flux applied the trusted bootstrap `02a1eb8`, then the [signed GitHub merge](https://github.com/unfold-hq/unfold-cluster/pull/5)
at `8b2dc8b`. Both source and root reported Ready, with HEAD verification enabled.
The following inventory records the earlier starting point. The Forgejo fallback procedure
is historical after source retirement. Use [source recovery](break-glass.md#github-is-down-or-a-signature-is-refused).
Independent credentials, alert delivery, restore and operator access require separate verification.

## Verified starting point, 2026-12-31

* Forgejo main and the running Flux revision were b0a9066f4f61558ee4b5ce5dc0dd3591e799aa26.
* All three lab workload Kustomizations were suspended. The lab namespace alone was active.
* The active source was https://github.com/webgrip/unfold-cluster.git, with a warm Forgejo fallback.
* The only vault ClusterSecretStore was openbao-homelab. The two namespaced stores used the Kubernetes provider.
* Local metrics, application logs, restricted audit logs, alert evaluators and Grafana pods were ready.
  Ingestion completeness, paging and recovery were not proven by pod readiness.
* hcloud-luks, hcloud-luks-drill and hcloud-volumes were the available StorageClasses.
* unfold-hq already owned unfold and unfold-client. webgrip still owned unfold-cluster and private unfold-desktop.

## 1. Preserve and move source

Ownership was transferred on 2026-12-31: [unfold-cluster](https://github.com/unfold-hq/unfold-cluster)
is public and [unfold-desktop](https://github.com/unfold-hq/unfold-desktop) remains private. The
cluster main commit remained b0a9066f4f61558ee4b5ce5dc0dd3591e799aa26. Branch and tag inventories
showed no missing refs after transfer. This does not mean the runtime cutover happened.

The explicit source-URL change is reviewed separately from CI and the dormant vault. It retains
signature verification. [The signing bootstrap](https://forgejo.webgrip.dev/webgrip/unfold-cluster/pulls/290)
is the first reviewable trust prerequisite. Before approving the GitHub delivery cutover, establish a trusted signing
path for the first new main commit and stop the old Forgejo mirror writer. The old fallback and
Forgejo signing key still exist at this stage and must be retired in the final trust cutover.
Do not treat the repository transfer or this URL edit as proof of that retirement.

Inventory every branch, tag, open pull request, package, deployment key, ruleset, GitHub App,
webhook and mirror writer for the two repositories before changing ownership. Preserve the
private desktop repository's visibility. Prefer transferring the existing GitHub repositories
over creating a second canonical history; prepare pending Forgejo pull requests as GitHub branches
without merging infrastructure. Check each resulting commit with git ls-remote.

The owner-approved cutover stops the Forgejo push mirror, transfers the GitHub repositories to
unfold-hq, restores repository protections and checks, updates consumers and revokes the old
writer. Keep the old source read-only during the rollback window. No force pushes.
Do not delete the old source or its open pull requests before the owner can inspect their replacements.

## 2. Establish independent verification

[GitHub workflows](../../.github/workflows/infra-check.yml) preserve the existing verification scripts
on hosted Ubuntu runners, including mocked OpenTofu, admission, runtime, supply-chain,
observability, dependency and identity checks. The extra pins are in [mise.ci.toml](../../mise.ci.toml).
The workflows request contents:read and do not request an OIDC token or infrastructure credentials.

The [queue rollout](github-governance.md) replaces the manual main ruleset update.
The [target ruleset](../../github/main-ruleset.json) keeps the 16 existing checks, adds
the governance test and requires resolved review threads. Each check must run for both
pull requests and merge groups. Review the rollout before switching ownership.

PR verification never receives deployment secrets. The agent packages now resolve
from GitHub at the same commit. Follow the [operations handover](#proposed-github-operations-handover)
for the remaining jobs. Verify the Renovate identity separately.

For deployment, establish a protected GitHub environment and a GitHub OIDC role bound to the exact
repository, protected ref, environment and workflow. An apply must still require the reviewed plan
digest. Flux must trust an Unfold-owned signing authority and read the unfold-hq source; a GitHub
transfer or green workflow alone does not prove a running deployment. Record reconciled revision
and running image digest after the approved merge.

## 3. Bootstrap OpenBao without itself

Land the image admission permission in a separate approved merge before enabling the workload.
The vault requires its own TLS, Raft data, static seal and recovery material. Its seal Secret
cannot be an ExternalSecret sourced from that vault. The static seal format is documented by
[OpenBao](https://openbao.org/docs/configuration/seal/static/).

The owner must establish the bootstrap-floor seal key and preserve it in independent recovery
storage; no value is committed, logged or supplied to an agent. The existing disk KMS key and
hcloud-luks passphrase must also be recoverable independently. Reusing an already provisioned
encrypted volume is acceptable only after its original encryption key is preserved and a restore
has been tested. A new encrypted StorageClass must not require the vault it is about to store.

Create narrow namespaced roles and stores. Start with the five lab references in
[the lab runbook](zitadel-lab.md); prove forbidden stable-path access and rotation before moving
another consumer. Keep each original encryption key. Configure and exercise off-cluster snapshots,
audit delivery and a restore into an isolated instance before making the vault authoritative.

## 4. Move identity and operations

Provision a stable ZITADEL issuer and clients for Kubernetes, Headscale, Grafana, consoles and
the application. Separate operator roles from customer organisations. Keep the lab issuer excluded
from operator trust. Check audience, stable subject, operator claims, short lifetime, MFA and
revocation at each consumer. Test access from a fresh device and recovery while the issuer is down.

Independently own DNS, certificate renewal and edge credentials. Move alerts off homelab ntfy and
move the external watchdog receiver. Testing delivery sends a real notification: the owner chooses
when to perform it. Local pod readiness does not replace a delivery test.

## 5. Retire the gateway last

Check runtime flows, rather than only text matches, for 443, 8200, 8427 and 9150. Verify clean-cache
builds, image signatures, node unlock, backup restore, first login, signed deploy and alert delivery
without the homelab. Then remove legacy sources, roles, keys, ACLs, DNS writers, runner pools and
mirror credentials in reviewed changes. Keep state and plan encryption identifiers stable.

Rollback before credential revocation restores the old source and network rules first, then the
affected consumer. After revocation, issue replacement scoped credentials; do not silently restore
retired homelab trust. Preserve existing disk, database and vault encryption keys throughout.

## Historical signing recovery before retiring the Forgejo signer

On 2026-12-31, GitHub main advanced before the Forgejo signing bootstrap reached Flux. Source
verification correctly refused the new PGP-signed head while the old artifact remained in service.
The operator account cannot patch GitRepository resources. Do not disable verification or read
private credentials to work around that restriction.

The integration pull request promotes the reviewed dormant OpenBao and source changes
from their old feature-branch target to main and includes the public trust files approved in
[Forgejo #290](https://forgejo.webgrip.dev/webgrip/unfold-cluster/pulls/290). Merge that integration
first, so the subsequent GitHub reconciliation preserves the new public key.

An administrator can then use the existing break-glass source procedure to fetch the trusted
Forgejo main once, leaving HEAD verification enabled. That revision installs the GitHub public
key and restores the declared GitHub URL. Observe the bootstrap revision, then the new GitHub
revision and Ready conditions before revoking the old mirror deploy key or enforcing the main
ruleset. The current agent identity cannot perform this administrator step.

Keep the existing telemetry exports and network permissions during source recovery. Retire
the duplicate streams in a separate review after checking local metrics, application and
audit log ingestion, independent paging, the external watchdog and the ACL-only plan.
OpenBao remains suspended and outside the cluster root. No vault, stable identity or new
notification receiver is activated by the signing recovery.

## Proposed GitHub operations handover

Keep the existing schedules until a matching manual GitHub run succeeds. The new
jobs skip until the corresponding repository variable equals `true`. A skipped
job proves nothing. Restrict each environment to protected main and the runner
group to its exact workflow on main. Use disposable isolated runners. Never
register an existing Forgejo runner with GitHub.

| Workflow | Switch | Environment | Runner group |
| --- | --- | --- | --- |
| [Restore](../../.github/workflows/etcd-backup-check.yml) | ENABLE_RESTORE | ops-restore | unfold-restore |
| [Infrastructure](../../.github/workflows/infra.yml) | ENABLE_INFRA | ops-infra | unfold-infra |
| [Rebuild](../../.github/workflows/rebuild-drill.yml) | ENABLE_DRILL and REBUILD_DRILL=enabled | ops-drill | unfold-drill |
| [Runner smoke test](../../.github/workflows/ci-smoke.yml) | ENABLE_SMOKE | ops-smoke | unfold-smoke |
| [Agent instructions](../../.github/workflows/agents-check.yml) | ENABLE_AGENTS | ops-agents | GitHub hosted |

For the first three configure the trusted HTTPS OPENBAO_ADDR in the repository,
validate the existing workflow variables and provision GitHub JWT auth at
`unfold-operations`. The role and audience equal the runner group. Bind each to
repository ID 1424322320, its exact workflow ref on main and its environment.
Require the owner for manual runs. Permit scheduled runs only for restore.
Restrict reads to each workflow’s listed paths. Keep drill credentials confined
to the disposable project. Review every infrastructure write separately before
granting it. Use the existing toolchain with Node 24 action support. Give
ops-agents only read access to the private instruction package through
AGENT_INSTRUCTIONS_TOKEN.

Prove the restore first with a fresh snapshot and a deliberately corrupted
download. Check the manual plan against state without applying it. Verify the
sandbox smoke test and agent checks. Run the destructive drill only in an
approved window. Disable each old trigger and revoke its old role only after
the corresponding check succeeds. Keep the two infrastructure writers mutually
exclusive across providers. On failure disable the new switch before rollback.
