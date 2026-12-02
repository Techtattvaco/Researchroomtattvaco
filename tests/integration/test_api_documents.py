"""Phase 3 over HTTP: documents, evidence, claims, Reader and Analyst runs, review inbox."""

from __future__ import annotations

from tests.fixtures.documents import PORT_TEXT, make_pdf
from tests.integration.test_agents import call
from tests.integration.test_api import (NEW_SESSION, _events, bearer, fake_ai, fast_events, oidc,  # noqa: F401
                                        token)
from tests.integration.test_reader import FINISH as READER_FINISH
from tests.integration.test_reader import QUOTE


def setup_session(client, h):
    sid = client.post("/api/v1/research/sessions", json=NEW_SESSION, headers=h).json()["id"]
    from integrations.sources.openalex import normalize_work
    from services import source_service
    from tests.fixtures.openalex import work
    from core.access import Actor, acting_as
    from core.database import session_scope
    from core.models import User

    with session_scope() as s:
        uid = s.query(User).filter_by(email="res@example.test").one().id
    with acting_as(Actor(uid, "res@example.test", "res", "researcher")):
        src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
    return sid, src


def upload(client, h, sid, src, data=None, name="port.pdf"):
    return client.post(f"/api/v1/research/sessions/{sid}/documents", headers=h, data={"source_id": str(src)},
                       files={"file": (name, data or make_pdf(["Front matter.", PORT_TEXT]), "application/pdf")})


def test_upload_list_passages_and_download(oidc):
    h = bearer(token("res@example.test"))
    sid, src = setup_session(oidc, h)
    data = make_pdf(["Front matter.", PORT_TEXT])
    r = upload(oidc, h, sid, src, data)
    assert r.status_code == 201, r.text
    doc_id = r.json()["document_id"]
    assert r.json()["status"] == "completed" and r.json()["chunk_count"] == 2

    [doc] = oidc.get(f"/api/v1/research/sessions/{sid}/documents", headers=h).json()
    assert (doc["id"], doc["filename"], doc["kind"]) == (doc_id, "port.pdf", "PDF")
    hits = oidc.get(f"/api/v1/documents/{doc_id}/passages?q=August", headers=h).json()
    assert len(hits) == 1 and "late August" in hits[0]["text"] and hits[0]["locator"] == "page 2"

    file = oidc.get(f"/api/v1/documents/{doc_id}/file", headers=h)
    assert file.status_code == 200 and file.content == data
    assert file.headers["content-type"] == "application/pdf"
    assert 'filename="port.pdf"' in file.headers["content-disposition"]


def test_upload_rules_over_http(oidc):
    h = bearer(token("res@example.test"))
    sid, src = setup_session(oidc, h)
    bad = upload(oidc, h, sid, src, b"not a pdf at all", "notes.pdf")
    assert bad.status_code == 422 and "PDF and DOCX" in bad.json()["message"]
    viewer = upload(oidc, bearer(token("viewer@example.test")), sid, src)
    assert viewer.status_code == 403
    assert upload(oidc, {}, sid, src).status_code == 401


def test_reader_then_analyst_over_http_with_review_inbox(oidc, fake_ai, fast_events):
    h = bearer(token("res@example.test"))
    sid, src = setup_session(oidc, h)
    doc_id = upload(oidc, h, sid, src).json()["document_id"]
    [chunk] = oidc.get(f"/api/v1/documents/{doc_id}/passages?q=August", headers=h).json()

    fake_ai([[call("search_passages", {"query": "August", "document_id": None})],
             [call("propose_evidence", {"passage_id": chunk["id"], "quote": QUOTE, "reason": "Gives the month."})],
             [READER_FINISH]])
    run = oidc.post(f"/api/v1/research/sessions/{sid}/agents/reader", headers=h)
    assert run.status_code == 200, run.text
    events = _events(oidc.get(f"/api/v1/agent-runs/{run.json()['run']['id']}/events", headers=h).text)
    assert events[-1] == ("done", {"status": "completed"})

    inbox = oidc.get("/api/v1/proposals", headers=h).json()
    assert [(p["kind"], p["session_title"]) for p in inbox] == [("evidence", "Monsoon")]
    assert oidc.get("/api/v1/proposals?kind=source", headers=h).json() == []
    assert oidc.post(f"/api/v1/proposals/{inbox[0]['id']}/approve", headers=h).status_code == 200
    [ev] = oidc.get(f"/api/v1/research/sessions/{sid}/evidence", headers=h).json()
    assert ev["excerpt"] == QUOTE and ev["locator_value"] == "2"

    fake_ai([[call("list_evidence", {}, "le")],
             [call("propose_claim", {"claim_text": "Ships probably left the port in late August.",
                                     "claim_type": "factual", "reason": "Dates departure.",
                                     "evidence": [{"evidence_id": ev["id"], "relationship": "supports",
                                                   "basis": "probably left the port in late August"}]}, "pc")],
             [call("finish", {"summary": "One claim.", "open_questions": []})]])
    run = oidc.post(f"/api/v1/research/sessions/{sid}/agents/analyst", headers=h)
    assert run.status_code == 200, run.text
    _events(oidc.get(f"/api/v1/agent-runs/{run.json()['run']['id']}/events", headers=h).text)
    [claim] = oidc.get("/api/v1/proposals?kind=claim", headers=h).json()
    oidc.post(f"/api/v1/proposals/{claim['id']}/approve", headers=h)
    [c] = oidc.get(f"/api/v1/research/sessions/{sid}/claims", headers=h).json()
    assert c["verification_status"] == "pending_review" and c["origin"] == "ai_extracted"


def test_agents_need_material_first(oidc, fake_ai):
    h = bearer(token("res@example.test"))
    sid, _ = setup_session(oidc, h)
    r = oidc.post(f"/api/v1/research/sessions/{sid}/agents/reader", headers=h)
    assert r.status_code == 422 and "no readable documents" in r.json()["message"]
    r = oidc.post(f"/api/v1/research/sessions/{sid}/agents/analyst", headers=h)
    assert r.status_code == 422 and "no recorded evidence" in r.json()["message"]
    assert oidc.post(f"/api/v1/research/sessions/{sid}/agents/reader",
                     headers=bearer(token("viewer@example.test"))).status_code == 403
