#!/usr/bin/env bash
# Creates stacks/netbox/.env with random secrets. Never overwrites an existing .env.
set -euo pipefail
cd "$(dirname "$0")"
if [ -f .env ]; then echo ".env already exists, not touching it"; exit 0; fi
rand() { openssl rand -base64 64 | tr -dc 'A-Za-z0-9' | head -c "$1"; }
umask 077
cat > .env <<EOT
NETBOX_SECRET_KEY=$(rand 60)
NETBOX_API_TOKEN_PEPPER=$(rand 60)
NETBOX_DB_PASSWORD=$(rand 24)
NETBOX_REDIS_PASSWORD=$(rand 24)
NETBOX_REDIS_CACHE_PASSWORD=$(rand 24)
EOT
echo "created .env with random secrets (chmod 600)"
