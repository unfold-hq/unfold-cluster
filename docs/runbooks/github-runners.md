# GitHub runners: Actions jobs on the CI pool

A job with `runs-on: unfold-github` in a private repository of the `webgrip` organisation on GitHub runs here, under gVisor on the `ci` pool. Why, and what it cannot do: [ADR 0020](../adr/0020-github-actions-jobs-run-on-the-ci-pool-through-arc.md).

## The pieces

| Piece | Where | What it does |
| --- | --- | --- |
| Controller `arc-controller` | namespace `arc-systems`, Flux Kustomization `github-runners-controller` | Makes the listener and the runner pods. Watches `github-runners` only. |
| Listener | namespace `arc-systems` | Holds one connection to GitHub's job queue open and asks for a runner per waiting job. |
| Scale set `unfold-github` | namespace `github-runners`, Flux Kustomization `github-runners` | At most four job pods. Each registers itself with a one-time configuration, runs one job and is gone. |
| GitHub App `webgrip-runners` | OpenBao `secret/unfold-main/ci/github-runners`: `app_id`, `installation_id`, `private_key` | Copied to the Secret `github-app` in `github-runners`, which no runner pod mounts. |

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
- An Android app can be built here. The job brings its own JDK from GitHub's releases; the policy lets it reach the Android SDK, Gradle and Maven Central. Maven Central redirects the React Native Android archive to `repo.reactnative.dev`. Both names need DNS and HTTPS on port 443.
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
