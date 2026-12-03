"""Source discovery and registration (spec §07.4–7.5, §05).

- Search goes through a registered provider; results are discovery leads.
- Registering a candidate creates (or reuses) a ``sources`` row with provenance,
  marked ``metadata_available``: only metadata has been seen, not the content.
  It is never marked as evidence or as fully inspected here.
- Duplicates are detected by provider + external id, then by DOI.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy import select

from config import get_settings
from core.database import session_scope
from core.enums import AccessStatus, SourceType
from core.models import ResearchSession, SessionSource, Source
from core.access import requires
from integrations.sources.base import SearchResponse, SourceCandidate, SourceProvider
from integrations.sources.openalex import OpenAlexProvider
from repositories import audit_repository as audit
from services.research_service import NotFoundError

PROVIDER_LABELS = {"openalex": "OpenAlex"}


def get_provider(key: str = "openalex") -> SourceProvider:
    if key == "openalex":
        return OpenAlexProvider(api_key=get_settings().openalex_api_key)
    raise ValueError(f"Unknown source provider {key!r}")


@requires("research.write")
def search(query: str, provider: SourceProvider | None = None, limit: int = 10,
           published_since: date | None = None) -> SearchResponse:
    """Catalogue search. ``published_since`` limits results to works published on or after
    that date (used by the nightly Discovery agent)."""
    kwargs = {"published_since": published_since} if published_since else {}
    return (provider or get_provider()).search(query, limit=limit, **kwargs)


@dataclass(frozen=True)
class RegistrationResult:
    source_id: int
    created_source: bool
    linked: bool  # False when the source was already part of this session


def _authors_text(authors: tuple[str, ...]) -> str | None:
    if not authors:
        return None
    shown = "; ".join(authors[:10])
    return shown + (f"; and {len(authors) - 10} more" if len(authors) > 10 else "")


def _provenance(c: SourceCandidate, query: str, when: datetime) -> str:
    lines = [
        f"Discovered via {PROVIDER_LABELS.get(c.provider, c.provider)} search on "
        f"{when:%Y-%m-%d %H:%M} UTC for query: “{query}”.",
        f"{PROVIDER_LABELS.get(c.provider, c.provider)} id: {c.external_id}.",
        "Only catalogue metadata has been seen; the work itself has not been inspected.",
    ]
    if c.work_type:
        lines.append(f"Work type: {c.work_type}" + (f"; venue type: {c.venue_type}." if c.venue_type else "."))
    if c.open_access_url:
        lines.append(f"Open-access copy reported at: {c.open_access_url}")
    if c.license:
        lines.append(f"Reported licence: {c.license}.")
    if c.is_retracted:
        lines.append("WARNING: the provider reports this work as RETRACTED.")
    return "\n".join(lines)


@requires("research.write")
def register_candidate(session_id: int, candidate: SourceCandidate, query: str) -> RegistrationResult:
    """Register a catalogue result to a session (creating the source if new). Afterwards, a
    background job looks for an open-access full text and attaches it (``fulltext_service``)."""
    result = _register(session_id, candidate, query)
    if result.created_source or result.linked:
        from services import fulltext_service

        fulltext_service.request_automatically(session_id, result.source_id)
    return result


def _register(session_id: int, candidate: SourceCandidate, query: str) -> RegistrationResult:
    now = datetime.now(timezone.utc)
    with session_scope() as s:
        if s.get(ResearchSession, session_id) is None:
            raise NotFoundError(f"Research session {session_id} not found")

        source = s.scalars(
            select(Source).where(Source.provider == candidate.provider,
                                 Source.external_id == candidate.external_id)
        ).first()
        if source is None and candidate.doi:
            source = s.scalars(select(Source).where(Source.doi == candidate.doi)).first()

        created = source is None
        if created:
            source = Source(
                title=candidate.title[:500],
                author=(_authors_text(candidate.authors) or "")[:500] or None,
                publisher=(candidate.venue or "")[:500] or None,
                publication_date=candidate.publication_date or (
                    str(candidate.publication_year) if candidate.publication_year else None),
                source_type=SourceType.UNCLASSIFIED.value,  # a researcher classifies it
                source_url=candidate.landing_url,
                access_status=AccessStatus.METADATA_AVAILABLE.value,
                access_date=date.today(),
                provenance_notes=_provenance(candidate, query, now),
                provider=candidate.provider,
                external_id=candidate.external_id,
                doi=candidate.doi,
            )
            s.add(source)
            s.flush()
            audit.record(s, "source.registered", "source", source.id,
                         {"provider": candidate.provider, "external_id": candidate.external_id,
                          "doi": candidate.doi})

        existing_link = s.scalars(
            select(SessionSource).where(SessionSource.research_session_id == session_id,
                                        SessionSource.source_id == source.id)
        ).first()
        if existing_link is None:
            s.add(SessionSource(research_session_id=session_id, source_id=source.id,
                                discovery_query=query))
            audit.record(s, "source.linked_to_session", "source", source.id,
                         {"research_session_id": session_id, "query": query})
        return RegistrationResult(source.id, created, existing_link is None)


@dataclass(frozen=True)
class SessionSourceView:
    source_id: int
    title: str
    author: str | None
    publisher: str | None
    publication_date: str | None
    source_url: str | None
    doi: str | None
    access_status: str
    provider: str | None
    external_id: str | None
    discovery_query: str | None
    provenance_notes: str | None
    added_at: datetime
    fulltext_status: str | None = None   # automatic open-access full text: queued, fetched, not_available, failed
    fulltext_note: str | None = None
    fulltext_url: str | None = None


def session_sources(session_id: int) -> list[SessionSourceView]:
    with session_scope() as s:
        rows = s.execute(
            select(Source, SessionSource)
            .join(SessionSource, SessionSource.source_id == Source.id)
            .where(SessionSource.research_session_id == session_id)
            .order_by(SessionSource.created_at.desc(), SessionSource.id.desc())
        ).all()
        return [
            SessionSourceView(src.id, src.title, src.author, src.publisher, src.publication_date,
                              src.source_url, src.doi, src.access_status, src.provider,
                              src.external_id, link.discovery_query, src.provenance_notes,
                              link.created_at, src.fulltext_status, src.fulltext_note, src.fulltext_url)
            for src, link in rows
        ]


def registered_keys(session_id: int) -> set[tuple[str, str]]:
    """(provider, external_id) pairs already linked to the session, for UI state."""
    with session_scope() as s:
        rows = s.execute(
            select(Source.provider, Source.external_id)
            .join(SessionSource, SessionSource.source_id == Source.id)
            .where(SessionSource.research_session_id == session_id, Source.provider.is_not(None))
        ).all()
        return {(r.provider, r.external_id) for r in rows}
