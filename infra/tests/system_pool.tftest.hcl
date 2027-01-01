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

run "the_system_pool_is_one_cpx32_in_fsn1_beside_the_hub" {
  command = plan

  assert {
    condition = alltrue([
      var.worker_pools.system.server_type == "cpx32",
      var.worker_pools.system.location == "fsn1",
      var.worker_pools.system.node_count == 1,
      var.worker_pools.system.name_prefix == "unfold-system",
      var.worker_pools.system.first_host == 51,
      var.worker_pools.system.labels == tomap({ "node.webgrip.io/pool" = "system" }),
      var.worker_pools.system.taints == tomap({ "node.webgrip.io/pool" = "system:NoSchedule" }),
    ])
    error_message = "the system pool of ADR 0013 is one CPX32 in fsn1 at stage S1, beside the hub and its volumes, labelled and tainted node.webgrip.io/pool=system, in the address block from 10.64.0.51"
  }

  assert {
    condition     = !contains(var.autoscaled_worker_pools, "system")
    error_message = "the system pool is fixed: the cluster-autoscaler runs on it and must never be the one deciding to delete its node"
  }

  assert {
    condition     = local.tailnet_tag_by_pool.system == "tag:system"
    error_message = "a system node joins the tailnet as tag:system"
  }
}

run "the_plan_adds_one_cpx32_in_its_role_and_changes_no_other_node" {
  command = plan

  assert {
    condition = alltrue([
      hcloud_server.worker["unfold-system-1"].server_type == "cpx32",
      hcloud_server.worker["unfold-system-1"].location == "fsn1",
      one(hcloud_server.worker["unfold-system-1"].network).ip == "10.64.0.51",
      hcloud_server.worker["unfold-system-1"].labels.pool == "system",
      hcloud_server.worker["unfold-system-1"].delete_protection,
    ])
    error_message = "the pool gives exactly one CPX32, unfold-system-1, in fsn1 at 10.64.0.51, delete-protected like every fixed node"
  }

  assert {
    condition     = sort(keys(hcloud_server.worker)) == sort(["unfold-app-1", "unfold-app-2", "unfold-ci-1", "unfold-system-1"])
    error_message = "keep the two hub hosts separate from the sole system and fixed CI workers"
  }

  assert {
    condition = yamldecode(local.worker_pool_patch["system"]) == {
      apiVersion = "v1alpha1"
      kind       = "KubeNodeConfig"
      labels     = { "node.webgrip.io/pool" = "system" }
      taints     = { "node.webgrip.io/pool" = "system:NoSchedule" }
    }
    error_message = "the system node registers with the label node.webgrip.io/pool=system and the taint node.webgrip.io/pool=system:NoSchedule, which the platform workloads prefer and tolerate"
  }

  assert {
    condition     = length(local.worker_sandbox_patches["system"]) == 0
    error_message = "the system node runs no sandbox runtime: no CI job or Run is scheduled there"
  }

  assert {
    condition     = local.worker_tailnet_tag["unfold-system-1"] == "tag:system" && endswith(data.external.worker_tailnet_key["unfold-system-1"].query.request, " tag:system")
    error_message = "the system node's pre-auth key is minted with tag:system"
  }
}


run "the_lab_can_place_two_database_instances_on_distinct_hub_hosts" {
  command = plan

  assert {
    condition = alltrue([
      var.worker_pools.unfold.node_count == 2,
      !contains(var.autoscaled_worker_pools, "unfold"),
      var.worker_pools.unfold.labels["node.webgrip.io/pool"] == "unfold",
      var.worker_pools.unfold.taints["node.webgrip.io/pool"] == "unfold:NoSchedule",
      length([for node in hcloud_server.worker : node if node.labels.pool == "unfold"]) == 2,
    ])
    error_message = "the two required anti-affine database pods need two fixed workers with the existing hub label and taint"
  }

  assert {
    condition = alltrue([
      for name, slot in { "unfold-app-1" = 21, "unfold-app-2" = 22 } :
      try(alltrue([
        hcloud_server.worker[name].location == "fsn1",
        hcloud_server.worker[name].server_type == (name == "unfold-app-2" ? "cpx32" : "cx33"),
        one(hcloud_server.worker[name].network).ip == cidrhost(local.cloud_subnet_range, slot),
        hcloud_server.worker[name].delete_protection,
        hcloud_server.worker[name].rebuild_protection,
        local.worker_tailnet_tag[name] == "tag:hub",
        endswith(data.external.worker_tailnet_key[name].query.request, " tag:hub"),
      ]), false)
    ])
    error_message = "keep both protected hubs beside the Falkenstein volumes, on their own addresses and under the existing hub role"
  }
}

run "the_second_host_override_can_be_disabled" {
  command = plan

  variables {
    second_hub_cpx32 = false
  }

  assert {
    condition = alltrue([
      hcloud_server.worker["unfold-app-1"].server_type == "cx33",
      hcloud_server.worker["unfold-app-2"].server_type == "cx33",
      hcloud_server.worker["unfold-app-2"].location == "fsn1",
      one(hcloud_server.worker["unfold-app-2"].network).ip == "10.64.0.22",
      hcloud_server.worker["unfold-app-2"].delete_protection,
      hcloud_server.worker["unfold-app-2"].rebuild_protection,
    ])
    error_message = "Disabling the CPX32 option must preserve the first hub and the second hub's location, address and protections."
  }
}
