"""Lab portal backend (backend-for-frontend): serves the pages and answers
/api/* from the lab's own services, so the browser only ever talks to this
one origin and never sees internal addresses or credentials."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from app.common import TIMEOUT
from app.kuma import read_kuma
from app.noc import NocReport, build_noc
from app.pihole import PiholeSession, session_from_env
from app.status import StatusReport, build_status
from app.topology import TopologyReport, build_topology

# SITE_DIR is the static frontend (pages, CSS, JS, fonts), copied into the
# image next to the app package.
SITE_DIR = Path(__file__).resolve().parent.parent / "site"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Open one HTTP client and one Pi-hole session for the app's whole life
    (connections and the Pi-hole login are reused), and log out on shutdown."""
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        pihole = session_from_env()
        app.state.http = client
        app.state.pihole = pihole
        yield
        await pihole.logout(client)


# app keeps the API docs under /api so "/" stays free for the static pages.
app = FastAPI(
    title="docker-lab portal",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)


def _http(request: Request) -> httpx.AsyncClient:
    """Return the shared HTTP client that lifespan created."""
    client = request.app.state.http
    assert isinstance(client, httpx.AsyncClient)
    return client


def _pihole(request: Request) -> PiholeSession:
    """Return the shared Pi-hole session that lifespan created."""
    session = request.app.state.pihole
    assert isinstance(session, PiholeSession)
    return session


@app.get("/api/health")
async def health() -> dict[str, bool]:
    """Report that the app is up; Docker's HEALTHCHECK calls this."""
    return {"ok": True}


@app.get("/api/status")
async def status(request: Request) -> StatusReport:
    """Return every lab service with its state, from Kuma's status page.

    Always answers 200: when Kuma fails, the services come back NOT_CHECKED
    and `errors` says why, so the page can show the reason and keep going.
    """
    return build_status(await read_kuma(_http(request)))


@app.get("/api/noc")
async def noc(request: Request) -> NocReport:
    """Return host load, ens33 traffic, containers, DNS stats and what is down.

    Always answers 200: a failed source leaves its section empty and is
    named in `errors`.
    """
    return await build_noc(_http(request), _pihole(request))


@app.get("/api/topology")
async def topology(request: Request) -> TopologyReport:
    """Return Docker networks with their containers (IP, MAC, Kuma state),
    the host and its uplink, from the host's topology.json.

    Always answers 200: a missing or old file is reported in `errors` and
    `stale`, so the page can warn instead of breaking.
    """
    return await build_topology(_http(request))


# Mounted last on purpose: a mount on "/" matches every path, so routes
# registered after it would never be reached.
app.mount("/", StaticFiles(directory=SITE_DIR, html=True), name="site")
