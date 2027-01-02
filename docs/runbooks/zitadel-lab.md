# Try ZITADEL on the Unfold cluster

Use signed, reviewed [GitHub changes](https://github.com/unfold-hq/unfold-cluster/pulls) for each phase.
Keep staging on Authentik. Every Flux unit of the lab is enabled.
No public DNS, tunnel, Unfold client or customer access is created.

The lab is disposable. Its passwords and keys are generated once inside the cluster
by External Secrets, no copy exists elsewhere, and its database has no backup. Losing
the database volumes or a key means starting again with an empty lab. Put nothing in
it that must survive. A stable issuer needs escrowed keys, a backup and a tested
restore before its first user, and shares no key, volume or database with the lab.

## Preflight

Run `mise exec -- uv run --with pyyaml python scripts/check_zitadel_lab.py`.
Use the cluster context unfold-oidc. Check the Flux source revision, cert-manager,
external-secrets and cloudnative-pg readiness. Confirm capacity for two database
instances and two replicas of each service.
The two database pods require separate schedulable hosts labelled
`node.webgrip.io/pool=unfold`. With fewer Ready hosts the second instance stays
Pending and the units behind it wait. Keep required pod anti-affinity in place.
Review the chart's init and setup hooks and confirm there is no machine owner, generated
admin token or permission to write bootstrap credentials. Keep rendered files private.

## Bring up one layer at a time

Flux orders the units through `dependsOn` in [ks.yaml](../../kubernetes/apps/zitadel-lab/ks.yaml).
Check them in the same order and stop at the first one that is not Ready.

1. `zitadel-lab-storage` generates the [volume passphrase](zitadel-lab-storage.md) and
   creates the two storage classes.
2. `zitadel-lab-secrets` generates the [master key, the session cookie secret and the
   first owner](../../kubernetes/apps/zitadel-lab/secrets/external.yaml), and issues the
   login signing certificate. The master key is immutable and stays when its
   ExternalSecret goes away.
3. `zitadel-lab-db` starts two database instances on separate hosts. Verify both are
   Ready and that their data and WAL volumes use `zitadel-lab-luks`.
4. `zitadel-lab` runs init and setup and starts two replicas of the API and the login.
   Verify the Flux revision, image digests, both Deployments and the service names
   against the render. Keep the existing identity provider available.

## Connect from a single workstation

The standard operator role cannot port-forward. This section requires separately approved access. Keep the operator role unchanged.
Use an isolated test browser profile. Map auth-lab.unfoldhq.dev to 127.0.0.1
on this workstation only. Use three terminals in the worktree.

```sh
mise exec -- kubectl --context unfold-oidc -n zitadel-lab port-forward --address 127.0.0.1 svc/zitadel 18080:8080
mise exec -- kubectl --context unfold-oidc -n zitadel-lab port-forward --address 127.0.0.1 svc/zitadel-login 13000:3000
mise exec -- caddy run --config docs/runbooks/zitadel-lab.Caddyfile --adapter caddyfile
```

Caddy does not install its local CA. Trust the verified local Caddy root only in the
test profile. Do not bypass certificate warnings. Check the discovery document at
`https://auth-lab.unfoldhq.dev:8443/.well-known/openid-configuration` for exactly
`https://auth-lab.unfoldhq.dev:8443` as issuer. Open /ui/console and sign in as the
first owner, `lab-owner@unfold-lab.auth-lab.unfoldhq.dev`. The generated password is in
the Secret `zitadel-first-owner`, which the operator role cannot read; the approved
access for this section includes reading that one Secret. Change the password when
asked, register a passkey and test a second recovery identity. Then remove the
`zitadel-first-owner` ExternalSecret, its generator, its Secret and `configSecretName`
through review. Keep the master key.

## Google pilot

Create an isolated lab organisation and enable Google only there. Use a dedicated
Google web OAuth client in testing mode with one approved test account. Copy the
exact redirect URI from the ZITADEL console, including the port. Store client
credentials privately. Keep automatic linking by email and public registration off.
Link the pre-created test user through an authenticated flow. Test sign-in with
the organisation scope urn:zitadel:iam:org:id:{id} and verify an unrelated user
cannot gain membership. Check Cilium denies if provider discovery or token exchange
fails. Only the API has the Google HTTPS allowance.

This loopback issuer is for browser testing. Unfold pods cannot use a workstation
loopback address. Before integrating a separate Unfold lab client, provision a
cluster-reachable TLS edge, verify issuer and callback URLs and retest federation.
Do not repoint the staging client. Exercise revocation and tenant isolation with
two test organisations before onboarding real users.

## Stop

Stop the forwards and Caddy, remove the local host mapping and discard the test
profile. Revoke the Google test client if retiring the lab. Suspending reconciliation
does not stop running workloads. Keep the namespace, database and keys until an
explicit teardown review. The retained volumes have to be deleted separately.
