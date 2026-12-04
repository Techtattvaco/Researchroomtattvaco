"""Phase 5 step 5 over HTTP: claims and verification, evidence, AI assistance, sources, citation audit."""

from __future__ import annotations

import pytest

from tests.integration.test_api import NEW_SESSION, bearer, oidc, token  # noqa: F401

OWNER, RES, VIEWER = (bearer(token(e)) for e in ("owner@example.test", "res@example.test", "viewer@example.test"))
EXCERPT = "Ships probably left the port in late August, once the monsoon had eased."


@pytest.fixture
def session(oidc):
    """A session with one registered source (registered through the service, as the researcher)."""
    from core.access import Actor, acting_as
    from core.database import session_scope
    from core.models import User
    from integrations.sources.openalex import normalize_work
    from services import source_service
    from tests.fixtures.openalex import work

    sid = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=RES).json()["id"]
    with session_scope() as s:
        uid = s.query(User).filter_by(email="res@example.test").one().id
    with acting_as(Actor(uid, "res@example.test", "res", "researcher")):
        src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
    return sid, src


def add_evidence(client, sid, src, excerpt=EXCERPT, locator="214"):
    r = client.post(f"/api/v1/research/sessions/{sid}/evidence", headers=RES,
                    json={"source_id": src, "excerpt": excerpt, "locator_type": "page", "locator_value": locator})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_claim_lifecycle_and_editorial_rules(oidc, session):
    sid, src = session
    eid = add_evidence(oidc, sid, src)
    claim = oidc.post(f"/api/v1/research/sessions/{sid}/claims", headers=RES,
                      json={"claim_text": "Ships probably left the port in late August."}).json()
    cid = claim["id"]
    assert claim["verification_status"] == "unsupported"

    bad = oidc.post(f"/api/v1/claims/{cid}/verification", headers=OWNER,
                    json={"status": "supported", "confidence": "unassessed"})
    assert bad.status_code == 422 and "exact locator" in bad.json()["message"], "supported needs located evidence"

    linked = oidc.post(f"/api/v1/claims/{cid}/links", headers=RES, json={"evidence_id": eid, "relationship": "supports"})
    assert linked.status_code == 201, linked.text
    link_id = linked.json()["links"][0]["id"]

    refused = oidc.post(f"/api/v1/claims/{cid}/verification", headers=RES,
                        json={"status": "supported", "confidence": "unassessed"})
    assert refused.status_code == 403, "verifying as supported is an editor's decision"
    pending = oidc.post(f"/api/v1/claims/{cid}/verification", headers=RES,
                        json={"status": "pending_review", "confidence": "unassessed"})
    assert pending.status_code == 200 and pending.json()["verification_status"] == "pending_review"
    ok = oidc.post(f"/api/v1/claims/{cid}/verification", headers=OWNER,
                   json={"status": "supported", "confidence": "medium", "rationale": "One located primary account."})
    assert ok.status_code == 200 and ok.json()["verification_status"] == "supported"

    edited = oidc.post(f"/api/v1/claims/{cid}/text", headers=RES,
                       json={"new_text": "Ships left the port in late August.", "reason": "Tighter wording"}).json()
    assert edited["verification_reset"] is True, "rewording a verified claim sends it back for review"

    blocked = oidc.post(f"/api/v1/claim-links/{link_id}/unlink", headers=RES, json={"reason": "Wrong excerpt"})
    assert blocked.status_code == 422 and "Change the claim's status first" in blocked.json()["message"]
    oidc.post(f"/api/v1/claims/{cid}/verification", headers=RES, json={"status": "unsupported", "confidence": "unassessed"})
    assert oidc.post(f"/api/v1/claim-links/{link_id}/unlink", headers=RES, json={"reason": "Wrong excerpt"}).json() == {"ok": True}
    assert oidc.post(f"/api/v1/research/sessions/{sid}/claims", headers=VIEWER,
                     json={"claim_text": "Viewers cannot add claims at all."}).status_code == 403


def test_ai_extraction_import_requires_verbatim_basis(oidc, session, monkeypatch):
    from integrations.llm import LLMResult, LLMUsage
    from prompts.claim_extraction import CandidateClaim, ClaimExtractionOutput
    from services import llm_service

    sid, src = session
    eid = add_evidence(oidc, sid, src)
    good = CandidateClaim(claim_text="Ships probably left in late August.", claim_type="factual", is_opinion=False,
                          relationship="supports", excerpt_basis="Ships probably left the port in late August, once the monsoon had eased",
                          uncertainty_note="probably")
    invented = CandidateClaim(claim_text="Ships left on 28 August.", claim_type="factual", is_opinion=False,
                              relationship="supports", excerpt_basis="left on 28 August", uncertainty_note="")

    class Fake:
        provider = "fake"

        def generate_structured(self, **kw):
            return LLMResult(ClaimExtractionOutput(claims=[good, invented]), "fake-model", "r", LLMUsage(1, 2, 3), 4)

    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setenv("GROQ_MODEL", "fake-model")
    from config import reset_settings_cache
    reset_settings_cache()
    monkeypatch.setattr(llm_service, "build_default_client", lambda settings=None: Fake())

    out = oidc.post(f"/api/v1/evidence/{eid}/extract-claims", headers=RES).json()
    assert [c["basis_found"] for c in out["candidates"]] == [True, False], "invented basis flagged"
    assert oidc.get(f"/api/v1/research/sessions/{sid}/claims", headers=RES).json() == [], "nothing stored yet"

    url = f"/api/v1/research/sessions/{sid}/evidence/{eid}/import-claims"

    # CR-04: the old browser-supplied form is refused with a clear message, even with a real basis.
    forged = {"usage_log_id": out["usage_log_id"],
              "candidates": [{k: v for k, v in out["candidates"][0].items() if k not in ("basis_found", "index")}]}
    r = oidc.post(url, headers=RES, json=forged)
    assert r.status_code == 422 and "out of date" in r.json()["message"]

    # The suggestion with an invented basis can't be imported by position either.
    r = oidc.post(url, headers=RES, json={"suggestion_id": out["suggestion_id"], "indices": [1]})
    assert r.status_code == 422 and "copied exactly from the excerpt" in r.json()["message"]
    assert oidc.get(f"/api/v1/research/sessions/{sid}/claims", headers=RES).json() == [], "nothing half-imported"

    imported = oidc.post(url, headers=RES, json={"suggestion_id": out["suggestion_id"], "indices": [0]})
    assert imported.status_code == 201, imported.text
    [c] = oidc.get(f"/api/v1/research/sessions/{sid}/claims", headers=RES).json()
    assert (c["origin"], c["verification_status"]) == ("ai_extracted", "pending_review")
    assert c["claim_text"] == out["candidates"][0]["claim_text"], "text comes from the stored suggestion"

    again = oidc.post(url, headers=RES, json={"suggestion_id": out["suggestion_id"], "indices": [0]})
    assert again.status_code == 422 and "already been imported" in again.json()["message"]
    viewer = oidc.post(url, headers=VIEWER, json={"suggestion_id": out["suggestion_id"], "indices": [0]})
    assert viewer.status_code == 403


def test_sources_classification_quality_and_dependencies(oidc, session):
    sid, src = session
    items = oidc.get(f"/api/v1/research/sessions/{sid}/source-items", headers=VIEWER).json()
    assert [s["id"] for s in items["sources"]] == [src] and items["sources"][0]["quality"] is None

    assert oidc.post(f"/api/v1/sources/{src}/classification", headers=RES,
                     json={"source_type": "primary", "access_status": "full_text_accessible",
                           "note": "Read the full text"}).json() == {"ok": True}
    q = oidc.post(f"/api/v1/research/sessions/{sid}/quality", headers=RES,
                  json={"source_id": src, "authority": 20, "methodology": 18, "relevance": 15, "corroboration": 10,
                        "context": 8, "rationale": "Peer-reviewed, well-documented archive study."})
    assert q.status_code == 201 and q.json()["total"] == 71
    too_high = oidc.post(f"/api/v1/research/sessions/{sid}/quality", headers=RES,
                         json={"source_id": src, "authority": 99, "methodology": 0, "relevance": 0, "corroboration": 0,
                               "context": 0, "rationale": "Scores are bounded by the rubric."})
    assert too_high.status_code == 422 and "authority" in too_high.json()["message"]

    items = oidc.get(f"/api/v1/research/sessions/{sid}/source-items", headers=VIEWER).json()
    s = items["sources"][0]
    assert (s["source_type"], s["access_status"], s["quality"]["total"]) == ("primary", "full_text_accessible", 71)

    self_dep = oidc.post(f"/api/v1/research/sessions/{sid}/dependencies", headers=RES,
                         json={"source_id": src, "depends_on_source_id": src, "dependency_type": "repeats"})
    assert self_dep.status_code == 422


def test_citation_audit_and_gaps(oidc, session):
    sid, src = session
    oidc.post(f"/api/v1/research/sessions/{sid}/claims", headers=RES, json={"claim_text": "A claim with no evidence yet."})
    audit = oidc.get(f"/api/v1/research/sessions/{sid}/audit", headers=VIEWER).json()
    assert {"report", "passed", "gaps"} <= set(audit)
    assert [c["text"] for c in audit["gaps"]["claims_without_evidence"]] == ["A claim with no evidence yet."]
    assert audit["report"]["claims_total"] == 1
