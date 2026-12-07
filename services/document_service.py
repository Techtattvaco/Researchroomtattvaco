"""Document upload, extraction, passage search and evidence-from-passage (Milestone 6).

- Files are validated by content (PDF/DOCX), size-limited, and stored privately under
  the key ``documents/<sha256>.<ext>`` in the configured file store (a local folder, or a
  private Supabase Storage bucket; see ``integrations/file_store.py``). The uploaded
  filename is kept for display only and never used as a path.
- The same file uploaded twice for a source is detected by content hash.
- Extraction failures are recorded on the document (status ``failed`` + reason);
  the file is kept so the failure can be investigated.
- Evidence taken from a passage must be a verbatim part of that passage, and its
  locator (page or paragraph) is filled from the passage — not typed.
- A successful upload marks a not-yet-inspected source as full-text accessible,
  recorded in the audit trail with the reason.
"""

from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, or_, select

from config import get_settings
from core.database import session_scope
from core.enums import AccessStatus, ExtractionStatus
from core.logging_config import get_logger
from core.models import Document, DocumentChunk, Evidence, SessionSource, Source
from core.access import requires
from integrations.documents.extract import MIME, ExtractionError, UnsupportedFileError, detect_type, extract
from integrations.file_store import FileNotStored, FileStoreError, get_file_store
from repositories import audit_repository as audit
from repositories.search_utils import ESCAPE, like_pattern, match_all_terms, terms_of
from schemas.evidence import MAX_EXCERPT_CHARS, EvidenceInput
from services import evidence_service
from services.evidence_service import RuleViolation
from services.research_service import NotFoundError
from services import rate_limit_service

log = get_logger("document_service")
UNINSPECTED = {AccessStatus.DISCOVERED.value, AccessStatus.METADATA_AVAILABLE.value,
               AccessStatus.ACCESS_UNKNOWN.value}


@dataclass(frozen=True)
class UploadResult:
    document_id: int
    status: str
    duplicate: bool
    page_count: int | None
    chunk_count: int
    error: str | None
    source_access_updated: bool


@dataclass(frozen=True)
class DocumentItem:
    id: int
    source_id: int
    source_title: str
    filename: str
    kind: str
    status: str
    page_count: int | None
    chunk_count: int
    size_bytes: int | None
    error: str | None
    created_at: datetime


@dataclass(frozen=True)
class ChunkItem:
    id: int
    document_id: int
    chunk_index: int
    text: str
    page_number: int | None
    page_label: str | None
    section_reference: str | None

    @property
    def locator(self) -> tuple[str, str]:
        return chunk_locator(self.page_number, self.page_label, self.section_reference)


def chunk_locator(page_number: int | None, page_label: str | None, section: str | None) -> tuple[str, str]:
    """(locator_type, locator_value) for evidence taken from a chunk."""
    if page_number is not None:
        if page_label:
            return "page", f"{page_label} (PDF page {page_number})"
        return "page", str(page_number)
    return "paragraph", section or "unknown"


def _safe_display_name(filename: str) -> str:
    name = os.path.basename(filename or "").strip() or "document"
    name = "".join(ch for ch in name if ch.isprintable())
    return name[:200]


@requires("research.write")
def upload_document(research_session_id: int, source_id: int, filename: str, data: bytes) -> UploadResult:
    settings = get_settings()
    limit = settings.max_upload_mb * 1024 * 1024
    if not data:
        raise RuleViolation("The file is empty.")
    if len(data) > limit:
        raise RuleViolation(f"The file is larger than the {settings.max_upload_mb} MB limit.")
    kind = detect_type(data)
    if kind is None:
        raise RuleViolation("Only PDF and DOCX files are supported (checked by file content, not name).")

    rate_limit_service.count(rate_limit_service.UPLOAD)  # P0 T12: automatic full-text downloads (jobs) don't count
    digest = hashlib.sha256(data).hexdigest()
    with session_scope() as s:
        src = s.get(Source, source_id)
        if src is None:
            raise NotFoundError(f"Source {source_id} not found")
        linked = s.scalar(select(func.count()).select_from(SessionSource).where(
            SessionSource.source_id == source_id, SessionSource.research_session_id == research_session_id))
        if not linked:
            raise RuleViolation("Documents can only be attached to a source registered to this research.")
        existing = s.scalars(select(Document).where(Document.source_id == source_id,
                                                    Document.content_hash == digest)).first()
        if existing is not None:
            chunks = s.scalar(select(func.count()).select_from(DocumentChunk)
                              .where(DocumentChunk.document_id == existing.id)) or 0
            return UploadResult(existing.id, existing.extraction_status, True, existing.page_count,
                                chunks, existing.extraction_error, False)

    key = f"documents/{digest}.{kind}"  # same key in every store: portable across hosts
    get_file_store().put(key, data, MIME[kind])

    with session_scope() as s:
        doc = Document(source_id=source_id, filename=_safe_display_name(filename), mime_type=MIME[kind],
                       storage_path=key,
                       extraction_status=ExtractionStatus.PROCESSING.value,
                       content_hash=digest, size_bytes=len(data), uploaded_in_session_id=research_session_id)
        s.add(doc)
        s.flush()
        doc_id = doc.id
        audit.record(s, "document.uploaded", "document", doc_id,
                     {"source_id": source_id, "sha256": digest, "size_bytes": len(data), "kind": kind})

    try:
        result = extract(data)
        error = None
    except (ExtractionError, UnsupportedFileError) as exc:
        result, error = None, str(exc)
    except Exception:  # never let a parser bug take down the page
        log.exception("Unexpected extraction failure for document %s", doc_id)
        result, error = None, "Text could not be extracted from this file because of an unexpected error."

    access_updated = False
    with session_scope() as s:
        doc = s.get(Document, doc_id)
        doc.extracted_at = datetime.now(timezone.utc)
        if result is None:
            doc.extraction_status = ExtractionStatus.FAILED.value
            doc.extraction_error = error
            audit.record(s, "document.extraction_failed", "document", doc_id, {"error": error})
            chunk_count = 0
        else:
            doc.extraction_status = ExtractionStatus.COMPLETED.value
            doc.page_count = result.page_count
            for i, c in enumerate(result.chunks):
                s.add(DocumentChunk(document_id=doc_id, chunk_index=i, text_content=c.text,
                                    page_number=c.page_number, page_label=c.page_label,
                                    section_reference=c.section_reference, token_count=c.word_count,
                                    char_count=len(c.text)))
            chunk_count = len(result.chunks)
            audit.record(s, "document.extracted", "document", doc_id,
                         {"chunks": chunk_count, "page_count": result.page_count})
            src = s.get(Source, source_id)
            if src.access_status in UNINSPECTED:
                before = src.access_status
                src.access_status = AccessStatus.FULL_TEXT_ACCESSIBLE.value
                access_updated = True
                audit.record(s, "source.classified", "source", source_id,
                             {"before": {"access_status": before},
                              "after": {"access_status": src.access_status},
                              "note": f"Set automatically: full text uploaded as document {doc_id}."})
        status = doc.extraction_status
        page_count = doc.page_count
    return UploadResult(doc_id, status, False, page_count, chunk_count, error, access_updated)


def session_documents(research_session_id: int) -> list[DocumentItem]:
    with session_scope() as s:
        counts = (select(DocumentChunk.document_id, func.count().label("n"))
                  .group_by(DocumentChunk.document_id).subquery())
        rows = s.execute(
            select(Document, Source.title, func.coalesce(counts.c.n, 0))
            .join(Source, Source.id == Document.source_id)
            .join(SessionSource, SessionSource.source_id == Source.id)
            .outerjoin(counts, counts.c.document_id == Document.id)
            .where(SessionSource.research_session_id == research_session_id)
            .order_by(Document.created_at.desc(), Document.id.desc())
        ).all()
        return [DocumentItem(d.id, d.source_id, title, d.filename,
                             "PDF" if d.mime_type == MIME["pdf"] else "DOCX", d.extraction_status,
                             d.page_count, n, d.size_bytes, d.extraction_error, d.created_at)
                for d, title, n in rows]


def _chunk_item(c: DocumentChunk) -> ChunkItem:
    return ChunkItem(c.id, c.document_id, c.chunk_index, c.text_content, c.page_number, c.page_label,
                     c.section_reference)


def document_chunks(document_id: int, query: str | None = None, limit: int = 300) -> list[ChunkItem]:
    with session_scope() as s:
        stmt = select(DocumentChunk).where(DocumentChunk.document_id == document_id)
        cond = match_all_terms([DocumentChunk.text_content], query)
        if cond is not None:
            stmt = stmt.where(cond)
        return [_chunk_item(c) for c in s.scalars(stmt.order_by(DocumentChunk.chunk_index).limit(limit))]


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    return re.sub(r"\s+", " ", text).strip()


normalise_quote = _normalise


def check_verbatim(excerpt: str, passage_text: str) -> None:
    """Raise RuleViolation unless the excerpt is a verbatim part of the passage (spacing and
    quote style aside) and within the excerpt length limit."""
    excerpt = (excerpt or "").strip()
    if len(excerpt) > MAX_EXCERPT_CHARS:
        raise RuleViolation(f"Excerpts are limited to {MAX_EXCERPT_CHARS} characters; shorten the selection.")
    if not excerpt or _normalise(excerpt) not in _normalise(passage_text):
        raise RuleViolation("The excerpt must be copied exactly from the passage (you may shorten it, "
                            "but not reword it).")


@dataclass(frozen=True)
class SessionPassage:
    chunk_id: int
    document_id: int
    source_id: int
    source_title: str
    filename: str
    text: str
    page_number: int | None
    page_label: str | None
    section_reference: str | None

    @property
    def locator(self) -> tuple[str, str]:
        return chunk_locator(self.page_number, self.page_label, self.section_reference)


def session_passage(research_session_id: int, chunk_id: int) -> SessionPassage:
    """A passage, only if its document belongs to a source registered to this research session."""
    with session_scope() as s:
        row = s.execute(
            select(DocumentChunk, Document, Source.title)
            .join(Document, Document.id == DocumentChunk.document_id)
            .join(Source, Source.id == Document.source_id)
            .join(SessionSource, SessionSource.source_id == Source.id)
            .where(DocumentChunk.id == chunk_id, SessionSource.research_session_id == research_session_id)
        ).first()
        if row is None:
            raise NotFoundError(f"Passage {chunk_id} is not in this research session's documents")
        c, d, title = row
        return SessionPassage(c.id, d.id, d.source_id, title, d.filename, c.text_content, c.page_number,
                              c.page_label, c.section_reference)


PARTIAL_CANDIDATES = 400  # passages scored when no passage contains every word


def search_session_passages(research_session_id: int, query: str, document_id: int | None = None,
                            limit: int = 5) -> list[SessionPassage]:
    """Keyword search over passages of this session's documents: passages containing every word
    first; then, to fill the results, passages containing the most of the words (a long document
    rarely has a passage with all of a researcher's words)."""
    terms = terms_of(query)
    if not terms:
        return []
    with session_scope() as s:
        stmt = (select(DocumentChunk, Document, Source.title)
                .join(Document, Document.id == DocumentChunk.document_id)
                .join(Source, Source.id == Document.source_id)
                .join(SessionSource, SessionSource.source_id == Source.id)
                .where(SessionSource.research_session_id == research_session_id))
        if document_id is not None:
            stmt = stmt.where(Document.id == document_id)
        rows = list(s.execute(stmt.where(match_all_terms([DocumentChunk.text_content], query))
                              .order_by(Document.id, DocumentChunk.chunk_index).limit(limit)).all())
        if len(rows) < limit and len(terms) > 1:
            have = {c.id for c, _, _ in rows}
            any_term = or_(*[DocumentChunk.text_content.ilike(like_pattern(t), escape=ESCAPE) for t in terms])
            candidates = s.execute(stmt.where(any_term).limit(PARTIAL_CANDIDATES)).all()
            scored = []
            for c, d, t in candidates:
                if c.id in have:
                    continue
                text = c.text_content.lower()
                scored.append((sum(1 for term in terms if term.lower() in text), -c.chunk_index, (c, d, t)))
            scored.sort(key=lambda x: (-x[0], -x[1]))
            rows += [row for _, _, row in scored[:limit - len(rows)]]
        return [SessionPassage(c.id, d.id, d.source_id, t, d.filename, c.text_content, c.page_number,
                               c.page_label, c.section_reference) for c, d, t in rows]


@requires("research.write")
def evidence_from_chunk(research_session_id: int, chunk_id: int, excerpt: str, notes: str | None = None) -> int:
    """Record evidence from a document passage. The excerpt must be a verbatim part of the passage."""
    with session_scope() as s:
        chunk = s.get(DocumentChunk, chunk_id)
        if chunk is None:
            raise NotFoundError(f"Passage {chunk_id} not found")
        doc = s.get(Document, chunk.document_id)
        item = _chunk_item(chunk)
        source_id = doc.source_id
    excerpt = (excerpt or "").strip()
    check_verbatim(excerpt, item.text)
    locator_type, locator_value = item.locator
    return evidence_service.add_evidence(EvidenceInput(
        source_id=source_id, research_session_id=research_session_id, excerpt=excerpt,
        locator_type=locator_type, locator_value=locator_value[:500], notes=notes,
        document_chunk_id=chunk_id,
    ))


def evidence_count_for_document(document_id: int) -> int:
    with session_scope() as s:
        return s.scalar(
            select(func.count()).select_from(Evidence)
            .join(DocumentChunk, DocumentChunk.id == Evidence.document_chunk_id)
            .where(DocumentChunk.document_id == document_id)
        ) or 0


def storage_key(storage_path: str) -> str:
    """The file-store key for a document. Files are content-addressed, so only the file name
    matters; this also maps absolute paths recorded before Milestone 10."""
    return f"documents/{Path(storage_path).name}"


def stored_file_path(storage_path: str) -> Path:
    """Where a document's file would be in the local store (backups, older tools)."""
    return get_settings().documents_dir / Path(storage_path).name


@dataclass(frozen=True)
class StoredFile:
    filename: str
    mime_type: str
    data: bytes


def read_document_file(document_id: int) -> StoredFile:
    """The original uploaded file, for download. Raises NotFoundError if it is gone."""
    with session_scope() as s:
        doc = s.get(Document, document_id)
        if doc is None:
            raise NotFoundError(f"Document {document_id} not found")
        filename, mime, key = doc.filename, doc.mime_type, storage_key(doc.storage_path)
    try:
        return StoredFile(filename, mime, get_file_store().get(key))
    except FileNotStored:
        raise NotFoundError("The original file is no longer stored; its extracted text is still available.") from None


@requires("editorial.decide")
def delete_document(document_id: int, reason: str) -> dict:
    """Delete an uploaded document and its passages (spec §10.5 retention).

    Evidence recorded from its passages is KEPT (excerpt and locator stay); only the
    link to the passage is cleared. The stored file is removed when no other document
    record uses the same content.
    """
    if not reason or len(reason.strip()) < 3:
        raise RuleViolation("Give a reason for deleting the document.")
    with session_scope() as s:
        doc = s.get(Document, document_id)
        if doc is None:
            raise NotFoundError(f"Document {document_id} not found")
        evidence_kept = s.scalar(
            select(func.count()).select_from(Evidence)
            .join(DocumentChunk, DocumentChunk.id == Evidence.document_chunk_id)
            .where(DocumentChunk.document_id == document_id)) or 0
        chunk_ids = list(s.scalars(select(DocumentChunk.id).where(DocumentChunk.document_id == document_id)))
        if chunk_ids:  # explicit, so behaviour does not depend on the database's FK actions
            for ev in s.scalars(select(Evidence).where(Evidence.document_chunk_id.in_(chunk_ids))):
                ev.document_chunk_id = None
        shared = s.scalar(select(func.count()).select_from(Document).where(
            Document.content_hash == doc.content_hash, Document.id != doc.id)) or 0
        key = storage_key(doc.storage_path)
        details = {"filename": doc.filename, "source_id": doc.source_id, "sha256": doc.content_hash,
                   "evidence_kept": evidence_kept, "file_removed": not shared, "reason": reason.strip()}
        audit.record(s, "document.deleted", "document", doc.id, details)
        s.delete(doc)
    if not shared:
        try:
            get_file_store().delete(key)
        except FileStoreError as exc:  # the record is already gone; don't report a failed delete
            log.warning("document %s deleted but its file could not be removed: %s", document_id, exc)
            details = {**details, "file_removed": False}
    return details
