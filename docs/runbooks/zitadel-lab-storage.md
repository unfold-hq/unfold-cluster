# Encrypted ZITADEL lab volumes

The [storage unit](../../kubernetes/apps/zitadel-lab/ks.yaml) creates the passphrase and
the storage classes for the lab database. It creates no database. Regular volumes are
retained when their claim goes away. The restore drill class deletes its volumes and
has no user while the lab has no backup. Other database consumers keep their existing
defaults.

## The passphrase

External Secrets [generates the passphrase](../../kubernetes/apps/zitadel-lab/storage/volume-key.yaml)
once, inside the cluster, in the same way as the
[vault's own volume key](../../kubernetes/platform/openbao/volume-key/volume-key.yaml).
The Secret is immutable and stays when its ExternalSecret goes away. Nobody types it
and no copy exists outside the cluster. That is acceptable for the
[disposable lab](zitadel-lab.md) only. A stable database needs a passphrase that its
owner escrowed before the first mount.

The namespace `zitadel-lab-storage` holds the passphrase and runs no workload. Only the
volume driver reads it, through the [storage classes](../../kubernetes/apps/zitadel-lab/storage/storageclasses.yaml).
The [volume admission policy](../../kubernetes/platform/admission-policies/encrypted-volumes.yaml)
restricts both classes to the lab's own database claims and refuses the other
encrypted classes in the lab.

## Verify

1. The ExternalSecret `volume-key` is Ready and its Secret is immutable. Do not print it.
2. The data and WAL claims of both instances are Bound on `zitadel-lab-luks`.
3. After one database pod restarts, its volumes mount again with the same passphrase.

## Recovery

There is none. If the passphrase is lost, the volumes are unreadable. Remove the lab
database, its claims and the retained volumes, and let the lab start again empty. Never
replace the passphrase under an existing volume.
