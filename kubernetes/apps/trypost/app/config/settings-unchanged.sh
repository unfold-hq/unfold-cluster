#!/bin/sh
set -eu
[ "$(sh /etc/trypost/config/settings-digest.sh)" = "$(cat /tmp/settings-digest)" ]
