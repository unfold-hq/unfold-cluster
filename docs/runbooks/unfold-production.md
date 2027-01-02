# Unfold production

Production Unfold and Ploeg for `https://app.unfoldhq.dev`. The first phase registers the workbench alone. The full stack remains disconnected. The separate connector uses its retained immutable Secret. This page says what it is, what only the owner can do, and the order in which it goes live. Everything is in `kubernetes/apps/unfold-production/`.

It exists because staging breaks a rule production must keep. On staging, model-directed code shares a node with Ploeg's database, the LiteLLM master key and Unfold's store key, behind one sandbox ([ADR 0017](../adr/0017-staging-runs-here-with-agents-under-gvisor-on-the-hub.md)). In production, agents run on servers of their own ([ADR 0019](../adr/0019-production-agents-run-on-their-own-pool.md)).

## First public login preparation

The [initial workbench](../../kubernetes/apps/unfold-production/first-login/helmrelease.yaml)
is registered through the [initial unit](../../kubernetes/apps/unfold-production/first-login/activation/ks.yaml).
The [production connector](../../kubernetes/apps/unfold-production/first-login/edge/connector.yaml)
depends on the initial release. The transfer unit stays disconnected after delivery. Do not enable the
full stack at the same time. Keep the existing staging isolation and runs pool gates.

This phase offers the live workbench at `https://app.unfoldhq.dev` behind a dedicated
Access application for one mailbox. Local login adds a second check. There are no
model credentials, agents, task sources or external integrations. The workbench has
no outbound traffic. Only the dedicated connector and chart smoke test may connect.
The cluster denies traffic by default. Allow the test pod to reach the workbench on
TCP 4080 as well as allowing its traffic into the workbench. A failed test can leave
a healthy Deployment with a failed HelmRelease. Retry the test after fixing its route.
One connector on the system worker means a restart interrupts access.
Both probes use `cloudflared tunnel --metrics 127.0.0.1:2000 ready` inside the container.
Keep the listener on loopback. The edge policy denies inbound traffic, including
HTTP probes sent to the pod address.
Reserve 320Mi for the single-owner app and allow up to 1Gi. Check that the hub also
has room for the chart test (64Mi on install, 128Mi for the upgrade check).
Revisit sizing before adding users or integrations.

Verify capacity, encrypted storage recovery, the signed release, the production-only
connector credential and the Access policy before exposing the route. Supply the
connector token as the key `token` in `unfold-production-edge/cloudflare-tunnel`.
Never point the connector at staging. Check the app health and login methods first.
Confirm anonymous HTTPS requests require Access on the root, API and webhook paths.

The owner may temporarily read only the [initial password](../../kubernetes/apps/unfold-production/first-login/owner.yaml)
with the local password manager. Remove that grant after sign-in. Keep both generated
Secrets and the encrypted claim. Never regenerate the store key on an existing disk.
If login fails, withdraw DNS first, stop the connector and preserve the data.
Before central sign-in, link the operator account and verify access and revocation.
Keep the public rollout blocked if the owner has not approved the temporary login.

## What runs where

| Namespace | What | Placement |
| --- | --- | --- |
| `unfold-production` | Unfold, ploegd, `ploeg-db`, the `clickup-webhook` job | hub |
| `litellm-production` | LiteLLM with production's own provider keys and budgets, `litellm-db` | hub |
| `unfold-production-workers` | Ploeg's credential gateway | hub |
| `unfold-production-workers` | Ploeg's Run pods, started by KEDA when a Run waits, under `gvisor-runs` | `runs` pool only |
| `unfold-production-workspaces` | Unfold's agent workspaces, under `gvisor-runs` | `runs` pool only |

What differs from staging, besides the names:

* **A Run's pod holds no credential.** Ploeg's credential gateway holds the forge token and the model key and makes the calls. The pod references no Secret, mounts no service-account token, and reaches the gateway and DNS only.
* **KEDA starts Runs.** Staging's CronJobs start a pod every two minutes to ask for work, which would keep a server up all day. KEDA counts waiting Runs in `ploeg-db` with a read-only login, and the pool goes back to zero servers about ten minutes after the last Run.
* **A pinned release.** The chart is pinned by tag and digest and moves in a pull request. Staging discovers candidates automatically. Check the [staging hold](unfold-staging.md#how-a-release-reaches-staging) before relying on an upgrade.
* **GitHub is the forge**, through a GitHub App, so production does not need the homelab's Forgejo. ClickUp is the board.
* **Backups from the first day.** Both databases include the backup component ([postgres databases](postgres-databases.md)).
* **The store key is a Secret**, not a file beside the data it encrypts.

A Run after a quiet period waits about five minutes for its server to boot.

## What proves it

`scripts/test-production-isolation.sh` renders the tree as Flux does, and fails when an agent could land beside the databases or keys, reads a Secret or mounts a token, or when anything else leaves the hub. It sends every built-in object to a throwaway API server that carries this cluster's admission policies and the chart's own. `--mutation-test` breaks each rule and requires the check to notice. CI runs it on every change to the files it reads.

The same script refuses to let `kubernetes/clusters/main` name `unfold-production` while staging's agents are still on the hub, while the cluster-autoscaler has no `runs` group, or while a placeholder is left in `ks.yaml`.

Not proven, because it needs the running cluster: a server booting in the `runs` pool, KEDA reading the queue, the sign-in, and a Run from ticket to pull request.

## Secrets only you can seed

Keep production disconnected until independent OpenBao recovery has passed and
the owner has verified the public CA fingerprint. Supply the verified public root
as ConfigMap `openbao-ca` with key `ca.crt` in both production namespaces before
enabling the stores. Keep the CA signing key in OpenBao's namespace.

Follow the [JWT trust procedure](zitadel-lab-store.md#establish-trust) with separate
mounts and the production files below. For each namespace use `jwt-<namespace>`
as the auth mount and the namespace as both role and policy name. Verify the
service account signing keys independently. Never reuse the lab role.

| Namespace | Role and policy | KV v2 paths under secret/ |
| --- | --- | --- |
| unfold-production | [role](../../kubernetes/apps/unfold-production/openbao/unfold-production.json) and [policy](../../kubernetes/apps/unfold-production/openbao/unfold-production.hcl) | `unfold-main/production/clickup`, `unfold-main/production/github-app` |
| litellm-production | [role](../../kubernetes/apps/unfold-production/openbao/litellm-production.json) and [policy](../../kubernetes/apps/unfold-production/openbao/litellm-production.hcl) | `unfold-main/production/litellm` |

Seed the properties below in the independent store. Check both stores become Ready
and each identity gets read access to its listed paths and denial for the other
namespace, staging and identity paths. Stop if any check fails. The existing
in-cluster exchange of the generated LiteLLM master key is separate.

| Value | Where it comes from |
| --- | --- |
| `fireworks-api-key`, `hetzner-inference-api-key` | A production key from each provider, never staging's, with a monthly cap |
| `api-token` | The ClickUp token of a member made for production. Never staging's bot: assigning that member starts paid work |
| `private-key` | The private key of the GitHub App Ploeg works through, as the whole PEM file. The App gets Contents and Pull requests (read and write), Checks and Commit statuses (read), on the repositories Ploeg may change, and nothing more ([Ploeg's guide](https://github.com/ploeg-hq/ploeg/blob/development/docs/how-to/connect-github-as-a-forge.md)) |

The backup keys are shared with staging and are in [postgres databases](postgres-databases.md). Every other Secret is generated in the cluster. ADR 0007 names `secret/unfold-main/litellm/providers/<provider>` for the provider keys; staging settled on `unfold-main/<environment>/litellm`, and production follows staging.

## Proposed first public login

The [production endpoint](../../infra/production-edge/main.tf) is a separate OpenTofu root.
It has no shared tunnel, webhook exception, editor token or dependency on the staging apply.
Its [encrypted state](../../infra/production-edge/versions.tf) uses a separate object.
The [tests](../../infra/production-edge/tests/production.tftest.hcl) use mocked providers.
Merging this definition creates no DNS records or infrastructure.

The [plan workflow](../../.github/workflows/production-edge.yml) is owner-dispatched
on main only. Set UNFOLD_EDGE_OWNER in the main-only infra-edge environment. Restrict
the disposable unfold-edge runner group to this repository and this workflow on main.
The [preflight](../../scripts/production_edge.py) checks for existing routes and permits
only six creates. A blank dispatch plans only. The owner must approve the one-time
[connector transfer](../../kubernetes/apps/unfold-production/first-login/transfer/reader.yaml)
before merging or supplying the digest from the [reviewed plan](https://github.com/unfold-hq/unfold-cluster/actions/runs/53210537232).

Require a green origin test and a live, empty target path. The delivery role has create
access to only `secret/data/unfold-production-edge/connector`. Bind the one-use role to
the same workflow and owner with the separate audience `unfold-edge-connector`.
Only the namespace-specific reader may retrieve this item via the existing service
account issuer. Limit this window to delivering the connector, never application data.
A changed digest, a route conflict or an existing item stops delivery. If creation
succeeds but transfer fails, preserve state and inspect the release before retrying.

After successful delivery, verify the immutable orphaned Secret through controller
status, the running connector and the external challenge. Retire both roles and the
temporary workflow access. Move the retained edge namespace under the connector,
remove its transfer dependency and prune the transfer unit. Preserve the running
connector Secret. Do not remove the owner login grant until the owner has signed in.

Before activation, obtain the approved mailbox outside Git and verify the account, zone,
existing PIN provider and absence of conflicting DNS, tunnel and Access applications.
Review the six creates in isolation. Reject replacements and changes to existing resources.
Keep the connector credential in protected storage and out of logs. Deliver it only to
the dedicated production edge. Verify the origin and separate app login before publishing.
Access must cover the whole hostname, including API, Android and webhook paths.
Confirm TLS, denial for an unrelated mailbox, successful owner sign-in and logout.
If validation fails, withdraw the production record and stop its connector before
removing Access. Preserve the encrypted data and keys.

## Going live, in this order

1. **The pool.** Run an `infra` apply after the pull request that adds the `runs` pool is merged. It writes the pool's boot config and creates no server.
2. **Staging's agents leave the hub.** Merge the pull request that gives the cluster-autoscaler its `runs` group (minimum 0, maximum 2, `cpx42`, `nbg1`) and moves staging's Runs and workspaces to `gvisor-runs`. Not before step 1: the autoscaler exits when a group has no boot config, and CI scaling stops with it.
3. **Prove the pool on fixture data.** [One Run on staging](unfold-staging.md#after-the-move-to-the-runs-pool) boots a server, finishes on it and leaves none behind.
4. **Backups.** The bucket and both keys exist, and staging's first restore drill passed.
5. **Secrets.** The four above.
6. **Values in `ks.yaml`.** The ClickUp Workspace, List and member, and the GitHub App's id and login (`<app>[bot]`, in quotes) replace the placeholders.
7. **Sign-in.** The proposed [ZITADEL issuer](../adr/0021-unfold-owns-delivery-secrets-and-identity.md) is `https://auth.unfoldhq.dev`. Verify TLS, discovery, issuer equality and reachability from the workbench before activation. Set `UNFOLD_PRODUCTION_OIDC_CLIENT_ID` and the separate `UNFOLD_PRODUCTION_GRAFANA_AUDIENCE` from the registered clients. Register a public PKCE client with redirect `https://app.unfoldhq.dev/api/auth/oidc/callback`. Verify that only intended members receive `unfold-app-admins` in the groups claim. Test denial and revocation. Federated sign-in is the only way in: local sign-in stays off, the local administrator included.
8. **The public name.** A tunnel, its DNS record and an Access application for `app.unfoldhq.dev` in `infra/`, and `cloudflared` in a namespace `unfold-production-edge`, as [staging's edge](unfold-staging-edge.md) has them. The network policies already admit that namespace. The Access application is temporary: remove it once federated sign-in, denial, revocation and the isolation of a new account from other users' data are proven, so that people can register themselves. Registering grants no administrator role.
9. **Turn it on.** Add `../../apps/unfold-production` to `kubernetes/clusters/main/kustomization.yaml`.
10. **The GitHub webhook.** On the target repository, to `https://app.unfoldhq.dev/webhooks/forge/github`, content type JSON, for pull requests, pull request reviews, check runs and statuses. Its secret is generated in the cluster and takes the break-glass kubeconfig to read: `kubectl -n unfold-production get secret ploeg-forge-webhook -o jsonpath='{.data.PLOEG_GITHUB_FORGE_SECRET}' | base64 -d`.
11. **Prove it.** One ticket on the List becomes a pull request. Check the node: `kubectl -n unfold-production-workers get pods -o wide` shows the Run on an `unfold-runs` server and the gateway on `unfold-app-1`. When no Run starts, look at KEDA's access first: `kubectl -n unfold-production logs deploy/ploeg | grep ploeg_observer` must say `grants applied`; `role absent` means ploegd started before the database had the role, and a restart fixes it.

Memory is not in the way. Production requests 2.0 GiB on the hub and staging 2.1 GiB, of the 7.08 GiB a CX33 can give, once no agent runs there.

## What still depends on the homelab

| What | Effect when the homelab is down | Without the homelab |
| --- | --- | --- |
| Staging and operator login through Authentik | New staging and operator sessions fail | Production has no fallback to staging. Prove stable login and operator recovery separately. |
| Forgejo, for merging and CI, and the `unfold-infra` runner | No change reaches production | GitHub as the source of this repository; its mirror is already what Flux reads |

The forge, the board, the model providers and the images do not depend on it.

## Not covered yet

* The volume `unfold-data`, with Unfold's own database, has no backup. Losing it loses sessions and links, not Ploeg's ledger.
* Alerts for production. Staging's rules name staging's namespaces.
