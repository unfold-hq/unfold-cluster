# The social media planner (TryPost)

[TryPost](https://github.com/trypostit/trypost) (AGPL) plans and places our posts on social networks.
It runs in this cluster at `https://social.unfoldhq.dev`. A person uses its screens; an agent such as
Claude writes, plans and checks posts through its MCP server. Everything is in
`kubernetes/apps/trypost/`; the public name is in
[infra/social-planner-edge.tf](../../infra/social-planner-edge.tf).

## What runs where

| Piece | What it does |
| --- | --- |
| Deployment `trypost`, one replica on the hub (`node.webgrip.io/pool=unfold`), six containers and one init container | the whole planner, from one image pinned by digest |
| init container `setup` | migrates the database, copies the web files, points the live updates at the public name, makes the first account and its workspace (`config/ensure-owner.php`) |
| `app` (nginx, 8000), `php` | the screens, the API and the MCP server |
| `reverb` | live updates in an open page |
| `scheduler` | hands over a post when its time comes |
| `publisher`, `background` | place the posts; everything else that takes a while |
| `trypost-db` (CNPG, one instance) | posts, accounts, sessions, the queue and the cache; there is no Redis |
| PersistentVolumeClaim `trypost-media` | pictures and films |

One replica with `Recreate`: a second scheduler would hand a post over twice, and the media volume
attaches to one node. A new version means about a minute without the screens; a post whose time
falls in that minute leaves when the scheduler is back.

The memory requests are about 600 MiB, and 256 MiB for the database. Measured on a test cluster on
2026-12-31, at rest: 25 to 75 MiB of anonymous memory per PHP process.

**Nothing is backed up yet.** The database template's backup component is off everywhere until the
bucket exists ([postgres databases](postgres-databases.md)), and the media volume has none. A lost
volume costs the planned posts and the connected accounts, not what is already placed.

## How a request gets in

```text
browser or agent
  │  DNS: social.unfoldhq.dev, a proxied CNAME to the tunnel unfold-staging
  ▼
Cloudflare edge: TLS, then Access
  │  /.well-known/, /mcp/, /oauth/register, /oauth/token, /api/uploads/, /storage/  → no Access
  │  everything else → Access application "Social planner", the people staging lets in, 7 days
  ▼
cloudflared in unfold-staging-edge → trypost.trypost.svc.cluster.local:8000
```

The paths without Access are the ones a program calls, and each has its own check:

| Path | Who calls it | What protects it |
| --- | --- | --- |
| `/.well-known/`, `/oauth/register`, `/oauth/token` | an agent that connects | registering gives a client name and nothing else; a token needs a code, and a code comes from `/oauth/authorize`, which is behind Access and the planner's own sign-in |
| `/mcp/` | a connected agent | the OAuth token, for one person and one workspace |
| `/api/uploads/` | a connected agent that sends a picture | a signed address that expires, handed out over MCP |
| `/storage/` | the social networks, which fetch a post's pictures | nothing: these are the pictures that go public, under names nobody can guess |

`infra/tests/social_planner_edge.tftest.hcl` pins that list. A path added to it is a path without
Access.

The planner shares the tunnel, the identity provider and the list of people with
[Unfold staging's edge](unfold-staging-edge.md): turning that edge off turns the planner off.

## Sign-in

People sign in twice, both times with Google: at Access, then in the planner. The planner knows a
person by e-mail address. The first account is made by `setup` from `TRYPOST_OWNER_NAME`,
`TRYPOST_OWNER_EMAIL` and `TRYPOST_OWNER_WORKSPACE` in `app/helmrelease.yaml`; it has no password, so
Google is the only way in. Everyone else needs an invitation from the screens, under the workspace's
members, and an address that Access lets in.

The Google client is the one staging uses (`secret/unfold-main/staging/google-oidc`, read by the
ExternalSecret `trypost-google`). It needs a third authorised redirect URI:
`https://social.unfoldhq.dev/auth/google/callback`, added in the Google Cloud console under
APIs & Services → Credentials → `Unfold staging`.

The planner sends no mail (`MAIL_MAILER: log`): an invitation is a link to hand over.

## LinkedIn

A planner that runs here needs an app of our own at each network. LinkedIn's is free:

1. [Create the app](https://www.linkedin.com/developers/apps/new). It asks for a LinkedIn Page.
2. Under *Products*, request *Share on LinkedIn* and *Sign In with LinkedIn using OpenID Connect*.
   Both are granted at once.
3. Under *Auth*, add the redirect URL `https://social.unfoldhq.dev/accounts/linkedin/callback`.
4. Store the *Client ID* and the *Primary Client Secret* from that same tab in OpenBao
   `secret/unfold-main/trypost/linkedin`, as `client-id` and `client-secret`:

   ```sh
   mise run wellhead -- seed trypost/trypost-linkedin
   ```

5. Add `- linkedin.yaml` under `resources` in the [TryPost Kustomization](../../kubernetes/apps/trypost/app/kustomization.yaml) through a pull request.
   After Flux applies it, check `kubectl -n trypost get externalsecret trypost-linkedin` for `Ready=True`.
6. In the planner, connect the account under the workspace's channels.

LinkedIn is off by default. The [ExternalSecret](../../kubernetes/apps/trypost/app/linkedin.yaml) stays outside the deployed resources until step 5.
Each container that uses the optional Secret checks for changes and restarts itself within a few minutes
(`config/settings-digest.sh`, `config/settings-unchanged.sh`).

LinkedIn's access ends after 60 days, and the planner asks to connect again.

## Another network

1. Put its app's keys in OpenBao and add them to `app/secrets.yaml`, with `optional: true` in
   `envFrom` and in the `settings` volume.
2. Turn it on in `app/helmrelease.yaml` (`X_ENABLED`, `YOUTUBE_ENABLED` and so on) and add its queue
   (`social-x`, `social-youtube`) to the `publisher`. A network that is on without its queue plans
   posts that never leave.
3. Name its hosts in `app/networkpolicy.yaml`, in both the DNS rule and `toFQDNs`, and in
   [external dependencies](../architecture/external-dependencies.md#hosts-the-code-names).

Bluesky and Mastodon (`mastodon.social`) need no app and are on. TikTok and YouTube keep what an
unapproved app places private until they have reviewed it. X charges per post.

## An agent

The MCP server is `https://social.unfoldhq.dev/mcp/trypost`. The client registers itself, the person
signs in and picks the workspace the agent may use. An agent for a second workspace is a second
connection. *Settings → Workspace → MCP* lists the connected agents and takes the access away.

## A new version

Renovate opens the pull request with the new tag and digest. `setup` runs the migrations, so read the
release notes for a migration that needs a hand, and for the names this deployment leans on:

- the live-update address in the web files. `setup` replaces it and says so in its log when it cannot
  find it; then an open page only refreshes on reload.
- the queue names of `publisher` and `background` in `app/helmrelease.yaml`; upstream lists them in
  its `config/horizon.php`.

## When something is wrong

| What you see | Look at |
| --- | --- |
| The address answers 502 | `kubectl -n trypost get pods`; the pod is starting, or `setup` failed (`kubectl -n trypost logs deploy/trypost -c setup`) |
| Google says `redirect_uri_mismatch` | the redirect URI under [Sign-in](#sign-in) |
| The planner does not let someone in after Google | that address has no invitation |
| A post stayed planned | the logs of `scheduler`, then of `publisher` |
| A post failed | the reason is on the post; a host the network policy does not name shows up as a dropped flow ([egress by name](egress-by-name.md)) |
