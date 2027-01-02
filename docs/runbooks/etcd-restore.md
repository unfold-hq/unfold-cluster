# Restore etcd from a snapshot

Use this when etcd has lost quorum and cannot get it back, or when its contents are damaged on
every member. It puts one snapshot back on the existing control planes.

**Not rehearsed.** The daily [restore check](etcd-backup.md) proves that the newest snapshot opens
and serves its keys in a throwaway etcd. Nobody has yet run the steps below against Talos nodes.
The commands follow the [Talos 1.14 procedure](https://docs.siderolabs.com/talos/v1.14/build-and-extend-talos/cluster-operations-and-maintenance/disaster-recovery)
and their flags were checked against `talosctl` 1.14.9. Rehearse them before you rely on them.

## Is this the right procedure

| Situation | Do this |
| --- | --- |
| Two of three members answer | Not this. Quorum holds; replace the broken control plane. |
| One member lost its disk, the others are up | Not this. The same. |
| The servers are gone | [Rebuild the cluster](../reproducibility.md) first. Flux and External Secrets bring back what they own. |
| Quorum is lost and the members cannot be restarted | This. |
| Something deleted or damaged objects and Git does not hold them | This, with a snapshot from before it happened. |

A restore takes the whole cluster back to the snapshot. Up to six hours of changes are lost, and
the API is down until it finishes.

## Before you touch a node

1. Hold every `infra` run until the end. An apply during the restore changes the same nodes.
2. Check that the disk KMS answers ([break-glass](break-glass.md#the-disk-kms-unfold-headscale-is-down)).
   The wipe reboots each control plane, and a node that cannot reach the KMS stays locked.
3. Use the control planes' public addresses from an address in `ADMIN_CIDRS`. The VIP `10.64.0.10`
   and the tailnet may be down. The admin `talosconfig` is described in
   [identity and access](../architecture/identity-and-access.md#break-glass-kubeconfig-and-talosconfig).

```sh
export TALOSCONFIG=<admin talosconfig>
CP1=<public address of unfold-cp-1>
CP2=<public address of unfold-cp-2>
CP3=<public address of unfold-cp-3>
t() { talosctl --endpoints "$1" --nodes "$1" "${@:2}"; }

for cp in "$CP1" "$CP2" "$CP3"; do t "$cp" service etcd; t "$cp" etcd members; t "$cp" get machinetype; done
```

Stop if a node reports the machine type `init`, which this procedure does not support. When you are
here for lost quorum, also stop if two members answer: repairing the third is safer than a restore.

## Get a snapshot

Prefer a fresh one from a member that still answers. It loses the least:

```sh
t "$CP1" etcd snapshot etcd.db
```

Otherwise use the newest backup. Run this on Linux: the scripts need GNU `date` and `head`, and
stop on macOS. The credentials and the age identity come from the
[offline seed](break-glass.md#the-offline-seed).

```sh
read -rs S3_ACCESS_KEY
read -rs S3_SECRET_KEY
export S3_ACCESS_KEY S3_SECRET_KEY MAX_AGE_HOURS=7
. ./scripts/etcd-backup-target.sh
./scripts/fetch-newest-etcd-snapshot.sh listing.xml snapshot.snap.age
AGE_IDENTITY_FILE=<age private key> ./scripts/verify-etcd-snapshot.sh snapshot.snap.age
AGE_IDENTITY_FILE=<age private key> ./scripts/open-etcd-snapshot.sh snapshot.snap.age etcd.db
```

Raise `MAX_AGE_HOURS` when the backups stopped earlier. The download always takes the newest
snapshot. For one from before the damage, pick its key from `listing.xml`:

```sh
key=unfold-main/unfold-main-<time>.snap.zst.age
printf 'user = "%s:%s"\n' "$S3_ACCESS_KEY" "$S3_SECRET_KEY" \
  | curl -q -sS --fail --config - --aws-sigv4 "aws:amz:${S3_REGION}:s3" \
      -o snapshot.snap.age "${S3_ENDPOINT}/${BUCKET}/${key//:/%3A}"
```

Do not use a snapshot from 27 November to 24 December 2026 without opening it first
([why](etcd-backup.md#snapshots-from-december-2026)).

Only when no snapshot can be had, copy the database file from a broken member with
`t "$CP1" cp /var/lib/etcd/member/snap/db .` and add `--recover-skip-hash-check` to the bootstrap.
That copy has no checksum and may be inconsistent.

`etcd.db` holds every Kubernetes Secret in readable form. Keep it on an encrypted disk.

## Restore

**This deletes the etcd data on the control planes.** Have `etcd.db` verified and a second copy of
it before the first wipe.

1. Wipe the `EPHEMERAL` partition of each control plane whose etcd is not `Preparing`. `STATE`, and
   with it the machine config, stays.

   ```sh
   for cp in "$CP1" "$CP2" "$CP3"; do
     t "$cp" reset --graceful=false --reboot --system-labels-to-wipe=EPHEMERAL
   done
   ```

2. Wait until all three report `Preparing`. Go no further while one does not.

   ```sh
   for cp in "$CP1" "$CP2" "$CP3"; do t "$cp" service etcd; done
   ```

3. Bootstrap **one** control plane from the snapshot. The others join it by themselves.

   ```sh
   t "$CP1" bootstrap --recover-from=./etcd.db
   ```

4. Wait for three members, each answering:

   ```sh
   t "$CP1" etcd members
   for cp in "$CP1" "$CP2" "$CP3"; do t "$cp" etcd status; done
   ```

5. Restart the kubelet on every worker, because it may still trust data newer than the snapshot
   ([Kubernetes advice](https://kubernetes.io/docs/tasks/administer-cluster/configure-upgrade-etcd/#restoring-an-etcd-cluster)).
   The control planes restarted in step 1.

   ```sh
   t <worker address> service kubelet restart
   ```

## Check it worked

1. `kubectl get nodes` shows every node Ready.
2. `kubectl -n flux-system get gitrepositories,kustomizations` shows Ready on the current revision.
3. Compare what the snapshot cannot know. Servers the autoscaler added and volumes created after the
   snapshot exist at Hetzner without an object in the cluster. Find them before you delete anything.
4. Each control plane is back on the tailnet. The wipe removed its Tailscale state, and it signs in
   again with the key in its machine config. That key lasts 90 days from
   the apply that wrote it. After that the node needs a new one from an `infra` apply ([how the keys work](../reproducibility.md#headscale-survives-a-rebuild)).
5. Take a new backup, then run `etcd-backup-check`:

   ```sh
   kubectl -n etcd-backup create job --from=cronjob/etcd-backup etcd-backup-after-restore
   ```

6. Run `infra` with `plan-only`. Release the hold only when the plan shows nothing unexpected.
7. Delete `etcd.db`, the downloads and the age identity from the machine you used.

Write down when the restore ran, which snapshot it used and how long the API was down.
