path "secret/data/unfold-main/production/clickup" {
  capabilities = ["read"]
}

path "secret/data/unfold-main/production/github-app" {
  capabilities = ["read"]
}

path "auth/token/lookup-self" {
  capabilities = ["read"]
}

path "auth/token/revoke-self" {
  capabilities = ["update"]
}

path "sys/capabilities-self" {
  capabilities = ["update"]
}
