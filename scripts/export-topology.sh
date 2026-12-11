#!/usr/bin/env bash
# Writes every Docker network (driver, subnet, attached containers with IP and
# MAC) to stacks/portal/data/topology.json for the portal's Topology tab.
# Runs on the host every minute (host/portal-topology.timer), so the portal
# container never needs the Docker socket.
# Atomic: write a temp file in the same folder, then mv (a rename), so the
# portal never reads a half-written file.
set -euo pipefail
cd "$(dirname "$0")/.."

out_dir=stacks/portal/data
mkdir -p "$out_dir"
tmp=$(mktemp "$out_dir/.topology.XXXXXX")
trap 'rm -f "$tmp"' EXIT          # clean up if anything below fails

# shellcheck disable=SC2046       # one argument per network id is intended
docker network inspect $(docker network ls -q) > "$tmp"
chmod 644 "$tmp"                  # readable by the portal's non-root user
mv "$tmp" "$out_dir/topology.json"
