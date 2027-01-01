variable "enable_direct_tailnet_ingress" {
  type        = bool
  default     = true
  description = "Allow the fixed UDP port for direct tailnet connections. The resize workflow preserves its applied setting."
}

resource "hcloud_firewall" "nodes" {
  name = "unfold-nodes"

  rule {
    direction  = "in"
    protocol   = "icmp"
    source_ips = ["0.0.0.0/0", "::/0"]
  }

  dynamic "rule" {
    for_each = length(var.admin_cidrs) == 0 ? [] : ["50000", "6443"]

    content {
      direction  = "in"
      protocol   = "tcp"
      port       = rule.value
      source_ips = var.admin_cidrs
    }
  }

  dynamic "rule" {
    for_each = var.enable_direct_tailnet_ingress ? [local.tailscale_port] : []

    content {
      direction  = "in"
      protocol   = "udp"
      port       = tostring(rule.value)
      source_ips = ["0.0.0.0/0"]
    }
  }

  labels = {
    cluster = "unfold-main"
  }
}
