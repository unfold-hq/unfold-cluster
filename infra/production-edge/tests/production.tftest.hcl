mock_provider "cloudflare" {}
mock_provider "random" {}

variables {
  state_passphrase     = "mock-state-phrase-with-thirty-two-characters"
  cloudflare_api_token = "fixture"
  account_id           = "0123456789abcdef0123456789abcdef"
  zone_id              = "0123456789abcdef0123456789abcdef"
  pin_provider_id      = "12345678-1234-1234-1234-123456789012"
  owner_email          = "owner@example.org"
}

run "one_owner_one_origin" {
  command = plan
  assert {
    condition = (
      cloudflare_dns_record.production.name == "app.unfoldhq.dev" &&
      cloudflare_dns_record.production.proxied &&
      cloudflare_zero_trust_access_application.production.domain == cloudflare_dns_record.production.name &&
      one(cloudflare_zero_trust_access_application.production.destinations).uri == "app.unfoldhq.dev" &&
      one(cloudflare_zero_trust_access_application.production.allowed_idps) == var.pin_provider_id &&
      length(cloudflare_zero_trust_access_application.production.policies) == 1 &&
      cloudflare_zero_trust_access_policy.owner.decision == "allow" &&
      one(cloudflare_zero_trust_access_policy.owner.include).email.email == var.owner_email
    )
    error_message = "Protect the entire proxied production hostname for one mailbox."
  }
  assert {
    condition = (
      length(cloudflare_zero_trust_tunnel_cloudflared_config.production.config.ingress) == 2 &&
      cloudflare_zero_trust_tunnel_cloudflared_config.production.config.ingress[0].hostname == "app.unfoldhq.dev" &&
      cloudflare_zero_trust_tunnel_cloudflared_config.production.config.ingress[0].service == "http://unfold.unfold-production.svc.cluster.local:4080" &&
      cloudflare_zero_trust_tunnel_cloudflared_config.production.config.ingress[1].hostname == null &&
      cloudflare_zero_trust_tunnel_cloudflared_config.production.config.ingress[1].service == "http_status:404"
    )
    error_message = "Route only the workbench, reject every other hostname."
  }
}

run "no_domain_grant" {
  command = plan
  variables { owner_email = "*@example.org" }
  expect_failures = [var.owner_email]
}

run "no_second_mailbox" {
  command = plan
  variables { owner_email = "first@example.org,second@example.org" }
  expect_failures = [var.owner_email]
}
