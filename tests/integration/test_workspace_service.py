from core.database import session_scope
from core.models import Claim, Dossier, Project, ResearchSession
from services.workspace_service import get_system_health, get_workspace_overview


def test_empty_workspace_reports_zeros(migrated_db):
    overview = get_workspace_overview()
    assert overview.active_projects == 0
    assert overview.active_research_sessions == 0
    assert overview.claims_pending_review == 0
    assert overview.dossiers == 0
    assert overview.discoveries_awaiting_review == 0


def test_overview_counts_reflect_database(migrated_db):
    with session_scope() as s:
        s.add_all([Project(title="A"), Project(title="B", status="archived")])
        active = ResearchSession(title="Open", research_question="q", status="in_progress")
        done = ResearchSession(title="Done", research_question="q", status="completed")
        s.add_all([active, done])
        s.flush()
        s.add_all([
            Claim(research_session_id=active.id, claim_text="x", verification_status="pending_review"),
            Claim(research_session_id=active.id, claim_text="y"),
        ])
        s.add(Dossier(research_session_id=done.id, title="D", content_markdown="# D"))

    overview = get_workspace_overview()
    assert overview.active_projects == 1
    assert overview.active_research_sessions == 1
    assert overview.claims_pending_review == 1
    assert overview.dossiers == 1


def test_health_unmigrated(database_url):
    health = get_system_health()
    assert health.database_reachable
    assert health.schema_current is None
    assert not health.ready


def test_health_ready_and_no_secrets(migrated_db, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-not-leak")
    from config import reset_settings_cache
    reset_settings_cache()
    health = get_system_health()
    assert health.ready
    assert health.ai_configured
    assert "sk-should-not-leak" not in repr(health)


def test_health_ready_when_database_is_ahead_of_code(migrated_db):
    from sqlalchemy import create_engine, text

    with create_engine(migrated_db).begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = '9999_from_a_newer_release'"))
    health = get_system_health()
    assert health.schema_ahead and not health.schema_up_to_date
    assert health.ready
