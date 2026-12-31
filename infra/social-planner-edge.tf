variable "social_planner_hostname" {
  description = "The public hostname of the social media planner, TryPost (docs/runbooks/social-planner.md). It shares Unfold staging's tunnel and exists only while unfold_staging_edge_enabled is true. It stays one level below unfoldhq.dev, the depth Cloudflare's free Universal SSL covers."
  type        = string
  default     = "social.unfoldhq.dev"

  validation {
    condition     = can(regex("^[a-z0-9-]+\\.unfoldhq\\.dev$", var.social_planner_hostname))
    error_message = "The planner's hostname must be a name under unfoldhq.dev, the zone the token covers."
  }
}

locals {
  social_planner_ingress = [
    {
      hostname = var.social_planner_hostname
      path     = null
      service  = "http://trypost.trypost.svc.cluster.local:8000"
    },
  ]

  social_planner_access_session = "168h"

  social_planner_machine_paths = var.unfold_staging_edge_enabled ? {
    discovery       = "/.well-known/"
    mcp             = "/mcp/"
    register_client = "/oauth/register"
    exchange_token  = "/oauth/token"
    signed_upload   = "/api/uploads/"
    posted_media    = "/storage/"
  } : {}
}

resource "cloudflare_dns_record" "social_planner" {
  for_each = local.unfold_staging_edge

  depends_on = [
    cloudflare_zero_trust_access_application.social_planner,
    cloudflare_zero_trust_access_application.social_planner_machines,
  ]

  zone_id = var.cloudflare_zone_id_unfoldhq
  name    = var.social_planner_hostname
  type    = "CNAME"
  content = "${cloudflare_zero_trust_tunnel_cloudflared.unfold_staging[each.key].id}.cfargotunnel.com"
  proxied = true
  ttl     = 1
  comment = "The social media planner, through the tunnel unfold-staging; managed by unfold-cluster infra"
}

resource "cloudflare_zero_trust_access_policy" "social_planner_people" {
  for_each = local.unfold_staging_edge

  account_id       = var.cloudflare_account_id
  name             = "social planner people"
  decision         = "allow"
  session_duration = local.social_planner_access_session
  include = concat(
    [for domain in var.unfold_staging_access_email_domains : { email_domain = { domain = domain } }],
    [for email in var.unfold_staging_access_emails : { email = { email = email } }],
  )
}

resource "cloudflare_zero_trust_access_policy" "social_planner_machines" {
  for_each = local.unfold_staging_edge

  account_id = var.cloudflare_account_id
  name       = "social planner machines"
  decision   = "bypass"
  include    = [{ everyone = {} }]
}

resource "cloudflare_zero_trust_access_application" "social_planner" {
  for_each = local.unfold_staging_edge

  account_id                 = var.cloudflare_account_id
  name                       = "Social planner"
  type                       = "self_hosted"
  domain                     = var.social_planner_hostname
  destinations               = [{ type = "public", uri = var.social_planner_hostname }]
  session_duration           = local.social_planner_access_session
  allowed_idps               = contains(local.unfold_staging_google, each.key) ? [cloudflare_zero_trust_access_identity_provider.google_workspace[each.key].id] : [cloudflare_zero_trust_access_identity_provider.one_time_pin[each.key].id]
  auto_redirect_to_identity  = true
  app_launcher_visible       = false
  http_only_cookie_attribute = true
  same_site_cookie_attribute = "lax"
  policies = [
    { id = cloudflare_zero_trust_access_policy.social_planner_people[each.key].id, precedence = 1 },
  ]
}

resource "cloudflare_zero_trust_access_application" "social_planner_machines" {
  for_each = local.social_planner_machine_paths

  account_id           = var.cloudflare_account_id
  name                 = "Social planner, ${replace(each.key, "_", " ")}"
  type                 = "self_hosted"
  domain               = "${var.social_planner_hostname}${each.value}"
  destinations         = [{ type = "public", uri = "${var.social_planner_hostname}${each.value}" }]
  session_duration     = local.social_planner_access_session
  app_launcher_visible = false
  policies = [
    { id = cloudflare_zero_trust_access_policy.social_planner_machines["unfold-staging"].id, precedence = 1 },
  ]
}
