#!/usr/bin/env bash
# Creates .env with random passwords for MariaDB and the Nextcloud admin.
# Prints the admin password once so you can log in. Never commit .env.
set -euo pipefail
cd "$(dirname "$0")"
if [[ -f .env ]]; then
  echo ".env already exists, not overwriting." >&2
  exit 1
fi
umask 077
admin_pw=$(openssl rand -base64 18 | tr -d '/+=')
cat > .env <<ENV
MARIADB_ROOT_PASSWORD=$(openssl rand -hex 24)
MARIADB_PASSWORD=$(openssl rand -hex 24)
NEXTCLOUD_ADMIN_PASSWORD=${admin_pw}
ENV
echo "Created .env (mode 600)."
echo "Nextcloud login: admin / ${admin_pw}"
echo "Save it in your password manager. It is also in .env."
