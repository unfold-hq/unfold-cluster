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

## Live worker plan

Dispatch hub.yml on main using the isolated unfold-hub runner and the infra-hub environment. Leave order_digest blank to plan only. It checks project addresses, reports the monthly net price of a CPX32 with IPv4 in fsn1, and checks whether the provider reports that type available without deprecation. It targets only the second server. Check account quota separately. Availability can change before provisioning.

Only unfold-app-2 uses the CPX32 override in this pool. The first worker stays on CX33. After confirming recovery, provider limits and owner approval, supply the digest from the [approved plan](https://github.com/unfold-hq/unfold-cluster/actions/runs/53198074388). The order requires a fresh identical plan, matching approval and an exact monthly price of EUR 35.99 net including IPv4. Check encrypted state and provider inventory before retrying any interrupted order. Retire access after the run.

Only a single server creation can produce an approval digest. This first stage starts billing and leaves a server awaiting configuration. It cannot join Kubernetes yet. Keep the node firewall, control planes and existing workers unchanged.

Once the provider assigns the public address, plan bootstrap separately and verify that the only disk KMS firewall difference is that one new IPv4 /32 on TCP 4050. Stop for unknown sources or any other changes. That plan needs its own review and approval. Never reuse the server digest for bootstrap. Disable temporary access after the run.

If the CPX32 check fails, the workflow reports the provider status for that location and compares CX33, CX43 and CPX42 prices where available. These are quotes only. Never change the type of the whole worker pool to order one alternative, since that could resize the existing worker. Require a reviewed plan for any different server.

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
