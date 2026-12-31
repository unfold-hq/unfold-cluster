mock_provider "hcloud" {
  mock_resource "hcloud_network" {
    defaults = {
      id = "101"
    }
  }

  mock_resource "hcloud_firewall" {
    defaults = {
      id = "102"
    }
  }

  mock_resource "hcloud_primary_ip" {
    defaults = {
      id = "103"
    }
  }

  mock_resource "hcloud_ssh_key" {
    defaults = {
      id = "104"
    }
  }

  mock_resource "hcloud_placement_group" {
    defaults = {
      id = "105"
    }
  }

  mock_resource "hcloud_server" {
    defaults = {
      id           = "106"
      ipv4_address = "198.51.100.10"
    }
  }

  mock_data "hcloud_images" {
    defaults = {
      images = []
    }
  }
}

mock_provider "talos" {}

mock_provider "helm" {}

mock_provider "tls" {}

mock_provider "random" {}

mock_provider "cloudflare" {}

mock_provider "external" {
  mock_data "external" {
    defaults = {
      result = {
        key             = "hskey-auth-mocked"
        state           = "ordered"
        product         = "AX41-NVMe"
        server_number   = "2345678"
        server_ip       = "198.51.100.40"
        monthly_net_eur = ""
        setup_net_eur   = ""
        id              = "31337"
        mac             = "a8:a1:59:0b:1c:2d"
      }
    }
  }
}

variables {
  state_passphrase             = "mock-passphrase-of-at-least-thirty-two-characters"
  admin_ssh_public_key         = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMockOwnerKey owner"
  admin_cidrs                  = ["203.0.113.7/32", "2001:db8::/64"]
  unfold_staging_edge_enabled  = true
  cloudflare_api_token         = "mock-cloudflare-token"
  cloudflare_account_id        = "0123456789abcdef0123456789abcdef"
  cloudflare_zone_id_unfoldhq  = "fedcba9876543210fedcba9876543210"
  unfold_staging_access_emails = ["owner@example.org"]
}

run "the_planner_has_no_public_name_while_the_edge_is_off" {
  command = plan

  variables {
    unfold_staging_edge_enabled = false
    cloudflare_api_token        = ""
  }

  assert {
    condition = alltrue([
      length(cloudflare_dns_record.social_planner) == 0,
      length(cloudflare_zero_trust_access_application.social_planner) == 0,
      length(cloudflare_zero_trust_access_application.social_planner_machines) == 0,
      length(cloudflare_zero_trust_access_policy.social_planner_machines) == 0,
    ])
    error_message = "without unfold_staging_edge_enabled the plan declares no record, Access application or bypass for the planner"
  }
}

run "a_hostname_deeper_than_universal_ssl_covers_is_refused" {
  command = plan

  variables {
    social_planner_hostname = "social.app.unfoldhq.dev"
  }

  expect_failures = [var.social_planner_hostname]
}

run "the_record_is_proxied_so_traffic_meets_cloudflare_before_the_tunnel" {
  command = plan

  override_resource {
    target = cloudflare_zero_trust_tunnel_cloudflared.unfold_staging
    values = {
      id = "0b6a1e2c-3d4f-4a5b-8c6d-7e8f9a0b1c2d"
    }
  }

  assert {
    condition = alltrue([
      cloudflare_dns_record.social_planner["unfold-staging"].proxied == true,
      cloudflare_dns_record.social_planner["unfold-staging"].type == "CNAME",
      cloudflare_dns_record.social_planner["unfold-staging"].name == "social.unfoldhq.dev",
      cloudflare_dns_record.social_planner["unfold-staging"].content == "0b6a1e2c-3d4f-4a5b-8c6d-7e8f9a0b1c2d.cfargotunnel.com",
    ])
    error_message = "the planner's name is a proxied CNAME to the tunnel; an unproxied record would skip Access"
  }
}

run "only_our_own_people_open_the_planner" {
  command = plan

  assert {
    condition = alltrue([
      cloudflare_zero_trust_access_application.social_planner["unfold-staging"].domain == "social.unfoldhq.dev",
      cloudflare_zero_trust_access_policy.social_planner_people["unfold-staging"].decision == "allow",
      [for rule in cloudflare_zero_trust_access_policy.social_planner_people["unfold-staging"].include : rule.email_domain.domain if rule.email_domain != null] == ["webgrip.nl"],
      [for rule in cloudflare_zero_trust_access_policy.social_planner_people["unfold-staging"].include : rule.email.email if rule.email != null] == ["owner@example.org"],
      alltrue([for rule in cloudflare_zero_trust_access_policy.social_planner_people["unfold-staging"].include : rule.everyone == null]),
    ])
    error_message = "the planner's host is behind an Access allow policy for the webgrip.nl domain and the listed addresses only"
  }
}

run "access_lets_machines_past_on_the_paths_that_carry_their_own_proof_and_nowhere_else" {
  command = plan

  assert {
    condition = toset([for application in cloudflare_zero_trust_access_application.social_planner_machines : application.domain]) == toset([
      "social.unfoldhq.dev/.well-known/",
      "social.unfoldhq.dev/api/uploads/",
      "social.unfoldhq.dev/mcp/",
      "social.unfoldhq.dev/oauth/register",
      "social.unfoldhq.dev/oauth/token",
      "social.unfoldhq.dev/storage/",
    ])
    error_message = "Claude's connector and the networks reach exactly these paths without a person: the approval screen /oauth/authorize, the sign-in and the rest of the API stay behind Access"
  }

  assert {
    condition     = cloudflare_zero_trust_access_policy.social_planner_machines["unfold-staging"].decision == "bypass"
    error_message = "a connector and a social network cannot answer the Access sign-in, so these paths bypass it"
  }
}
