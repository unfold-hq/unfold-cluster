# Break-glass: when something outside the cluster is down

One section per external dependency that can stop an operation, from the
[inventory](../architecture/external-dependencies.md). Each says what still works, what to do, and
what is not possible yet. Run the read-only checks first; every imperative step here is a deliberate
exception to GitOps and ends with the change put back into git.

The examples reach the API without the tailnet and without the VIP: through one control plane's
public address, which the host firewall opens to `ADMIN_CIDRS`, checking the certificate against the
VIP's address:

```sh
kubectl --kubeconfig ~/.kube/unfold.yaml --server https://<control-plane-public-ip>:6443 --tls-server-name 10.64.0.10 get nodes
```

## The offline seed

The owner keeps encrypted recovery copies in a private password manager account that
can be recovered without the homelab or the cluster. Keep account recovery material
separately. Check who owns each entry before saving it. A folder is only a way to
organise entries.

Start with the existing disk keys. Replacing either one can make existing data unreadable.
Use the exact original values, including the encoding of the KMS key and all lines of the
Talos bundle. The paths below are relative to the `secret` mount of the current OpenBao.

| Recovery purpose | Path | Fields |
| --- | --- | --- |
| Unlock node disks | `unfold-cluster/disk-kms` | `master_key` |
| Mount existing encrypted volumes | `unfold-main/hcloud-luks` | `encryption-passphrase` |
| Download and decrypt a snapshot | `unfold-cluster/etcd-backup` | `ETCD_BACKUP_READ_ACCESS_KEY`, `ETCD_BACKUP_READ_SECRET_KEY`, `ETCD_BACKUP_AGE_IDENTITY` |
| Restore the backup writer | `unfold-cluster/etcd-backup` | `ETCD_BACKUP_WRITE_ACCESS_KEY`, `ETCD_BACKUP_WRITE_SECRET_KEY` |
| Read and decrypt infrastructure state | `unfold-cluster/tofu-state` | `STATE_S3_ACCESS_KEY`, `STATE_S3_SECRET_KEY`, `STATE_PASSPHRASE` |
| Preserve the cluster identity | `unfold-cluster/talos-secrets` | `bundle` |
| Provision cloud infrastructure | `hetzner/unfold-tofu` | `HCLOUD_TOKEN` |
| Restore the cloud controller and storage driver | `hetzner/unfold-cluster` | `HCLOUD_TOKEN_CLUSTER` |
| Move the API address | `hetzner/unfold-vip` | `HCLOUD_TOKEN_VIP` |
| Restore the autoscaler | `hetzner/unfold-autoscaler` | `HCLOUD_TOKEN_AUTOSCALER` |

1. Transfer entries privately from the source to the encrypted store. Keep originals
   intact. Avoid terminal output, clipboard history, screen sharing and plaintext exports.
2. Verify each saved value against the original privately. Sync a second trusted device,
   disconnect it from the network and check that the items remain readable after unlocking.
   Record the check date and item references privately. Repeat after rotations.
3. Prove an [isolated etcd restore](etcd-backup.md) with the read credentials and
   the original age identity. An offline entry or successful upload alone does not prove recovery.
   Follow the separate [OpenBao bootstrap](openbao-bootstrap.md) for the new vault keys.

Cross-check the [infrastructure inputs](../../.forgejo/workflows/infra.yml) and
[restore inputs](../../.forgejo/workflows/etcd-backup-check.yml) before an operation.
The table covers core recovery. An infrastructure apply also needs other inputs,
including the identity provider and any enabled edge or bare-metal services.

## The homelab is down

The signed GitHub source and hosted verification can continue during a homelab outage.
The last applied workloads remain in place. Secret sync, operator sign-in, alerts, runner
provisioning and credentialed infrastructure operations can still depend on the homelab.
Check each required service before attempting a rollout. Check offsite storage separately.

**Read the cluster.** The admin kubeconfig comes from the state, which lives on garage-fsn1. From a
checkout of this repository, with the state keys and passphrase from the offline seed:

```sh
cd infra
export AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... TF_VAR_state_passphrase=...
mise exec -- tofu init -backend-config="bucket=unfold-cluster-tfstate" -backend-config="region=garage" -backend-config='endpoints={s3="https://s3-offsite.webgrip.dev"}'
( umask 077; mise exec -- tofu output -raw kubeconfig > ~/.kube/unfold-admin.yaml )
```

The admin kubeconfig is `system:masters` and cannot be revoked; delete the file when done.

**Deliver a manifest change.** Use the protected GitHub pull request path. Check the
verified source revision and the root Kustomization's applied revision against the merge SHA.
The [infrastructure workflow](infra-workflow.md) remains a separate dependency.

**Rotate a secret or apply infrastructure.** Not possible yet. The plan reads the disk KMS master key
from OpenBao (`scripts/disk-kms-key.sh` exits `OpenBao could not be read`), and every credential of the
workflow comes from there. [ADR 0015](../adr/0015-production-stays-operable-without-the-homelab.md)
adds a laptop apply from the offline seed and moves production's secrets into the cluster. Until
then, wait for the homelab, or for a dead node, accept the outage.

## GitHub is down or a signature is refused

Keep the last applied revision running. Wait for GitHub to recover before publishing changes.
Do not reset main, disable signature verification or point Flux at a previous mirror.

Compare `git ls-remote https://github.com/unfold-hq/unfold-cluster.git refs/heads/main`
with both resources below. Check the URL, branch, HEAD verification, source conditions and
last applied revision. A Ready root can still be applying an old artifact.

```sh
mise exec -- kubectl -n flux-system get gitrepository flux-system -o yaml
mise exec -- kubectl -n flux-system get kustomization flux-system -o yaml
```

If only a commit is invalid, review and merge a correction signed by a trusted signer.
For routine rotation, add the new verified public key while the old one still works.
Verify an actual signed deployment before removing the old key. If all trusted signers
are unavailable, stop and arrange owner-approved recovery through an independently
authenticated administrator. The historical Forgejo bootstrap is no longer available.

## The disk KMS (`unfold-headscale`) is down

Still works: every running node. Stops: a node that reboots stays locked at STATE, and no new node
joins. Do not reboot or upgrade nodes until it is back.

Check it answers TLS with a valid certificate, from an address in `ADMIN_CIDRS`:

```sh
echo | openssl s_client -connect headscale.webgrip.dev:4050 -servername headscale.webgrip.dev 2>/dev/null | openssl x509 -noout -subject -enddate
```

If the server is off, start it in the Hetzner Console. If it is gone, raise `headscale_generation` and
apply: the new server gets the same master key from OpenBao, so every disk opens again. That apply
needs the homelab OpenBao today; with the homelab down too, there is no way back until it returns.
A second KMS in another project (ADR 0015) removes this.

## Cloudflare DNS is down

Nodes reach the KMS by the name `headscale.webgrip.dev` before their machine config is read, through
Hetzner's resolvers, so no host entry in Talos can help. Do not reboot nodes until names resolve again.
Certificate renewals wait; certificates have at least 30 days left when renewal starts.

## Headscale's tailnet is down

Admins use the public path above with the admin kubeconfig and `talosctl` against a node's public
address. External Secrets, metrics and logs to the homelab, and the CI trigger use the tailnet today
and pause.

## Authentik is down

OIDC `kubectl`, Headscale's browser login and Grafana stop. Use the admin kubeconfig as above
([kubernetes-login](kubernetes-login.md#break-glass)); every call it makes shows in the audit log as
user `admin`, which Vector holds in its buffer while the homelab log store is unreachable.

## garage-fsn1 is down

No plan or apply can read the state, the etcd backup fails and alerts after 7 hours, the restore
check fails. Nothing to do from the cluster; bring the box back. The state has no second copy yet
(RFC 0001 step 3).

## An upstream registry is down

Zot serves what it has cached, and nodes fall back to upstream for the rest. Do not replace or reboot
nodes: a booting node pulls Cilium and the control plane images upstream, before Zot runs. Check what
Zot holds: `kubectl -n zot logs zot-0 | grep -i "on demand"`.

## The Hetzner API is down

The API VIP cannot move if its control plane dies; use another control plane's public address as
above. Pods with volumes cannot move to another node, the autoscaler cannot add nodes, and no apply
works. In-cluster clients reach the API servers through KubePrism and keep working.
