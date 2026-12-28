# Talos upgrades

A Talos upgrade writes a new system image to a node and reboots it. The `infra` workflow does not do that to a running node: it only prepares the image and the config. A person upgrades each running node with `talosctl`, one at a time.

## What moves where

| Step | Changes | Reboots |
| --- | --- | --- |
| Merge the version bump | nothing | nothing |
| `infra` apply | builds the Hetzner snapshot for the new version, points `install.image` at it, and gives the autoscaler the new snapshot | nothing |
| A new autoscaled node | starts on the new version | itself |
| `talosctl upgrade` on a node | that node | that node |

`servers.tf` ignores changes to `image`, so an apply never replaces a running node for a new Talos version.

A bump changes `talosVersion` in `talos/talenv.yaml`, the version and both checksums of `talosctl` in `scripts/diagnose-cluster.sh`, and the tag in `talos/metal-image.yaml`, which must start with the Talos version (`scripts/check-metal-image.sh`). Renovate waits for approval on the dependency dashboard.

## Before you start

1. The newest `etcd-backup` Job succeeded and `UnfoldEtcdBackupStale` is quiet ([etcd backup](etcd-backup.md)).
2. The Headscale server answers. It also runs the key server that unlocks a node's encrypted disks at boot, so a node that reboots without it stays locked.
3. `kubectl get nodes` shows every node Ready, and all three control planes are healthy etcd members: `talosctl -n 10.64.0.11,10.64.0.12,10.64.0.13 etcd status`.
4. No deploy and no other `infra` run is in progress.

## Is there room when a control plane is down?

Yes, with little to spare. Measured on 2026-12-28, on control planes with about 3.8 GiB each:

| Node | Free memory | Memory of the pods a drain moves | Left above the kubelet's 500 MiB soft eviction line |
| --- | --- | --- | --- |
| `unfold-cp-1` | 776 MiB | 108 MiB | 276 MiB |
| `unfold-cp-2` | 685 MiB | 200 MiB | 185 MiB |
| `unfold-cp-3` | 561 MiB | 159 MiB | 61 MiB |

The API servers use about 1550 MiB of a 1600 MiB soft limit, so they barely grow when they take over connections. Start with `unfold-cp-3`: it has the least room, and it comes back from the reboot with the most. Measure again before you start. If a node that stays up has less than about 700 MiB free, resize the control planes first, and upgrade in the same reboot.

## Upgrade the nodes

Read the talosconfig with `tofu output -raw talosconfig` and use a `talosctl` of the new version. Do one node, check it, then the next, in this order: `unfold-cp-3`, `unfold-cp-2`, `unfold-cp-1`, then the workers `unfold-ci-1`, `unfold-system-1` and `unfold-app-1`.

```sh
talosctl -n <node address> upgrade \
  --image factory.talos.dev/installer/<talos_cloud_schematic>:<version>
```

Take the schematic from `talos_cloud_schematic` in `infra/variables.tf`; another one drops the Tailscale, gVisor and guest-agent extensions. The command cordons and drains the node (5 minutes at most by default), reboots it and waits. Databases on a worker are down until it is back.

After each node, continue only when all of this holds:

- `talosctl -n <node address> version` shows the new version, and `kubectl get nodes` shows the node Ready and schedulable.
- After a control plane: `talosctl -n 10.64.0.11,10.64.0.12,10.64.0.13 etcd status` lists three members without errors, with nearly the same raft index.
- `kubectl get pods -A -o wide --field-selector spec.nodeName=<node>` shows nothing crash looping.
- The two control planes that stayed up still have more than 500 MiB available.

Autoscaled nodes are not upgraded. They go away when idle, and new ones start on the new version.

## Going back

`talosctl -n <node address> rollback` boots the previous system image, which Talos keeps until the next upgrade. If a node does not come back at all, leave the other two alone: etcd keeps its quorum with two members and loses it with one.

## Never upgrade Kubernetes with talosctl

`talosctl upgrade` moves Talos only. The `upgrade-k8s` subcommand is not used here ([Kubernetes upgrades](kubernetes-upgrades.md#never-use-the-talos-kubernetes-upgrade-command)).
