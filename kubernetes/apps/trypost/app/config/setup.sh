#!/bin/sh
set -eu
cd /var/www/html

hostname="${APP_URL#https://}"
baked_address='wsHost:`localhost`,wsPort:`8080`,wssPort:`8080`,forceTLS:!1'
public_address="wsHost:\`${hostname}\`,wsPort:443,wssPort:443,forceTLS:!0"

mkdir -p storage/app/public storage/app/private
cp -R public/. /srv/public/
ln -sfn /var/www/html/storage/app/public /srv/public/storage
sed -i "s|${baked_address}|${public_address}|g" /srv/public/build/assets/*.js
grep -qF "${public_address}" /srv/public/build/assets/*.js ||
  echo "setup: this release bakes its live-update address in another form, so pages only refresh on reload" >&2

php artisan migrate --force
php artisan changelog:sync
php artisan db:seed --class='Database\Seeders\PassportSeeder' --force
php /etc/trypost/config/ensure-owner.php
