# Encrypted ZITADEL lab volumes

The [storage unit](../../kubernetes/apps/zitadel-lab/ks.yaml) is suspended. It creates
no database. The lab uses an independent vault and an independent key for database
and WAL volumes. Each regular volume is retained. Only the restore drill's temporary
volumes may be deleted when its claims go away. Other database consumers keep their
existing defaults.

## Before the first claim

1. Confirm that the [volume admission policy](../../kubernetes/platform/admission-policies/encrypted-volumes.yaml)
   restricts both lab classes to their respective CloudNativePG claims and refuses
   the legacy classes in the lab. Verify its signed revision on the cluster. Stop if
   a lab volume already exists until its original key and recovery have been verified.
2. Complete [store trust](zitadel-lab-store.md#establish-trust) and verify the lab
   store is Ready. The storage reader uses the same verified JWT issuer with a
   separate role, audience, Kubernetes namespace and [read policy](../../kubernetes/apps/zitadel-lab/openbao/storage-policy.hcl).
   The application reader must never have access to the volume key.
3. In a reviewed change add the same verified public CA bundle to the
   [storage directory](../../kubernetes/apps/zitadel-lab/storage/kustomization.yaml)
   as ConfigMap `openbao-ca` with key `ca.crt` in `zitadel-lab-storage`.
   Keep the bundles in sync during CA rotation. The namespace must remain
   dedicated to the key and its delivery, with no workload access.
4. The owner provisions a new independently generated passphrase of at least
   32 random characters through the independent vault's secure input. Keep the
   original in an offline recovery store as well. In KV v2 mount `secret`, use
   `storage/lab/zitadel`, property `encryption-passphrase`, version 1. Do not
   overwrite or destroy that version. The immutable [target](../../kubernetes/apps/zitadel-lab/storage/volume-key.yaml)
   references this version even if the target has to be restored.
5. In the authenticated owner session for the independent vault, check the target
   and compare any existing role and policy first. For first-time setup run

```sh
mise exec -- bao policy write zitadel-lab-storage kubernetes/apps/zitadel-lab/openbao/storage-policy.hcl
mise exec -- bao write auth/jwt-zitadel-lab/role/zitadel-lab-storage - < kubernetes/apps/zitadel-lab/openbao/storage-role.json
```

6. Enable only `zitadel-lab-storage` in a reviewed change. Verify the store and
   ExternalSecret Ready conditions, the target's immutability and the [class
   references](../../kubernetes/apps/zitadel-lab/storage/storageclasses.yaml).
   Confirm the actual storage role can read only its exact data path, with
   denied reads of application, stable and other volume paths. Check the
   application role cannot read the storage key. Do not print a token or key.
7. Verify independent key recovery before creating any volume. Continue with
   [the database stage](zitadel-lab.md#bring-up-one-layer-at-a-time) only once
   two eligible hosts are ready. Verify the data and WAL mounts, a backup and
   an isolated restore using the drill class. Check the recovered canary and
   the drill cleanup. Verify a remount after a restart before enabling login.

## Recovery

Do not change a bound claim's class or replace a missing passphrase. Pause the
affected stage and restore the original vault path and version from recovery
media. Check the restored key out of band against escrow. Existing retained
volumes need their original key even if all Kubernetes resources have been
rebuilt. Keep them and the recovery material until an explicit retirement review.
