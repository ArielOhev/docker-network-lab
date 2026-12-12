# Build log: docker-network-lab

What was actually done, in order. Source for `host/setup.md` and the README.

## Slice 1: Docker host

### 1.1 VM (2026-12-11)
- VMware Workstation, VM `Docker-Lab`, "install OS later" (no Easy Install).
- 2 vCPU, 8 GB RAM, 40 GB single-file disk.
- Network adapter Bridged, "Replicate physical network connection state".
- Virtual Network Editor: VMnet0 bridged explicitly to the wired Ethernet NIC (not Automatic).

### 1.2 Ubuntu install
- Ubuntu Server 26.04.1 LTS (kernel 7.0), hostname `docker-lab`, user `arieloh`.
- Got DHCP address 192.168.1.213 on `ens33` → proves bridged networking works.
- Storage: LVM. Gotcha: installer gives `ubuntu-lv` only ~19 GB of 38 GB; edited to max.
- OpenSSH server installed. No featured snaps (no snap Docker).

### 1.3 SSH and updates
- From Windows PowerShell: `ssh arieloh@<ip>`.
- `sudo apt update && sudo apt upgrade -y`; kernel already current, no reboot needed.

### 1.4 Static IP
- Router DHCP pool: 192.168.1.100–249 → static IPs chosen below .100. Router not changed.
- HOST_IP `192.168.1.20`, reserved PIHOLE_IP `192.168.1.53`. Both pinged free first.
- `/etc/netplan/00-installer-config.yaml` (backup kept in ~):
  ```yaml
  network:
    version: 2
    ethernets:
      ens33:
        dhcp4: false
        addresses: [192.168.1.20/24]
        routes:
          - to: default
            via: 192.168.1.1
        nameservers:
          addresses: [192.168.1.1, 1.1.1.1]
  ```
- `chmod 600`, `netplan generate`, `netplan apply`, reconnected on new IP. Verified with `ip -br a`, `ip route`, `ping google.com`.

### 1.5 Hardening
- `/etc/fstab`: `tmpfs /dev/shm tmpfs defaults,noexec,nosuid,nodev 0 0`, remounted, verified with `mount | grep /dev/shm`.
- ufw: `allow OpenSSH` before `enable`; `ufw status verbose` shows active, 22/tcp allowed.

### 1.6 Docker Engine
- Docker apt repo (deb822 `docker.sources`, signed by `/etc/apt/keyrings/docker.asc`).
- Installed `docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin`.
- User added to `docker` group (note: equivalent to root on this host).
- Verified: `hello-world` OK. Docker Engine 29.10.2 (API 1.57), containerd v2.4.3, runc 1.5.3, Docker Compose v5.8.1.

### 1.7 Docker daemon metrics
- `/etc/docker/daemon.json` = `{ "metrics-addr": "0.0.0.0:9323" }`, `systemctl restart docker`.
- Verified `curl -s localhost:9323/metrics` returns Prometheus text format.
- Port 9323 is reachable from the host only: ufw blocks it from the LAN (not a Docker-published port). Opened to Prometheus only in Slice 4.

### 1.8 Git and GitHub on the VM
- `git config --global` name `ArielOhev`, GitHub noreply email (keeps real email out of public commits).
- `ssh-keygen -t ed25519`, public key added to GitHub as `docker-lab`; `ssh -T git@github.com` authenticated.
- Repo cloned to `~/docker-network-lab` over SSH.

### 1.9 .env
- `cp .env.example .env` (values already match this network); `git status` clean proves `.env` is ignored.

**Slice 1 done.**

## Slice 2: DNS with Pi-hole

### 2.1 macvlan test
- `ip link set ens33 promisc on`, temporary macvlan network `test-mv` on `ens33`, alpine container at `192.168.1.250`.
- From the Windows PC: ping 192.168.1.250 → 4/4 replies, TTL 64, <1 ms. `arp -a` shows its own MAC `4e-68-58-58-0f-7d` (locally administered, not the VM's MAC).
- Result: **macvlan works** on this network (wired NIC, VMware bridged). `LAN_DRIVER=macvlan`.

### 2.2 Shared networks
- Test container and network removed. `host/promisc-ens33.service` installed and enabled (promisc survives reboot).
- `scripts/create-networks.sh` created `lan` (macvlan on ens33, ip-range 192.168.1.53/32) and `lab` (bridge 172.30.0.0/24, Linux interface `br-lab`).
- `br-lab` shows DOWN until a container attaches (normal: a bridge with no ports up).

### 2.3 Pi-hole running
- `stacks/dns/.env` created with `read -rsp` (password not echoed, not in shell history), `chmod 600`.
- `docker compose --env-file ../../.env --env-file .env up -d` → image `pihole/pihole:2026.11.0`.
- Logs: FTL started, web server on 80/443 (self-signed cert for pi.hole created).
- From the VM through the bridge leg: `dig @172.30.0.53 netbox.lab.home.arpa` → `192.168.1.20` (local record); `google.com` → resolved via upstream. `br-lab` now UP.
- Web UI reached from the PC at `http://192.168.1.53/admin` (macvlan leg).

### 2.4 Client test (PC DNS left unchanged)
- From the Windows PC: `nslookup netbox.lab.home.arpa 192.168.1.53` → `192.168.1.20` (Server: pi.hole). Pi-hole works for LAN clients.
- Windows' default resolver uses the router's IPv6 DNS (learned from router advertisements), so the PC does not use Pi-hole unless configured.
- Decision: leave the PC's DNS settings untouched (lab only). Test with an explicit server; open web UIs by IP:port. Optional for later: split DNS with a Windows NRPT rule for `.lab.home.arpa` only.

**Slice 2 done.**

## Slice 3: NetBox

### 3.1 First start
- `./gen-env.sh` → random secrets in `stacks/netbox/.env`. `./nb.sh pull` cloned netbox-docker tag 5.1.2 (detached HEAD, expected) and pulled netbox v4.7-5.1.2, postgres:18-alpine, valkey:9.1-alpine.
- `./nb.sh up -d`: postgres, redis, redis-cache healthy; **netbox marked unhealthy** after upstream's 90 s `start_period` because first start applies ~400 DB migrations; worker not started (`depends_on: service_healthy`).
- Logs showed migrations finished and granian listening on 8080. Fix: rerun `up -d`; override now sets `healthcheck.start_period: 300s` for fresh installs.
- Reran `./nb.sh up -d`: all 5 containers healthy (netbox, netbox-worker, postgres, redis, redis-cache). Only NetBox publishes a port (8000→8080); Postgres and Valkey are internal only.

### 3.2 Admin user
- No default superuser (`SKIP_SUPERUSER=true`, avoids a known default password). Created one with `./nb.sh exec netbox /opt/netbox/netbox/manage.py createsuperuser`; logged in at `http://192.168.1.20:8000`.

### 3.3–3.4 Documenting the lab in NetBox
- Site `home-lab`. Prefixes `192.168.1.0/24` (Home LAN) and `172.30.0.0/24` (Docker lab bridge), both scoped to the site.
- IP range `192.168.1.100–249` = router DHCP pool, marked populated and utilized.
- Virtualization: cluster type `VMware Workstation`, cluster `ariel-pc`, VM `docker-lab` (2 vCPU, 8 GB), interface `ens33`.
- IPs: `192.168.1.20/24` (docker-lab, primary, on ens33), `192.168.1.53/24` + `172.30.0.53/24` (Pi-hole), `192.168.1.1/24` (gateway).
- Result: Home LAN 60.2% utilized ((150 + 3) / 254), lab bridge 0.4%.

**Slice 3 done.**

## Slice 4: Monitoring

### 4.1 Uptime Kuma
- `stacks/uptime-kuma`: Uptime Kuma 2.5.13 on `lab`, UI on 3001, SQLite.
- Monitors: `Pi-hole DNS` (A record `netbox.lab.home.arpa` via resolver 172.30.0.53 → 192.168.1.20), `NetBox` (HTTP 192.168.1.20:8000/login/), `Pi-hole Web` (HTTP 172.30.0.53/admin/).
- Failure test: `docker stop pihole` → DNS monitor DOWN `queryA ETIMEOUT`, web monitor DOWN `EHOSTUNREACH 172.30.0.53:80`; `docker start pihole` → both UP again within a minute.

### 4.2 Prometheus + exporters
- `sudo ufw allow in on br-lab to any port 9100,9323 proto tcp`: node-exporter (host network) and the Docker daemon metrics endpoint listen on the host, so ufw must let the `lab` bridge reach them. Ports that Docker publishes (like NetBox 8000) bypass ufw.
- `stacks/monitoring/.env` with the Grafana admin password; `docker compose up -d` → prometheus v3.17.0, grafana 13.4.0, cadvisor 0.61.1, node-exporter v1.13.1.
- Status → Target health: `prometheus`, `cadvisor`, `node` (172.30.0.1:9100) and `docker` (172.30.0.1:9323) UP right after start. `netbox` (172.30.0.1:8000) showed UNKNOWN / last scrape "never" on the first look (not scraped yet).
- Targets are static (listed in `prometheus/prometheus.yml`); Prometheus pulls `/metrics` from each every 15 s and stores `up` = 1 or 0.

### 4.3 Grafana
- Admin password set with `grafana cli admin reset-admin-password` (env var only applies on first start, when Grafana's DB is created); value kept in git-ignored `stacks/monitoring/.env`.
- Prometheus data source came from provisioning (`grafana/provisioning/datasources/prometheus.yml`), no manual setup.
- Imported dashboard 1860 (Node Exporter Full) via `/dashboard/import`: node `docker-lab`, instance 172.30.0.1:9100, 2 cores, 7 GiB RAM, 37 GiB root FS. Network panel shows ens33, docker0, br-lab, the NetBox project bridge and one veth per container.
- Imported dashboard 14282 (Cadvisor exporter): per-container CPU, memory and network with real container names (pihole, grafana, netbox-netbox-1, ...), so cAdvisor 0.61.1 works with Docker 29. NetBox is the biggest consumer (~1.1 GiB RAM).

### 4.4 Uptime Kuma metrics in Prometheus
- Created a Kuma API key (Settings → API Keys). The first key was pasted into chat by mistake, so it was deleted and replaced.
- Saved the key with `read -rsp` into `stacks/monitoring/secrets/kuma_api_key` (44 bytes, mode 644: Prometheus runs as `nobody` inside the container).
- Gotcha: `secrets/` was owned by root, because `docker compose up` in 4.2 created the missing bind-mount folder as root → `Permission denied`. Fixed with `sudo chown`. The repo now ships `secrets/.keep` so the folder exists after clone.
- Enabled the `uptime-kuma` job (basic auth, API key as password), `docker compose restart prometheus` (config is read at start). All 6 targets UP.

**Slice 4 done.**

## Slice 5: VPN (WG-Easy, LAN only)

### 5.1–5.2 WG-Easy up and configured
- `stacks/vpn`: `ghcr.io/wg-easy/wg-easy:15.5.0` on `lab`, ports 51820/udp (tunnel) and 51821/tcp (UI), `NET_ADMIN` + `SYS_MODULE`, `ip_forward=1`, `INSECURE=true` (HTTP UI on the LAN), `DISABLE_IPV6=true`. No `.env`: the admin user is created in the setup wizard.
- Wizard: admin account, new setup, host `192.168.1.20`, port `51820`.
- Admin Panel → Config: client DNS `172.30.0.53` (Pi-hole's bridge leg; the macvlan leg is not reachable from the host). Allowed IPs left at `0.0.0.0/0` (full tunnel).

### 5.3–5.4 Phone client and tests
- Client `phone` created in WG-Easy (key pair generated, tunnel IP from 10.8.0.0/24), imported into the WireGuard app by QR. QR not saved or screenshotted.
- Phone on home Wi-Fi, tunnel on: handshake visible in WG-Easy.
- From the phone, `http://netbox.lab.home.arpa:8000` and `http://grafana.lab.home.arpa:3000` open: names resolve through Pi-hole (client DNS 172.30.0.53 pushed by WG-Easy), something the PC can't do without changing its DNS.
- WG-Easy's IP on `lab`: `172.30.0.6`. WG-Easy NATs clients, so Pi-hole sees queries from 172.30.0.6, not from the phone's 10.8.0.x.
- VPN slice verified end to end; DNS by name works over the tunnel. Learned and documented: tunnel/encapsulation, key pairs, AllowedIPs (route + ACL), ip_forward/NET_ADMIN, NAT vs static route, full vs split tunnel.

**Slice 5 done.**

## Slice 6: NetAlertX

### 6.1 NetAlertX up
- `stacks/netalertx`: `ghcr.io/jokob-sk/netalertx:26.11.1`, `network_mode: host`, `cap_drop: ALL` + NET_RAW/NET_ADMIN (+ entrypoint caps), `read_only: true`, tmpfs `/tmp`.
- `sudo ufw allow from 192.168.1.0/24 to any port 20211 proto tcp`: host-network ports are not Docker-published, so ufw applies.
- UI at `http://192.168.1.20:20211`: 0 devices before the first scan.

### 6.2 Manual ARP scan
- `docker exec netalertx arp-scan --interface=ens33 192.168.1.0/24`: 256 hosts in ~1.8 s, 6 replies (router + home devices). Several MACs are "locally administered" (phones using private/random Wi-Fi MACs).
- Pi-hole's macvlan address 192.168.1.53 did not answer: the host can't reach its own macvlan children (expected).
- `SCAN_SUBNETS = ['192.168.1.0/24 --interface=ens33']` set in Settings.

### 6.3 First automatic scan
- NetAlertX auto-filled `SCAN_SUBNETS` with three networks, including NetBox's internal `172.18.0.0/16` (65,536 addresses). That scan exceeded `ARPSCAN_RUN_TIMEOUT=300`, so the whole run was cancelled and no devices were saved. Fix: removed the /16, kept `192.168.1.0/24 --interface=ens33` and `172.30.0.0/24 --interface=br-lab`.
- Next scan: 13 devices. Home LAN: router, PC, phones, the VM itself (`local_MAC`, VMware OUI 00:0c:29). `lab` bridge: Pi-hole 172.30.0.53, WG-Easy 172.30.0.6 and the other containers. Plus the public IP (INTRNT plugin).
- Screenshot not committed: it shows home device names, MACs and the public IP.

**Slice 6 done.**

## Slice 7: Heimdall + Nextcloud

### 7.1 Heimdall
- `stacks/heimdall`: `lscr.io/linuxserver/heimdall:v2.8.5-ls376` on `lab`, UI on 8081, `PUID/PGID=1000` so files in the volume belong to the Linux user, not root.
- Tiles: Pi-hole, NetBox, Grafana, Uptime Kuma, NetAlertX, WireGuard (WG-Easy).
- Scope change: Nextcloud and Vaultwarden dropped (Ariel's decision). Nextcloud's lesson (app + DB on a private network) is already covered by NetBox; Vaultwarden adds little for a network role. Slice 8 is Traefik only.

**Slice 7 done.**
- Slice 8 (Traefik) skipped by Ariel's decision; moved to the README Roadmap.

## Slice 9: Lab portal

### 9.1 Portal v1: status page in our own nginx image (2026-12-11 / 12)
- `stacks/portal`: `Dockerfile` on `nginx:1.31.11-alpine` (pinned), our `nginx.conf` reverse-proxies `/kuma/` to `uptime-kuma:3001` over the `lab` network, so the browser talks to one origin (no CORS). Image `docker-network-lab/portal:1.0`, host port 8080.
- UI design: a modern NOC web-app look (a first "briefing board" direction was reviewed and replaced).
  - Result: left sidebar (Status; NOC and Topology "Soon"), LIVE pill and last sync, counts, verdict card with one notice per non-UP service (NIL NOTAMS when all up), a separate "Kuma unreachable" state, service cards with a 50-check heartbeat bar, response sparkline and 24 h uptime, Networks table, phone layout, dark default + light theme, WCAG AA contrast measured in both themes.
  - Fonts self-hosted (Overpass, Overpass Mono, `site/fonts/`), no CDN.
- Checked against local fake Kuma servers (all up / two down / Kuma unreachable / pending) through an SSH tunnel; design approved by Ariel.
- `docker compose up -d --build`: layers 1–2 (`FROM`, `COPY nginx.conf`) came from cache, only `COPY site/` was rebuilt, because Dockerfile lines go from least to most changing. Container recreated, healthy; page and fonts served on `:8080`.
- Kuma (Ariel): HTTP/DNS monitors for Pi-hole (DNS + Web), NetBox, Grafana, Prometheus, NetAlertX, WG-Easy, Heimdall, and status page `lab` (group "Services", 8 monitors), published. Before that, `/api/status-page/lab` answered 404 "Status Page Not Found" and the page showed its "status unknown" state.
- NetAlertX runs with `network_mode: host`, so Kuma (on `lab`) reaches it at `172.30.0.1:20211` through `br-lab`: `sudo ufw allow in on br-lab to any port 20211 proto tcp`. Its monitor was DOWN until then and UP since 22:34.
- **Still open in 9.1:** the `docker stop pihole` test (card and notice turn red within a minute).

### 9.2 Portal v2 skeleton: FastAPI + multi-stage image (2026-12-11)
- `stacks/portal` rewritten: `app/main.py` (FastAPI) serves `site/` as static files, `GET /api/health` → `{"ok": true}`, and proxies `GET /kuma/...` to `KUMA_URL` (3 s timeout, 502 + message if Kuma does not answer) so the v1 page works unchanged until 9.3. API docs at `/api/docs`. `nginx.conf` removed.
- `requirements.txt` pinned: `fastapi==0.167.0`, `uvicorn==0.56.0`, `httpx==0.29.0`. Code checked with `ruff` and `mypy --strict` in a throwaway container.
- `Dockerfile`, multi-stage, every line commented: stage `build` (`python:3.13.18-slim`) makes `/opt/venv` and installs the requirements; the runtime stage (same base) copies only the venv, then `app/` and `site/` (most-changing last), runs as system user `portal` (uid 10001), `EXPOSE 8000`, `HEALTHCHECK` with Python's `urllib` (slim has no curl/wget), `CMD uvicorn app.main:app`.
- `compose.yaml`: image `docker-network-lab/portal:2.0`, `8080:8000`, `KUMA_URL=http://uptime-kuma:3001`, network `lab`.
- Verified: container `healthy`; `curl :8080/api/health` → `{"ok":true}`; `docker run --rm --entrypoint id docker-network-lab/portal:2.0` → `uid=10001(portal) gid=999(portal)`; page, fonts and `/kuma/` proxy (live Kuma data) work on `:8080`.
- `docker image ls`: `portal:1.0` 102 MB (28.9 MB content, nginx on Alpine) vs `portal:2.0` 221 MB (53.1 MB content, Python on Debian slim + venv). Multi-stage keeps install leftovers out of the final image; the bigger base is the price of Python.

### 9.3 Status tab from the backend: `GET /api/status` (2026-12-11)
- Checked the live Kuma API with curl first: `/api/status-page/lab` → groups and monitors; `/api/status-page/heartbeat/lab` → up to 100 checks per monitor `{status, time, msg, ping}` + `uptimeList["<id>_24"]`. For a missing slug the status-page call is **404 "Status Page Not Found"** while the heartbeat call is **200 with empty lists**, so only the first call can tell "not found" from "no data".
- Backend-for-frontend: `app/main.py` now owns the service list (`SERVICES`, moved from the page), reads both Kuma endpoints in parallel (`asyncio.TaskGroup`, 3 s timeout each), validates them with Pydantic models, and returns one `StatusReport`: `kuma` (`ok` / `not_found` / `unreachable` / `bad_response`), `slug`, `services[]` (`id` S01–S08, `state`, `uptime_24h`, last 50 `beats`) and an `errors` list. It always answers 200, so the page keeps working when Kuma fails (fail soft).
- `KUMA_SLUG=lab` added to `compose.yaml`. The `/kuma/` proxy is removed (`/kuma/...` → 404).
- The page makes one call to `/api/status` and only draws. Distinct messages for: Kuma not reachable ("check `stacks/monitoring`"), status page `lab` not found ("Kuma answers; create and publish `lab`"), and the portal API itself not answering.
- Rebuild: everything up to `WORKDIR` from cache (venv too, `requirements.txt` unchanged); only `COPY app/` and `COPY site/` rebuilt.
- Verified on `:8080`: `kuma: ok`, 8 services UP. Two short-lived test containers from the same image on `lab`: `KUMA_SLUG=nope` → `not_found` + "HTTP 404" error, Kuma card UP, others `not_checked`; `KUMA_URL=http://no-such-kuma:3001` → `unreachable` + `ConnectError`, Kuma card DOWN. `ruff` and `mypy --strict` pass.

### 9.4 NOC tab: `GET /api/noc` (2026-12-11)
- Ariel created a Pi-hole **app password** and saved it with `read -rsp` to `stacks/portal/.env` as `PIHOLE_APP_PASSWORD` (`chmod 600`, git-ignored by `*.env`, kept out of the image by `.dockerignore`). It reaches the container only through `env_file` (`required: false`, so the portal still starts without it).
- Checked every source with curl first:
  - Prometheus: values come as strings in `[time, "value"]`; instant queries return a `vector`, `query_range` a `matrix` (61 points for 30 min at a 30 s step); cAdvisor series carry the label `name`; `up == 0` returns an empty list when all targets are up; a bad query answers 400 with `{"status": "error", "error": ...}`.
  - Pi-hole v6 (from a script that never prints the password or sid): `POST /api/auth` → `session.sid`, valid 1800 s; without a valid sid `stats/summary` answers 401; a wrong password answers 401 with `session.valid: false`. Fields used: `queries.total`, `queries.blocked`, `queries.percent_blocked` (already a percentage: 0.79 means 0.79 %), `clients.active`, `gravity.domains_being_blocked`. The test logged out (`DELETE /api/auth`) so it held no session.
- Backend split into small modules: `common.py` (3 s timeout, `SourceError`), `kuma.py`, `status.py` (service list, `/api/status`), `prometheus.py` (the spec's PromQL), `pihole.py`, `noc.py`; `main.py` only has the routes. One shared `httpx.AsyncClient` for the app's life (lifespan).
- `GET /api/noc` runs 8 Prometheus queries, the Pi-hole stats and the two Kuma calls in parallel (`asyncio.TaskGroup`), and returns `host` (CPU/RAM/disk %), `traffic` (ens33 rx/tx bit/s), `containers` (busiest first), `dns`, `down` and `errors`. A failed source leaves its section empty and is named in `errors`; the rest still shows.
- Pi-hole session: log in once, cache the sid in memory, send it as `X-FTL-SID`; on 401 log in again once; a lock lets parallel requests share one login; log out on shutdown so no session slot is left. The sid field has `repr=False`, and only HTTP codes are logged. Checked: neither the password nor the word "sid" appears in the API answer or the container log. Second call 0.02 s (no new login).
- "Down right now" = Kuma monitors whose last check is not UP (with Kuma's message) + Prometheus targets with `up == 0` (job and address).
- Page (same design as Status): NOC in the sidebar is live (no more "Soon"); CSS moved to `site/style.css`, theme/clock/refresh to `site/common.js`, the NOC view is `site/noc.html`. Sections: Down right now, Host gauges (marks at 70 % and 90 %), ens33 graph (inline SVG, no library), Pi-hole DNS, Containers. LIVE / PARTIAL / OFFLINE pill and one red note per failed source.
- Tests: live → no errors, nothing down, CPU 24.8 %, RAM 49.6 %, disk 50.5 %, 1,433 DNS queries, 16 containers. Test containers on `lab`: wrong password → `Pi-hole rejected the app password (HTTP 401)`; no password → `PIHOLE_APP_PASSWORD is not set`; wrong `PROMETHEUS_URL` → `Prometheus not reachable (ConnectError)`, Pi-hole still shown. Down-list logic fed made-up data (Kuma DOWN + PENDING, Prometheus target down). `ruff`, `mypy --strict` pass; new colours pass AA; both page scripts run in Node (`node:24-alpine`, throwaway) against live, failed-source and API-down data. Not looked at in a browser yet (no browser on the VM).
- Known limit: a value from `env_file` is visible to anyone who can run `docker inspect portal` on the host. Fine for this lab; Docker secrets would avoid it.
- **Still to verify (Ariel):** numbers match Grafana and the Pi-hole dashboard; the ens33 graph moves during a download on the VM.

### 9.5 Topology tab: `GET /api/topology` and the SVG map (2026-12-11)
- Live networks first: `lab` (bridge `br-lab`, 8 containers), `lan` (macvlan on `ens33`, ip-range `192.168.1.53/32`, Pi-hole only), `netbox_default` (bridge, 5 NetBox containers), `host` (node-exporter and netalertx, no IP of their own), `bridge` and `none` empty.
- `scripts/export-topology.sh`: `docker network inspect $(docker network ls -q)` into a temp file in `stacks/portal/data/`, `chmod 644`, then `mv` (an atomic rename on the same file system, so the portal never reads half a file). `data/` is git-ignored (`**/data/`).
- `host/portal-topology.service` (`Type=oneshot`, `User=arieloh`: the docker group is enough, no root) and `host/portal-topology.timer` (`OnBootSec=1min`, `OnUnitActiveSec=1min`). `systemd-analyze verify` clean. Ariel installed them: `sudo cp … /etc/systemd/system/`, `sudo systemctl daemon-reload`, `sudo systemctl enable --now portal-topology.timer`. Steps also in `host/setup.md` §8.
- Portal: `./data:/data:ro`. The **folder**, not the file: a single-file bind mount pins the old inode, so after the script's `mv` the container would keep seeing the old file. Write test inside the container: "Read-only file system". The root `.env` (network values only, no secrets) is now an `env_file`, so `HOST_IP`, `LAN_IF` and `LAN_GATEWAY` come from the same place as every stack.
- `app/topology.py`: reads the file (off the event loop), Kuma and `node_network_up{device="ens33"}` in parallel. It returns networks (driver, subnet, gateway, ip-range, macvlan parent, Linux bridge) with containers (IPv4, MAC, service, Kuma state), the host and its uplink state, the router IP, the file's age (`stale` after 5 min), and `missing`: services whose container is on no network (a stopped container leaves every network and would otherwise just vanish). `SERVICES` now carries each service's container name. Empty `bridge`/`none` are skipped.
- Page `site/topology.html` (same design as Status and NOC):
  - The map is our own SVG and layout code, no library: router → `docker-lab` (`ens33`) → network hubs → containers, and Pi-hole between `lan` and `lab` with a link to each.
  - Link colour comes from Kuma; not-monitored links are grey and dashed.
  - You can drag nodes, pan, zoom, use Fit view and Reset layout, move nodes with the keyboard, and hover a node for a details card (IP and MAC per network).
  - Below the map: "Not on the map" and a table with the same data.
  - The sidebar has no "Soon" left.
- Checks:
  - `ruff` and `mypy --strict` pass.
  - The page was run in jsdom with live, down, missing, stale, no-file and API-down data.
  - The label overlaps found among the long NetBox names were fixed by spacing the zig-zag more.
  - The scale is about 0.79 on a laptop canvas.
- Test: `docker run -d --name maptest --network lab nginx:1.31.11-alpine` → on the map under `lab` after 35 s with `172.30.0.9` / `c2:8b:28:38:a3:ad` (same as `docker inspect`), shown as not monitored; `docker rm -f maptest` → gone after 65 s.
- Not looked at in a browser yet (no browser on the VM).

### 9.6 Wrap-up: failure test and screenshots (2026-12-12)
- Failure test with `docker stop pihole` on all three pages:
  - Status: the Pi-hole card turned red, banner "1 service down".
  - NOC: the Pi-hole API timeout (`ConnectTimeout`) showed about a minute before Uptime Kuma marked Pi-hole down.
  - Topology: Pi-hole dropped off the map, because a stopped container leaves all its networks, and appeared under "Not on the map".
- Screenshots added: `docs/screenshots/portal-noc.png`, `portal-status-pihole-down.png`, `portal-noc-pihole-down.png`, `portal-topology.png`. README has a new "Lab portal" section.
- Startup check after host sleep: 14 containers up, `portal-topology.timer` running every minute.

## Slice 10: Security checks and publish

### 10.1 Secret scan (2026-12-12)
- `gitleaks git` over the whole history (45 commits) and `gitleaks dir` over the working tree: no leaks found.
- Manual check: no real `.env` file was ever committed (only `.env.example` files with `change-me`), the Kuma API key file is git-ignored, no WireGuard keys or client configs, screenshots show lab addresses only.

### 10.2 Image vulnerability scan with Trivy (2026-12-12)
- `aquasec/trivy:0.77.0 image --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed docker-network-lab/portal:2.0`.
- First scan: 0 CRITICAL, 14 HIGH, all with a fix available. None in the app's own packages (FastAPI, uvicorn, httpx: 0):
  - 9 in Debian packages of the base image (glibc, OpenSSL, zstd).
  - 5 in libraries that pip bundles (msgpack, setuptools, urllib3).
- Fix in the Dockerfile: `apt-get upgrade` in the runtime stage, and pip removed from the runtime image (it is only needed to build).
- Gotcha: the first try failed with `No module named pip`. `PATH` puts the venv first, so a bare `python` was the venv's Python again. Fixed with the full path `/usr/local/bin/python`.
- Rebuilt with `docker compose build --pull --no-cache`. Second scan: 0 vulnerabilities.

### 10.3 Code security audit (2026-12-12)
- Read-only audit of the whole repository with Cloudflare's open-source `security-audit` skill (unit review: 4 units, 38 files, an independent second check of every finding, a cross-unit pass and a chain step). The report stays private, outside the repo. The dependency check was skipped because Trivy already covered it (10.2).
- Result: 0 issues that block publishing. 2 primitives (critical only if chained), 2 medium, 3 low confirmed, 1 refuted.
- Fixed:
  - Uptime Kuma no longer mounts `/var/run/docker.sock`. Every monitor is HTTP or DNS, and the Docker API is root-equivalent even with `:ro`.
  - cAdvisor no longer runs with `privileged: true`. Checked: still `healthy`, and Prometheus still has `container_last_seen` for 17 named containers.
  - The ufw rules for host-network ports (9100, 9323, 20211) are now in `host/setup.md` §7a, not only in this log.
- Accepted for a LAN-only lab (no port forward), listed under Security notes in the README: the portal has no login, the WG-Easy UI is plain HTTP (`INSECURE=true`), the NetAlertX UI is open to the home LAN, and NetBox `/metrics` shares port 8000. The fix for all of them is a reverse proxy with TLS and auth (Traefik, on the Roadmap).
