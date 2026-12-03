"""Automatic open-access full texts: finding copies, the download guards, attaching the document,
the automatic trigger on registration, and the endpoint. Fake HTTP; no network."""

from __future__ import annotations

import socket

import pytest
import requests
from sqlalchemy import select

from agents import jobs
from config import reset_settings_cache
from core.database import session_scope
from core.models import AuditLog, Document, Source
from integrations import fulltext
from integrations.fulltext import FetchError, Link, LinkReport
from integrations.sources.openalex import normalize_work
from schemas.research import ResearchInput
from services import fulltext_service, research_service, source_service
from tests.fixtures.documents import PORT_TEXT, make_image_only_pdf, make_pdf
from tests.fixtures.openalex import work

PDF = make_pdf([PORT_TEXT, "A second page about the monsoon and the pepper trade."])


# --- Fakes ----------------------------------------------------------------------------------------


class Resp:
    def __init__(self, status=200, body=b"", headers=None, json_body=None):
        self.status_code, self._body, self.headers, self._json = status, body, headers or {}, json_body

    def iter_content(self, size):
        for i in range(0, len(self._body), size):
            yield self._body[i:i + size]

    def json(self):
        return self._json

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeHTTP:
    def __init__(self, routes):
        self.routes, self.seen = routes, []

    def get(self, url, **kw):
        self.seen.append(url)
        r = self.routes.get(url)
        if r is None:
            raise requests.ConnectionError("no route")
        return r


@pytest.fixture
def public_dns(monkeypatch):
    """Every host resolves to a public address unless listed as private."""
    private = {"intranet.local": "10.0.0.5", "metadata.internal": "169.254.169.254", "localhost": "127.0.0.1"}

    def fake(host, port, proto=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (private.get(host, "93.184.216.34"), port))]

    monkeypatch.setattr(fulltext.socket, "getaddrinfo", fake)


@pytest.fixture
def ctx(migrated_db):
    sid = research_service.create_session(ResearchInput(title="Ports", research_question="How did monsoons shape trade?"))
    src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
    return type("Ctx", (), dict(sid=sid, src=src))


def links(*items, is_oa=True):
    return lambda **kw: LinkReport(links=list(items), is_open_access=is_oa)


# --- Download guards --------------------------------------------------------------------------------


def test_only_public_http_addresses_are_fetched(public_dns):
    for url in ("ftp://example.org/a.pdf", "file:///etc/passwd", "http://intranet.local/a.pdf",
                "http://metadata.internal/latest", "http://localhost:8000/admin"):
        with pytest.raises(FetchError):
            fulltext.safe_download(url, max_bytes=10_000, session=FakeHTTP({}))


def test_a_redirect_to_a_private_address_is_refused(public_dns):
    http = FakeHTTP({"https://journal.example/a.pdf": Resp(302, headers={"Location": "http://intranet.local/secret"})})
    with pytest.raises(FetchError, match="not a public internet address"):
        fulltext.safe_download("https://journal.example/a.pdf", max_bytes=10_000, session=http)


def test_size_limit_and_status_errors(public_dns):
    big = FakeHTTP({"https://x.example/a.pdf": Resp(200, b"x" * 5000)})
    with pytest.raises(FetchError, match="larger than"):
        fulltext.safe_download("https://x.example/a.pdf", max_bytes=1000, session=big)
    declared = FakeHTTP({"https://x.example/a.pdf": Resp(200, b"", headers={"Content-Length": "999999999"})})
    with pytest.raises(FetchError, match="larger than"):
        fulltext.safe_download("https://x.example/a.pdf", max_bytes=1000, session=declared)
    with pytest.raises(FetchError, match="HTTP 403"):
        fulltext.safe_download("https://x.example/a.pdf", max_bytes=1000,
                               session=FakeHTTP({"https://x.example/a.pdf": Resp(403)}))


def test_redirects_are_followed_and_the_final_url_kept(public_dns):
    http = FakeHTTP({"https://doi.example/1": Resp(301, headers={"Location": "https://repo.example/paper.pdf"}),
                     "https://repo.example/paper.pdf": Resp(200, PDF, headers={"Content-Type": "application/pdf"})})
    got = fulltext.safe_download("https://doi.example/1", max_bytes=10_000_000, session=http)
    assert got.url == "https://repo.example/paper.pdf" and got.data == PDF and got.content_type == "application/pdf"


def test_citation_pdf_meta_tag_is_found():
    html = '<html><head><meta name="citation_title" content="X"><meta content="/content/x.pdf" name="citation_pdf_url"></head>'
    assert fulltext.pdf_link_in_html(html, "https://journal.example/article/1") == "https://journal.example/content/x.pdf"
    assert fulltext.pdf_link_in_html("<html></html>", "https://a") is None


# --- Finding open-access copies -----------------------------------------------------------------------


def test_openalex_locations_pdfs_first_closed_copies_skipped():
    http = FakeHTTP({fulltext.OPENALEX_WORK.format(id="W1"): Resp(200, json_body={
        "open_access": {"is_oa": True, "oa_url": "https://journal.example/article/1"},
        "best_oa_location": {"is_oa": True, "pdf_url": "https://repo.example/p.pdf", "license": "cc-by",
                             "source": {"display_name": "Zenodo"}, "landing_page_url": "https://repo.example/p"},
        "locations": [{"is_oa": False, "pdf_url": "https://paywalled.example/p.pdf"},
                      {"is_oa": True, "landing_page_url": "https://arxiv.org/abs/2101.00001", "source": {"display_name": "arXiv"}}],
    })})
    report = fulltext.open_access_links(openalex_id="W1", doi=None, session=http)
    urls = [l.url for l in report.links]
    assert urls[:2] == ["https://repo.example/p.pdf", "https://arxiv.org/pdf/2101.00001"]
    assert "https://paywalled.example/p.pdf" not in urls and report.is_open_access
    assert report.links[0].license == "cc-by" and report.links[0].origin == "OpenAlex: Zenodo"


def test_unpaywall_is_used_only_when_an_email_is_configured():
    url = fulltext.UNPAYWALL.format(doi="10.1/x")
    http = FakeHTTP({url: Resp(200, json_body={"is_oa": True, "best_oa_location": {"url_for_pdf": "https://u.example/x.pdf"}})})
    assert fulltext.open_access_links(openalex_id=None, doi="10.1/x", session=http).links == []
    report = fulltext.open_access_links(openalex_id=None, doi="10.1/x", unpaywall_email="team@example.org", session=http)
    assert [l.url for l in report.links] == ["https://u.example/x.pdf"]


# --- Attaching the document -----------------------------------------------------------------------------


def test_fetch_attaches_the_pdf_and_records_where_it_came_from(ctx, monkeypatch):
    monkeypatch.setattr(fulltext, "open_access_links", links(Link("https://repo.example/port.pdf", "pdf", "OpenAlex: Zenodo", "cc-by")))
    monkeypatch.setattr(fulltext, "safe_download",
                        lambda url, max_bytes: fulltext.Downloaded(url, "application/pdf", PDF))
    result = fulltext_service.fetch(ctx.sid, ctx.src)
    assert result.status == "fetched" and result.document_id
    with session_scope() as s:
        src = s.get(Source, ctx.src)
        doc = s.get(Document, result.document_id)
        assert src.fulltext_status == "fetched" and src.fulltext_url == "https://repo.example/port.pdf"
        assert "licence cc-by" in src.fulltext_note and "passages" in src.fulltext_note
        assert "Full text fetched automatically" in src.provenance_notes
        assert src.access_status == "full_text_accessible" and doc.filename == "port.pdf"
        assert s.scalar(select(AuditLog).where(AuditLog.action == "source.fulltext_fetched")) is not None


def test_landing_page_leads_to_the_pdf(ctx, monkeypatch):
    page = b'<html><meta name="citation_pdf_url" content="https://journal.example/full.pdf"></html>'
    monkeypatch.setattr(fulltext, "open_access_links", links(Link("https://journal.example/a/1", "page", "OpenAlex")))
    monkeypatch.setattr(fulltext, "safe_download", lambda url, max_bytes: fulltext.Downloaded(
        url, *(("text/html", page) if url.endswith("/1") else ("application/pdf", PDF))))
    assert fulltext_service.fetch(ctx.sid, ctx.src).url == "https://journal.example/full.pdf"


def test_blocked_or_unreadable_copies_mean_not_available_with_reasons(ctx, monkeypatch):
    def download(url, max_bytes):
        if "blocked" in url:
            raise FetchError("www.publisher.example answered HTTP 403.")
        return fulltext.Downloaded(url, "application/pdf", make_image_only_pdf())

    monkeypatch.setattr(fulltext, "open_access_links", links(Link("https://blocked.example/a.pdf", "pdf", "Publisher"),
                                                             Link("https://blocked.example/b.pdf", "pdf", "Publisher"),
                                                             Link("https://scan.example/s.pdf", "pdf", "Archive")))
    monkeypatch.setattr(fulltext, "safe_download", download)
    result = fulltext_service.fetch(ctx.sid, ctx.src)
    assert result.status == "not_available"
    assert result.note.count("HTTP 403") == 1  # the same refusal is reported once
    assert "no text could be read" in result.note


def test_no_open_access_copy(ctx, monkeypatch):
    monkeypatch.setattr(fulltext, "open_access_links", links(is_oa=False))
    result = fulltext_service.fetch(ctx.sid, ctx.src)
    assert result.status == "not_available" and result.note == "No open-access copy is listed for this work."


def test_an_attached_full_text_is_not_fetched_again(ctx, monkeypatch):
    from services import document_service

    document_service.upload_document(ctx.sid, ctx.src, "mine.pdf", PDF)
    monkeypatch.setattr(fulltext, "open_access_links", lambda **kw: pytest.fail("should not look"))
    assert fulltext_service.fetch(ctx.sid, ctx.src).note == "A full text is already attached."


# --- The automatic trigger, the job and the endpoint ------------------------------------------------------


def test_registering_a_source_fetches_its_full_text_in_the_background(migrated_db, monkeypatch):
    monkeypatch.setenv("FULLTEXT_FETCH", "true")
    reset_settings_cache()
    monkeypatch.setattr(fulltext, "open_access_links", links(Link("https://repo.example/w2.pdf", "pdf", "OpenAlex")))
    monkeypatch.setattr(fulltext, "safe_download", lambda url, max_bytes: fulltext.Downloaded(url, "application/pdf", PDF))
    sid = research_service.create_session(ResearchInput(title="Ports", research_question="How did monsoons shape trade?"))
    src = source_service.register_candidate(sid, normalize_work(work(2)), "q").source_id
    jobs.dispatcher().drain()
    [view] = source_service.session_sources(sid)
    assert view.source_id == src and view.fulltext_status == "fetched" and view.fulltext_url.endswith("w2.pdf")


def test_nothing_is_fetched_when_switched_off(ctx):
    [view] = source_service.session_sources(ctx.sid)  # FULLTEXT_FETCH is off in tests
    assert view.fulltext_status is None


def test_a_job_crash_marks_the_source_failed(ctx, monkeypatch):
    def boom(**kw):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(fulltext, "open_access_links", boom)
    job_id = fulltext_service.request(ctx.sid, ctx.src)
    jobs.dispatcher().drain()
    assert jobs.get_job(job_id).status == "failed"
    with session_scope() as s:
        assert s.get(Source, ctx.src).fulltext_status == "failed"


def test_request_rules_and_endpoint(ctx, monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import create_app

    monkeypatch.setattr(fulltext, "open_access_links", links(is_oa=False))
    other = research_service.create_session(ResearchInput(title="Other", research_question="Unrelated question here?"))
    with pytest.raises(Exception, match="not registered to this research"):
        fulltext_service.request(other, ctx.src)
    assert fulltext_service.request(ctx.sid, ctx.src) is not None
    jobs.dispatcher().drain()
    with session_scope() as s:
        s.get(Source, ctx.src).fulltext_status = "fetched"
    assert fulltext_service.request(ctx.sid, ctx.src) is None  # already has its full text: not queued again
    r = TestClient(create_app()).post(f"/api/v1/research/sessions/{ctx.sid}/sources/{ctx.src}/fulltext")
    assert r.status_code == 200 and r.json()["queued"] is True  # a retry always queues
    jobs.dispatcher().drain()
    [view] = source_service.session_sources(ctx.sid)
    assert view.fulltext_status == "not_available"
