"""The Status tab: the lab's service list and each service's state from Kuma."""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum, auto

from pydantic import BaseModel

from app.common import SourceError
from app.kuma import KUMA_SLUG, Beat, KumaRead, KumaState

# BEATS is how many recent checks each service carries: enough for the
# heartbeat bar and the response sparkline, small enough to keep the JSON light.
BEATS = 50


@dataclass(frozen=True, slots=True)
class Service:
    """One lab service on the Status page; immutable because it is config."""

    # name is what the page shows.
    name: str
    # desc is the one-line purpose under the name.
    desc: str
    # url is where the card links to from the LAN.
    url: str
    # monitor is the monitor's name in Uptime Kuma. None means "Uptime Kuma
    # itself", whose state is simply whether it answered.
    monitor: str | None
    # container is the Docker container name, so the map can colour its node.
    container: str


# SERVICES is every service in the lab, in display order. The order gives the
# fixed numbers S01, S02, ... so adding a service is one line at the end.
SERVICES: tuple[Service, ...] = (
    Service(
        "Pi-hole",
        "DNS + ad blocking",
        "http://192.168.1.53/admin",
        "Pi-hole DNS",
        "pihole",
    ),
    Service(
        "NetBox",
        "IPAM / DCIM source of truth",
        "http://192.168.1.20:8000",
        "NetBox",
        "netbox-netbox-1",
    ),
    Service("Grafana", "Dashboards", "http://192.168.1.20:3000", "Grafana", "grafana"),
    Service(
        "Prometheus",
        "Metrics database",
        "http://192.168.1.20:9090",
        "Prometheus",
        "prometheus",
    ),
    Service(
        "Uptime Kuma",
        "Availability checks",
        "http://192.168.1.20:3001",
        None,
        "uptime-kuma",
    ),
    Service(
        "NetAlertX",
        "ARP device discovery",
        "http://192.168.1.20:20211",
        "NetAlertX",
        "netalertx",
    ),
    Service(
        "WG-Easy", "WireGuard VPN", "http://192.168.1.20:51821", "WG-Easy", "wg-easy"
    ),
    Service(
        "Heimdall", "Start page", "http://192.168.1.20:8081", "Heimdall", "heimdall"
    ),
)


class State(StrEnum):
    """A service's state as the page shows it, sent as a lowercase string."""

    # UP: the last check passed.
    UP = auto()
    # DOWN: the last check failed.
    DOWN = auto()
    # PENDING: Kuma is retrying after a failure.
    PENDING = auto()
    # MAINTENANCE: a Kuma maintenance window covers the monitor.
    MAINTENANCE = auto()
    # NO_DATA: the monitor is not on the status page.
    NO_DATA = auto()
    # UNKNOWN: the monitor is listed but has no usable check yet.
    UNKNOWN = auto()
    # NOT_CHECKED: Kuma could not be read, so nothing is known.
    NOT_CHECKED = auto()


# KUMA_STATES maps Kuma's numeric heartbeat status to our State.
KUMA_STATES: dict[int, State] = {
    0: State.DOWN,
    1: State.UP,
    2: State.PENDING,
    3: State.MAINTENANCE,
}


class ServiceStatus(BaseModel):
    """One service, ready to draw: the page needs no Kuma knowledge."""

    # id is the fixed number S01..S08 from the order of SERVICES.
    id: str
    # name, desc and url come from SERVICES.
    name: str
    desc: str
    url: str
    # address is the url without the scheme, for display.
    address: str
    # monitor is the Kuma monitor name, None for Uptime Kuma itself.
    monitor: str | None
    # state is the current state.
    state: State
    # uptime_24h is a 0..1 fraction, None when Kuma has none.
    uptime_24h: float | None
    # beats are the last BEATS checks, oldest first.
    beats: list[Beat]


class StatusReport(BaseModel):
    """The whole /api/status answer."""

    # checked_at is when the backend read Kuma (UTC).
    checked_at: datetime
    # kuma says how reading Kuma went.
    kuma: KumaState
    # slug is the Kuma status page that was read.
    slug: str
    # services are all of SERVICES, in order, with their state.
    services: list[ServiceStatus]
    # errors lists every failed source; empty when all went well.
    errors: list[SourceError]


def _service_state(
    svc: Service, read: KumaRead
) -> tuple[State, float | None, list[Beat]]:
    """Return one service's state, 24 h uptime and recent checks."""
    if svc.monitor is None:
        # Uptime Kuma itself: up if it answered anything, even a 404.
        state = State.DOWN if read.state is KumaState.UNREACHABLE else State.UP
        return state, None, []
    if read.state is not KumaState.OK:
        return State.NOT_CHECKED, None, []
    monitor_id = read.monitors.get(svc.monitor)
    if monitor_id is None:
        return State.NO_DATA, None, []
    beats = read.beats(monitor_id)[-BEATS:]
    uptime = read.uptime_24h(monitor_id)
    if not beats:
        return State.UNKNOWN, uptime, []
    return KUMA_STATES.get(beats[-1].status, State.UNKNOWN), uptime, beats


def service_state(svc: Service, read: KumaRead) -> State:
    """Return one service's current state from a Kuma read."""
    return _service_state(svc, read)[0]


def build_status(read: KumaRead) -> StatusReport:
    """Turn one Kuma read into the Status tab's answer, one entry per service."""
    services = []
    for i, svc in enumerate(SERVICES):
        state, uptime, beats = _service_state(svc, read)
        services.append(
            ServiceStatus(
                id=f"S{i + 1:02d}",
                name=svc.name,
                desc=svc.desc,
                url=svc.url,
                address=svc.url.removeprefix("http://").removeprefix("https://"),
                monitor=svc.monitor,
                state=state,
                uptime_24h=uptime,
                beats=beats,
            )
        )
    return StatusReport(
        checked_at=datetime.now(UTC),
        kuma=read.state,
        slug=KUMA_SLUG,
        services=services,
        errors=read.errors,
    )
