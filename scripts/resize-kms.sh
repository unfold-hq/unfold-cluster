#!/usr/bin/env bash
set -eu
[[ "$*" == "get unfold-cluster/disk-kms master_key" ]]
printf '%s' "${RESIZE_KMS:?}"
