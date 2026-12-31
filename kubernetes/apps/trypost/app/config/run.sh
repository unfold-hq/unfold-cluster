#!/bin/sh
set -eu
cd /var/www/html
sh /etc/trypost/config/settings-digest.sh > /tmp/settings-digest
php artisan optimize
exec "$@"
