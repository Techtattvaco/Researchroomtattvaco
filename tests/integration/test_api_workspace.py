"""Phase 5 over HTTP: Writer and Ideation runs, dossier, Idea Lab, projects, team, admin, dashboard, library."""

from __future__ import annotations

from tests.integration.test_agents import call
from tests.integration.test_api import (NEW_SESSION, _events, bearer, fake_ai, fast_events, oidc,  # noqa: F401
                                        token)
from tests.integration.test_ideation import concept

OWNER, RES, VIEWER = (bearer(token(e)) for e in ("owner@example.test", "res@example.test", "viewer@example.test"))


def verified_claim(client, h):
    """A session with one claim verified as supported (set up through services, as the owner)."""
    from core.access import Actor, acting_as
    from core.database import session_scope
    from core.models import User
    from integrations.sources.openalex import normalize_work
    from tests.fixtures.openalex import work
    from tests.integration.test_writer import _claim
    from services import source_service

    sid = client.post("/api/v1/research/sessions", json=NEW_SESSION, headers=h).json()["id"]
    with session_scope() as s:
        uid = s.query(User).filter_by(email="owner@example.test").one().id
    with acting_as(Actor(uid, "owner@example.test", "Owner", "owner")):
        src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
        cid = _claim(sid, src, "Ships probably left Calicut in late August.", "Ships probably left in late August.")
    return sid, cid


def test_writer_dossier_flow_over_http(oidc, fake_ai, fast_events):
    sid, cid = verified_claim(oidc, OWNER)
    fake_ai([[call("list_verified_claims", {}, "lv")],
             [call("propose_section", {"heading": "The sailing season", "reason": "Season.", "sentences": [
                 {"text": "Ships probably left Calicut in late August.", "claim_ids": [cid]}]}, "ps")],
             [call("finish", {"summary": "One section.", "not_covered": []})]])
    run = oidc.post(f"/api/v1/research/sessions/{sid}/agents/writer", headers=RES)
    assert run.status_code == 200, run.text
    _events(oidc.get(f"/api/v1/agent-runs/{run.json()['run']['id']}/events", headers=RES).text)

    [p] = oidc.get("/api/v1/proposals?kind=dossier_section", headers=RES).json()
    assert oidc.post(f"/api/v1/proposals/{p['id']}/approve", headers=RES).status_code == 403, "editors decide"
    assert oidc.post(f"/api/v1/proposals/{p['id']}/approve", headers=OWNER).status_code == 200

    preview = oidc.get(f"/api/v1/research/sessions/{sid}/dossier/preview", headers=VIEWER).json()
    assert "### The sailing season" in preview["markdown"] and preview["versions"] == []
    assert oidc.post(f"/api/v1/research/sessions/{sid}/dossier", headers=RES).status_code == 403
    saved = oidc.post(f"/api/v1/research/sessions/{sid}/dossier", json={"change_summary": "First"}, headers=OWNER)
    assert saved.status_code == 201, saved.text
    did = saved.json()["id"]
    record = oidc.get(f"/api/v1/dossiers/{did}", headers=VIEWER).json()
    assert record["dossier"]["version"] == 1 and record["previous_version"] is None
    md = oidc.get(f"/api/v1/dossiers/{did}/markdown", headers=VIEWER)
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert "-v1.md" in md.headers["content-disposition"] and b"The sailing season" in md.content


def test_idea_lab_over_http(oidc, fake_ai, fast_events):
    sid, cid = verified_claim(oidc, OWNER)
    assert oidc.get(f"/api/v1/research/sessions/{sid}/ideas", headers=VIEWER).json()["supported_claims"] == 1
    fake_ai([[call("list_claims", {}, "lc")],
             [call("propose_concept", concept([{"text": "Ships probably left Calicut in late August.",
                                                "label": "verified_fact", "claim_ids": [cid]}]), "pc")],
             [call("finish", {"summary": "One.", "research_needed": []})]])
    run = oidc.post(f"/api/v1/research/sessions/{sid}/agents/ideation", json={"formats": ["documentary"]}, headers=RES)
    assert run.status_code == 200, run.text
    _events(oidc.get(f"/api/v1/agent-runs/{run.json()['run']['id']}/events", headers=RES).text)
    [idea] = oidc.get(f"/api/v1/research/sessions/{sid}/ideas", headers=VIEWER).json()["ideas"]
    assert idea["creative_status"] == "exploring"
    assert oidc.post(f"/api/v1/ideas/{idea['id']}/status", json={"status": "shortlisted"}, headers=RES).status_code == 403
    done = oidc.post(f"/api/v1/ideas/{idea['id']}/status", json={"status": "shortlisted", "note": "Strong"}, headers=OWNER)
    assert done.json()["creative_status"] == "shortlisted"


def test_projects_over_http(oidc):
    sid = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=RES).json()["id"]
    assert oidc.post("/api/v1/projects", json={"title": "Monsoon film"}, headers=VIEWER).status_code == 403
    created = oidc.post("/api/v1/projects", json={"title": "Monsoon film", "project_type": "documentary"}, headers=RES)
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    assert oidc.post("/api/v1/projects/assign", json={"research_session_id": sid, "project_id": pid},
                     headers=RES).json() == {"ok": True}
    detail = oidc.get(f"/api/v1/projects/{pid}", headers=VIEWER).json()
    assert [s["id"] for s in detail["sessions"]] == [sid]
    assert [p["title"] for p in oidc.get("/api/v1/projects", headers=VIEWER).json()] == ["Monsoon film"]


def test_team_and_audit_need_admin_rights(oidc):
    assert oidc.get("/api/v1/users", headers=RES).status_code == 403
    assert oidc.get("/api/v1/audit", headers=RES).status_code == 403
    users = oidc.get("/api/v1/users", headers=OWNER).json()
    assert {u["email"] for u in users} >= {"owner@example.test", "viewer@example.test"}
    new = oidc.post("/api/v1/users", json={"email": "new@example.test", "display_name": "New", "role": "viewer"},
                    headers=OWNER)
    assert new.status_code == 201, new.text
    uid = new.json()["id"]
    assert oidc.post(f"/api/v1/users/{uid}/role", json={"role": "researcher"}, headers=OWNER).json() == {"ok": True}
    assert oidc.post(f"/api/v1/users/{uid}/active", json={"active": False}, headers=OWNER).json() == {"ok": True}
    actions = [e["action"] for e in oidc.get("/api/v1/audit", headers=OWNER).json()]
    assert "user.added" in actions or any(a.startswith("user.") for a in actions)


def test_admin_dashboard_and_library(oidc):
    assert oidc.get("/api/v1/admin/overview", headers=RES).status_code == 403
    overview = oidc.get("/api/v1/admin/overview", headers=OWNER).json()
    assert {"health", "checks", "usage", "today", "recent", "providers"} <= set(overview)
    assert oidc.post("/api/v1/admin/ai-test", headers=RES).status_code == 403
    dash = oidc.get("/api/v1/dashboard", headers=VIEWER).json()
    assert {"overview", "library", "recent_dossiers"} <= set(dash)
    lib = oidc.get("/api/v1/library", headers=VIEWER).json()
    assert {"counts", "dossiers", "sources", "claims", "ideas", "projects"} <= set(lib)
