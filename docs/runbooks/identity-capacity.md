# A second hub for identity workloads

Approved capacity proposal. The [worker pool](../../infra/variables.tf) requests one
additional fixed CPX32 with a public IPv4 address. A merge changes the desired node
count for future applies. Provisioning it adds recurring charges and requires
separate owner approval of a fresh plan. Check current availability, cost, quota
and the budget before merging. The historical price table is not a quote.

The [database template](../../kubernetes/platform/cloudnative-pg/cluster-template/cluster.yaml)
requires different hostnames for the two lab instances and restricts them to the
Unfold pool. Its existing label, taint, network role and placement stay unchanged.
Both workers must be in Falkenstein for existing volumes. This provides distinct
Kubernetes hosts in the same location. It does not ensure physical host or zone
redundancy. The API and login prefer spreading and can still share a host.

## Alternatives and limits

A database pod could fit on the system worker by requested resources alone. That
would require a separate placement decision, tolerance for the platform taint
and a capacity check with monitoring, operators and the vault under peak load.
It would also leave the API and login on a single eligible hub worker.
Do not weaken database anti-affinity or move workloads onto CI or Run hosts.

## Before provisioning

1. Confirm a fresh readable etcd snapshot, an isolated restore and independent
   recovery of the original storage keys. Confirm the state backend can read
   and write reliably. Stop if storage is degraded.
2. Use the reviewed deployment workflow for the exact approved Git revision.
   The GitHub verification workflow uses mocked providers and cannot apply
   infrastructure. Do not dispatch a deployment against stale source.
3. Review the [plan and digest](infra-workflow.md#the-three-modes). Expect
   exactly one additional hub server in the first stage. Review bootstrap separately. Check
   the private address is free, the existing node identities and roles are
   preserved, and no existing node will be reinstalled, replaced or destroyed.
   Reject any unrelated change or unexpected disk-encryption transition.
4. After the approved apply, verify two Ready, schedulable workers with the hub
   label and taint in the intended storage location. Confirm matching Talos
   versions, Cilium health, volume attachment, DNS, access policy and available
   capacity. The [lab procedure](zitadel-lab.md) has its own approval and
   recovery gates. A new node enables no identity service on its own.

Before provisioning, withdrawing the proposal leaves the current node count
intact. Afterwards, reducing the count is a separate decommissioning decision.
Keep delete protection enabled. Check workload disruption budgets, storage
attachments, database health and recovery before any drain or removal.

## Second worker connection plan

[The order](https://github.com/unfold-hq/unfold-cluster/actions/runs/53279157968) created
unfold-app-2 in Falkenstein. The [workflow](../../.github/workflows/hub.yml) plans its
connection, and connects it only when dispatched with the digest the owner approved. Dispatch on main in the isolated unfold-hub runner during a temporary
[owner window](openbao-bootstrap.md#reopening-temporary-owner-access). Disable the workflow
and close the tunnel and grants afterwards, including after a failure.

[The check](../../scripts/join_plan.py) compares the protected CPX32 with encrypted state.
It preserves tracked encryption selections and requests encryption on the new machine.
The only permitted firewall change adds that server's IPv4 /32 on inbound TCP 4050.
Ordering a server also attaches it to the nodes firewall, which the provider reports as drift.
The check accepts that observation only when rules, name and labels are unchanged and every
tracked node is still attached. It lists any other drift with its changed fields and stops.
Only new disk setup, worker key and Talos configuration resources for this host are expected.
Without a digest the workflow reads existing tailnet keys without minting one and applies nothing.
With a digest it plans again, stops on any other digest, mints the one worker key, applies the
plan and waits until both volumes report encryption. It passes no Talos client configuration to
the installation step, so that step stops on a machine that is no longer in maintenance and never
wipes one. The digest belongs to this review alone.

[The encryption selection](../../infra/variables.tf) lists the new host, so later plans keep it
encrypted. Before the approved deployment confirm the new host is still in maintenance, verify KMS availability and review any deferred configuration.
Never wipe a configured machine for this operation. Verify both encrypted volumes, pool
membership and workload placement after joining. Never reuse the server order digest.

## What the second worker enables

The second worker provides a distinct hostname for the lab database. It cannot replace independent recovery storage or enable production login by itself. The diagram shows placement and dependencies, not an activation order. Dashed lines indicate proposed dependencies.

```mermaid
flowchart TB
    subgraph current["Existing cluster"]
        CP["Three control planes"]
        S["System worker"]
        A["Application worker 1 · CX33"]
        CI["CI worker"]
        ST["Staging"]
        A --> ST
    end
    subgraph plan["Server plan only"]
        B["Application worker 2 · CPX32"]
    end
    subgraph lab["Proposed identity lab"]
        DB1["PostgreSQL instance 1"]
        DB2["PostgreSQL instance 2"]
        Z["ZITADEL lab"]
        Z -.-> DB1
        Z -.-> DB2
    end
    A -.-> DB1
    B -.-> DB2
    S -.-> V["OpenBao"]
    V -.-> Backup["Independent encrypted backups"]
    V -.-> Z
    subgraph prod["Separate production rollout"]
        Google["Google federation"] -.-> Auth["Production ZITADEL"]
        Auth -.-> App["Unfold"]
        App -.-> Engine["Ploeg"]
        Engine -.-> Jobs["On-demand Run workers"]
        Jobs -.-> Models["Gateway and LiteLLM"]
    end
    V -.-> Auth
    V -.-> App
```

The plan reports full-month server and IPv4 rates for the current project inventory and separate volume capacity and rates. Do not count workloads on those nodes as additional servers. See [the dashboard assumptions](observability.md#finops) for excluded items. The current model infers the application worker price from CPU count and would underprice a four-core CPX32 as a CX33. Update that model before provisioning.

The proposed persistent claims include 10 GiB for OpenBao, two pairs of 10 GiB data and WAL claims for the lab, two more pairs for production Ploeg and LiteLLM, and 10 GiB for Unfold. Check provider rounding, temporary restore disks, stable identity storage, object storage, traffic and model usage separately. The lab is not the stable production identity service.
