"""Read Pi-hole v6 DNS stats with an app password.

The session id (sid) is a secret like the password: it is kept in memory
only, never logged and never sent to the browser.
"""

import asyncio
import logging
import os

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.common import SourceFailure

# PIHOLE_URL is Pi-hole's API on the `lab` network (its fixed lab IP).
PIHOLE_URL = os.environ.get("PIHOLE_URL", "http://172.30.0.53/api")

# logger records login failures by HTTP code only, never the password or sid.
logger = logging.getLogger(__name__)


# ---------- Pi-hole's JSON, checked against the live API with curl ----------


class _AuthSession(BaseModel):
    """`session` of POST /api/auth."""

    # valid is false when the password was wrong.
    valid: bool
    # sid is the session id; repr=False keeps it out of any printed model.
    sid: str | None = Field(default=None, repr=False)


class _Auth(BaseModel):
    """Whole POST /api/auth answer."""

    # session holds the result of the login.
    session: _AuthSession


class _Queries(BaseModel):
    """`queries` of GET /api/stats/summary (Pi-hole keeps the last 24 h)."""

    # total is all DNS queries.
    total: int
    # blocked is the queries Pi-hole blocked.
    blocked: int
    # percent_blocked is already a percentage: 0.79 means 0.79 %.
    percent_blocked: float


class _Clients(BaseModel):
    """`clients` of GET /api/stats/summary."""

    # active is clients that sent queries recently.
    active: int


class _Gravity(BaseModel):
    """`gravity` of GET /api/stats/summary."""

    # domains_being_blocked is the size of the blocklist.
    domains_being_blocked: int


class _Summary(BaseModel):
    """GET /api/stats/summary, reduced to what the NOC tab shows."""

    # queries, clients and gravity are the three blocks we read.
    queries: _Queries
    clients: _Clients
    gravity: _Gravity


class DnsStats(BaseModel):
    """What /api/noc returns for Pi-hole."""

    # total_queries, blocked and percent_blocked cover the last 24 h.
    total_queries: int
    blocked: int
    percent_blocked: float
    # active_clients is how many LAN devices use Pi-hole right now.
    active_clients: int
    # blocklist_domains is how many domains gravity blocks.
    blocklist_domains: int


class PiholeSession:
    """Logs in once and reuses the sid, as the spec asks: Pi-hole allows only
    a few sessions, so logging in on every refresh would use them up."""

    def __init__(self, password: str | None) -> None:
        """Start without a session; the first stats call logs in."""
        self._password = password
        self._sid: str | None = None
        # _lock lets only one request log in at a time.
        self._lock = asyncio.Lock()

    async def _login(self, client: httpx.AsyncClient) -> str:
        """POST the app password and return a new sid."""
        if not self._password:
            raise SourceFailure(
                "pihole", "PIHOLE_APP_PASSWORD is not set (stacks/portal/.env)"
            )
        try:
            resp = await client.post(
                f"{PIHOLE_URL}/auth", json={"password": self._password}
            )
        except httpx.TransportError as err:
            raise SourceFailure(
                "pihole", f"Pi-hole not reachable ({type(err).__name__})"
            ) from err
        if resp.status_code == 401:
            logger.warning("pihole login refused: HTTP 401")
            raise SourceFailure(
                "pihole", "Pi-hole rejected the app password (HTTP 401)"
            )
        if resp.status_code != 200:
            logger.warning("pihole login failed: HTTP %s", resp.status_code)
            raise SourceFailure(
                "pihole", f"Pi-hole login answered HTTP {resp.status_code}"
            )
        try:
            session = _Auth.model_validate_json(resp.content).session
        except ValidationError as err:
            raise SourceFailure(
                "pihole", "Pi-hole login answered in an unexpected format"
            ) from err
        if not session.valid or not session.sid:
            raise SourceFailure("pihole", "Pi-hole login gave no valid session")
        return session.sid

    async def _sid_for(self, client: httpx.AsyncClient, stale: str | None) -> str:
        """Return the cached sid, logging in if there is none or if it equals
        `stale` (the one Pi-hole just refused). The lock makes parallel
        requests share one login."""
        async with self._lock:
            if self._sid is None or self._sid == stale:
                self._sid = None
                self._sid = await self._login(client)
            return self._sid

    async def _get(
        self, client: httpx.AsyncClient, path: str, sid: str
    ) -> httpx.Response:
        """GET an API path with the sid in the X-FTL-SID header."""
        try:
            return await client.get(f"{PIHOLE_URL}{path}", headers={"X-FTL-SID": sid})
        except httpx.TransportError as err:
            raise SourceFailure(
                "pihole", f"Pi-hole not reachable ({type(err).__name__})"
            ) from err

    async def stats(self, client: httpx.AsyncClient) -> DnsStats:
        """Return Pi-hole's summary; on HTTP 401 (sid expired) log in again once."""
        sid = await self._sid_for(client, stale=None)
        resp = await self._get(client, "/stats/summary", sid)
        if resp.status_code == 401:
            sid = await self._sid_for(client, stale=sid)
            resp = await self._get(client, "/stats/summary", sid)
        if resp.status_code != 200:
            raise SourceFailure(
                "pihole", f"Pi-hole stats answered HTTP {resp.status_code}"
            )
        try:
            summary = _Summary.model_validate_json(resp.content)
        except ValidationError as err:
            raise SourceFailure(
                "pihole", "Pi-hole stats in an unexpected format"
            ) from err
        return DnsStats(
            total_queries=summary.queries.total,
            blocked=summary.queries.blocked,
            percent_blocked=summary.queries.percent_blocked,
            active_clients=summary.clients.active,
            blocklist_domains=summary.gravity.domains_being_blocked,
        )

    async def logout(self, client: httpx.AsyncClient) -> None:
        """End the session on shutdown, so it doesn't hold one of Pi-hole's
        session slots until it times out. Best effort."""
        if self._sid is None:
            return
        try:
            await client.delete(f"{PIHOLE_URL}/auth", headers={"X-FTL-SID": self._sid})
        except httpx.TransportError:
            logger.info("pihole logout skipped: not reachable")
        self._sid = None


def session_from_env() -> PiholeSession:
    """Build the session from PIHOLE_APP_PASSWORD (stacks/portal/.env)."""
    return PiholeSession(os.environ.get("PIHOLE_APP_PASSWORD"))
