"""Lab portal backend (part 9.2 skeleton): serve the status page and proxy
Uptime Kuma, so the browser only ever talks to this one origin."""

import os
from pathlib import Path

import httpx
from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

# KUMA_URL is where Uptime Kuma answers on the `lab` network. compose.yaml
# sets it; the default is the container name, so the image also runs alone.
KUMA_URL = os.environ.get("KUMA_URL", "http://uptime-kuma:3001")

# TIMEOUT bounds every outbound call (spec: 3 s), so a hung service can never
# hang the page.
TIMEOUT = httpx.Timeout(3.0)

# SITE_DIR is the static frontend (index.html, fonts), copied into the image
# next to the app package.
SITE_DIR = Path(__file__).resolve().parent.parent / "site"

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


@app.get("/kuma/{path:path}")
async def kuma_proxy(path: str) -> Response:
    """Pass the page's /kuma/... reads through to Uptime Kuma, as nginx did in
    v1, so the current page keeps working until part 9.3 adds /api/status.

    A Kuma that does not answer becomes a 502 with a short JSON message, which
    the page shows as its "Kuma not reachable" state.
    """
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            upstream = await client.get(f"{KUMA_URL}/{path}")
    except httpx.HTTPError as err:
        return JSONResponse(
            {"msg": f"Uptime Kuma not reachable ({type(err).__name__})"},
            status_code=502,
        )
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
    )


# Mounted last on purpose: a mount on "/" matches every path, so routes
# registered after it (/api, /kuma) would never be reached.
app.mount("/", StaticFiles(directory=SITE_DIR, html=True), name="site")
