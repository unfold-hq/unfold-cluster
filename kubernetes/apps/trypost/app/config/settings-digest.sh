#!/bin/sh
set -eu
find -L /etc/trypost/settings -type f -not -path '*/..*' | sort | xargs -r cat | sha256sum
