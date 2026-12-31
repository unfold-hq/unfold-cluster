# Try ZITADEL on the Unfold cluster

Use signed, reviewed [GitHub changes](https://github.com/unfold-hq/unfold-cluster/pulls) for each phase.
Keep staging on Authentik. Only the namespace is enabled. The store, storage, database, secrets
and application are separate suspended Flux units.
No public DNS, tunnel, Unfold client or customer access is created.

## Preflight

Run `mise exec -- uv run --with pyyaml python scripts/check_zitadel_lab.py`.
Use the cluster context unfold-oidc. Check the Flux source revision, cert-manager,
external-secrets, openbao and plugin-barman-cloud readiness. Confirm capacity for two
database instances, the existing backup template and two replicas of each service.
The two database pods require separate schedulable hosts labelled
`node.webgrip.io/pool=unfold`. Verify two such hosts are Ready before enabling
the database. Keep required pod anti-affinity in place.
Review the chart's init and setup hooks and confirm there is no machine owner, generated
admin token or permission to write bootstrap credentials. Keep rendered files private.

## Bring up one layer at a time

1. Follow [the isolated store procedure](zitadel-lab-store.md) first. Leave the other
   four units suspended. Verify the store, its CA and denied stable access. Use dedicated backup reader and writer credentials
   scoped to the lab backup prefix, stored at `identity/lab/zitadel/backup-reader` and
   `identity/lab/zitadel/backup-writer`. Confirm the substitution values in ks.yaml.
   Verify the namespace has lost the old store label after Flux reconciliation.
2. Seed `identity/lab/zitadel/bootstrap` in the independent store using hidden input.
   Set masterkey to exactly 32 random ASCII bytes, login-cookie to an independent
   random value of at least 32 characters without commas, and first-owner-config to
   the YAML configuration of FirstInstance.Org.Human. Include UserName, FirstName,
   LastName, Email.Address, a strong unique Password and PasswordChangeRequired set to true.
   Use an independent recovery identity. Back up the master key separately.
3. Stop while the database or its restore drill uses a homelab-backed volume key.
   Complete [independent encrypted storage](zitadel-lab-storage.md) first. Then set suspend to false
   for zitadel-lab-secrets and zitadel-lab-db in the lab ks.yaml.
   Review and merge. Verify all ExternalSecrets, the login signing certificate, both
   database instances, a backup and an isolated restore before continuing.
4. Enable zitadel-lab in ks.yaml by the same route. Verify Flux revision, image
   digests, init, setup, both Deployments and service names against the render.
   Stop on a mismatch. Keep the existing identity provider available.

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
`https://auth-lab.unfoldhq.dev:8443` as issuer. Open /ui/console, change the bootstrap
password, register a passkey, test a second recovery identity, then remove the
first-owner-config reference and bootstrap ExternalSecret through review and retire
the stored bootstrap material. Keep the master key.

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
does not stop running workloads. Preserve the namespace, database, backups and keys
until an explicit teardown review.
