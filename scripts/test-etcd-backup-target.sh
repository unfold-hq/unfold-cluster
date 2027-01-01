#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

check() {
  local tree="$1"
  kubectl kustomize "$tree" | yq eval -o=json -I=0 '.' - | jq -es '
    (map(select(.kind == "CronJob" and .metadata.name == "etcd-backup")) | .[0]
      .spec.jobTemplate.spec.template.spec.containers[] | select(.name == "talos-backup")
      | .env | map({key: .name, value: .value}) | from_entries) as $job |
    (map(select(.kind == "CiliumNetworkPolicy" and .metadata.name == "etcd-backup")) | .[0].spec.egress) as $egress |
    (env.S3_ENDPOINT | sub("^https://"; "")) as $host |
    (env.S3_ENDPOINT | test("^https://[a-z0-9.-]+$")) and
    ($job.CUSTOM_S3_ENDPOINT == env.S3_ENDPOINT) and
    ($job.AWS_REGION == env.S3_REGION) and
    ($job.BUCKET == env.BUCKET) and
    ($job.S3_PREFIX == env.PREFIX) and
    ($job.USE_PATH_STYLE == "true") and
    ([$egress[].toPorts[]?.rules.dns[]?.matchName] | index($host) != null) and
    ([$egress[] | select(.toFQDNs) | .toFQDNs[].matchName] == [$host]) and
    ([$egress[] | select(.toFQDNs) | .toPorts[].ports[] | [.port, .protocol]] == [["443","TCP"]])
  ' >/dev/null
}

unset BUCKET PREFIX S3_REGION S3_ENDPOINT
. ./scripts/etcd-backup-target.sh
tree="${root}/kubernetes/platform/etcd-backup"
check "$tree" || { echo "etcd backup target disagrees with the rendered writer or its egress" >&2; exit 1; }

for field in BUCKET PREFIX S3_REGION S3_ENDPOINT; do
  if (export "$field=wrong"; check "$tree"); then
    echo "missed a mismatched $field" >&2
    exit 1
  fi
done

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir "$work/scripts"
cp ./scripts/etcd-backup-target.sh "$work/scripts/"
cp -R "$tree" "$work/blocked"
host="${S3_ENDPOINT#https://}" yq -i '(.spec.egress[].toFQDNs[]? | select(.matchName == strenv(host))).matchName = "blocked.invalid"' "$work/blocked/networkpolicy.yaml"
if check "$work/blocked"; then
  echo "missed a blocked S3 host" >&2
  exit 1
fi

for script in set-etcd-backup-lifecycle fetch-newest-etcd-snapshot; do
  workflow=infra
  expected_prefix="${PREFIX}/"
  if [[ "$script" = fetch-newest-etcd-snapshot ]]; then
    workflow=etcd-backup-check
    expected_prefix="$PREFIX"
  fi
  step="$(script_name="$script.sh" yq -r '.jobs[].steps[] | select(.run and (.run | contains(strenv(script_name)))) | .run' "${root}/.forgejo/workflows/${workflow}.yml")"
  printf '%s\n' '#!/usr/bin/env bash' 'set -eu' 'printenv S3_ENDPOINT' 'printenv S3_REGION' 'printenv BUCKET' 'printenv PREFIX' >"$work/scripts/$script.sh"
  chmod +x "$work/scripts/$script.sh"
  actual="$(cd "$work" && env -i PATH="$PATH" RUNNER_TEMP="$work" TF_VAR_etcd_backup_s3_access_key= TF_VAR_etcd_backup_s3_secret_key= bash -eu -c "$step")"
  expected="$(printf '%s\n' "$S3_ENDPOINT" "$S3_REGION" "$BUCKET" "$expected_prefix")"
  [[ "$actual" == "$expected" ]] || { echo "$workflow did not use the published target" >&2; exit 1; }
done
echo "etcd writer, egress, restore and lifecycle use the same target"

restore_step="$(yq -r '.jobs[].steps[] | select(.run and (.run | contains("verify-etcd-snapshot.sh"))) | .run' .forgejo/workflows/etcd-backup-check.yml)"
cat >"$work/scripts/verify-etcd-snapshot.sh" <<'STUB'
#!/usr/bin/env bash
set -eu
[[ "$AGE_IDENTITY_FILE" == "-" && -z "${AGE_IDENTITY-}" ]]
IFS= read -r input
[[ "$input" == fixture ]]
STUB
chmod +x "$work/scripts/verify-etcd-snapshot.sh"
(cd "$work" && env -i PATH="$PATH" RUNNER_TEMP="$work" AGE_IDENTITY=fixture bash -eu -c "$restore_step")
[[ ! -e "$work/age-identity.txt" ]]
echo "the restore receives its identity on stdin"
