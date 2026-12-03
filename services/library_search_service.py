"""Unified Knowledge Library search (spec §00 5.5, Milestone 7).

Searches what is actually recorded — sources, claims, evidence, document passages,
dossiers, ideas and projects — with filters by project, research session, type,
claim status and source access status. Results carry their research context so
the user can open them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select

from core.database import session_scope
from core.models import (
    Claim,
    Document,
    DocumentChunk,
    Dossier,
    Evidence,
    Idea,
    Project,
    ResearchSession,
    SessionSource,
    Source,
)
from repositories.search_utils import match_all_terms, snippet, terms_of

KINDS = ("source", "claim", "evidence", "passage", "dossier", "idea", "project")
KIND_LABELS = {"source": "Source", "claim": "Claim", "evidence": "Evidence", "passage": "Document passage",
               "dossier": "Dossier", "idea": "Idea", "project": "Project"}
KIND_PLURALS = {"source": "Sources", "claim": "Claims", "evidence": "Evidence", "passage": "Document passages",
                "dossier": "Dossiers", "idea": "Ideas", "project": "Projects"}
PER_KIND_LIMIT = 50


@dataclass(frozen=True)
class SearchFilters:
    kinds: tuple[str, ...] = KINDS
    project_id: int | None = None
    research_session_id: int | None = None
    claim_statuses: tuple[str, ...] = ()
    access_statuses: tuple[str, ...] = ()


@dataclass(frozen=True)
class SearchHit:
    kind: str
    id: int
    title: str
    snippet: str
    research_session_id: int | None = None
    session_title: str | None = None
    badges: tuple[tuple[str, str], ...] = field(default_factory=tuple)  # (enum-ish key, value) for UI labels
    locator: str | None = None


@dataclass(frozen=True)
class SearchResults:
    query: str
    hits: tuple[SearchHit, ...]
    counts: dict[str, int]
    truncated_kinds: tuple[str, ...]

    def of(self, kind: str) -> list[SearchHit]:
        return [h for h in self.hits if h.kind == kind]


def _session_scope_ids(s, filters: SearchFilters) -> list[int] | None:
    """Session ids allowed by the project/session filters; None means unrestricted."""
    if filters.research_session_id is not None:
        return [filters.research_session_id]
    if filters.project_id is not None:
        return list(s.scalars(select(ResearchSession.id).where(ResearchSession.project_id == filters.project_id)))
    return None


def search(query: str, filters: SearchFilters | None = None) -> SearchResults:
    filters = filters or SearchFilters()
    query = (query or "").strip()
    hits: list[SearchHit] = []
    truncated: list[str] = []
    with session_scope() as s:
        session_ids = _session_scope_ids(s, filters)
        titles = dict(s.execute(select(ResearchSession.id, ResearchSession.title)).all())

        def run(kind, stmt, build):
            rows = s.execute(stmt.limit(PER_KIND_LIMIT + 1)).all()
            if len(rows) > PER_KIND_LIMIT:
                truncated.append(kind)
                rows = rows[:PER_KIND_LIMIT]
            hits.extend(build(r) for r in rows)

        if "source" in filters.kinds:
            stmt = (select(Source, SessionSource.research_session_id)
                    .join(SessionSource, SessionSource.source_id == Source.id))
            cond = match_all_terms([Source.title, Source.author, Source.publisher, Source.doi,
                                    Source.provenance_notes], query)
            if cond is not None:
                stmt = stmt.where(cond)
            if session_ids is not None:
                stmt = stmt.where(SessionSource.research_session_id.in_(session_ids))
            if filters.access_statuses:
                stmt = stmt.where(Source.access_status.in_(filters.access_statuses))
            run("source", stmt.order_by(Source.updated_at.desc()), lambda r: SearchHit(
                "source", r[0].id, r[0].title,
                snippet(" · ".join(x for x in (r[0].author, r[0].publisher, r[0].publication_date) if x), query),
                r[1], titles.get(r[1]),
                (("source_type", r[0].source_type), ("access_status", r[0].access_status))))

        if "claim" in filters.kinds:
            stmt = select(Claim)
            cond = match_all_terms([Claim.claim_text, Claim.confidence_rationale], query)
            if cond is not None:
                stmt = stmt.where(cond)
            if session_ids is not None:
                stmt = stmt.where(Claim.research_session_id.in_(session_ids))
            if filters.claim_statuses:
                stmt = stmt.where(Claim.verification_status.in_(filters.claim_statuses))
            run("claim", stmt.order_by(Claim.updated_at.desc()), lambda r: SearchHit(
                "claim", r[0].id, r[0].claim_text, snippet(r[0].confidence_rationale or "", query),
                r[0].research_session_id, titles.get(r[0].research_session_id),
                (("claim_status", r[0].verification_status), ("confidence", r[0].confidence_level),
                 ("origin", r[0].origin))))

        if "evidence" in filters.kinds:
            stmt = (select(Evidence, Source.title, SessionSource.research_session_id)
                    .join(Source, Source.id == Evidence.source_id)
                    .join(SessionSource, SessionSource.source_id == Source.id))
            cond = match_all_terms([Evidence.excerpt, Evidence.notes, Source.title], query)
            if cond is not None:
                stmt = stmt.where(cond)
            if session_ids is not None:
                stmt = stmt.where(SessionSource.research_session_id.in_(session_ids))
            run("evidence", stmt.order_by(Evidence.created_at.desc()), lambda r: SearchHit(
                "evidence", r[0].id, r[1], snippet(r[0].excerpt, query), r[2], titles.get(r[2]),
                (), f"{r[0].locator_type} {r[0].locator_value}" if r[0].locator_value else None))

        if "passage" in filters.kinds and terms_of(query):  # passages only via search (there are many)
            stmt = (select(DocumentChunk, Document.filename, Source.title, SessionSource.research_session_id)
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .join(Source, Source.id == Document.source_id)
                    .join(SessionSource, SessionSource.source_id == Source.id)
                    .where(match_all_terms([DocumentChunk.text_content], query)))
            if session_ids is not None:
                stmt = stmt.where(SessionSource.research_session_id.in_(session_ids))
            run("passage", stmt.order_by(DocumentChunk.document_id, DocumentChunk.chunk_index), lambda r: SearchHit(
                "passage", r[0].id, f"{r[2]} — {r[1]}", snippet(r[0].text_content, query), r[3], titles.get(r[3]),
                (), (f"page {r[0].page_label or r[0].page_number}" if r[0].page_number else r[0].section_reference)))

        if "dossier" in filters.kinds:
            stmt = select(Dossier)
            cond = match_all_terms([Dossier.title, Dossier.content_markdown, Dossier.change_summary], query)
            if cond is not None:
                stmt = stmt.where(cond)
            if session_ids is not None:
                stmt = stmt.where(Dossier.research_session_id.in_(session_ids))
            run("dossier", stmt.order_by(Dossier.created_at.desc()), lambda r: SearchHit(
                "dossier", r[0].id, f"{r[0].title} (v{r[0].version})",
                snippet(r[0].content_markdown, query) if terms_of(query) else (r[0].change_summary or ""),
                r[0].research_session_id, titles.get(r[0].research_session_id),
                (("dossier_status", r[0].status),)))

        if "idea" in filters.kinds:
            stmt = select(Idea)
            cond = match_all_terms([Idea.title, Idea.logline, Idea.synopsis], query)
            if cond is not None:
                stmt = stmt.where(cond)
            if filters.project_id is not None:
                stmt = stmt.where(Idea.project_id == filters.project_id)
            if filters.research_session_id is not None:
                stmt = stmt.where(Idea.research_session_id == filters.research_session_id)
            run("idea", stmt.order_by(Idea.updated_at.desc()), lambda r: SearchHit(
                "idea", r[0].id, r[0].title, snippet(r[0].logline or r[0].synopsis or "", query),
                r[0].research_session_id, titles.get(r[0].research_session_id), (("format", r[0].format),)))

        if "project" in filters.kinds and filters.research_session_id is None:
            stmt = select(Project)
            cond = match_all_terms([Project.title, Project.description], query)
            if cond is not None:
                stmt = stmt.where(cond)
            if filters.project_id is not None:
                stmt = stmt.where(Project.id == filters.project_id)
            run("project", stmt.order_by(Project.updated_at.desc()), lambda r: SearchHit(
                "project", r[0].id, r[0].title, snippet(r[0].description or "", query), None, None,
                (("project_status", r[0].status), ("format", r[0].project_type))))

    # A source linked to several sessions appears once per session; keep the first.
    seen, unique = set(), []
    for h in hits:
        key = (h.kind, h.id)
        if key not in seen:
            seen.add(key)
            unique.append(h)
    counts = {k: sum(1 for h in unique if h.kind == k) for k in KINDS}
    return SearchResults(query, tuple(unique), counts, tuple(truncated))


# --- Search by words and by meaning (AI-native Phase 6) ------------------------------------------

SEMANTIC_KINDS = ("source", "claim", "evidence", "passage")
SEMANTIC_LIMIT = 15


@dataclass(frozen=True)
class RankedHit:
    hit: SearchHit
    match: str                 # "words", "meaning" or "both"
    similarity: float | None   # cosine similarity when found by meaning


@dataclass(frozen=True)
class CombinedResults:
    query: str
    hits: tuple[RankedHit, ...]
    meaning_enabled: bool      # False: search by meaning is off or unavailable; words only


def search_combined(query: str, filters: SearchFilters | None = None) -> CombinedResults:
    """Keyword results (as ``search``), then records that match by meaning but share no words
    with the query. Keyword results that also match by meaning are marked ``both``."""
    from services import embedding_service

    filters = filters or SearchFilters()
    words = search(query, filters)
    kinds = [k for k in SEMANTIC_KINDS if k in filters.kinds]
    enabled = embedding_service.enabled()
    matches = embedding_service.nearest(query, kinds, research_session_id=filters.research_session_id,
                                        limit=SEMANTIC_LIMIT) if enabled and kinds and terms_of(query) else []
    by_key = {(m.kind, m.ref_id): m.similarity for m in matches}
    ranked = [RankedHit(h, "both" if (h.kind, h.id) in by_key else "words", by_key.get((h.kind, h.id)))
              for h in words.hits]
    shown = {(h.kind, h.id) for h in words.hits}
    extra = [m for m in matches if (m.kind, m.ref_id) not in shown]
    hits = _hits_for(extra, filters)
    ranked += [RankedHit(hits[(m.kind, m.ref_id)], "meaning", m.similarity) for m in extra if (m.kind, m.ref_id) in hits]
    return CombinedResults(query, tuple(ranked), enabled)


def _hits_for(matches, filters: SearchFilters) -> dict[tuple[str, int], SearchHit]:
    """Build search hits for records found by meaning (same shape as keyword hits)."""
    want: dict[str, list[int]] = {}
    for m in matches:
        want.setdefault(m.kind, []).append(m.ref_id)
    out: dict[tuple[str, int], SearchHit] = {}
    with session_scope() as s:
        titles = dict(s.execute(select(ResearchSession.id, ResearchSession.title)).all())
        session_ids = _session_scope_ids(s, filters)

        def first_session(source_id: int) -> int | None:
            stmt = select(SessionSource.research_session_id).where(SessionSource.source_id == source_id)
            if session_ids is not None:
                stmt = stmt.where(SessionSource.research_session_id.in_(session_ids))
            return s.scalar(stmt.order_by(SessionSource.research_session_id).limit(1))

        for src in s.scalars(select(Source).where(Source.id.in_(want.get("source", [])))):
            sid = first_session(src.id)
            out[("source", src.id)] = SearchHit(
                "source", src.id, src.title, " · ".join(x for x in (src.author, src.publisher, src.publication_date) if x),
                sid, titles.get(sid), (("source_type", src.source_type), ("access_status", src.access_status)))
        for c in s.scalars(select(Claim).where(Claim.id.in_(want.get("claim", [])))):
            out[("claim", c.id)] = SearchHit(
                "claim", c.id, c.claim_text, (c.confidence_rationale or "")[:220], c.research_session_id,
                titles.get(c.research_session_id), (("claim_status", c.verification_status),
                                                    ("confidence", c.confidence_level), ("origin", c.origin)))
        for ev, title in s.execute(select(Evidence, Source.title).join(Source, Source.id == Evidence.source_id)
                                   .where(Evidence.id.in_(want.get("evidence", [])))).all():
            sid = first_session(ev.source_id)
            out[("evidence", ev.id)] = SearchHit(
                "evidence", ev.id, title, snippet(ev.excerpt, ""), sid, titles.get(sid), (),
                f"{ev.locator_type} {ev.locator_value}" if ev.locator_value else None)
        for ch, filename, title, source_id in s.execute(
                select(DocumentChunk, Document.filename, Source.title, Source.id)
                .join(Document, Document.id == DocumentChunk.document_id).join(Source, Source.id == Document.source_id)
                .where(DocumentChunk.id.in_(want.get("passage", [])))).all():
            sid = first_session(source_id)
            out[("passage", ch.id)] = SearchHit(
                "passage", ch.id, f"{title} — {filename}", snippet(ch.text_content, ""), sid, titles.get(sid), (),
                f"page {ch.page_label or ch.page_number}" if ch.page_number else ch.section_reference)
    return out
