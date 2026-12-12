# Host setup

How the Docker host was built. Values match `.env.example`.

## 1. VM (VMware Workstation)
- New VM → Typical → "I will install the operating system later" (avoids Easy Install).
- Guest: Linux / Ubuntu 64-bit. 2 vCPU, 8 GB RAM, 40 GB disk (single file).
- Network adapter: **Bridged**, "Replicate physical network connection state".
- Virtual Network Editor → Change Settings → `VMnet0` bridged to the wired NIC
  explicitly (not Automatic).

## 2. Ubuntu Server 26.04 LTS
- Hostname `docker-lab`. OpenSSH server: yes. Featured snaps: none.
- Storage: LVM. Edit `ubuntu-lv` to use the whole volume group (the installer
  defaults to about half).

## 3. Updates
```bash
sudo apt update && sudo apt upgrade -y
```

## 4. Static IP
Copy [netplan/00-installer-config.yaml](netplan/00-installer-config.yaml) to
`/etc/netplan/`, then:
```bash
sudo chmod 600 /etc/netplan/00-installer-config.yaml
sudo netplan generate
sudo netplan apply      # SSH drops; reconnect on the new IP
```

## 5. Hardening
```bash
# /dev/shm: no exec, no setuid, no device files
echo 'tmpfs /dev/shm tmpfs defaults,noexec,nosuid,nodev 0 0' | sudo tee -a /etc/fstab
sudo systemctl daemon-reload && sudo mount -o remount /dev/shm

# Firewall: allow SSH first, then enable
sudo ufw allow OpenSSH
sudo ufw enable
```

## 6. Docker Engine
```bash
sudo apt install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

sudo tee /etc/apt/sources.list.d/docker.sources > /dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF

sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker $USER   # log out and back in
docker run --rm hello-world
```

## 7. Docker metrics (for Prometheus, Slice 4)
Copy [daemon.json](daemon.json) to `/etc/docker/daemon.json`, then
`sudo systemctl restart docker`.

### 7a. ufw rules for services on the host network
Ports that Docker publishes bypass ufw, but ports of host-network services and
of the Docker daemon do not. node-exporter (9100), the Docker metrics endpoint
(9323, bound to 0.0.0.0 in `daemon.json`) and NetAlertX (20211) stay closed to
the LAN except where opened here:
```bash
# Prometheus and Uptime Kuma on the lab bridge reach the host-side services
sudo ufw allow in on br-lab to any port 9100,9323 proto tcp
sudo ufw allow in on br-lab to any port 20211 proto tcp
# NetAlertX UI from the home LAN (narrow it to your own PC's IP if you prefer)
sudo ufw allow from 192.168.1.0/24 to any port 20211 proto tcp
sudo ufw status numbered
```

## 8. Topology export for the portal (Slice 9.5)
The portal's Topology tab reads `stacks/portal/data/topology.json`, written by
[`scripts/export-topology.sh`](../scripts/export-topology.sh) every minute by a
systemd timer. The portal has no Docker socket. The service runs as `arieloh`
(in the `docker` group), not root.
```bash
sudo cp host/portal-topology.service host/portal-topology.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now portal-topology.timer   # enable the timer, not the service
systemctl list-timers portal-topology.timer         # NEXT within a minute
journalctl -u portal-topology.service -n 5 --no-pager
```
