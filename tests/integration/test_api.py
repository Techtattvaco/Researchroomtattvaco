"""HTTP API: sign-in verification, role enforcement over HTTP, and the Scout flow end to end.

Tokens are minted locally with test keys (HS256 shared secret and an ES256 key served via a
fake JWKS), in the shape Supabase Auth issues. No network.
"""

from __future__ import annotations

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from api import auth
from api.main import create_app
from config import reset_settings_cache
from core.database import session_scope
from core.models import User
from integrations.llm import ToolCall
from tests.integration.test_agents import FINISH, FakeProvider, FakeToolClient, call, candidate

SUPABASE = "https://example-project.supabase.co"
SECRET = "test-secret-at-least-32-characters-long!!"


def token(email="owner@example.test", *, provider="google", alg="HS256", key=SECRET, exp_in=600,
          aud="authenticated", iss=f"{SUPABASE}/auth/v1", name="Owner Person", kid=None) -> str:
    now = int(time.time())
    claims = {"sub": "uuid-1", "email": email, "aud": aud, "iss": iss, "iat": now, "exp": now + exp_in,
              "role": "authenticated", "app_metadata": {"provider": provider, "providers": [provider]},
              "user_metadata": {"full_name": name}}
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": kid} if kid else None)


def bearer(t: str) -> dict:
    return {"Authorization": f"Bearer {t}"}


def add_user(email, role):
    with session_scope() as s:
        s.add(User(email=email, display_name=email, role=role))


@pytest.fixture
def oidc(monkeypatch, migrated_db):
    monkeypatch.setenv("AUTH_MODE", "oidc")
    monkeypatch.setenv("SUPABASE_URL", SUPABASE + "/")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GROQ_MODEL", "fake-model")
    monkeypatch.setenv("AI_PROVIDER", "groq")
    reset_settings_cache()
    auth.reset_jwks_cache()
    add_user("owner@example.test", "owner")
    add_user("res@example.test", "researcher")
    add_user("viewer@example.test", "viewer")
    return TestClient(create_app())


@pytest.fixture
def local(migrated_db):
    reset_settings_cache()
    return TestClient(create_app())


# --- Health and local development ------------------------------------------------------------


def test_health_needs_no_sign_in_and_reveals_no_config(oidc):
    r = oidc.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok", "version": "0.1.0"}


def test_local_mode_acts_as_local_owner(local):
    r = local.get("/api/v1/me")
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "owner" and "research.write" in body["permissions"]
    assert body["ai"]["state"] == "not_configured"


# --- Token verification -------------------------------------------------------------------------


def test_missing_or_garbage_token_is_401(oidc):
    assert oidc.get("/api/v1/me").status_code == 401
    r = oidc.get("/api/v1/me", headers=bearer("not.a.jwt"))
    assert r.status_code == 401 and r.json()["error"] == "InvalidToken"


def test_valid_google_token_resolves_role_from_research_room_not_token(oidc):
    r = oidc.get("/api/v1/me", headers=bearer(token("RES@example.test")))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["email"], body["role"]) == ("res@example.test", "researcher")
    assert "editorial.decide" not in body["permissions"]


@pytest.mark.parametrize("kwargs,status", [
    ({"exp_in": -10}, 401),
    ({"aud": "anon"}, 401),
    ({"iss": "https://evil.example/auth/v1"}, 401),
    ({"key": "a-different-secret-that-is-long-enough!!"}, 401),
    ({"provider": "email"}, 403),  # email/password sign-up could claim anyone's address
    ({"email": "stranger@example.test"}, 403),  # not added by an admin
])
def test_rejected_tokens(oidc, kwargs, status):
    r = oidc.get("/api/v1/me", headers=bearer(token(**kwargs)))
    assert r.status_code == status, r.text


def test_expired_token_message(oidc):
    r = oidc.get("/api/v1/me", headers=bearer(token(exp_in=-10)))
    assert "expired" in r.json()["message"]


def test_asymmetric_es256_token_via_jwks(oidc, monkeypatch):
    private = ec.generate_private_key(ec.SECP256R1())

    class FakeJWKS:
        def get_signing_key_from_jwt(self, t):
            assert jwt.get_unverified_header(t)["kid"] == "k1"
            return type("K", (), {"key": private.public_key()})()

    requested = []
    monkeypatch.setattr(auth, "_jwks_client", lambda url: requested.append(url) or FakeJWKS())
    r = oidc.get("/api/v1/me", headers=bearer(token(alg="ES256", key=private, kid="k1")))
    assert r.status_code == 200, r.text
    assert requested == [f"{SUPABASE}/auth/v1/.well-known/jwks.json"]


def test_hs256_refused_when_no_shared_secret_configured(oidc, monkeypatch):
    monkeypatch.delenv("SUPABASE_JWT_SECRET")
    reset_settings_cache()
    r = oidc.get("/api/v1/me", headers=bearer(token()))
    assert r.status_code == 401 and "Unsupported" in r.json()["message"]


def test_api_unusable_without_supabase_url(oidc, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL")
    reset_settings_cache()
    r = oidc.get("/api/v1/me", headers=bearer(token()))
    assert r.status_code == 503


def test_deactivated_person_is_refused(oidc):
    with session_scope() as s:
        s.query(User).filter_by(email="res@example.test").one().is_active = False
    assert oidc.get("/api/v1/me", headers=bearer(token("res@example.test"))).status_code == 403


# --- Roles enforced over HTTP ---------------------------------------------------------------------

NEW_SESSION = {"title": "Monsoon", "research_question": "How did monsoons shape trade?"}


def test_viewer_cannot_create_research(oidc):
    r = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=bearer(token("viewer@example.test")))
    assert r.status_code == 403 and "viewer" in r.json()["message"]


def test_researcher_cannot_accept_plans(oidc):
    from core.enums import PlanReviewStatus
    from core.models import ResearchPlan

    h = bearer(token("res@example.test"))
    sid = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=h).json()["id"]
    with session_scope() as s:
        plan = ResearchPlan(research_session_id=sid, version=1, plan={}, review_status=PlanReviewStatus.UNREVIEWED.value)
        s.add(plan)
        s.flush()
        plan_id = plan.id
    r = oidc.post(f"/api/v1/plans/{plan_id}/review", json={"decision": "accepted"}, headers=h)
    assert r.status_code == 403
    owner = oidc.post(f"/api/v1/plans/{plan_id}/review", json={"decision": "accepted"},
                      headers=bearer(token("owner@example.test")))
    assert owner.status_code == 200 and owner.json()["review_status"] == "accepted"


def test_validation_errors_are_422(oidc):
    r = oidc.post("/api/v1/research/sessions", json={"title": "x"}, headers=bearer(token()))
    assert r.status_code == 422


def test_unknown_session_is_404(oidc):
    r = oidc.get("/api/v1/research/sessions/999", headers=bearer(token()))
    assert r.status_code == 404 and r.json()["error"] == "NotFoundError"


# --- The Scout flow over HTTP ----------------------------------------------------------------------


@pytest.fixture
def fake_ai(monkeypatch):
    """Patch the default model client and the catalogue used by real requests."""
    from services import llm_service, source_service

    provider = FakeProvider([candidate(1), candidate(2)])
    monkeypatch.setattr(source_service, "get_provider", lambda key="openalex": provider)
    holder: dict = {}

    def install(turns):
        holder["client"] = FakeToolClient(turns)
        monkeypatch.setattr(llm_service, "build_default_client", lambda settings=None: holder["client"])

    return install


def test_scout_end_to_end_over_http(oidc, fake_ai):
    h = bearer(token("res@example.test"))
    sid = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=h).json()["id"]
    fake_ai([[call("search_sources", {"query": "monsoon trade"})],
             [call("propose_source", {"source_id": "W1", "reason": "Core study."}, "a"),
              call("propose_source", {"source_id": "W2", "reason": "Context."}, "b")],
             [FINISH]])

    r = oidc.post(f"/api/v1/research/sessions/{sid}/agents/scout", json={"max_proposals": 3}, headers=h)
    assert r.status_code == 200, r.text
    run, proposals = r.json()["run"], r.json()["proposals"]
    assert run["status"] == "completed" and run["agent"] == "scout"
    assert [s["kind"] for s in run["steps"]][-1] == "finish"
    assert {p["title"] for p in proposals} == {"Work 1", "Work 2"}

    timeline = oidc.get(f"/api/v1/agent-runs/{run['id']}", headers=h).json()
    assert timeline["steps"] == run["steps"]
    inbox = oidc.get(f"/api/v1/research/sessions/{sid}/proposals?status=unreviewed", headers=h).json()
    assert len(inbox) == 2

    first, second = inbox
    assert oidc.post(f"/api/v1/proposals/{first['id']}/approve", json={"note": "yes"}, headers=h).status_code == 200
    assert oidc.post(f"/api/v1/proposals/{second['id']}/reject", headers=h).json()["status"] == "rejected"
    again = oidc.post(f"/api/v1/proposals/{first['id']}/approve", headers=h)
    assert again.status_code == 422 and "already approved" in again.json()["message"]
    sources = oidc.get(f"/api/v1/research/sessions/{sid}/sources", headers=h).json()
    assert [s["title"] for s in sources] == [first["title"]]


def test_other_researchers_cannot_see_or_stop_my_run(oidc, fake_ai):
    add_user("other@example.test", "researcher")
    mine, theirs = bearer(token("res@example.test")), bearer(token("other@example.test"))
    sid = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=mine).json()["id"]
    fake_ai([[FINISH]])
    run_id = oidc.post(f"/api/v1/research/sessions/{sid}/agents/scout", headers=mine).json()["run"]["id"]
    assert oidc.get(f"/api/v1/agent-runs/{run_id}", headers=theirs).status_code == 404
    assert oidc.post(f"/api/v1/agent-runs/{run_id}/stop", headers=theirs).status_code == 404
    assert oidc.get("/api/v1/agent-runs", headers=theirs).json() == []
    assert oidc.get(f"/api/v1/agent-runs/{run_id}", headers=bearer(token("owner@example.test"))).status_code == 200


def test_one_active_agent_run_per_person(oidc, fake_ai):
    from agents.runtime import create_run
    from agents.scout import SCOUT
    from core.access import Actor, acting_as

    h = bearer(token("res@example.test"))
    sid = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=h).json()["id"]
    with session_scope() as s:
        uid = s.query(User).filter_by(email="res@example.test").one().id
    with acting_as(Actor(uid, "res@example.test", "res", "researcher")):
        create_run(SCOUT, goal="already running", research_session_id=sid)
    fake_ai([[FINISH]])
    r = oidc.post(f"/api/v1/research/sessions/{sid}/agents/scout", headers=h)
    assert r.status_code == 422 and "already have an agent running" in r.json()["message"]


def test_agent_ai_not_configured_is_reported_not_crashed(oidc, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY")
    reset_settings_cache()
    h = bearer(token("res@example.test"))
    sid = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=h).json()["id"]
    r = oidc.post(f"/api/v1/research/sessions/{sid}/agents/scout", headers=h)
    assert r.status_code == 200
    assert r.json()["run"]["status"] == "failed"


def test_cors_only_for_configured_origins(monkeypatch, migrated_db):
    monkeypatch.setenv("API_CORS_ORIGINS", "https://app.example.test/")
    reset_settings_cache()
    client = TestClient(create_app())
    ok = client.options("/api/v1/health", headers={"Origin": "https://app.example.test",
                                                     "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "https://app.example.test"
    bad = client.options("/api/v1/health", headers={"Origin": "https://evil.example",
                                                      "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


assert ToolCall  # re-exported helpers are used above


# --- Background runs and live progress (Phase 1) ---------------------------------------------------


def _events(text: str) -> list[tuple[str, dict]]:
    import json

    out = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith(":"))
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


@pytest.fixture
def fast_events(monkeypatch):
    from api import main

    monkeypatch.setattr(main, "EVENTS_POLL_SECONDS", 0.02)


def test_scout_in_background_streams_its_timeline(oidc, fake_ai, fast_events):
    h = bearer(token("res@example.test"))
    sid = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=h).json()["id"]
    fake_ai([[call("search_sources", {"query": "monsoon trade"})],
             [call("propose_source", {"source_id": "W1", "reason": "Core study."}, "a")],
             [FINISH]])

    r = oidc.post(f"/api/v1/research/sessions/{sid}/agents/scout", json={"wait": False}, headers=h)
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["id"]
    assert r.json()["proposals"] == []

    with oidc.stream("GET", f"/api/v1/agent-runs/{run_id}/events", headers=h) as s:
        assert s.headers["content-type"].startswith("text/event-stream")
        events = _events("".join(s.iter_text()))

    kinds = [e for e, _ in events]
    assert "run" in kinds and kinds[-1] == "done" and kinds.count("done") == 1
    assert events[-1][1] == {"status": "completed"}
    steps = [d for e, d in events if e == "step"]
    assert [st["seq"] for st in steps] == list(range(1, len(steps) + 1)), "each step once, in order"
    assert steps[-1]["kind"] == "finish"
    assert oidc.get(f"/api/v1/agent-runs/{run_id}", headers=h).json()["steps"] == steps
    assert len(oidc.get(f"/api/v1/research/sessions/{sid}/proposals", headers=h).json()) == 1


def test_run_events_are_private_and_need_sign_in(oidc, fake_ai, fast_events):
    add_user("other@example.test", "researcher")
    mine = bearer(token("res@example.test"))
    sid = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=mine).json()["id"]
    fake_ai([[FINISH]])
    run_id = oidc.post(f"/api/v1/research/sessions/{sid}/agents/scout", headers=mine).json()["run"]["id"]
    assert oidc.get(f"/api/v1/agent-runs/{run_id}/events").status_code == 401
    theirs = oidc.get(f"/api/v1/agent-runs/{run_id}/events", headers=bearer(token("other@example.test")))
    assert theirs.status_code == 404
    done = _events(oidc.get(f"/api/v1/agent-runs/{run_id}/events", headers=mine).text)
    assert done[-1] == ("done", {"status": "completed"}), "a finished run replays its timeline and closes"


def test_background_scout_rejects_unknown_session_before_starting(oidc, fake_ai):
    h = bearer(token("res@example.test"))
    r = oidc.post("/api/v1/research/sessions/99999/agents/scout", json={"wait": False}, headers=h)
    assert r.status_code == 404
    assert oidc.get("/api/v1/agent-runs", headers=h).json() == []


def test_events_end_for_a_run_cut_off_by_a_restart(oidc, fast_events):
    from datetime import datetime, timedelta, timezone

    from agents.runtime import create_run
    from agents.scout import SCOUT
    from core.access import Actor, acting_as
    from core.models import AgentRun

    h = bearer(token("res@example.test"))
    sid = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=h).json()["id"]
    with session_scope() as s:
        uid = s.query(User).filter_by(email="res@example.test").one().id
    with acting_as(Actor(uid, "res@example.test", "res", "researcher")):
        run_id = create_run(SCOUT, goal="cut off", research_session_id=sid)
    with session_scope() as s:
        run = s.get(AgentRun, run_id)
        run.status, run.created_at = "running", datetime.now(timezone.utc) - timedelta(minutes=11)
    events = _events(oidc.get(f"/api/v1/agent-runs/{run_id}/events", headers=h).text)
    assert events[-1] == ("done", {"status": "running", "stale": True})


def test_api_docs_only_outside_production(monkeypatch, migrated_db):
    import dataclasses

    from api import main
    from config import get_settings

    reset_settings_cache()
    assert TestClient(create_app()).get("/api/v1/openapi.json").status_code == 200
    production = dataclasses.replace(get_settings(), app_env="production")
    monkeypatch.setattr(main, "get_settings", lambda: production)
    client = TestClient(create_app())
    assert client.get("/api/v1/openapi.json").status_code == 404
    assert client.get("/api/v1/docs").status_code == 404
    assert client.get("/api/v1/health").status_code == 200


def test_run_research_over_http(oidc, fake_ai, fast_events):
    from services import llm_service
    from tests.integration.test_agents import PLAN

    h = bearer(token("res@example.test"))
    sid = oidc.post("/api/v1/research/sessions", json=NEW_SESSION, headers=h).json()["id"]
    fake_ai([[call("search_sources", {"query": "monsoon"})], [FINISH]])
    llm_service.build_default_client().plan = PLAN

    r = oidc.post(f"/api/v1/research/sessions/{sid}/agents/research", headers=h)
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["id"]
    events = _events(oidc.get(f"/api/v1/agent-runs/{run_id}/events", headers=h).text)
    assert events[-1] == ("done", {"status": "completed"})
    notes = [d["data"].get("event") for e, d in events if e == "step" and d["kind"] == "note"]
    assert notes[:2] == ["plan_started", "plan_ready"]
    detail = oidc.get(f"/api/v1/research/sessions/{sid}", headers=h).json()
    assert detail["plan"]["review_status"] == "unreviewed"
    viewer = oidc.post(f"/api/v1/research/sessions/{sid}/agents/research", headers=bearer(token("viewer@example.test")))
    assert viewer.status_code == 403


def test_health_ok_when_database_is_ahead_of_code(oidc, migrated_db):
    from sqlalchemy import create_engine, text

    with create_engine(migrated_db).begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = '9999_from_a_newer_release'"))
    assert oidc.get("/api/v1/health").json() == {"status": "ok", "database": "ahead_of_code", "version": "0.1.0"}
