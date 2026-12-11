"""Lab portal backend (backend-for-frontend): serves the status page and
answers /api/* from the lab's own services, so the browser only ever talks to
this one origin and never sees internal addresses or credentials."""

import asyncio
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum, auto
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

# KUMA_URL is where Uptime Kuma answers on the `lab` network. compose.yaml
# sets it; the default is the container name, so the image also runs alone.
KUMA_URL = os.environ.get("KUMA_URL", "http://uptime-kuma:3001")

# KUMA_SLUG is the Kuma status page that lists the lab's monitors.
KUMA_SLUG = os.environ.get("KUMA_SLUG", "lab")

# TIMEOUT bounds every outbound call (spec: 3 s), so a hung service can never
# hang the page.
TIMEOUT = httpx.Timeout(3.0)

# BEATS is how many recent checks each service carries: enough for the
# heartbeat bar and the response sparkline, small enough to keep the JSON light.
BEATS = 50

# SITE_DIR is the static frontend (index.html, fonts), copied into the image
# next to the app package.
SITE_DIR = Path(__file__).resolve().parent.parent / "site"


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


# SERVICES is every service in the lab, in display order. The order gives the
# fixed numbers S01, S02, ... so adding a service is one line at the end.
SERVICES: tuple[Service, ...] = (
    Service("Pi-hole", "DNS + ad blocking", "http://192.168.1.53/admin", "Pi-hole DNS"),
    Service(
        "NetBox", "IPAM / DCIM source of truth", "http://192.168.1.20:8000", "NetBox"
    ),
    Service("Grafana", "Dashboards", "http://192.168.1.20:3000", "Grafana"),
    Service("Prometheus", "Metrics database", "http://192.168.1.20:9090", "Prometheus"),
    Service("Uptime Kuma", "Availability checks", "http://192.168.1.20:3001", None),
    Service(
        "NetAlertX", "ARP device discovery", "http://192.168.1.20:20211", "NetAlertX"
    ),
    Service("WG-Easy", "WireGuard VPN", "http://192.168.1.20:51821", "WG-Easy"),
    Service("Heimdall", "Start page", "http://192.168.1.20:8081", "Heimdall"),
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


class KumaState(StrEnum):
    """How the read of Uptime Kuma went; the page picks its message from this."""

    # OK: the status page and heartbeats were read.
    OK = auto()
    # NOT_FOUND: Kuma answered 404, it has no published status page KUMA_SLUG.
    NOT_FOUND = auto()
    # UNREACHABLE: no answer at all (connection refused, DNS, timeout).
    UNREACHABLE = auto()
    # BAD_RESPONSE: Kuma answered, but not with the JSON we expect.
    BAD_RESPONSE = auto()


# ---------- Kuma's JSON, validated: a surprise becomes an error, not a crash ----------


class KumaMonitor(BaseModel):
    """One monitor as listed on a Kuma status page."""

    # id keys the heartbeat and uptime lists.
    id: int
    # name is what SERVICES matches on.
    name: str


class KumaGroup(BaseModel):
    """One group of monitors on a Kuma status page."""

    # monitors are the monitors in the group.
    monitors: list[KumaMonitor] = Field(alias="monitorList")


class KumaStatusPage(BaseModel):
    """Kuma's /api/status-page/<slug> answer, reduced to what we use."""

    # groups hold every monitor on the page.
    groups: list[KumaGroup] = Field(alias="publicGroupList")


class Beat(BaseModel):
    """One check result, in Kuma's format; also sent to the page as is."""

    # status is Kuma's code: 0 down, 1 up, 2 pending, 3 maintenance.
    status: int
    # time is Kuma's timestamp of the check.
    time: str
    # msg is Kuma's error text for failed checks, empty when fine.
    msg: str | None = None
    # ping is the response time in ms, None when the check failed.
    ping: float | None = None


class KumaHeartbeats(BaseModel):
    """Kuma's /api/status-page/heartbeat/<slug> answer."""

    # beats maps a monitor id (as a string) to its recent checks, oldest first.
    beats: dict[str, list[Beat]] = Field(alias="heartbeatList")
    # uptime maps "<id>_24" to the 24 h uptime as a 0..1 fraction.
    uptime: dict[str, float] = Field(alias="uptimeList")


# ---------- What /api/status returns ----------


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


class SourceError(BaseModel):
    """A data source that failed, so the page can name it and keep the rest."""

    # source is which backend source failed, e.g. "kuma".
    source: str
    # message is a short, human-readable reason.
    message: str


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


async def _kuma_get[M: BaseModel](
    client: httpx.AsyncClient, path: str, model: type[M]
) -> tuple[M | None, KumaState, str]:
    """GET one Kuma endpoint and validate it into `model`.

    Never raises: it returns (data, OK, "") or (None, reason, message), so
    one failed call can't cancel the other one running next to it.
    """
    try:
        resp = await client.get(f"{KUMA_URL}{path}")
    except httpx.TransportError as err:  # refused, DNS failure, timeout
        return (
            None,
            KumaState.UNREACHABLE,
            f"Uptime Kuma not reachable ({type(err).__name__})",
        )
    if resp.status_code == 404:
        return (
            None,
            KumaState.NOT_FOUND,
            f'Uptime Kuma has no published status page "{KUMA_SLUG}" (HTTP 404)',
        )
    if resp.status_code != 200:
        return (
            None,
            KumaState.BAD_RESPONSE,
            f"Uptime Kuma answered HTTP {resp.status_code}",
        )
    try:
        return model.model_validate_json(resp.content), KumaState.OK, ""
    except ValidationError:
        return (
            None,
            KumaState.BAD_RESPONSE,
            "Uptime Kuma answered in an unexpected format",
        )


def _service_state(
    svc: Service,
    kuma: KumaState,
    monitor_ids: dict[str, int],
    heartbeats: KumaHeartbeats | None,
) -> tuple[State, float | None, list[Beat]]:
    """Return one service's state, 24 h uptime and recent checks."""
    if svc.monitor is None:
        # Uptime Kuma itself: up if it answered anything, even a 404.
        state = State.DOWN if kuma is KumaState.UNREACHABLE else State.UP
        return state, None, []
    if kuma is not KumaState.OK or heartbeats is None:
        return State.NOT_CHECKED, None, []
    monitor_id = monitor_ids.get(svc.monitor)
    if monitor_id is None:
        return State.NO_DATA, None, []
    beats = heartbeats.beats.get(str(monitor_id), [])[-BEATS:]
    uptime = heartbeats.uptime.get(f"{monitor_id}_24")
    if not beats:
        return State.UNKNOWN, uptime, []
    return KUMA_STATES.get(beats[-1].status, State.UNKNOWN), uptime, beats


# app keeps the API docs under /api so "/" stays free for the static page.
app = FastAPI(
    title="docker-lab portal",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)


@app.get("/api/health")
async def health() -> dict[str, bool]:
    """Report that the app is up; Docker's HEALTHCHECK calls this."""
    return {"ok": True}


@app.get("/api/status")
async def status() -> StatusReport:
    """Return every lab service with its state, from Kuma's status page.

    Always answers 200: when Kuma fails, the services come back NOT_CHECKED
    and `errors` says why, so the page can show the reason and keep going.
    """
    async with httpx.AsyncClient(timeout=TIMEOUT) as client, asyncio.TaskGroup() as tg:
        page_task = tg.create_task(
            _kuma_get(client, f"/api/status-page/{KUMA_SLUG}", KumaStatusPage)
        )
        beats_task = tg.create_task(
            _kuma_get(client, f"/api/status-page/heartbeat/{KUMA_SLUG}", KumaHeartbeats)
        )
    page, page_state, page_msg = page_task.result()
    heartbeats, beats_state, beats_msg = beats_task.result()

    # The status page call decides: only it tells "not found" from "empty".
    kuma = page_state if page_state is not KumaState.OK else beats_state
    # dict.fromkeys drops the duplicate when both calls failed the same way.
    errors = [
        SourceError(source="kuma", message=msg)
        for msg in dict.fromkeys((page_msg, beats_msg))
        if msg
    ]
    monitor_ids = (
        {m.name: m.id for g in page.groups for m in g.monitors} if page else {}
    )

    services = []
    for i, svc in enumerate(SERVICES):
        state, uptime, beats = _service_state(svc, kuma, monitor_ids, heartbeats)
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
        kuma=kuma,
        slug=KUMA_SLUG,
        services=services,
        errors=errors,
    )


# Mounted last on purpose: a mount on "/" matches every path, so routes
# registered after it would never be reached.
app.mount("/", StaticFiles(directory=SITE_DIR, html=True), name="site")
