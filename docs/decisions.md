# Design decisions

Short notes on why things are the way they are.

## Docker Engine on Ubuntu Server, not Docker Desktop
A headless server, managed over SSH, like a real data center host. Docker is
installed from Docker's own apt repository (signed with Docker's GPG key) to get
the current stable release, not the older Ubuntu package or the snap.

## Static IP outside the router's DHCP pool
The router hands out `192.168.1.100–249`. The server (`.20`) and Pi-hole (`.53`)
use addresses below `.100`, so the router can never give them to another device.
The static IP is set on the server with netplan; the router is not changed.

## Git is the source of truth, no Portainer
The course manages stacks by clicking in Portainer. Here every stack is a
`compose.yaml` in Git, so the lab can be rebuilt and reviewed.

## ufw and Docker
ufw is on and allows only SSH. Ports published by Docker (`ports:`) are inserted
into iptables by Docker and bypass ufw rules. This is expected Docker behavior;
the lab only runs on a home LAN and nothing is port-forwarded from the internet.

## Pi-hole on macvlan, and dual-homed
Pi-hole gets its own LAN address (`192.168.1.53`) on a **macvlan** network, so
LAN clients query it directly, like any other DNS server on the segment. No
port 53 is published on the host, so `systemd-resolved` on the host does not
need to be disabled. macvlan was chosen after a test (see build log 2.1); the
script also supports `ipvlan` L2 for networks that drop unknown MACs (Wi-Fi).

Linux blocks traffic between a host and its own macvlan children, and bridge
containers leave through the host, so they could not reach `192.168.1.53`.
Pi-hole therefore has a second leg on the internal `lab` bridge
(`172.30.0.53`). Containers and VPN clients use that address. `gw_priority`
puts its default route on the bridge.

The `lan` network has `--ip-range=192.168.1.53/32`, so Docker can only assign
that one LAN address and never collides with the router's DHCP pool.

Local records are defined in `compose.yaml` (`FTLCONF_dns_hosts`), not clicked
in the UI, so they are versioned in Git. Settings set by environment variables
are read-only in the Pi-hole UI.

## Client DNS left unchanged
The home network has IPv6, and Windows uses the router's IPv6 DNS server
first, so pointing only IPv4 DNS at Pi-hole is not enough. The owner chose not
to change the PC's network settings for a lab. Pi-hole is tested with an
explicit server (`nslookup <name> 192.168.1.53`) and services are opened by
IP:port. A clean option for later is split DNS: a Windows NRPT rule that sends
only `.lab.home.arpa` to Pi-hole.

## Monitoring layout
Prometheus, Grafana and cAdvisor sit on the `lab` bridge and reach each other
by container name. Host-level targets (node-exporter on 9100, Docker daemon
metrics on 9323, NetBox on 8000) are scraped at `172.30.0.1`, the host's own
address on `br-lab`. ufw allows 9100 and 9323 only `in on br-lab`, so the LAN
cannot read them. node-exporter uses the host network namespace so it reports
the VM's real interfaces. Grafana's data source is provisioned from a file.

## No Docker socket in any service
- **Choice:** no container mounts `/var/run/docker.sock`. Uptime Kuma had it
  read-only at first; it was removed after a security audit, because every
  monitor is HTTP or DNS and `:ro` only stops writes to the socket file: the
  Docker API behind it is still root-equivalent on the host.
- **Same idea elsewhere:** the portal's Topology tab gets its data from a host
  script and a systemd timer, not from the socket. cAdvisor runs without
  `privileged: true`, with read-only mounts and `/dev/kmsg` only.

## NetAlertX on the host network
- **Choice:** `network_mode: host`, not a second macvlan address.
- **Why:** upstream recommends it; arp-scan needs layer-2 access to the LAN and `ens33` already has it. Fewer moving parts than adding another IP to the `lan` ip-range.
- **Trade-off:** host networking skips Docker's network isolation, so the container is limited instead with `cap_drop: ALL`, a few `cap_add`, and `read_only: true`. Ports aren't Docker-published, so ufw controls access to 20211.
- **Side effect:** because of macvlan host isolation, the host can't ARP Pi-hole's macvlan address (192.168.1.53), so NetAlertX may not list it.

## Nextcloud and Vaultwarden dropped
- **Choice:** keep Heimdall and Traefik from the course's extra services; drop Nextcloud and Vaultwarden.
- **Why:** NetBox already shows an app with its database on a private network. Vaultwarden is one more app. Traefik (reverse proxy, TLS, name-based routing) is the part closest to a network / DC role, so the time goes there.

## Portal v2: Status, NOC, Map
- **Choice:** one FastAPI app with three tabs, multi-stage image, built on the VM from a written spec. v1 (static nginx image) is kept as the first step.
- **Topology source:** a host script + systemd timer writes `topology.json`; the portal gets it read-only. The portal never gets the Docker socket (root-equivalent).
- **Backend-for-frontend:** the browser only talks to the portal; the backend calls Kuma, Prometheus and Pi-hole. No CORS, and the Pi-hole app password stays server-side.
- **Out of scope:** NetBox API sync (saved for the NetBox course).
