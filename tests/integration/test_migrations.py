"""Alembic migrations: upgrade, downgrade, and drift against the ORM models."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from core.models import Base
from tests.conftest import alembic_config

EXPECTED_TABLES = {
    "users", "teams", "team_members", "projects", "project_members",
    "research_sessions", "research_tasks", "sources", "source_snapshots",
    "documents", "document_chunks", "claims", "evidence", "claim_evidence",
    "citations", "dossiers", "ideas", "idea_claims", "discovery_items",
    "source_registry_entries", "audit_logs", "ai_usage_logs", "research_plans", "session_sources",
    "agent_runs", "agent_steps", "agent_proposals", "copilot_messages", "jobs", "embeddings", "eval_runs", "research_briefs",
    "ai_claim_suggestions", "job_attempts",
    "ai_budget_reservations", "ai_budget_overrides", "rate_limit_events",
}


POSTGRES_ONLY_INDEXES = {"ix_embeddings_vector"}  # mirrors migrations/env.py


def _include_object(obj, name, type_, reflected, compare_to):
    return not (type_ == "index" and name and (name.startswith("ix_trgm_") or name in POSTGRES_ONLY_INDEXES))


def test_upgrade_creates_all_tables(migrated_db):
    tables = set(inspect(create_engine(migrated_db)).get_table_names())
    assert EXPECTED_TABLES <= tables
    assert "alembic_version" in tables


def test_models_and_migrations_have_no_drift(migrated_db):
    """Fails if someone changes core/models.py without writing a migration."""
    with create_engine(migrated_db).connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"include_object": _include_object})
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == [], f"Schema drift detected; generate a migration: {diff}"


def test_downgrade_to_base_and_back(migrated_db):
    cfg = alembic_config(migrated_db)
    command.downgrade(cfg, "base")
    remaining = set(inspect(create_engine(migrated_db)).get_table_names()) - {"alembic_version"}
    assert remaining == set()
    command.upgrade(cfg, "head")
    assert EXPECTED_TABLES <= set(inspect(create_engine(migrated_db)).get_table_names())


def test_offline_sql_generation_for_postgresql(capsys):
    """The migration renders valid PostgreSQL DDL (no SQLite-only constructs)."""
    cfg = alembic_config("postgresql://user@localhost/research_room")
    command.upgrade(cfg, "head", sql=True)
    sql = capsys.readouterr().out
    assert "CREATE TABLE claims" in sql
    assert "TIMESTAMP WITH TIME ZONE" in sql
    assert "ON DELETE CASCADE" in sql


def test_database_url_with_percent_sign(tmp_path, monkeypatch):
    """Regression: '%' in DATABASE_URL (passwords, URL-encoded characters) broke Alembic's
    ConfigParser interpolation. Found when connecting to Supabase on 2026-12-01."""
    from alembic.config import Config
    from config import PROJECT_ROOT, reset_settings_cache

    folder = tmp_path / "pct%zzdir"  # literal "%" that URL decoding leaves alone
    folder.mkdir()
    url = f"sqlite:///{folder / 'test.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    reset_settings_cache()
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))  # no URL set: env.py reads DATABASE_URL
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    assert "claims" in inspect(create_engine(url)).get_table_names()
