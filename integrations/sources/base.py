"""Common interface for source providers (spec §08.7).

A provider declares only capabilities that are implemented *and* tested.
Search results are discovery leads: metadata about a work, never evidence.
"""

from __future__ import annotations

import time
from datetime import date
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import requests

from core.exceptions import ResearchRoomError

CAPABILITY_SEARCH = "search"


class SourceProviderError(ResearchRoomError):
    user_message = "The source provider could not complete the request."


class ProviderRateLimitError(SourceProviderError):
    user_message = "The source provider's rate limit or daily budget was reached. Try again later."


class ProviderUnavailableError(SourceProviderError):
    user_message = "The source provider is unreachable or returned an error."


@dataclass(frozen=True)
class SourceCandidate:
    """A normalised search result, before registration."""

    provider: str
    external_id: str
    title: str
    authors: tuple[str, ...] = ()
    publication_year: int | None = None
    publication_date: str | None = None
    venue: str | None = None
    venue_type: str | None = None
    work_type: str | None = None
    doi: str | None = None
    landing_url: str | None = None
    open_access_url: str | None = None
    is_open_access: bool | None = None
    abstract_preview: str | None = None
    language: str | None = None
    cited_by_count: int | None = None
    is_retracted: bool = False
    license: str | None = None


@dataclass(frozen=True)
class SearchResponse:
    query: str
    results: tuple[SourceCandidate, ...]
    total_count: int | None = None
    budget_remaining_usd: float | None = None
    notices: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: Any


HttpGet = Callable[[str, dict, dict, float], HttpResponse]


def requests_get(url: str, params: dict, headers: dict, timeout: float) -> HttpResponse:
    """Default transport. Raises ProviderUnavailableError on network failure."""
    try:
        resp = requests.get(url, params=params, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        raise ProviderUnavailableError(f"Network error: {exc.__class__.__name__}") from exc
    try:
        body = resp.json()
    except ValueError:
        body = None
    return HttpResponse(resp.status_code, {k.lower(): v for k, v in resp.headers.items()}, body)


def get_with_retries(
    get: HttpGet,
    url: str,
    params: dict,
    headers: dict,
    *,
    timeout: float,
    max_retries: int = 2,
    sleep: Callable[[float], None] = time.sleep,
    max_wait: float = 5.0,
) -> HttpResponse:
    """GET with backoff on 429/5xx, honouring Retry-After (capped)."""
    attempt = 0
    while True:
        resp = get(url, params, headers, timeout)
        retryable = resp.status == 429 or resp.status >= 500
        if not retryable or attempt >= max_retries:
            return resp
        retry_after = resp.headers.get("retry-after")
        try:
            wait = float(retry_after) if retry_after is not None else 0.5 * (2**attempt)
        except ValueError:
            wait = 0.5 * (2**attempt)
        sleep(min(max(wait, 0.0), max_wait))
        attempt += 1


class SourceProvider(Protocol):
    key: str
    name: str
    capabilities: frozenset[str]

    def search(self, query: str, limit: int = 10, published_since: "date | None" = None) -> SearchResponse: ...
