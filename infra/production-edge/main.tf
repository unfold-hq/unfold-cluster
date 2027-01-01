variable "state_passphrase" {
  type      = string
  sensitive = true
  validation {
    condition     = length(var.state_passphrase) >= 32
    error_message = "Use the existing state encryption passphrase."
  }
}

variable "cloudflare_api_token" {
  type      = string
  sensitive = true
  validation {
    condition     = length(trimspace(var.cloudflare_api_token)) > 0
    error_message = "A Cloudflare token is required."
  }
}

variable "account_id" {
  type = string
}

variable "zone_id" {
  type = string
}

variable "pin_provider_id" {
  type = string
  validation {
    condition     = can(regex("^[a-f0-9]{8}-([a-f0-9]{4}-){3}[a-f0-9]{12}$", var.pin_provider_id))
    error_message = "Supply the verified account PIN provider ID."
  }
}

variable "owner_email" {
  type      = string
  sensitive = true
  validation {
    condition     = can(regex("^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9-]+(\\.[a-zA-Z0-9-]+)+$", var.owner_email))
    error_message = "Use one exact mailbox."
  }
}

locals {
  hostname = "app.unfoldhq.dev"
  origin   = "http://unfold.unfold-production.svc.cluster.local:4080"
}

resource "random_bytes" "connector" {
  length = 32
}

resource "cloudflare_zero_trust_tunnel_cloudflared" "production" {
  account_id    = var.account_id
  name          = "unfold-production"
  config_src    = "cloudflare"
  tunnel_secret = random_bytes.connector.base64
}

resource "cloudflare_zero_trust_access_policy" "owner" {
  account_id       = var.account_id
  name             = "Unfold production owner"
  decision         = "allow"
  session_duration = "1h"
  include          = [{ email = { email = var.owner_email } }]
}

resource "cloudflare_zero_trust_access_application" "production" {
  account_id                 = var.account_id
  name                       = "Unfold production"
  type                       = "self_hosted"
  domain                     = local.hostname
  destinations               = [{ type = "public", uri = local.hostname }]
  session_duration           = "1h"
  allowed_idps               = [var.pin_provider_id]
  auto_redirect_to_identity  = true
  app_launcher_visible       = false
  http_only_cookie_attribute = true
  same_site_cookie_attribute = "lax"
  policies                   = [{ id = cloudflare_zero_trust_access_policy.owner.id, precedence = 1 }]
}

resource "cloudflare_zero_trust_tunnel_cloudflared_config" "production" {
  depends_on = [cloudflare_zero_trust_access_application.production]
  account_id = var.account_id
  tunnel_id  = cloudflare_zero_trust_tunnel_cloudflared.production.id
  config = {
    ingress = [
      { hostname = local.hostname, service = local.origin },
      { hostname = null, service = "http_status:404" },
    ]
  }
}

resource "cloudflare_dns_record" "production" {
  depends_on = [cloudflare_zero_trust_tunnel_cloudflared_config.production]
  zone_id    = var.zone_id
  name       = local.hostname
  type       = "CNAME"
  content    = "${cloudflare_zero_trust_tunnel_cloudflared.production.id}.cfargotunnel.com"
  proxied    = true
  ttl        = 1
}
