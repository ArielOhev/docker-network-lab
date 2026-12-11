#!/usr/bin/env bash
# Creates the two shared Docker networks used by every stack.
#   lan : macvlan (or ipvlan L2) on the physical NIC -> containers get real LAN IPs
#   lab : internal bridge with a fixed Linux name (br-lab) for container-to-container traffic
# Values come from the root .env. Safe to run more than once.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

exists() { docker network inspect "$1" >/dev/null 2>&1; }

if exists lan; then
  echo "network 'lan' already exists"
else
  extra=()
  [ "$LAN_DRIVER" = "ipvlan" ] && extra=(-o ipvlan_mode=l2)
  docker network create -d "$LAN_DRIVER" \
    --subnet="$LAN_SUBNET" --gateway="$LAN_GATEWAY" \
    --ip-range="${PIHOLE_IP}/32" \
    -o parent="$LAN_IF" "${extra[@]}" \
    lan
  echo "created 'lan' ($LAN_DRIVER on $LAN_IF)"
fi

if exists lab; then
  echo "network 'lab' already exists"
else
  docker network create -d bridge \
    --subnet="$LAB_SUBNET" \
    -o com.docker.network.bridge.name=br-lab \
    lab
  echo "created 'lab' (bridge $LAB_SUBNET, br-lab)"
fi
