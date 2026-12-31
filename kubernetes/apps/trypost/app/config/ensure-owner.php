<?php

declare(strict_types=1);

use App\Actions\User\CreateUser;
use App\Models\User;
use Illuminate\Contracts\Console\Kernel;

require '/var/www/html/vendor/autoload.php';
(require '/var/www/html/bootstrap/app.php')->make(Kernel::class)->bootstrap();

$email = (string) getenv('TRYPOST_OWNER_EMAIL');

if (User::query()->where('email', $email)->exists()) {
    exit(0);
}

$owner = CreateUser::execute([
    'name' => (string) getenv('TRYPOST_OWNER_NAME'),
    'email' => $email,
    'email_verified_at' => now(),
    'locale' => 'nl',
    'timezone' => 'Europe/Amsterdam',
]);
$owner->currentWorkspace->update(['name' => (string) getenv('TRYPOST_OWNER_WORKSPACE')]);

fwrite(STDOUT, "setup: created the owner's account".PHP_EOL);
