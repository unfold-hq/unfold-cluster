# Independent OpenBao bootstrap

The desired phase keeps [bootstrap](../../kubernetes/platform/openbao/bootstrap-ks.yaml)
active and removes the [one-time key generator](../../kubernetes/platform/openbao/volume-key-ks.yaml)
from reconciliation. The server unit and HelmRelease remain suspended. No volume is mounted.
Before merging, confirm the owner has verified the recovery copy and revoked temporary access.
After reconciliation, complete step 5 below and verify the original immutable Secret UID
against the private record. Do not re-enable generation if the Secret is missing.
A fresh installation requires separate review of steps 1–4, including a fresh backup,
isolated restore and confirmation that no previous vault disk exists.

Before enabling the workload, verify admission and inspect the complete StatefulSet rendered with the pinned chart as required by [ADR 0021](../adr/0021-unfold-owns-delivery-secrets-and-identity.md).
The official image tag and digest were resolved from docker.io/openbao/openbao:2.7.4.
The GitHub ruleset includes openbao-check / render alongside the 15 other checks.
Verify that ruleset is active before enabling this component. The owner performs every pull request merge.

The [temporary owner window](../../kubernetes/platform/openbao/seal-window-ks.yaml) grants create
only in this namespace. Kubernetes RBAC cannot limit creation by name. Verify the live
[admission policy and Deny binding](../../kubernetes/platform/admission-policies/openbao-seal-create.yaml)
before opening the window. Keep them enforced throughout. The owner checks for conflicts with
a server dry run and verifies independent recovery storage before creating the immutable seal.
Remove the window after the attempt regardless of outcome, then confirm denial. Never retry
an uncertain write with fresh material.

## Prepare a fresh volume

The owner reviews each activation separately. Update the dormant-state checks with the intended
phase in the same review. Stop on a failed backup, missing recovery material or an unexpected
Flux revision. Never enable the generator for a restore.

1. Reconcile [the storage admission policy](https://github.com/unfold-hq/unfold-cluster/pull/6)
   before registering the component. Confirm `openbao/openbao-data` and any earlier vault disks
   are absent. A retained disk calls for recovery, even when Kubernetes has lost its claim.
2. Register the component in the cluster root and enable only
   [openbao-bootstrap](../../kubernetes/platform/openbao/bootstrap-ks.yaml). Check the namespace,
   both Ready certificates and the non-default `openbao-luks` class. Confirm the new 10 GiB
   claim is Pending and unbound. The class uses `WaitForFirstConsumer`. Waiting for a Bound
   claim here would deadlock startup. Do not mount it with a test pod.
3. Enable only the additional [openbao-volume-key unit](../../kubernetes/platform/openbao/volume-key-ks.yaml).
   Confirm the ExternalSecret is Ready. ESO generates a new 64-character password locally and
   retains the immutable orphan Secret `openbao/openbao-volume-key` under `encryption-passphrase`.
   The class passes that credential to Hetzner CSI at node publish. The existing `hcloud-luks`
   class and every original key remain unchanged.
4. The owner transfers the passphrase through a private, approved encrypted channel into independent
   recovery storage. Verify a read-back against the original without displaying either value.
   Record the cluster, Secret UID, claim UID and recovery record identifier, never the secret.
   Do not send key material, Kubernetes Secret objects or recovery output to an agent.
5. Remove `volume-key-ks.yaml` from the component's resources by reviewed change. The root prunes
   that unit and its [deletion policy](https://fluxcd.io/flux/components/kustomize/kustomizations/#deletion-policy)
   removes its Password and ExternalSecret. Confirm both objects are gone, and the original immutable
   Secret and its UID remain. [CreatedOnce](https://external-secrets.io/latest/api/externalsecret/#createdonce)
   can regenerate a deleted target while the ExternalSecret exists. Suspending Flux leaves ESO active.
   Do not proceed unless the issuer is gone and the escrow is verified.

## Required before the first mount

* An independently escrowed volume passphrase from the procedure above and a separate
  [32-byte static seal key](https://openbao.org/docs/configuration/seal/static/) in
  Secret `openbao/openbao-static-seal`, field `key`. The mounted file contains the raw bytes.
  Establish it through the approved bootstrap procedure, preserve the original in independent
  recovery storage and keep the identifier unfold-bootstrap-1 paired with that value. An agent must never
  read, create, log or transport the value. Do not generate a fresh key on reinstall or restore.
* A reviewed offline recovery procedure for the cluster, volume encryption and vault, independent
  of ZITADEL and the homelab. The static seal is a bootstrap-floor exception recorded in ADR 0021.
* Independent encrypted snapshot storage. This component supplies neither snapshot credentials
  nor a running backup job. Prove an isolated restore before migrating any durable secret.
* Verified capacity on the system pool: the single replica requests 100m CPU and 256Mi memory,
  and limits memory to 1Gi. A single replica has no availability during replacement or restart.

Certificates are generated by cert-manager using a namespace-local bootstrap CA; no homelab DNS
or OpenBao PKI is required to issue them. Distribute only the public CA certificate to consumers.
Do not grant consumers access to the CA or server TLS Secrets, which also contain private keys.
Plan CA rotation, server certificate reload and recovery before onboarding consumers.

The network policy admits ESO to 8200 and local Raft peers to 8201. Outbound traffic is denied.
This deliberately provides no API/JWKS, backup, public listener or unrestricted admin ingress.
Add each required flow with the auth/bootstrap/snapshot change that needs it. The [controller route](external-secrets.md#the-independent-vault) permits only the vault listener. A port-forward or read-only health probe is not a consumer sync test.

## Initialise and hand over

Enable the server unit and HelmRelease only after the mount gates have passed. Confirm the claim
binds on the system pool, record the PV and provider volume IDs and check the running image
digest. Confirm storage encryption on that node. The server readiness probe requires initialisation
and unseal. Arrange the operator session before starting the release and initialise during the
installation window. A readiness timeout is a reason to inspect state before retrying.

The owner initialises through an authenticated operator path and encrypts recovery shares and
the initial root token to an owner-held PGP key using bao operator init's PGP options. No plaintext
output is retained or sent to an agent. Establish scoped policies and authentication, enable audit
delivery, perform a snapshot restore and revoke the initial root token before normal operation.
The [OpenBao init command](https://openbao.org/docs/commands/operator/init/) describes those options.

Start consumer migration with the namespaced lab store and its three identity plus two backup
references. Publish the CA trust, configure the exact namespace/service-account role, add only
the required network flows and prove denied access to stable paths. Keep the lab workloads suspended
until those gates and database recovery pass. Never replace existing encryption keys with generators.

Do not scale this initial single-node Raft configuration to three replicas without adding peer
discovery/join, cluster addressing, peer Services, certificates and quorum recovery checks.

## Recover without regenerating keys

Keep the server offline and exclude the one-time issuer from Git throughout recovery. Recreate
the namespace and certificates first. For an existing volume, restore a reviewed static binding
to the recorded provider volume and verify its identity before allowing a consumer. Never let a
new claim dynamically provision a replacement during this procedure.

### Check the retained volume before mounting

Suspend the storage and server Flux units and the HelmRelease by reviewed change. Remove the
key unit completely. Once the static claim is bound, the owner checks the Kubernetes context
independently and runs [the read-only check](../../scripts/check_openbao_recovery.py) with
the original numeric volume ID from the offline record. Never derive the expected ID from
the cluster being checked.

```sh
mise exec -- uv run python scripts/check_openbao_recovery.py --context "$RECOVERY_CONTEXT" --volume-id "$RECORDED_VOLUME_ID"
```

The check needs list access to Flux Kustomizations, HelmReleases, StatefulSets, Pods, ExternalSecrets,
Password generators, PVCs, PVs and VolumeAttachments. It makes no writes and never requests Secrets.
It rejects an active controller, a remaining generator, a pod, a stale claim UID, a different
provider disk or CSI credential reference, a terminating binding or an attachment. Missing
permissions stop the check. Exactly one PV in the cluster must reference the recorded Hetzner
volume ID through the Hetzner CSI driver. Even a released PV with another name can have a
remaining attachment. Investigate duplicate references before mounting the disk.
Freeze other changes while recovering and verify the provider also
shows the volume detached. Passing does not establish that the keys, disk contents or snapshot
are correct. Do not apply this check to a new disk for a snapshot drill.

The owner restores the original immutable CSI Secret and the distinct static seal from the
independent records. Restore the original key ID and verify both records privately. If a replacement
credential appeared, stop and investigate before allowing any mount. Never initialise an existing
vault again. Recover the CA trust or distribute its replacement before opening client traffic.

Practise restoring a recent Raft snapshot in a separate, isolated instance with its own empty
volume. Check the original seal unlocks the data, verify a pre-recorded test entry and denied
access outside the test policy, restart and verify the entry again. Retain the snapshot time,
observed recovery time and result. Keep the original retained disk untouched throughout the drill.

## Verification still required

Local chart lint and render demonstrate manifest validity. They do not prove volume availability,
initialisation, unseal, certificate reload, audit export, auth, backup, restore or homelab independence.
Record each result at its gate. Keep consumer migration blocked until restoration is proven.

Local validation on 2026-12-31: anonymous GHCR chart pulls returned 403. The official bjw-s Helm
repository supplied app-template 5.0.1; lint, render and Kustomize passed with that local archive
through check_openbao.py --chart. This does not verify the pinned OCI transport, which CI must check.
