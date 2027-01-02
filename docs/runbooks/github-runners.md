# GitHub runners: Actions jobs on the CI pool

A job with `runs-on: unfold-github` in a private repository of the `webgrip` organisation on GitHub runs here, under gVisor on the `ci` pool. Why, and what it cannot do: [ADR 0020](../adr/0020-github-actions-jobs-run-on-the-ci-pool-through-arc.md).

## The pieces

| Piece | Where | What it does |
| --- | --- | --- |
| Controller `arc-controller` | namespace `arc-systems`, Flux Kustomization `github-runners-controller` | Makes the listener and the runner pods. Watches `github-runners` only. |
| Listener | namespace `arc-systems` | Holds one connection to GitHub's job queue open and asks for a runner per waiting job. |
| Scale set `unfold-github` | namespace `github-runners`, Flux Kustomization `github-runners` | At most four job pods. Each registers itself with a one-time configuration, runs one job and is gone. |
| GitHub App `webgrip-runners` | OpenBao `secret/unfold-main/ci/github-runners`: `app_id`, `installation_id`, `private_key` | Copied to the Secret `github-app` in `github-runners`, which no runner pod mounts. |

## Proposed second registration for Unfold Desktop

The [Unfold registration](../../kubernetes/platform/github-runners/unfold/kustomization.yaml) starts
[suspended](../../kubernetes/platform/github-runners/ks.yaml). Merging this configuration does not
register a runner, start a release or move a job from the existing organisation. Both registrations
share the controller, namespace, [pod template](../../kubernetes/platform/github-runners/scale-set/helmrelease.yaml)
and CI nodes. They have separate GitHub Apps, queues and Secret names. The controller is trusted by both.
The existing set still allows four concurrent jobs. The new one allows two more, which can start the
[overflow node](ci-autoscaler.md). Its unique scale set name prevents Kubernetes resource collisions.
The extra label `unfold-github` matches the [desktop workflow](https://github.com/unfold-hq/unfold-desktop/blob/main/.github/workflows/release.yml).

Before enabling the new registration, check each prerequisite.

1. In [Unfold's developer settings](https://github.com/organizations/unfold-hq/settings/apps/new)
   register a private GitHub App with only the organisation permission **Self-hosted runners** set
   to **Read and write**. Disable webhooks and install it on Unfold. In
   [runner groups](https://github.com/organizations/unfold-hq/settings/actions/runner-groups)
   verify that only trusted private repositories including Unfold Desktop can use the default group.
   Keep the registration suspended if the group permits untrusted jobs.
2. Complete [independent OpenBao bootstrap and recovery](openbao-bootstrap.md) first. Install the
   [policy](../../kubernetes/platform/github-runners/unfold/openbao/policy.hcl) as `unfold-hq-runners`.
   Configure the `jwt-unfold-hq-runners` JWT mount to verify the cluster issuer and its signing keys.
   Install the [role](../../kubernetes/platform/github-runners/unfold/openbao/role.json) as
   `unfold-hq-runners`. Supply the verified public CA certificate as `ca.crt` in the
   `openbao-ca` ConfigMap in `github-runners`. Keep private keys out of the ConfigMap.
3. The owner seeds `secret/ci/unfold-hq/runners` in Unfold's vault with `app_id`,
   `installation_id` and `private_key` for the new App. Keep the existing registration untouched.
   Verify that the reader cannot read any neighbouring vault path.
4. Confirm the runner policy allows the React Native download. In a separate reviewed change
   resume only the new Flux unit. Verify the store and ExternalSecret report Ready, the two
   listeners have distinct names and the [Unfold runner page](https://github.com/organizations/unfold-hq/settings/actions/runners)
   lists the new set. Check the original listener still accepts its own jobs.
5. After release approval, enable [Release](https://github.com/unfold-hq/unfold-desktop/actions/workflows/release.yml).
   First exercise its pull request path with a change matching the workflow filters. It must build
   the ARM64 APK without publishing. On the next approved version verify the APK against SHA256SUMS.
   A build signed with Expo's public test key is only for testing. Follow
   [release signing](https://github.com/unfold-hq/unfold-desktop/blob/main/mobile/README.md#android-release-signing)
   before distributing it to users.

To stop new jobs, disable the desktop workflow and restrict the new runner group. Drain running jobs
before removing the new set. Suspending Flux alone leaves existing listeners running.

## Storing or rotating the App key

Generate a key on the App's page, store it from a homelab-cluster checkout, and delete the old key on GitHub once a job has run:

```sh
mise exec -- just bao-login
export BAO_ADDR="$(mise exec -- just bao-addr)"
mise exec -- bao kv put secret/unfold-main/ci/github-runners app_id=<App ID> installation_id=<installation ID> private_key=@<path to the .pem>
```

External Secrets picks it up within the hour. Delete the `.pem` afterwards.

## Checking it

With `K="kubectl --kubeconfig access/unfold-oidc.kubeconfig.yaml"`:

1. `$K -n flux-system get kustomization github-runners-controller github-runners` shows both `Ready`.
2. `$K -n arc-systems get pods` shows the controller and one `unfold-github-…-listener`, both `Running`.
3. The organisation's [runner page](https://github.com/organizations/webgrip/settings/actions/runners) lists `unfold-github`.
4. While a job runs, `$K -n github-runners get pods -o wide` shows its pod on a node of the `ci` pool.

## Writing a job for it

- Steps run in Ubuntu 24.04 as uid 1001 with Node, git, curl and Chromium. `CHROME` holds the path of the browser. There is no `sudo`, `gh` or Docker, no Python and no C compiler. Use the Node that is there: `actions/setup-node` cannot unpack its own under gVisor.
- An Android app can be built here. The job brings its own JDK from GitHub's releases; the policy lets it reach the Android SDK, Gradle and Maven Central.
- GitHub also starts these jobs while a payment of the organisation is overdue, when it refuses jobs on its own machines (seen on 30 December 2026).
- Writable are `/home/runner` and `/tmp`. Both disappear with the pod; use `actions/cache` for what should stay.
- A host a job needs is added to `kubernetes/platform/github-runners/runners/networkpolicy.yaml`, in its own rule, named in the description, and listed in [external dependencies](../architecture/external-dependencies.md).

## When a job does not start

| Symptom | Look at |
| --- | --- |
| No listener pod | `$K -n arc-systems logs deploy/arc-controller`. `401` or `404` from GitHub means a wrong key or App without the *Self-hosted runners* permission. |
| Secret `github-app` missing | `$K -n github-runners describe externalsecret github-app`: the path in OpenBao is empty. |
| Job waits, listener runs | The repository is public, or the label differs. The default runner group refuses public repositories; keep it so. |
| Pod `Pending` | The pool is full and the overflow node is starting, about five minutes ([ci-autoscaler](ci-autoscaler.md)). |
| A download hangs or `getaddrinfo` fails | A host is not in the network policy: `hubble observe --verdict DROPPED -n github-runners`. |
