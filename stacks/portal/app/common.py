"""Pieces every data source shares: the timeout and how failures are reported,
so each API can return what it has plus an `errors` list (fail soft)."""

from collections.abc import Awaitable, Iterable

import httpx
from pydantic import BaseModel

# TIMEOUT bounds every outbound call (spec: 3 s), so a hung service can never
# hang the page.
TIMEOUT = httpx.Timeout(3.0)


class SourceError(BaseModel):
    """A data source that failed, so the page can name it and keep the rest."""

    # source is which backend source failed: "kuma", "prometheus" or "pihole".
    source: str
    # message is a short, human-readable reason. Never contains a secret.
    message: str


class SourceFailure(Exception):
    """Raised inside a source module when its call fails; carries the
    SourceError the API reports, so the route doesn't need to know why."""

    def __init__(self, source: str, message: str) -> None:
        """Keep the report next to the exception."""
        super().__init__(f"{source}: {message}")
        self.error = SourceError(source=source, message=message)


async def guarded[T](call: Awaitable[T]) -> T | SourceFailure:
    """Await one source call and hand back its failure instead of raising it,
    so one failed source can't cancel the others in the same TaskGroup."""
    try:
        return await call
    except SourceFailure as failure:
        return failure


def unique_errors(errors: Iterable[SourceError]) -> list[SourceError]:
    """Drop repeats, e.g. eight Prometheus queries failing for the same reason."""
    seen: dict[tuple[str, str], SourceError] = {}
    for err in errors:
        seen.setdefault((err.source, err.message), err)
    return list(seen.values())
