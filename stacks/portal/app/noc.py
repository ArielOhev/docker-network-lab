"""The NOC tab: host load, ens33 traffic, containers, Pi-hole DNS stats and
the "down right now" list, read from Prometheus, Pi-hole and Kuma in parallel."""

import asyncio
import time
from datetime import UTC, datetime
from enum import StrEnum, auto

import httpx
from pydantic import BaseModel

from app import prometheus as prom
from app.common import SourceError, SourceFailure, guarded, unique_errors
from app.kuma import KumaRead, read_kuma
from app.pihole import DnsStats, PiholeSession
from app.status import KUMA_STATES, State


class HostLoad(BaseModel):
    """The VM's load right now; a value is None when Prometheus had none."""

    # cpu_pct, ram_pct and disk_pct are 0..100.
    cpu_pct: float | None
    ram_pct: float | None
    disk_pct: float | None


class Traffic(BaseModel):
    """ens33 traffic for the graph: [unix time, bit/s] points, oldest first."""

    # interface is the host NIC the graph shows.
    interface: str
    # window_s and step_s say what the points cover.
    window_s: int
    step_s: int
    # rx_bps and tx_bps are received and sent bits per second.
    rx_bps: list[tuple[float, float | None]]
    tx_bps: list[tuple[float, float | None]]


class ContainerUsage(BaseModel):
    """One container's load from cAdvisor."""

    # name is the container name.
    name: str
    # cpu_pct is % of one core; above 100 means more than one core.
    cpu_pct: float | None
    # ram_bytes is memory in use, in bytes.
    ram_bytes: float | None


class DownSource(StrEnum):
    """Which system reported a problem."""

    # KUMA: an Uptime Kuma monitor whose last check is not UP.
    KUMA = auto()
    # PROMETHEUS: a scrape target with up == 0.
    PROMETHEUS = auto()


class DownItem(BaseModel):
    """One entry of "down right now"."""

    # name is the Kuma monitor name, or the Prometheus job.
    name: str
    # source says where it was seen.
    source: DownSource
    # state is down, pending or maintenance.
    state: State
    # detail is Kuma's error text or the target's address.
    detail: str


class NocReport(BaseModel):
    """The whole /api/noc answer. Sections whose source failed are None or
    empty, and `errors` says why."""

    # checked_at is when the backend read the sources (UTC).
    checked_at: datetime
    # host is CPU, RAM and disk of docker-lab.
    host: HostLoad
    # traffic is the ens33 graph, None if Prometheus failed.
    traffic: Traffic | None
    # containers are sorted by CPU, busiest first.
    containers: list[ContainerUsage]
    # dns is Pi-hole's summary, None if Pi-hole failed.
    dns: DnsStats | None
    # down is everything not UP right now, from Kuma and Prometheus.
    down: list[DownItem]
    # errors lists every failed source; empty when all went well.
    errors: list[SourceError]


def _first(result: list[prom.Sample] | SourceFailure) -> float | None:
    """Return the value of an instant query's first series, if any."""
    if isinstance(result, SourceFailure) or not result:
        return None
    return prom.number(result[0].value[1])


def _points(
    result: list[prom.Series] | SourceFailure,
) -> list[tuple[float, float | None]]:
    """Return the points of a range query's first series, if any."""
    if isinstance(result, SourceFailure) or not result:
        return []
    return [(t, prom.number(v)) for t, v in result[0].values]


def _by_name(result: list[prom.Sample] | SourceFailure) -> dict[str, float | None]:
    """Map the `name` label of each series to its value."""
    if isinstance(result, SourceFailure):
        return {}
    return {s.metric.get("name", "?"): prom.number(s.value[1]) for s in result}


def _down_from_kuma(read: KumaRead) -> list[DownItem]:
    """Kuma monitors whose last check is not UP, in status-page order."""
    items = []
    for name, monitor_id in read.monitors.items():
        beats = read.beats(monitor_id)
        if not beats or beats[-1].status == 1:
            continue
        last = beats[-1]
        items.append(
            DownItem(
                name=name,
                source=DownSource.KUMA,
                state=KUMA_STATES.get(last.status, State.UNKNOWN),
                detail=last.msg or "",
            )
        )
    return items


def _down_from_prometheus(result: list[prom.Sample] | SourceFailure) -> list[DownItem]:
    """Prometheus targets with up == 0."""
    if isinstance(result, SourceFailure):
        return []
    return [
        DownItem(
            name=s.metric.get("job", "?"),
            source=DownSource.PROMETHEUS,
            state=State.DOWN,
            detail=s.metric.get("instance", ""),
        )
        for s in result
    ]


async def build_noc(client: httpx.AsyncClient, pihole: PiholeSession) -> NocReport:
    """Read every NOC source at once, so the slowest one sets the total time
    (about 3 s at worst), and return what worked plus an errors list."""
    end = time.time()
    async with asyncio.TaskGroup() as tg:
        cpu = tg.create_task(guarded(prom.instant(client, prom.HOST_CPU)))
        ram = tg.create_task(guarded(prom.instant(client, prom.HOST_RAM)))
        disk = tg.create_task(guarded(prom.instant(client, prom.HOST_DISK)))
        rx = tg.create_task(guarded(prom.last_window(client, prom.NIC_RX, end)))
        tx = tg.create_task(guarded(prom.last_window(client, prom.NIC_TX, end)))
        c_cpu = tg.create_task(guarded(prom.instant(client, prom.CONTAINER_CPU)))
        c_ram = tg.create_task(guarded(prom.instant(client, prom.CONTAINER_RAM)))
        targets = tg.create_task(guarded(prom.instant(client, prom.TARGETS_DOWN)))
        dns = tg.create_task(guarded(pihole.stats(client)))
        kuma = tg.create_task(read_kuma(client))

    results = [t.result() for t in (cpu, ram, disk, rx, tx, c_cpu, c_ram, targets, dns)]
    errors = [r.error for r in results if isinstance(r, SourceFailure)]
    errors += kuma.result().errors

    cpu_by_name, ram_by_name = _by_name(c_cpu.result()), _by_name(c_ram.result())
    containers = [
        ContainerUsage(name=n, cpu_pct=cpu_by_name.get(n), ram_bytes=ram_by_name.get(n))
        for n in sorted(cpu_by_name.keys() | ram_by_name.keys())
    ]
    containers.sort(key=lambda c: c.cpu_pct or 0.0, reverse=True)

    rx_r, tx_r, dns_r = rx.result(), tx.result(), dns.result()
    traffic = None
    if not isinstance(rx_r, SourceFailure) and not isinstance(tx_r, SourceFailure):
        traffic = Traffic(
            interface="ens33",
            window_s=prom.TRAFFIC_WINDOW_S,
            step_s=prom.TRAFFIC_STEP_S,
            rx_bps=_points(rx_r),
            tx_bps=_points(tx_r),
        )

    return NocReport(
        checked_at=datetime.now(UTC),
        host=HostLoad(
            cpu_pct=_first(cpu.result()),
            ram_pct=_first(ram.result()),
            disk_pct=_first(disk.result()),
        ),
        traffic=traffic,
        containers=containers,
        dns=None if isinstance(dns_r, SourceFailure) else dns_r,
        down=_down_from_kuma(kuma.result()) + _down_from_prometheus(targets.result()),
        errors=unique_errors(errors),
    )
