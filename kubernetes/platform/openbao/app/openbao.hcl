ui = true
disable_mlock = true
api_addr = "https://openbao.openbao.svc.cluster.local:8200"
cluster_addr = "https://openbao.openbao.svc.cluster.local:8201"

storage "raft" {
  path = "/openbao/data"
}

listener "tcp" {
  address = "0.0.0.0:8200"
  cluster_address = "0.0.0.0:8201"
  tls_cert_file = "/etc/openbao/tls/tls.crt"
  tls_key_file = "/etc/openbao/tls/tls.key"
  tls_min_version = "tls12"
}

seal "static" {
  current_key_id = "unfold-bootstrap-1"
  current_key = "file:///etc/openbao/seal/key"
}

telemetry {
  disable_hostname = true
  prometheus_retention_time = "60s"
}

audit "file" "operator" {
  options {
    file_path = "stdout"
    log_raw = "false"
    hmac_accessor = "true"
  }
}
