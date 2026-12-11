#!/usr/bin/env bash
# Wrapper around docker compose for NetBox.
# Clones netbox-docker (pinned tag) into ./upstream on first use, then runs
# compose with upstream's file + our override + our .env.
# Usage: ./nb.sh up -d | ./nb.sh ps | ./nb.sh logs -f netbox | ./nb.sh down
set -euo pipefail
cd "$(dirname "$0")"
NETBOX_DOCKER_TAG=5.1.2   # netbox-docker release -> NetBox v4.7
if [ ! -d upstream ]; then
  git clone --depth 1 -b "$NETBOX_DOCKER_TAG" \
    https://github.com/netbox-community/netbox-docker.git upstream
fi
exec docker compose \
  --project-directory upstream \
  -f upstream/docker-compose.yml \
  -f docker-compose.override.yml \
  --env-file .env \
  "$@"
