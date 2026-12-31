# etcd backup

The CronJob `etcd-backup/etcd-backup` takes a snapshot of etcd every six hours through the Talos API, compresses it with zstd, encrypts it with age and writes it to the bucket `unfold-main-etcd-backups` on Hetzner Object Storage in Nuremberg. Snapshots from before the move are in `unfold-cluster-etcd` on garage-fsn1. The workflow `etcd-backup-check` restores the newest snapshot every day at 07:40 UTC.

## Separate the backup destination from the state backend

The [backup target](../../scripts/etcd-backup-target.sh) supplies the restore check and lifecycle
step. The [writer](../../kubernetes/platform/etcd-backup/cronjob.yaml) and its
[egress policy](../../kubernetes/platform/etcd-backup/networkpolicy.yaml) must match it.
The [target check](../../scripts/test-etcd-backup-target.sh) renders the manifests and runs
both workflow steps with stubbed commands and an empty environment. It needs no credentials.
Run it with `MISE_ENV=ci mise exec -- ./scripts/test-etcd-backup-target.sh`.

Until this target moved, it shared the full Garage host with OpenTofu, whose state is still there. Changing `STATE_ENDPOINT`
or `STATE_REGION` now affects only the state backend. The operating workflows still run on
Forgejo. A GitHub merge cannot switch the live restore check or lifecycle job by itself.

### Moving to Hetzner

Hetzner makes S3 key pairs only in its Console, so OpenTofu cannot create them. A key pair is valid
for every bucket in its project, so use a project that holds nothing but these backups. The write
and read values in OpenBao are the same key until a bucket policy separates them.

1. Create the project and its S3 credentials in the Hetzner Console.
2. From homelab-cluster, with `BAO_ADDR` set and a `bao` login:
   `bash scripts/hetzner-backup-store.sh unfold-main-etcd-backups nbg1 unfold-cluster/etcd-backup etcd`.
   It tests the key before it writes OpenBao, and keeps the age key.
3. Run an `infra` apply from a revision with this target, so the cluster gets the key and the bucket
   its expiry rule. Merge the manifests in the same window: the running job needs both.
4. Start one backup, run `etcd-backup-check`, and only then retire the old bucket.

For any other endpoint, provision a dedicated bucket that supports path-style HTTPS and test its
write and read roles independently. Preserve the existing age key. Restore an encrypted test
snapshot before moving scheduled writes. Confirm expiry, free space and the check's
`QUOTA_MIB` assumption with the provider. The lifecycle step replaces the bucket policy for
object expiry, so never point it at a shared bucket or a provider-managed retention policy.

Move the writer, both egress hostnames, the backup target and credentials together during
a reviewed window. Hold infrastructure applies until both workflow steps use the same
destination as the running writer. Check a fresh upload and isolated restore before retiring
the previous target or its keys. To roll back, restore the previous destination and credentials
together. Leave both copies intact.

## What tells you it stopped

| Signal | Says |
| --- | --- |
| `UnfoldEtcdBackupStale` | no run succeeded for 7 hours |
| `etcd-backup-check`, step "Download the newest snapshot and refuse a stale one" | the newest snapshot in the bucket is older than 7 hours, is empty, or cannot be downloaded; the message says which |
| `etcd-backup-check`, step "Refuse a bucket with less than a day of room left" | fewer than four more snapshots fit under the bucket's quota |

The alert needs the cluster's own metrics. The workflow does not, so believe the workflow when the two disagree.

## Find the cause

Run the `infra` workflow with `diagnose`. It prints the failed Jobs with their reason, the events in `etcd-backup`, the last log lines of the failed pod, and for each control plane the size of the etcd database, its alarms and its log.

A failed run leaves its pods behind, because the Job uses `restartPolicy: Never`. With `OnFailure` Kubernetes deletes the pod, and its log, when the Job gives up. Kubernetes keeps the last three failed Jobs.

## The server's disk is full

Check the storage host's free bytes as well as bucket usage. A proxy can return HTTP 502
while Garage has no S3 listener, even when the service manager reports it running. A listing
with room under the bucket quota does not prove that the host can store another snapshot.
Check the listener and recent errors before retrying. One possible error is
`LMDB: No space left on device`. garage-fsn1 keeps every bucket and Garage's own database on one disk, so nothing can be stored there any more, whatever the quotas say. This stopped the backups on 2026-12-21. Only the server's owner can make room: [emergency relief](https://forgejo.webgrip.dev/webgrip/homelab-cluster/src/branch/main/docs/techdocs/docs/runbooks/garage-offsite.md#emergency-relief) in the homelab's runbook.

Do not run an `infra` apply until a backup succeeds again. OpenTofu keeps its state on the same disk, so an apply can change servers and then fail to record it.

## Snapshots from December 2026

Garage before v2.3.0 answered success for uploads it could not write to the full disk and kept an empty file, so a snapshot that is listed can still be unreadable. The server was full most of the time from 9 to 24 December 2026 ([what happened](https://forgejo.webgrip.dev/webgrip/homelab-cluster/pulls/1130)). Do not rely on a snapshot from 27 November to 24 December 2026 without opening it first. The daily check never read one of them: until 25 December it could not download a snapshot at all, because it signed the colons in the name differently from the address it sent.

## The bucket is full

Garage refuses new objects once a bucket reaches its quota, and deletes still work. Only the server's owner can change the quota. homelab-cluster's `garage-fsn1/state.yaml` declares 5 GiB for this bucket, but its [reconcile script](https://forgejo.webgrip.dev/webgrip/homelab-cluster/src/branch/main/scripts/garage-offsite-reconcile.sh) holds a bucket that is fuller than that at its usage plus 20 GiB. The live quota is therefore at least 20 GiB, and that is what `QUOTA_MIB` in the workflow holds. A snapshot still landed on 2026-12-25 with 18 GiB in the bucket. Change `QUOTA_MIB` when `quotaHeadroom` or the declared size changes there.

The lifecycle rule expires snapshots after 30 days, which is about 120 snapshots, so 20 GiB is reached when a snapshot averages more than 170 MiB. In December 2026 an uncompressed snapshot was 244 MiB, of which etcd used 105 MiB. `etcd-backup-check` prints the size of the newest one.

Two ways out:

- Keep fewer days: lower the default of `EXPIRE_DAYS` in `scripts/set-etcd-backup-lifecycle.sh`. Every `infra` apply sends the rule, and Garage expires objects once a day, at midnight UTC. Expired snapshots cannot be recovered.
- Raise the quota in homelab-cluster and run `just garage-offsite-apply` there.

This section describes the old bucket. Hetzner has no quota below 100 TB, so `QUOTA_MIB` is now a budget of 50 GiB that warns about unexpected growth.

## Open a snapshot by hand

```sh
AGE_IDENTITY_FILE=<file with the age private key> ./scripts/open-etcd-snapshot.sh <downloaded snapshot> etcd.db
```

This works for `.snap.age` files, which are not compressed, and for `.snap.zst.age` files. It needs `age` and Node.js 22.15 or newer. It refuses a snapshot that does not match the checksum etcd wrote at its end.
