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
  state_passphrase     = "mock-passphrase-of-at-least-thirty-two-characters"
  admin_ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMockOwnerKey owner"
  admin_cidrs          = ["203.0.113.7/32"]
}

run "flux_accepts_only_the_canonical_github_source_and_reviewed_signers" {
  command = plan

  assert {
    condition = alltrue([
      local.flux_git_repository.spec.url == "https://github.com/unfold-hq/unfold-cluster.git",
      local.flux_git_repository.spec.ref.branch == "main",
      local.flux_git_repository.spec.verify.mode == "HEAD",
      local.flux_git_repository.spec.verify.secretRef.name == "trusted-signers",
      toset(keys(local.trusted_signers)) == toset(["github.asc", "ryan.sshpub"]),
    ])
    error_message = "The cluster and the bootstrap seed require a verified GitHub main and exactly the GitHub and owner signers."
  }

  assert {
    condition = alltrue([
      for f in fileset("${path.module}/../kubernetes", "**/*.yaml") :
      !strcontains(file("${path.module}/../kubernetes/${f}"), "unfold-cluster-forgejo")
      && !strcontains(file("${path.module}/../kubernetes/${f}"), "platform/flux-fallback-source")
    ])
    error_message = "The retired repository must have no active source, reference or bootstrap entry."
  }

  assert {
    condition     = !strcontains(file("${path.module}/../kubernetes/platform/network-policy/flux-system-egress.yaml"), "forgejo.webgrip.dev")
    error_message = "Flux no longer needs the former source host in its egress policy."
  }
}
