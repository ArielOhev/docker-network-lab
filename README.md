# docker-network-lab

A small **network services lab running on Docker**: DNS, IPAM/DCIM, monitoring
and a WireGuard VPN on a single Ubuntu server, defined as code so it can be
rebuilt from this repo.

> 🚧 **Work in progress.** Built step by step. See the progress table below and
> the full log in [docs/build-log.md](docs/build-log.md).

## Progress

| # | Slice | Status |
|---|---|---|
| 1 | Docker host: Ubuntu VM, static IP, hardening, Docker Engine | ✅ Done (Ubuntu 26.04, Docker 29.10, Compose 5.8) |
| 2 | DNS: Pi-hole on macvlan with `lab.home.arpa` records | ✅ Done (Pi-hole 2026.11.0 at 192.168.1.53 + 172.30.0.53) |
| 3 | NetBox (netbox-docker) documenting the lab | ✅ Done (NetBox v4.7, lab documented: site, prefixes, DHCP range, VM, IPs) |
| 4 | Monitoring: Prometheus, Grafana, cAdvisor, node-exporter, Uptime Kuma | ✅ Done: 6 Prometheus targets UP, Grafana node + container dashboards |
| 5 | VPN: WG-Easy (WireGuard), LAN-only | ✅ Done: phone over WireGuard reaches lab services by name |
| 6 | NetAlertX: network device discovery (ARP scan on the LAN) | ✅ Done: 13 devices found (LAN + lab bridge) |
| 7 | Heimdall start page | ✅ Done: tiles for every lab service |
| 8 | Traefik reverse proxy | ⏭️ Skipped, moved to Roadmap |
| 9 | Lab portal: status page in a custom Docker image (Dockerfile) | 🟡 In progress: v1 page, v2 FastAPI in a multi-stage non-root image, Status tab (`/api/status`) and NOC tab (`/api/noc`) |
| 10 | README, screenshots, publish | ⚪ Not started |

## Architecture (target)

```
                 Home LAN  192.168.1.0/24
                         │
       ┌─────────────────┴──────────────────────┐
       │ Ubuntu 26.04 VM (VMware, bridged)      │
       │ docker-lab  192.168.1.20               │
       │                                        │
       │  network "lan"  (macvlan)              │
       │   └─ pihole        192.168.1.53        │
       │                                        │
       │  network "lab"  (bridge 172.30.0.0/24) │
       │   ├─ pihole        172.30.0.53         │
       │   ├─ prometheus, grafana, cadvisor,    │
       │   │  uptime-kuma                       │
       │   └─ wg-easy  (UDP 51820)              │
       │                                        │
       │  node-exporter (host network)          │
       │  netbox + postgres + valkey  (:8000)   │
       └────────────────────────────────────────┘
```

## Stack

| Area | Tools |
|---|---|
| Host | Ubuntu Server 26.04 LTS, VMware Workstation, netplan, ufw |
| Containers | Docker Engine, Docker Compose |
| Networking | macvlan / ipvlan, bridge networks, WireGuard |
| DNS | Pi-hole v6 |
| Source of truth | NetBox |
| Monitoring | Prometheus, Grafana, cAdvisor, node-exporter, Uptime Kuma |

## Repository layout

```
docs/      spec, plan, build log, design decisions, screenshots
host/      host configuration (netplan, Docker daemon.json, setup notes)
stacks/    one folder per Docker Compose stack (added slice by slice)
```

## Screenshots

**Pi-hole** answering local `lab.home.arpa` records and forwarding the rest upstream:

![Pi-hole dashboard](docs/screenshots/pihole-dashboard.png)

**NetBox** as the source of truth for the lab's IP plan (the router's DHCP pool is modeled as an IP range):

![NetBox prefixes](docs/screenshots/netbox-prefixes.png)

**Uptime Kuma** catching a deliberate outage (`docker stop pihole`) and the recovery:

![Uptime Kuma failover test](docs/screenshots/uptime-kuma-failover-test.png)

## Roadmap

- DHCP from Pi-hole on an isolated VMware LAN segment
- Ansible: install Docker with a playbook, later NetBox as inventory
- GitHub Actions to validate compose files
- Remote VPN access (port forward + DDNS)
- Pi-hole exporter: DNS query and block counts in Prometheus/Grafana
- Traefik reverse proxy with HTTPS and name-based routing

## Docs

- [Spec](docs/spec.md) · [Plan](docs/plan.md) · [Build log](docs/build-log.md) · [Host setup](host/setup.md) · [Decisions](docs/decisions.md)
