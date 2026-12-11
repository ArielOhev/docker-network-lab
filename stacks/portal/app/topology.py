"""The Topology tab: Docker networks and their containers from the host's
topology.json, coloured with Kuma states and the ens33 link state.

The portal has no Docker socket. A systemd timer on the host runs
scripts/export-topology.sh every minute, and the portal reads the one file it
writes through a read-only bind mount.
"""

import asyncio
import ipaddress
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import BaseModel, Field, ValidationError

from app import prometheus as prom
from app.common import SourceError, SourceFailure, guarded, unique_errors
from app.kuma import read_kuma
from app.status import SERVICES, State, service_state

# TOPOLOGY_FILE is the host script's output, mounted read-only.
TOPOLOGY_FILE = Path(os.environ.get("TOPOLOGY_FILE", "/data/topology.json"))

# STALE_AFTER_S: the timer writes every minute, so 5 minutes means it stopped.
STALE_AFTER_S = 300

# HOST_NAME, HOST_IP, LAN_IF and LAN_GATEWAY describe the host and its
# uplink; compose.yaml passes them from the root .env (network values live
# there for every stack).
HOST_NAME = os.environ.get("HOST_NAME", "docker-lab")
HOST_IP = os.environ.get("HOST_IP", "192.168.1.20")
LAN_IF = os.environ.get("LAN_IF", "ens33")
LAN_GATEWAY = os.environ.get("LAN_GATEWAY", "192.168.1.1")

# DEFAULT_NETWORKS are Docker's built-in networks, hidden when nothing uses them.
DEFAULT_NETWORKS = {"bridge", "host", "none"}

# DRIVER_ORDER puts the networks in a row the way traffic flows: the LAN-side
# macvlan first, then bridges (lab before the others), then the host network.
DRIVER_ORDER = {"macvlan": 0, "ipvlan": 0, "bridge": 1, "host": 2}


# ---------- `docker network inspect` JSON, reduced to what the map uses ----------


class _IpamConfig(BaseModel):
    """One address block of a network."""

    # subnet, gateway and ip_range are empty for host and none.
    subnet: str | None = Field(default=None, alias="Subnet")
    gateway: str | None = Field(default=None, alias="Gateway")
    ip_range: str | None = Field(default=None, alias="IPRange")


class _Ipam(BaseModel):
    """IP address management of a network."""

    # config is null for some built-in networks.
    config: list[_IpamConfig] | None = Field(default=None, alias="Config")


class _Endpoint(BaseModel):
    """One container attached to a network."""

    # name is the container name.
    name: str = Field(alias="Name")
    # ipv4 is "172.30.0.2/24"; empty on the host network.
    ipv4: str = Field(default="", alias="IPv4Address")
    # mac is empty on the host network.
    mac: str = Field(default="", alias="MacAddress")


class _Network(BaseModel):
    """One Docker network."""

    # name and driver identify it.
    name: str = Field(alias="Name")
    driver: str = Field(alias="Driver")
    # ipam holds the subnet.
    ipam: _Ipam = Field(default_factory=_Ipam, alias="IPAM")
    # options hold the macvlan parent and the Linux bridge name.
    options: dict[str, str] = Field(default_factory=dict, alias="Options")
    # containers maps container id to its endpoint; null or {} when empty.
    containers: dict[str, _Endpoint] | None = Field(default=None, alias="Containers")


# ---------- What /api/topology returns ----------


class MapContainer(BaseModel):
    """A container node."""

    # name is the container name.
    name: str
    # ipv4 is the address without the prefix length; None on the host network.
    ipv4: str | None
    # mac is the endpoint's MAC address; None on the host network.
    mac: str | None
    # service is the lab service it runs, None when Kuma doesn't watch it.
    service: str | None
    # state is the service's Kuma state; UNKNOWN when not monitored.
    state: State


class MapNetwork(BaseModel):
    """A network hub and its containers."""

    # name and driver identify it.
    name: str
    driver: str
    # subnet, gateway and ip_range come from IPAM; None for host.
    subnet: str | None
    gateway: str | None
    ip_range: str | None
    # parent is the macvlan's host NIC; bridge is the Linux bridge name.
    parent: str | None
    bridge: str | None
    # containers are sorted by IP address.
    containers: list[MapContainer]


class MapHost(BaseModel):
    """The Docker host and its uplink."""

    # name, ip and nic describe docker-lab.
    name: str
    ip: str
    nic: str
    # uplink is the NIC's link state from node-exporter (node_network_up).
    uplink: State


class MissingService(BaseModel):
    """A lab service whose container is on no network (stopped or removed)."""

    # name is the service, container its container name.
    name: str
    container: str
    # state is what Kuma says about it.
    state: State


class TopologyReport(BaseModel):
    """The whole /api/topology answer."""

    # checked_at is when the backend answered (UTC).
    checked_at: datetime
    # written_at is when the host script wrote topology.json; None if missing.
    written_at: datetime | None
    # age_s is the file's age in seconds; stale means older than STALE_AFTER_S.
    age_s: float | None
    stale: bool
    # router is the LAN gateway the host uplinks to.
    router_ip: str
    # host is docker-lab.
    host: MapHost
    # networks are the hubs, in DRIVER_ORDER.
    networks: list[MapNetwork]
    # missing lists services that are not attached to any network.
    missing: list[MissingService]
    # errors lists every failed source; empty when all went well.
    errors: list[SourceError]


def _ip_key(ip: str | None) -> tuple[int, int]:
    """Sort key: containers by address, host-network ones (no IP) last."""
    if not ip:
        return (1, 0)
    return (0, int(ipaddress.ip_address(ip)))


def _read_file() -> tuple[list[_Network], float]:
    """Read and validate topology.json; return its networks and mtime."""
    try:
        raw = TOPOLOGY_FILE.read_bytes()
        mtime = TOPOLOGY_FILE.stat().st_mtime
    except FileNotFoundError as err:
        raise SourceFailure(
            "topology",
            f"{TOPOLOGY_FILE} not found: is portal-topology.timer running on the host?",
        ) from err
    except OSError as err:
        raise SourceFailure(
            "topology", f"cannot read {TOPOLOGY_FILE} ({type(err).__name__})"
        ) from err
    try:
        networks = [_Network.model_validate(n) for n in _parse_list(raw)]
    except (ValueError, ValidationError) as err:
        raise SourceFailure(
            "topology", f"{TOPOLOGY_FILE} is not docker network inspect output"
        ) from err
    return networks, mtime


def _parse_list(raw: bytes) -> list[object]:
    """Parse the file's JSON array (docker network inspect prints a list)."""
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("expected a JSON list")
    return data


async def _read_topology() -> tuple[list[_Network], float]:
    """Read the file off the event loop (disk I/O blocks)."""
    return await asyncio.to_thread(_read_file)


def _uplink_state(result: list[prom.Sample] | SourceFailure) -> State:
    """node_network_up: 1 up, 0 down; no answer means unknown."""
    if isinstance(result, SourceFailure) or not result:
        return State.UNKNOWN
    return State.UP if prom.number(result[0].value[1]) == 1 else State.DOWN


async def build_topology(client: httpx.AsyncClient) -> TopologyReport:
    """Read the file, Kuma and the uplink state in parallel and join them."""
    uplink_query = f'node_network_up{{device="{LAN_IF}"}}'
    async with asyncio.TaskGroup() as tg:
        file_task = tg.create_task(guarded(_read_topology()))
        kuma_task = tg.create_task(read_kuma(client))
        uplink_task = tg.create_task(guarded(prom.instant(client, uplink_query)))
    file_r, kuma, uplink_r = (
        file_task.result(),
        kuma_task.result(),
        uplink_task.result(),
    )

    errors = list(kuma.errors)
    if isinstance(uplink_r, SourceFailure):
        errors.append(uplink_r.error)

    by_container = {svc.container: svc for svc in SERVICES}
    networks: list[MapNetwork] = []
    seen: set[str] = set()
    written_at, age = None, None
    if isinstance(file_r, SourceFailure):
        errors.append(file_r.error)
    else:
        raw_networks, mtime = file_r
        written_at = datetime.fromtimestamp(mtime, UTC)
        age = max(0.0, time.time() - mtime)
        for net in raw_networks:
            endpoints = list((net.containers or {}).values())
            if net.name in DEFAULT_NETWORKS and not endpoints:
                continue
            cfg = (net.ipam.config or [_IpamConfig()])[0]
            containers = []
            for ep in endpoints:
                seen.add(ep.name)
                svc = by_container.get(ep.name)
                ip = ep.ipv4.split("/")[0] or None
                containers.append(
                    MapContainer(
                        name=ep.name,
                        ipv4=ip,
                        mac=ep.mac or None,
                        service=svc.name if svc else None,
                        state=service_state(svc, kuma) if svc else State.UNKNOWN,
                    )
                )
            containers.sort(key=lambda c: _ip_key(c.ipv4))
            networks.append(
                MapNetwork(
                    name=net.name,
                    driver=net.driver,
                    subnet=cfg.subnet,
                    gateway=cfg.gateway,
                    ip_range=cfg.ip_range,
                    parent=net.options.get("parent"),
                    bridge=net.options.get("com.docker.network.bridge.name"),
                    containers=containers,
                )
            )
        networks.sort(
            key=lambda n: (DRIVER_ORDER.get(n.driver, 3), n.name != "lab", n.name)
        )

    # A stopped container leaves every network, so it would silently vanish
    # from the map: list such services instead (only when the file was read).
    missing = (
        [
            MissingService(
                name=s.name, container=s.container, state=service_state(s, kuma)
            )
            for s in SERVICES
            if s.container not in seen
        ]
        if written_at
        else []
    )

    return TopologyReport(
        checked_at=datetime.now(UTC),
        written_at=written_at,
        age_s=age,
        stale=age is not None and age > STALE_AFTER_S,
        router_ip=LAN_GATEWAY,
        host=MapHost(
            name=HOST_NAME, ip=HOST_IP, nic=LAN_IF, uplink=_uplink_state(uplink_r)
        ),
        networks=networks,
        missing=missing,
        errors=unique_errors(errors),
    )
