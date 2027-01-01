path "secret/data/identity/lab/zitadel/bootstrap" {
  capabilities = ["read"]
}

path "secret/data/identity/lab/zitadel/backup-reader" {
  capabilities = ["read"]
}

path "secret/data/identity/lab/zitadel/backup-writer" {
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
