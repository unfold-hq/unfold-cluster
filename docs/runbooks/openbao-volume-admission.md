# Admit the independent vault volume

The existing hcloud-luks class obtains its encryption passphrase through the homelab vault.
An independent OpenBao needs a new empty volume with its own encryption credential, rather than
replacing the passphrase that already encrypts application data.

This prerequisite admits the openbao-luks StorageClass only for the claim openbao/openbao-data.
The fixtures cover acceptance of that exact claim and refusal in another namespace
and another claim name. All existing class and restore-drill restrictions remain enforced.

Merge and reconcile this policy before enabling the future storage bootstrap. This patch creates
no StorageClass, PVC or credential. The bootstrap must retain its volume and use an immutable,
one-time cluster-generated credential with independently tested recovery. Existing disk and volume
keys are preserved. [The integration prerequisite](https://github.com/unfold-hq/unfold-cluster/pull/5)
must restore GitHub reconciliation before a merge can be considered live.
