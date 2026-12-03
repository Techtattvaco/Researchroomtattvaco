"""Search by meaning (AI-native Phase 6).

Every evidence record, claim, document passage and source gets a vector (``embeddings``) that
captures its meaning, from Supabase's built-in ``gte-small`` model. A question is embedded the
same way, and the closest records are the ones that mean something similar, even with no words
in common ("ships departed" finds "vessels sailed").

- **Indexing** (``index_pending``) embeds only records that are new or whose text changed (by a
  hash of the embedded text) and drops vectors of deleted records. It runs as a background job,
  queued by the worker every few minutes when there is something to do.
- **Search** (``nearest``) runs in PostgreSQL with pgvector (cosine distance, HNSW index) or, on
  SQLite (tests, local development), in Python.
- **Keyword search always still works.** When search by meaning is off, not yet indexed, or the
  embedding service fails, ``nearest`` returns nothing and callers use keyword results alone.

The vectors are derived data: deleting them loses nothing; the next index run rebuilds them.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import delete, func, select, text

from core.database import session_scope
from core.logging_config import get_logger
from core.models import Claim, Document, DocumentChunk, Embedding, Evidence, SessionSource, Source
from integrations import embeddings as provider
from integrations.embeddings import EmbeddingClient, EmbeddingError

log = get_logger("embeddings")

KINDS = ("evidence", "claim", "passage", "source")
INDEX_BATCH = 64            # records embedded per index run step
MAX_TEXT_CHARS = 2000       # gte-small truncates at 512 tokens anyway
# Cosine similarity a match must reach to count. gte-small scores unrelated English text around
# 0.70-0.75 and close paraphrases above 0.85; calibrated live (docs/AI_NATIVE_PHASE_6.md).
MIN_SIMILARITY = 0.80

_client_override: EmbeddingClient | None = None


def set_client(client: EmbeddingClient | None) -> None:
    """Use this client instead of the configured one (tests, scripts)."""
    global _client_override
    _client_override = client


def client() -> EmbeddingClient | None:
    return _client_override or provider.build_client()


def enabled() -> bool:
    return client() is not None


# --- What gets embedded --------------------------------------------------------------------------


def _clean(*parts: str | None) -> str:
    return " ".join(" ".join(p.split()) for p in parts if p and p.strip())[:MAX_TEXT_CHARS]


def _records(kind: str) -> list[tuple[int, int | None, str]]:
    """(id, research_session_id or None, text) for every record of ``kind``."""
    with session_scope() as s:
        if kind == "evidence":
            rows = s.execute(select(Evidence.id, Evidence.captured_in_session_id, Evidence.excerpt, Evidence.notes,
                                    Source.title).join(Source, Source.id == Evidence.source_id)).all()
            return [(i, sid, _clean(excerpt, notes and f"Note: {notes}", f"Source: {title}"))
                    for i, sid, excerpt, notes, title in rows]
        if kind == "claim":
            return [(i, sid, _clean(t)) for i, sid, t in
                    s.execute(select(Claim.id, Claim.research_session_id, Claim.claim_text)).all()]
        if kind == "passage":
            return [(i, None, _clean(t)) for i, t in s.execute(select(DocumentChunk.id, DocumentChunk.text_content)).all()]
        if kind == "source":
            rows = s.execute(select(Source.id, Source.title, Source.author, Source.publisher)).all()
            return [(i, None, _clean(title, author and f"by {author}", publisher)) for i, title, author, publisher in rows]
    raise ValueError(kind)


def _hash(model: str, value: str) -> str:
    return hashlib.sha256(f"{model}\n{value}".encode()).hexdigest()


# --- Indexing --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class IndexResult:
    embedded: int
    removed: int
    remaining: int
    error: str | None = None


def index_pending(limit: int = 1000, embedder: EmbeddingClient | None = None) -> IndexResult:
    """Embed new or changed records (up to ``limit``) and drop vectors of deleted ones."""
    embedder = embedder or client()
    if embedder is None:
        return IndexResult(0, 0, 0, "Search by meaning is not configured.")
    todo: list[tuple[str, int, int | None, str, str]] = []
    removed = 0
    for kind in KINDS:
        records = _records(kind)
        with session_scope() as s:
            existing = dict(s.execute(select(Embedding.ref_id, Embedding.content_hash)
                                      .where(Embedding.kind == kind, Embedding.model == embedder.model)).all())
            gone = set(existing) - {r[0] for r in records}
            if gone:
                removed += s.execute(delete(Embedding).where(Embedding.kind == kind,
                                                             Embedding.ref_id.in_(gone))).rowcount
            s.execute(delete(Embedding).where(Embedding.kind == kind, Embedding.model != embedder.model))
        for ref_id, sid, value in records:
            digest = _hash(embedder.model, value)
            if value and existing.get(ref_id) != digest:
                todo.append((kind, ref_id, sid, value, digest))
    embedded = 0
    for start in range(0, min(len(todo), limit), INDEX_BATCH):
        batch = todo[start:min(start + INDEX_BATCH, limit)]
        try:
            vectors = embedder.embed([b[3] for b in batch])
        except EmbeddingError as exc:
            log.warning("embedding index stopped: %s", exc)
            return IndexResult(embedded, removed, len(todo) - embedded, exc.user_message)
        with session_scope() as s:
            for (kind, ref_id, sid, _value, digest), vector in zip(batch, vectors):
                row = s.scalars(select(Embedding).where(Embedding.kind == kind, Embedding.ref_id == ref_id)).first()
                if row is None:
                    s.add(Embedding(kind=kind, ref_id=ref_id, research_session_id=sid, content_hash=digest,
                                    model=embedder.model, embedding=vector))
                else:
                    row.content_hash, row.embedding, row.research_session_id, row.model = digest, vector, sid, embedder.model
        embedded += len(batch)
    if embedded or removed:
        log.info("embedding index: %s embedded, %s removed, %s remaining", embedded, removed, len(todo) - embedded)
    return IndexResult(embedded, removed, max(0, len(todo) - embedded))


def needs_indexing() -> bool:
    """Cheap check (no embedding calls): any record without a vector, or changed since?"""
    with session_scope() as s:
        counts = dict(s.execute(select(Embedding.kind, func.count()).group_by(Embedding.kind)).all())
        totals = {"evidence": s.scalar(select(func.count()).select_from(Evidence)),
                  "claim": s.scalar(select(func.count()).select_from(Claim)),
                  "passage": s.scalar(select(func.count()).select_from(DocumentChunk)),
                  "source": s.scalar(select(func.count()).select_from(Source))}
        if any((counts.get(k) or 0) != (totals[k] or 0) for k in KINDS):
            return True
        newest = s.scalar(select(func.max(Embedding.updated_at)))
        if newest is None:
            return False
        changed = s.scalar(select(func.count()).select_from(Claim).where(Claim.updated_at > newest)) or 0
        changed += s.scalar(select(func.count()).select_from(Source).where(Source.updated_at > newest)) or 0
        return changed > 0


@dataclass(frozen=True)
class IndexStatus:
    enabled: bool
    model: str | None
    indexed: dict[str, int]
    totals: dict[str, int]


def status() -> IndexStatus:
    embedder = client()
    with session_scope() as s:
        indexed = dict(s.execute(select(Embedding.kind, func.count()).group_by(Embedding.kind)).all())
        totals = {"evidence": s.scalar(select(func.count()).select_from(Evidence)) or 0,
                  "claim": s.scalar(select(func.count()).select_from(Claim)) or 0,
                  "passage": s.scalar(select(func.count()).select_from(DocumentChunk)) or 0,
                  "source": s.scalar(select(func.count()).select_from(Source)) or 0}
    return IndexStatus(embedder is not None, embedder.model if embedder else None,
                       {k: indexed.get(k, 0) for k in KINDS}, totals)


# --- Search ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Match:
    kind: str
    ref_id: int
    similarity: float


def session_ref_ids(research_session_id: int, kind: str) -> set[int]:
    """Ids of ``kind`` records that belong to a session (through its registered sources)."""
    with session_scope() as s:
        if kind == "claim":
            return set(s.scalars(select(Claim.id).where(Claim.research_session_id == research_session_id)))
        sources = select(SessionSource.source_id).where(SessionSource.research_session_id == research_session_id)
        if kind == "evidence":
            return set(s.scalars(select(Evidence.id).where(Evidence.source_id.in_(sources))))
        if kind == "source":
            return set(s.scalars(sources))
        if kind == "passage":
            return set(s.scalars(select(DocumentChunk.id).join(Document, Document.id == DocumentChunk.document_id)
                                 .where(Document.source_id.in_(sources))))
    raise ValueError(kind)


def nearest(query: str, kinds: Iterable[str] = KINDS, *, research_session_id: int | None = None,
            limit: int = 20, min_similarity: float = MIN_SIMILARITY) -> list[Match]:
    """Records closest in meaning to ``query``, best first. Empty when search by meaning is off
    or unavailable (callers then rely on keyword search)."""
    embedder = client()
    query = " ".join((query or "").split())
    if embedder is None or len(query) < 3:
        return []
    try:
        [vector] = embedder.embed([query[:MAX_TEXT_CHARS]])
    except EmbeddingError as exc:
        log.warning("search by meaning unavailable: %s", exc)
        return []
    matches: list[Match] = []
    for kind in kinds:
        allowed = session_ref_ids(research_session_id, kind) if research_session_id is not None else None
        if allowed is not None and not allowed:
            continue
        matches.extend(_nearest_of_kind(kind, vector, embedder.model, allowed, limit, min_similarity))
    matches.sort(key=lambda m: -m.similarity)
    return matches[:limit]


def _nearest_of_kind(kind: str, vector: list[float], model: str, allowed: set[int] | None, limit: int,
                     min_similarity: float) -> list[Match]:
    with session_scope() as s:
        if s.bind.dialect.name == "postgresql":
            literal = "[" + ",".join(f"{x:.7g}" for x in vector) + "]"
            sql = ("SELECT ref_id, 1 - (embedding <=> CAST(:q AS vector)) AS similarity FROM embeddings "
                   "WHERE kind = :kind AND model = :model" + (" AND ref_id = ANY(:ids)" if allowed is not None else "") +
                   " ORDER BY embedding <=> CAST(:q AS vector) LIMIT :limit")
            params = {"q": literal, "kind": kind, "model": model, "limit": limit}
            if allowed is not None:
                params["ids"] = list(allowed)
            rows = s.execute(text(sql), params).all()
            return [Match(kind, r, float(sim)) for r, sim in rows if sim >= min_similarity]
        stmt = select(Embedding.ref_id, Embedding.embedding).where(Embedding.kind == kind, Embedding.model == model)
        if allowed is not None:
            stmt = stmt.where(Embedding.ref_id.in_(allowed))
        scored = [Match(kind, r, _cosine(vector, e)) for r, e in s.execute(stmt).all()]
    scored = [m for m in scored if m.similarity >= min_similarity]
    scored.sort(key=lambda m: -m.similarity)
    return scored[:limit]


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0
