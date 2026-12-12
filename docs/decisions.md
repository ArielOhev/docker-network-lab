# Design decisions

## Docker Engine on Ubuntu Server
A headless server managed over SSH, like a data center host. Docker comes from
Docker's own signed apt repository, not the Ubuntu package or the snap.

## Static addresses outside the DHCP pool
The server and Pi-hole use addresses below the router's DHCP pool, so the
router never hands them to another device. The static IP is set with netplan;
the router is not changed.

## Git as the source of truth
Every stack is a `compose.yaml` in Git, with pinned image tags and no
click-configured state where it can be avoided (Pi-hole local records and the
Grafana data source are defined in files). No Portainer.

## Pi-hole on macvlan, dual-homed
Pi-hole gets its own LAN address on a macvlan network, so LAN clients query it
like any other DNS server and port 53 is not published on the host. The
`lan` network's `--ip-range` is a single /32, so Docker can never assign an
address from the router's pool.

Linux blocks traffic between a host and its own macvlan children, and bridge
containers leave through the host. Pi-hole therefore has a second leg on the
`lab` bridge, used by containers and VPN clients. `create-networks.sh` also
supports ipvlan L2 for networks that drop unknown MACs, such as Wi-Fi.

## ufw and Docker
ufw allows only SSH by default. Ports that Docker publishes are added to
iptables by Docker and bypass ufw; host-network services (node-exporter,
Docker metrics, NetAlertX) do not, so ufw opens them only where needed
([host/setup.md](../host/setup.md) §7a). Nothing is port-forwarded from the
internet.

## Monitoring layout
Prometheus, Grafana and cAdvisor reach each other by name on the `lab` bridge.
Host-level targets are scraped at the host's own address on `br-lab`, and ufw
allows those ports only from that bridge. node-exporter uses the host network
so it reports the VM's real interfaces. Prometheus covers white-box metrics;
Uptime Kuma adds black-box availability checks.

## No Docker socket in any container
The Docker API is root-equivalent on the host, even when mounted read-only.
Uptime Kuma only uses HTTP and DNS monitors, so it does not get the socket.
The portal's topology data comes from a host script run by a systemd timer
instead. cAdvisor runs without `privileged`, with read-only mounts only.

## NetAlertX on the host network
ARP scanning needs layer-2 access to the LAN, and the host NIC already has it.
Host networking skips Docker's isolation, so the container runs read-only with
`cap_drop: ALL` and only the capabilities it needs.

## Lab portal
One FastAPI app with three pages in a multi-stage, non-root image. It follows
a backend-for-frontend design: the browser talks only to the portal, which
calls Uptime Kuma, Prometheus and Pi-hole, so there is no CORS and the Pi-hole
app password stays on the server.

## Lab trade-offs
The lab runs on a home LAN only. The portal has no login, the WG-Easy UI is
plain HTTP, and the NetAlertX UI is open to the LAN. A reverse proxy with TLS
and authentication (Traefik) is the next step on the Roadmap.
