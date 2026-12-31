# Bootstrap GitHub commit trust

Historical procedure. After the Forgejo signer retires, use [source recovery](break-glass.md#github-is-down-or-a-signature-is-refused).

Unfold's cluster source is being transferred to [unfold-hq](https://github.com/unfold-hq/unfold-cluster).
Flux currently trusts the owner's SSH key and Forgejo's SSH signing key. GitHub web merges use
a different signing key, so a repository transfer alone cannot make their commits reconcile.

This change adds the public key published by [GitHub's web-flow account](https://github.com/web-flow.gpg)
to the existing trusted-signers generator. It preserves HEAD verification and the owner-held key.
Only the current public signing key, fingerprint 968479A1AFF927E37D1A566BB5690EEEBB952194,
is retained. The expired 4AEE18F83AFDEB23 key published alongside it is excluded.
It does not remove any signer or change the source URL. Flux identifies armored PGP keys by
their .asc suffix, as documented in [GitRepository verification](https://fluxcd.io/flux/components/source/gitrepositories/#verification).

The GitHub signing key is shared across GitHub web merges. Repository ownership, branch protection,
required checks and reviewer access must therefore control who can put a signed commit on main.
The key is not a substitute for repository protection. No private signing key is stored here.

## Owner-approved order

1. Review and merge this trust addition through the currently trusted source, or use an owner-signed
   integration. Do not first make an untrusted GitHub merge the head of the runtime source.
2. Verify Flux reconciles that exact revision and the trusted-signers data contains the GitHub key.
3. Configure GitHub's protected main path, move source and CI to unfold-hq, and stop the old Forgejo
   mirror writer. Keep each reviewed plan and its approval tied to its exact digest.
4. Verify a GitHub-signed reviewed commit reconciles and a commit from an unrelated signer fails.
5. In a separate reviewed change, remove the Forgejo signer, fallback source and unused egress after
   proving no required delivery path uses them. Retain the owner's independently held recovery key.

Until step 5, Forgejo trust has deliberately not been retired. Until step 2 is observed live, this
file is a bootstrap procedure rather than evidence that GitHub deploys work. Do not disable verification
to get past an untrusted commit.
