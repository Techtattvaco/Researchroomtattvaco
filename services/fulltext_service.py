"""Automatic open-access full texts for sources.

When a source is registered to a session (a Scout or Discovery proposal approved, or a source added
by hand), a background job looks for a legitimate open-access copy and, if it finds one, attaches it
as a document through the normal upload path (stored, deduplicated, text extracted into passages).
The Reader can then read it; nobody has to find and upload the file.

- **Only open-access copies** the catalogues list (OpenAlex locations, arXiv, and Unpaywall when
  ``UNPAYWALL_EMAIL`` is set). Nothing behind a paywall is fetched.
- **Recorded on the source:** ``fulltext_status`` (queued, fetched, not_available, failed), where the
  copy came from and its licence (also added to the provenance notes), or why none was found.
- **Runs as the person** whose action registered the source (their role applies to the upload).
- **Off in tests** (``FULLTEXT_FETCH``), so tests never reach the network.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import unquote, urlparse

from sqlalchemy import func, select

from config import get_settings
from core.access import requires
from core.database import session_scope
from core.enums import ExtractionStatus, FullTextStatus
from core.logging_config import get_logger
from core.models import Document, SessionSource, Source
from integrations import fulltext
from integrations.documents.extract import detect_type
from repositories import audit_repository as audit
from services import document_service
from services.evidence_service import RuleViolation
from services.research_service import NotFoundError

log = get_logger("fulltext")

JOB = "sources:fulltext"
MAX_LINKS_TRIED = 6


@dataclass(frozen=True)
class FullTextResult:
    status: str
    document_id: int | None
    url: str | None
    note: str


def _set(source_id: int, status: FullTextStatus, *, note: str | None = None, url: str | None = None) -> None:
    with session_scope() as s:
        src = s.get(Source, source_id)
        src.fulltext_status, src.fulltext_checked_at = status.value, datetime.now(timezone.utc)
        if note is not None:
            src.fulltext_note = note
        if url is not None:
            src.fulltext_url = url


def _linked(s, session_id: int, source_id: int) -> bool:
    return (s.scalar(select(func.count()).select_from(SessionSource).where(
        SessionSource.research_session_id == session_id, SessionSource.source_id == source_id)) or 0) > 0


@requires("research.write")
def request(session_id: int, source_id: int, *, force: bool = False) -> int | None:
    """Queue a full-text search for a source in a session. Returns the job id, or None when it
    already has one (or one is queued) and ``force`` is not set."""
    from agents import jobs

    with session_scope() as s:
        src = s.get(Source, source_id)
        if src is None:
            raise NotFoundError(f"Source {source_id} not found")
        if not _linked(s, session_id, source_id):
            raise RuleViolation("That source is not registered to this research.")
        if not force and src.fulltext_status in (FullTextStatus.QUEUED.value, FullTextStatus.FETCHED.value):
            return None
    _set(source_id, FullTextStatus.QUEUED, note="Looking for an open-access copy…")
    return jobs.enqueue(JOB, params={"research_session_id": session_id, "source_id": source_id})


_automatic_off: ContextVar[bool] = ContextVar("fulltext_automatic_off", default=False)


@contextmanager
def automatic_off():
    """Within this block, registering a source doesn't queue a fetch (the caller fetches itself)."""
    token = _automatic_off.set(True)
    try:
        yield
    finally:
        _automatic_off.reset(token)


def request_automatically(session_id: int, source_id: int) -> None:
    """Called after a source is registered. Best effort: never breaks the registration."""
    if not get_settings().fulltext_fetch or _automatic_off.get():
        return
    try:
        request(session_id, source_id)
    except Exception:
        log.exception("could not queue a full-text search for source %s", source_id)


def _filename(url: str, title: str) -> str:
    name = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    if not name.lower().endswith(".pdf"):
        name = re.sub(r"[^\w\- ]+", "", title)[:80].strip() or "full-text"
        name += ".pdf"
    return name


@requires("research.write")
def fetch(session_id: int, source_id: int) -> FullTextResult:
    """Find and attach an open-access copy (the job's work). Records the outcome on the source."""
    settings = get_settings()
    with session_scope() as s:
        src = s.get(Source, source_id)
        if src is None:
            raise NotFoundError(f"Source {source_id} not found")
        title, provider, external_id, doi = src.title, src.provider, src.external_id, src.doi
        have = s.scalar(select(Document.id).where(Document.source_id == source_id,
                                                  Document.extraction_status == ExtractionStatus.COMPLETED.value)
                        .limit(1))
    if have is not None:
        note = "A full text is already attached."
        _set(source_id, FullTextStatus.FETCHED, note=note)
        return FullTextResult(FullTextStatus.FETCHED.value, have, None, note)

    report = fulltext.open_access_links(openalex_id=external_id if provider == "openalex" else None, doi=doi,
                                        openalex_key=settings.openalex_api_key,
                                        unpaywall_email=settings.unpaywall_email)
    max_bytes = settings.max_upload_mb * 1024 * 1024
    problems: list[str] = []
    for link in report.links[:MAX_LINKS_TRIED]:
        try:
            got = fulltext.safe_download(link.url, max_bytes=max_bytes)
            if detect_type(got.data) is None and "html" in got.content_type:
                pdf = fulltext.pdf_link_in_html(got.data.decode("utf-8", "replace"), got.url)
                if pdf:
                    got = fulltext.safe_download(pdf, max_bytes=max_bytes)
            if detect_type(got.data) != "pdf":
                problems.append(f"{link.origin}: the link is a web page, not a PDF")
                continue
        except fulltext.FetchError as exc:
            problems.append(f"{link.origin}: {exc.user_message}")
            continue
        result = document_service.upload_document(session_id, source_id, _filename(got.url, title), got.data)
        if result.status != ExtractionStatus.COMPLETED.value:
            problems.append(f"{link.origin}: downloaded, but no text could be read from it "
                            f"({result.error or 'perhaps a scanned image'})")
            continue
        licence = f", licence {link.license}" if link.license else ""
        note = f"Open-access copy from {link.origin}{licence}: {result.chunk_count} passages, {result.page_count or '?'} pages."
        _set(source_id, FullTextStatus.FETCHED, note=note, url=got.url)
        with session_scope() as s:
            src = s.get(Source, source_id)
            line = (f"Full text fetched automatically on {datetime.now(timezone.utc):%Y-%m-%d} from {got.url} "
                    f"({link.origin}{licence}).")
            src.provenance_notes = f"{src.provenance_notes}\n{line}" if src.provenance_notes else line
            audit.record(s, "source.fulltext_fetched", "source", source_id,
                         {"url": got.url, "origin": link.origin, "license": link.license,
                          "document_id": result.document_id})
        return FullTextResult(FullTextStatus.FETCHED.value, result.document_id, got.url, note)

    if not report.links:
        note = ("No open-access copy is listed for this work." if report.is_open_access is not None
                else "Couldn't check for an open-access copy: " + ("; ".join(report.notes) or "the catalogue gave no answer."))
        if provider != "openalex" and not doi:
            note = "This source has no catalogue id or DOI to look up a copy by."
    else:
        unique = list(dict.fromkeys(problems))  # the same refusal from two links of one site reads once
        note = "Open-access copies are listed, but none could be downloaded: " + "; ".join(unique[:3])
    _set(source_id, FullTextStatus.NOT_AVAILABLE, note=note)
    return FullTextResult(FullTextStatus.NOT_AVAILABLE.value, None, None, note)
