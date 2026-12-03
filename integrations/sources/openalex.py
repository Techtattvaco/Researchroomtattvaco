"""OpenAlex works search (https://api.openalex.org).

Verified 2026-11-27 against help.openalex.org and a live call:
- Data is CC0. No key required; keyless calls share a $0.10/day budget per IP
  (a search costs $0.001). An optional free key (OPENALEX_API_KEY) gives $1/day.
- The remaining budget is reported in ``x-ratelimit-remaining-usd``.
- Plaintext abstracts are not shipped; they are rebuilt from ``abstract_inverted_index``.
- Titles/abstracts are unsanitised upstream; the UI escapes all text.

No email or other personal data is sent.
"""

from __future__ import annotations

from datetime import date

from core.logging_config import get_logger
from integrations.sources.base import (
    CAPABILITY_SEARCH,
    HttpGet,
    ProviderRateLimitError,
    ProviderUnavailableError,
    SearchResponse,
    SourceCandidate,
    SourceProviderError,
    get_with_retries,
    requests_get,
)

log = get_logger("openalex")

BASE_URL = "https://api.openalex.org/works"
USER_AGENT = "ResearchRoom/0.4 (research discovery tool)"
MAX_PER_PAGE = 25
ABSTRACT_PREVIEW_CHARS = 600
SELECT_FIELDS = ",".join([
    "id", "doi", "display_name", "publication_year", "publication_date", "type",
    "authorships", "primary_location", "open_access", "abstract_inverted_index",
    "cited_by_count", "is_retracted", "language",
])


def reconstruct_abstract(inverted_index: dict | None, limit: int = ABSTRACT_PREVIEW_CHARS) -> str | None:
    if not inverted_index:
        return None
    positions: list[tuple[int, str]] = []
    for word, idxs in inverted_index.items():
        for i in idxs or []:
            positions.append((i, word))
    if not positions:
        return None
    text = " ".join(word for _, word in sorted(positions))
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def normalize_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    doi = doi.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.lower().startswith(prefix):
            doi = doi[len(prefix):]
    return doi.lower() or None


def normalize_work(work: dict) -> SourceCandidate | None:
    work_id = work.get("id")
    if not work_id:
        return None
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    open_access = work.get("open_access") or {}
    authors = tuple(
        name
        for a in (work.get("authorships") or [])
        if (name := (a.get("author") or {}).get("display_name") or a.get("raw_author_name"))
    )
    return SourceCandidate(
        provider="openalex",
        external_id=work_id.rsplit("/", 1)[-1],
        title=(work.get("display_name") or "").strip() or "(untitled)",
        authors=authors,
        publication_year=work.get("publication_year"),
        publication_date=work.get("publication_date"),
        venue=source.get("display_name") or location.get("raw_source_name"),
        venue_type=source.get("type"),
        work_type=work.get("type"),
        doi=normalize_doi(work.get("doi")),
        landing_url=location.get("landing_page_url") or work.get("doi") or work_id,
        open_access_url=open_access.get("oa_url"),
        is_open_access=open_access.get("is_oa"),
        abstract_preview=reconstruct_abstract(work.get("abstract_inverted_index")),
        language=work.get("language"),
        cited_by_count=work.get("cited_by_count"),
        is_retracted=bool(work.get("is_retracted")),
        license=location.get("license"),
    )


class OpenAlexProvider:
    key = "openalex"
    name = "OpenAlex"
    capabilities = frozenset({CAPABILITY_SEARCH})

    def __init__(
        self,
        api_key: str | None = None,
        *,
        http_get: HttpGet = requests_get,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        sleep=None,
    ) -> None:
        self._api_key = api_key
        self._get = http_get
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._sleep = sleep

    def search(self, query: str, limit: int = 10, published_since: date | None = None) -> SearchResponse:
        query = (query or "").strip()
        if not query:
            raise ValueError("Search query is empty")
        params = {
            "search": query,
            "per_page": max(1, min(limit, MAX_PER_PAGE)),
            "select": SELECT_FIELDS,
        }
        if published_since:
            params["filter"] = f"from_publication_date:{published_since.isoformat()}"
        if self._api_key:
            params["api_key"] = self._api_key

        kwargs = {"timeout": self._timeout, "max_retries": self._max_retries}
        if self._sleep is not None:
            kwargs["sleep"] = self._sleep
        resp = get_with_retries(self._get, BASE_URL, params, {"User-Agent": USER_AGENT}, **kwargs)

        if resp.status == 429:
            remaining = resp.headers.get("x-ratelimit-remaining-usd")
            detail = "daily budget exhausted" if remaining in ("0", "0.0") else "rate limit"
            raise ProviderRateLimitError(f"OpenAlex {detail}")
        if resp.status in (401, 403):
            raise SourceProviderError(f"OpenAlex rejected the request (HTTP {resp.status}); check OPENALEX_API_KEY")
        if resp.status >= 400 or not isinstance(resp.body, dict):
            raise ProviderUnavailableError(f"OpenAlex error: HTTP {resp.status}")

        meta = resp.body.get("meta") or {}
        results = tuple(
            c for c in (normalize_work(w) for w in resp.body.get("results") or []) if c is not None
        )
        notices = []
        if not self._api_key:
            notices.append(
                "Using OpenAlex without a key: a shared $0.10/day budget per network. "
                "A free key (OPENALEX_API_KEY) raises this to $1/day."
            )
        log.info("OpenAlex search: %d results (of %s)", len(results), meta.get("count"))
        return SearchResponse(
            query=query,
            results=results,
            total_count=meta.get("count"),
            budget_remaining_usd=_float(resp.headers.get("x-ratelimit-remaining-usd")),
            notices=tuple(notices),
        )


def _float(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None
