# Personal hosts (proposed, disabled)

This is an operator tool outside the deployment tree. No reconciliation loop, public endpoint or cluster permission is installed. Exercise the fake cluster with `mise exec -- python3 -B scripts/test_personal_host.py`. For an offline plan pipe the following synthetic input to `mise exec -- python3 -B scripts/personal_host.py`.

```json
{
  "actor": "one",
  "policy": {
    "owner": "one", "project": "p",
    "image": "registry.example/companion:1@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "cpu": 1, "memoryGiB": 2, "storageGiB": 10, "storageCentsPerMonth": 40, "idleSeconds": 900
  },
  "request": {"action": "wake", "operation": "first", "generation": 0, "approved": true}
}
```

The example image is a placeholder. Before a separately approved staging trial, supply a verified companion image listening privately on 6770, an authenticated gateway with the matching host label, a trusted drain reporter, and project entitlement and budget checks. Egress is closed, including inference. Prove isolation, storage support and connectivity in staging before enabling users.

The mutating entry point is `scripts/personal_host_controller.py CONTEXT OWNER`. It reads the same input but takes the authenticated owner from the operator argument. Never expose this tool to user input. The trusted operator must derive policy, approval and activity independently. Status takes only `{"action":"status"}` as request. Check requested and ready replicas separately. Usage shows requested resources and monthly disk estimate in cents from the configured per-GiB price. Sleeping retains the claim and storage charge. Compute billing and account-wide caps are external.

Use a new operation and current generation per transition. For idle, send action `idle` with a top-level activity report. Hold the admission lock from drain until the old pod has stopped. Report host, generation, observed and lastInteraction in Unix seconds, drained true and zero calls, transfers, writes and connections. Keep failed writes outstanding. Without fresh evidence the controller leaves compute running.

After a timeout check status and retry the identical request. A partial namespace is never adopted. Inspect partial resources manually, including billable claims. To roll back, stop issuing wakes and drain to zero. Never delete the namespace or claim as part of rollback.

## Local companion rehearsal

Use Python 3.14 with zstd, bsdtar, the GitHub CLI with release read access and Docker with Linux amd64 support. Run from the repository root. Keep the build context limited to the fresh runtime directory. The pinned [Desktop release](https://github.com/unfold-hq/unfold-client/releases/tag/v0.1.0-alpha.8) provides the server only for this rehearsal.

```sh
set -eu
work=$(mktemp -d)
mise exec -- gh release download v0.1.0-alpha.8 -R unfold-hq/unfold-client -p 'Unfold-Desktop-0.1.0-alpha.8-linux.deb' -O "$work/client.deb"
mise exec -- python3 -B scripts/personal_companion/prepare.py "$work/client.deb" "$work/runtime"
mise exec -- docker build --platform linux/amd64 --network=none -f scripts/personal_companion/Dockerfile -t unfold-personal-companion:local "$work/runtime"
mise exec -- sh scripts/personal_companion/smoke.sh
```

The smoke test replaces the container with a second one on the same disposable volume. It checks TCP readiness, rejection of a project request without a handshake, clean shutdown, host identity and project contents. It publishes no port and removes the volume on exit. Remove the temporary build directory after inspection.

When updating the release, check the Debian asset digest against GitHub and update the server version together. Its suffix is the first 12 hex digits of SHA-256 over the concatenated files in [client artifact order](https://github.com/unfold-hq/unfold-client/blob/v0.1.0-alpha.8/src/shared/remote-runtime/orcad-distribution/orcad-artifacts.ts), including the mobile assets followed by the packaged browser. The image build verifies Node against the release marker.

Keep the image local. Pairing is disabled. A listening port does not establish account access, restore an active agent or authorize inference. The staging prerequisites above still apply.
