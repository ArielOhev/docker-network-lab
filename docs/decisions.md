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
To be filled in Slice 2.
