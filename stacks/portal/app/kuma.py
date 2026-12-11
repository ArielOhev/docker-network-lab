"""Read Uptime Kuma's public status page API (two calls) into one KumaRead,
used by the Status tab and by the NOC tab's "down right now" list."""

import asyncio
import os
from dataclasses import dataclass
from enum import StrEnum, auto

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.common import SourceError

# KUMA_URL is where Uptime Kuma answers on the `lab` network. compose.yaml
# sets it; the default is the container name, so the image also runs alone.
KUMA_URL = os.environ.get("KUMA_URL", "http://uptime-kuma:3001")

# KUMA_SLUG is the Kuma status page that lists the lab's monitors.
KUMA_SLUG = os.environ.get("KUMA_SLUG", "lab")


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


@dataclass(frozen=True, slots=True)
class KumaRead:
    """Everything one read of Kuma produced, good or bad."""

    # state says how the read went.
    state: KumaState
    # monitors maps each monitor name on the status page to its id, in page order.
    monitors: dict[str, int]
    # heartbeats is None unless state is OK.
    heartbeats: KumaHeartbeats | None
    # errors explains a state other than OK.
    errors: list[SourceError]

    def beats(self, monitor_id: int) -> list[Beat]:
        """Return a monitor's recent checks, oldest first; empty if none."""
        if self.heartbeats is None:
            return []
        return self.heartbeats.beats.get(str(monitor_id), [])

    def uptime_24h(self, monitor_id: int) -> float | None:
        """Return a monitor's 24 h uptime (0..1), None when Kuma has none."""
        if self.heartbeats is None:
            return None
        return self.heartbeats.uptime.get(f"{monitor_id}_24")


async def _get[M: BaseModel](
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


async def read_kuma(client: httpx.AsyncClient) -> KumaRead:
    """Read the status page and its heartbeats in parallel. Never raises."""
    async with asyncio.TaskGroup() as tg:
        page_task = tg.create_task(
            _get(client, f"/api/status-page/{KUMA_SLUG}", KumaStatusPage)
        )
        beats_task = tg.create_task(
            _get(client, f"/api/status-page/heartbeat/{KUMA_SLUG}", KumaHeartbeats)
        )
    page, page_state, page_msg = page_task.result()
    heartbeats, beats_state, beats_msg = beats_task.result()

    # The status page call decides: only it tells "not found" from "empty".
    state = page_state if page_state is not KumaState.OK else beats_state
    # dict.fromkeys drops the duplicate when both calls failed the same way.
    errors = [
        SourceError(source="kuma", message=msg)
        for msg in dict.fromkeys((page_msg, beats_msg))
        if msg
    ]
    monitors = {m.name: m.id for g in page.groups for m in g.monitors} if page else {}
    return KumaRead(
        state=state,
        monitors=monitors,
        heartbeats=heartbeats if state is KumaState.OK else None,
        errors=errors,
    )
