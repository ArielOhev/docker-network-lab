# docker-network-lab

A home network services lab on Docker: DNS, IPAM/DCIM, monitoring, device
discovery and a WireGuard VPN on one Ubuntu server, plus a self-built NOC
portal. Everything is defined as code, so the lab can be rebuilt from this repo.

![NOC page of the lab portal](docs/screenshots/portal-noc.png)

## What's inside

| Service | Role | Network |
|---|---|---|
| Pi-hole | DNS server with local `lab.home.arpa` records and ad blocking | macvlan (own LAN address) + lab bridge |
| NetBox | Source of truth: sites, prefixes, IP ranges, devices | own bridge |
| Prometheus | Metrics collection (pull model) | lab bridge |
| Grafana | Dashboards for host and container metrics | lab bridge |
| node-exporter / cAdvisor | Host metrics / per-container metrics | host network / lab bridge |
| Uptime Kuma | Availability checks (HTTP, DNS) and status page | lab bridge |
| WG-Easy | WireGuard VPN server with a web UI for client keys | lab bridge |
| NetAlertX | ARP-based discovery of devices on the LAN | host network |
| Heimdall | Start page for all services | lab bridge |
| Lab portal | Own FastAPI app: service status, NOC view, network topology map | lab bridge |

## Architecture

```mermaid
flowchart TB
    LAN["Home LAN"] --- HOST

    subgraph HOST["Ubuntu Server VM: Docker Engine, ufw"]
        direction TB
        subgraph MACVLAN["lan (macvlan on the physical NIC)"]
            PH1["Pi-hole"]
        end
        subgraph LAB["lab (bridge)"]
            PH2["Pi-hole"]
            MON["Prometheus · Grafana · cAdvisor"]
            KUMA["Uptime Kuma"]
            WG["WG-Easy"]
            UI["Heimdall · Lab portal"]
        end
        subgraph NB["netbox (bridge)"]
            NETBOX["NetBox · PostgreSQL · Valkey"]
        end
        subgraph HN["host network"]
            NE["node-exporter"]
            NAX["NetAlertX"]
        end
    end

    PHONE["VPN client"] -.->|WireGuard UDP| WG
```

## Networking concepts in this lab

- **macvlan vs bridge:** Pi-hole has its own MAC and IP on the LAN like a real
  DNS server. Linux blocks host-to-macvlan traffic, so Pi-hole also has a leg on
  the internal bridge for containers and VPN clients.
- **Firewall and Docker:** ports that Docker publishes bypass ufw, while
  host-network services are filtered by ufw.
- **WireGuard:** `AllowedIPs` acts as both the route and the ACL. WG-Easy NATs
  VPN clients into the lab bridge, and clients use Pi-hole for DNS.
- **Monitoring:** Prometheus pulls metrics from exporters (white-box), and
  Uptime Kuma probes services from outside (black-box).
- **Layer 2 discovery:** NetAlertX finds devices with ARP scans of the local
  segment.

## Lab portal

A FastAPI backend with a static HTML/JS front end in its own multi-stage,
non-root Docker image. It has three pages:

- **Status:** every service from Uptime Kuma, with the last 50 checks and uptime.
- **NOC:** host CPU, RAM and disk, interface traffic, DNS statistics and
  per-container load, from Prometheus and the Pi-hole API.
- **Topology:** a live map of the Docker networks and the containers on them.

The browser talks only to the portal backend, so API credentials stay on the
server. The portal has no access to the Docker socket. A systemd timer on the
host exports the network data every minute, and the portal reads it read-only.

**Failure test:** with `docker stop pihole`, all three pages show the outage.
The Topology page lists Pi-hole under "Not on the map", because a stopped
container leaves all its networks.

| Status | Topology |
|---|---|
| ![Status page with Pi-hole down](docs/screenshots/portal-status-pihole-down.png) | ![Topology page with Pi-hole down](docs/screenshots/portal-topology.png) |

## More screenshots

| Grafana: host | Grafana: containers |
|---|---|
| ![Grafana node-exporter dashboard](docs/screenshots/grafana-node-exporter.png) | ![Grafana cAdvisor dashboard](docs/screenshots/grafana-cadvisor.png) |

| NetBox: IP plan | Uptime Kuma: outage and recovery |
|---|---|
| ![NetBox prefixes](docs/screenshots/netbox-prefixes.png) | ![Uptime Kuma failover test](docs/screenshots/uptime-kuma-failover-test.png) |

## Deploy

1. Prepare the host: [host/setup.md](host/setup.md) (Ubuntu Server, static IP,
   ufw, Docker Engine).
2. Copy `.env.example` to `.env` and set your network values.
3. Create the shared networks: `scripts/create-networks.sh`
4. Start each stack from its folder under `stacks/` with `docker compose up -d`.
   Stacks that need secrets ship a `.env.example`.

## Repository layout

```
host/      host configuration: netplan, Docker daemon, systemd units, setup guide
scripts/   shared network creation, topology export
stacks/    one Docker Compose stack per folder
docs/      design decisions, screenshots
```

Image tags are pinned, secrets live only in git-ignored `.env` files, and the
reasons behind the main choices are in [docs/decisions.md](docs/decisions.md).

## Roadmap

- Traefik reverse proxy with HTTPS and name-based routing
- DHCP from Pi-hole on an isolated lab segment
- Ansible playbooks, with NetBox as the inventory
- Remote VPN access
- Pi-hole metrics in Prometheus and Grafana

## License

[MIT](LICENSE)
