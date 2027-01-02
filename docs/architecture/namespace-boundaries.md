# Unfold namespace boundaries and independence

Proposed, 2026-12-31. Baseline b0a9066, before the lab bootstrap. This is a migration plan.
The lab generates its own disposable secrets and has no backup.
A stable issuer needs escrowed keys and a tested restore.
Do not merge the pending two-line bootstrap change as it stands.

## Where a workload belongs

Use one namespace for workloads that share a trusted deployer, secret access, network exposure,
restore procedure and failure impact. Split when one of those must be enforced independently.
Group related namespaces by labels under unfoldhq.dev, for example domain=identity,
environment=lab, owner=platform and exposure=internal. These are inventory labels.
Never let application maintainers grant access by changing these labels.

| Domain | Namespace | Responsibility and boundary |
| --- | --- | --- |
| Identity | zitadel-lab, zitadel | Separate lab and stable issuers, CNPG clusters, signing keys, OAuth clients, callbacks and backups. No operator login through lab. |
| Identity | zitadel-lab-edge | If remote access is needed, dedicate a connector and narrowly scoped tunnel credentials. Route only API and login ports. Verify API, login, callback and administration paths separately. |
| Secret storage | openbao | Only server, Raft peers and essential service accounts. No client applications. Keep recovery, unseal and backup recovery credentials independently accessible. |
| Secret delivery | external-secrets | Keep the operator. Provision a namespaced SecretStore and dedicated vault role per consuming trust boundary. Restrict store creation, service account token issuance and remote paths. |
| Certificates | cert-manager | Issue certificates. Keep private keys in the consuming namespace. Restrict issuers and DNS credentials. |
| Operator access | ops-auth, ops-gateway, headlamp, policy-reporter | Keep distinct. Separate operator login and recovery from customer identity. |
| Delivery | flux-system, arc-systems, github-runners, ci, zot | Keep controllers and untrusted jobs apart. Retire legacy CI only after inventorying other users. Isolate infrastructure jobs from PR jobs. |
| Data | cnpg-system, volume-encryption, etcd-backup | Controllers and recovery services. Application databases follow their app where trust matches. Separate the database if frontend deployers must not be able to mount its credentials. |
| Telemetry | observability | Local metrics, logs, audit, alerting and Grafana. Restrict audit access. Split audit ingestion and storage when ordinary dashboard maintainers can change or mount them. |
| Workloads | unfold-staging, unfold-production | Workbench and trusted control services per environment. Keep existing names. Production manifests are dormant at baseline. |
| Execution | unfold-{environment}-workers, unfold-{environment}-workspaces | Keep distinct identities, quotas, sandboxing and egress. Never give a workspace a general vault role. |
| AI and edge | litellm-{environment}, unfold-staging-edge | Keep model and tunnel credentials outside agent namespaces. Add a dedicated production edge only when needed. |
| Other applications | trypost | Separate lifecycle and vault policy. Its missing LinkedIn fields do not belong to Unfold identity. |

A ZITADEL organisation maps to an application tenant by stable ID, never by email.
A namespace is not created on every signup. Create dedicated execution boundaries for customers
with separate credentials, network policy or quota requirements. Evaluate stronger isolation for
untrusted tenants. A namespace alone cannot isolate a compromised node or cluster administrator.

## Dependency migration register

Each source row from [the inventory](external-dependencies.md) has a destination below.
E48 occurs twice. Keep both meanings until inbound references are reconciled. Treat historical
entries as hypotheses to verify, not proof of running traffic.

| Source IDs | Destination and acceptance test |
| --- | --- |
| E01 | openbao plus external recovery. Restore a snapshot independently. Prove a lab role cannot read stable paths. |
| E02 E03 E04 E05 E08 E10 | Independent canonical Git, CI issuer, protected runner and signing authority. Prove a signed review reaches Flux, an unsigned revision is refused and infrastructure can be rebuilt without home credentials. |
| E06 E09 E16 E34 E35 E36 E37 E38 E42 E49 E50 | Independently owned registry, pins, signing and verification. Retain Zot where useful. Test a clean node pull and build with empty caches. Remove obsolete trusted keys after migration. |
| E07 E17 E51 E48-toolchain | Independent queue, runners, Renovate and package access. Test a PR from zero runners and a release without the home queue. |
| E11 | Retire the gateway last. Account separately for 443, 8200, 8427 and 9150. Remove both ends, routes, ACLs and credentials after proving zero required flows. |
| E12 E14 E23 E27 E33 | Independent DNS publishing, token issuance, certificate renewal and application tunnels. Prove initial provisioning and renewal without home resolvers or controllers. |
| E13 E43 | Independent operator login for Kubernetes, Headscale, consoles and Grafana. Test group mapping and revocation before retiring Authentik trust. Keep recovery outside the workload cluster. |
| E15 E22 E46 | Local observability plus independent notification receiver and external probes. Test paging, audit access, cost reporting and dashboards before stopping duplicate exports. |
| E18 E28 E29 E30 E31 E32 | Independent provider ownership, capacity checks, firewall access and rescue. Test node provisioning and rescue from a non-home connection. |
| E19 E44 | Per-environment LiteLLM and model accounts. Check budget, key rotation and usage without the old proxy. |
| E20 E21 E48-ClickUp | Remove unused tracker and graph bridges after checking consumers. Exercise an approved tracker fixture and verify no duplicate dispatch. |
| E24 E25 E26 E39 E40 E41 E45 | Off-cluster recovery, DNS, time, discovery, Headscale, KMS and offline seed. Verify the actual state backend, restore encrypted volumes and test a fresh operator device. Preserve existing disk keys. |
| E52 | Independent app credentials and social integrations for Trypost, or retire them with the owner. |

## Staged cutover

1. Record each service owner, current credential source, restore location and rollback window.
   Secure independent operator access, DNS, Git signing, OpenTofu state and the original disk keys.
   Test restoring without relying on the cluster that is being restored.
2. Establish independent OpenBao. If in-cluster, ensure its storage, TLS, unseal and recovery
   can start without ESO reading from that same OpenBao. Restore a backup in isolation first.
3. Pilot a new namespaced store in zitadel-lab. Replace all three identity remote references,
   and handle the CNPG backup reader and writer separately. The shared backup component defaults
   to openbao-homelab. Inspect the complete rendered lab tree, including the backup component.
   Ensure no legacy store or permission label remains before enabling secrets and database.
4. Migrate one consumer at a time. Compare readiness, exercise rotation and verify application
   behaviour. Never have two controllers own the same target Secret. Keep the old source available
   for rollback until each consumer has passed. Preserve encryption keys throughout.
5. Migrate CI, identity, alerting, telemetry and network dependencies per the register. Remove
   duplicate telemetry after verifying local retention. Keep the old gateway available until
   independent DNS, login, key recovery, deploy, alerting and offsite restore all pass.
6. Rehearse a homelab outage with an independent operator and a rollback window. Reconcile
   a signed change, add a node, restore a test database, rotate a test credential, verify a
   fresh login and deliver an alert. Check network flows in both directions. Revoke obsolete
   trust, retire the gateway and rotate migrated access credentials. Keep recovery material.

Run `mise exec -- python3 scripts/audit-homelab.py --files` to find configuration candidates.
This is a read-only inventory. Classify labels, comments, fixtures and dormant manifests separately.
Check live controller status, external DNS, audit records and network flows before claiming independence.
