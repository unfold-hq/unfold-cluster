# Connect the ZITADEL lab to an independent OpenBao

The [store](../../kubernetes/apps/zitadel-lab/store/store.yaml) is proposed and
[suspended](../../kubernetes/apps/zitadel-lab/ks.yaml). This step creates no workload,
client, private key or stable issuer. Read [ADR 0021](../adr/0021-unfold-owns-delivery-secrets-and-identity.md)
before enabling anything. The owner approves each infrastructure change.

## Establish trust

1. Check that the signed GitHub revision has reconciled. The namespace must no longer
   carry the old vault approval label. Require a ready, unsealed, independently restored
   OpenBao, its audit sink and a working operator recovery path.
2. Check the [public CA](../../kubernetes/apps/zitadel-lab/trust/ca.crt) fingerprint against
   both the CA CertificateRequest and the issuer chain of the vault server CertificateRequest.
   Both suspended readers use this bundle. Verify the live TLS chain before activating either. Use the public certificate only. Keep the CA signing Secret
   and the server TLS Secret exclusively in the vault namespace. For rotation, admit
   both verified roots first, switch the server certificate, test a new login and then
   retire the old root.
3. Use the cluster administrator's authenticated connection to retrieve the service
   account issuer from `/.well-known/openid-configuration` and the public keys from
   `/openid/v1/jwks`. Verify the issuer and signing key against the control plane.
   The [public key export](external-secrets.md#when-the-cluster-is-rebuilt) works for
   one RSA key. Stop if multiple keys are active until all have been verified.
   Repeat verification on rebuild and before each key rotation. Retire a superseded
   key after existing ten-minute service account tokens expire.

## Configure the operator-owned role

Use an authenticated owner session with the independent vault's HTTPS address and
verified CA. Check the target cluster and vault identity first. The repository's
wellhead task targets the legacy gateway and must not be used for this procedure.
Require an existing KV v2 mount at `secret`. The following first-time commands use
the verified public PEM file and issuer supplied by the operator. If the mount,
policy or role already exists, compare its configuration before writing anything.

```sh
mise exec -- bao auth enable -path=jwt-zitadel-lab jwt
mise exec -- bao write auth/jwt-zitadel-lab/config \
  "bound_issuer=${SERVICE_ACCOUNT_ISSUER:?}" \
  "jwt_validation_pubkeys=@${PUBLIC_KEY_PEM:?}"
mise exec -- bao policy write zitadel-lab kubernetes/apps/zitadel-lab/openbao/policy.hcl
mise exec -- bao write auth/jwt-zitadel-lab/role/zitadel-lab - < kubernetes/apps/zitadel-lab/openbao/role.json
```

The [JWT method](https://openbao.org/docs/auth/jwt/#jwt-verification) verifies signatures
locally. The vault needs neither a reviewer token nor outbound access to Kubernetes.
The [role](../../kubernetes/apps/zitadel-lab/openbao/role.json) binds one service account
subject and one audience. The controller can request a token for that account only
in this namespace. In [ESO v2.11.0](https://github.com/external-secrets/external-secrets/blob/v2.11.0/providers/v1/vault/auth_jwt.go)
an omitted additional audience defaults to `vault`. The empty list prevents this extra
audience. The [policy](../../kubernetes/apps/zitadel-lab/openbao/policy.hcl) permits
three exact data reads, self lookup, self revocation and inspection of the current token’s own permissions via [sys/capabilities-self](https://github.com/openbao/openbao/blob/main/internal/vault/policy/policy_store.go). No default policy is attached.

## Prove the boundary

1. Enable only `zitadel-lab-store` in a reviewed change. Verify the applied revision,
   the SecretStore Ready condition and the audit log for the expected role. A missing
   CA, vault or role must stop the rollout. Never substitute another vault.
2. In an isolated owner session check the actual lab token's capabilities without
   displaying it. Use `bao token capabilities PATH` for each path with the lab identity already authenticated. Never pass a token argument. Each of the three exact paths in the policy must grant only
   `read`. Require `deny` for `secret/data/identity/stable/zitadel/bootstrap`,
   `secret/data/identity/lab/zitadel/other` and `secret/metadata/identity/lab/zitadel`.
   Check that a wrong service account and a wrong audience cannot log in. Verify
   these decisions in the independent audit sink. Stop on any unexpected grant.
3. Continue with the [lab procedure](zitadel-lab.md#bring-up-one-layer-at-a-time).
   Rotate a disposable lab credential, confirm that ESO refreshes it and verify an
   isolated database restore. Never rotate the master key as a test.

To halt access, revoke the lab role and its issued tokens, then remove the lab
binding and egress rule through review. Suspending Flux does not revoke permissions.
Keep existing database encryption and master keys recoverable. The lab issuer must
never be trusted for staging, production or operator login.
