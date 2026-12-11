"""Query Prometheus's HTTP API (instant and range queries) for the NOC tab."""

import math
import os

import httpx
from pydantic import BaseModel, ValidationError

from app.common import SourceFailure

# PROMETHEUS_URL is where Prometheus answers on the `lab` network.
PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090")

# ---------- PromQL from docs/portal-spec.md ----------

# HOST_CPU is busy CPU %: 100 minus the idle share, averaged over all cores.
HOST_CPU = '100 - avg(rate(node_cpu_seconds_total{mode="idle"}[1m])) * 100'
# HOST_RAM is used RAM %; "available" counts reclaimable cache as free.
HOST_RAM = "(1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) * 100"
# HOST_DISK is used % of the root file system.
HOST_DISK = (
    '(1 - node_filesystem_avail_bytes{mountpoint="/"}'
    ' / node_filesystem_size_bytes{mountpoint="/"}) * 100'
)
# NIC_RX and NIC_TX are ens33 traffic in bit/s (byte counters * 8).
NIC_RX = 'rate(node_network_receive_bytes_total{device="ens33"}[1m]) * 8'
NIC_TX = 'rate(node_network_transmit_bytes_total{device="ens33"}[1m]) * 8'
# CONTAINER_CPU is CPU % per container from cAdvisor (100 = one full core).
CONTAINER_CPU = (
    'sum by (name) (rate(container_cpu_usage_seconds_total{name!=""}[1m])) * 100'
)
# CONTAINER_RAM is memory in bytes per container from cAdvisor.
CONTAINER_RAM = 'sum by (name) (container_memory_usage_bytes{name!=""})'
# TARGETS_DOWN lists scrape targets Prometheus could not reach last time.
TARGETS_DOWN = "up == 0"

# TRAFFIC_WINDOW_S and TRAFFIC_STEP_S shape the ens33 graph: last 30 min,
# one point every 30 s (61 points).
TRAFFIC_WINDOW_S = 1800
TRAFFIC_STEP_S = 30


# ---------- Prometheus's JSON ----------


class Sample(BaseModel):
    """One series of an instant query: its labels and [time, "value"]."""

    # metric holds the labels, e.g. {"name": "grafana"}.
    metric: dict[str, str]
    # value is [unix time, value as a string]; Prometheus sends numbers as text.
    value: tuple[float, str]


class Series(BaseModel):
    """One series of a range query: its labels and a list of [time, "value"]."""

    # metric holds the labels.
    metric: dict[str, str]
    # values are [unix time, value as a string], oldest first.
    values: list[tuple[float, str]]


class _VectorData(BaseModel):
    """`data` of an instant query."""

    # result is one Sample per matching series; empty when nothing matches.
    result: list[Sample]


class _MatrixData(BaseModel):
    """`data` of a range query."""

    # result is one Series per matching series.
    result: list[Series]


class _Vector(BaseModel):
    """Whole instant-query answer."""

    # data holds the samples.
    data: _VectorData


class _Matrix(BaseModel):
    """Whole range-query answer."""

    # data holds the series.
    data: _MatrixData


def number(text: str) -> float | None:
    """Parse Prometheus's value text; NaN and Inf become None (not valid JSON)."""
    value = float(text)
    return value if math.isfinite(value) else None


async def _call[M: BaseModel](
    client: httpx.AsyncClient, path: str, params: dict[str, str], model: type[M]
) -> M:
    """GET one Prometheus endpoint, raising SourceFailure on any problem."""
    try:
        resp = await client.get(f"{PROMETHEUS_URL}{path}", params=params)
    except httpx.TransportError as err:
        raise SourceFailure(
            "prometheus", f"Prometheus not reachable ({type(err).__name__})"
        ) from err
    if resp.status_code != 200:
        # A bad query answers 400 with {"status": "error", "error": "..."}.
        try:
            reason = str(resp.json().get("error", ""))
        except ValueError:
            reason = ""
        raise SourceFailure(
            "prometheus", f"Prometheus answered HTTP {resp.status_code} {reason}"
        )
    try:
        return model.model_validate_json(resp.content)
    except ValidationError as err:
        raise SourceFailure(
            "prometheus", "Prometheus answered in an unexpected format"
        ) from err


async def instant(client: httpx.AsyncClient, query: str) -> list[Sample]:
    """Run an instant query: the value of each series right now."""
    answer = await _call(client, "/api/v1/query", {"query": query}, _Vector)
    return answer.data.result


async def last_window(
    client: httpx.AsyncClient, query: str, end: float
) -> list[Series]:
    """Run a range query over the last TRAFFIC_WINDOW_S seconds up to `end`."""
    params = {
        "query": query,
        "start": str(end - TRAFFIC_WINDOW_S),
        "end": str(end),
        "step": str(TRAFFIC_STEP_S),
    }
    answer = await _call(client, "/api/v1/query_range", params, _Matrix)
    return answer.data.result
