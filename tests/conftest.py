"""Shared fixtures. Every test gets an isolated SQLite database and clean caches."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from config import PROJECT_ROOT, reset_settings_cache
from core.database import reset_engine_cache

CONFIG_ENV_VARS = (
    "AI_FALLBACK_INPUT_COST_PER_MILLION",
    "AI_FALLBACK_OUTPUT_COST_PER_MILLION",
    "AI_USER_DAILY_SHARE",
    "AI_SHARED_RESERVE",
    "RATE_LIMITS_ENABLED",
    "AI_REQUESTS_PER_10_MINUTES",
    "UPLOADS_PER_HOUR",
    "APP_ENV",
    "DATABASE_URL",
    "STORAGE_DIR",
    "FILE_STORAGE",
    "SUPABASE_SECRET_KEY",
    "SUPABASE_STORAGE_BUCKET",
    "LOG_LEVEL",
    "AI_PROVIDER",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "GROQ_API_KEY",
    "GROQ_MODEL",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "AI_FALLBACK_PROVIDER",
    "AI_FALLBACK_COOLDOWN_SECONDS",
    "AI_TIMEOUT_SECONDS",
    "AI_MAX_RETRIES",
    "AI_INPUT_COST_PER_MILLION",
    "AI_OUTPUT_COST_PER_MILLION",
    "OPENALEX_API_KEY",
    "MAX_UPLOAD_MB",
    "AUTH_MODE",
    "LOCAL_USER_EMAIL",
    "BOOTSTRAP_ADMIN_EMAIL",
    "AI_DAILY_TOKEN_LIMIT",
    "AI_DAILY_COST_LIMIT_USD",
    "LOG_FORMAT",
    "SUPABASE_URL",
    "SUPABASE_JWT_SECRET",
    "SUPABASE_AUTH_PROVIDERS",
    "API_CORS_ORIGINS",
    "WORKER_ENABLED",
    "WORKER_CONCURRENCY",
    "CRON_SECRET",
    "DISCOVERY_RUN_AS",
    "EMBEDDINGS_PROVIDER",
    "EMBEDDINGS_URL",
    "EMBEDDINGS_SECRET",
    "FULLTEXT_FETCH",
    "UNPAYWALL_EMAIL",
)


# Opt-in: run the whole suite against PostgreSQL (spec §03.6 step 9).
#   RR_TEST_POSTGRES_URL=postgresql+psycopg://user:pw@host:port/<name>_test pytest
# Each test drops and recreates the public schema, so the database name MUST end in
# "_test" — any other name is refused to protect real data.
_PG_ENV = "RR_TEST_POSTGRES_URL"


def _postgres_test_url() -> str | None:
    url = os.environ.get(_PG_ENV)
    if not url:
        return None
    from sqlalchemy.engine import make_url

    name = make_url(url).database or ""
    if not name.endswith("_test"):
        raise pytest.UsageError(f"{_PG_ENV} database must end in '_test' (got {name!r}); refusing to wipe it.")
    return url


def _reset_postgres_schema(url: str) -> None:
    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()


def alembic_config(database_url: str) -> Config:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[str]:
    """Point the app at a fresh temp database and keep any real .env out of tests."""
    for var in CONFIG_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("config.load_dotenv", lambda *a, **k: False)

    database_url = _postgres_test_url() or f"sqlite:///{tmp_path / 'test.db'}"
    if database_url.startswith("postgresql"):
        _reset_postgres_schema(database_url)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))

    reset_settings_cache()
    reset_engine_cache()
    yield database_url
    _finish_background_jobs()
    reset_engine_cache()
    reset_settings_cache()


def _finish_background_jobs() -> None:
    """Let any job a test started finish, then forget the dispatcher (no work leaks into the
    next test's database)."""
    import sys

    jobs = sys.modules.get("agents.jobs")
    if jobs is not None:
        if jobs._dispatcher is not None:
            jobs._dispatcher.drain(timeout=10)
        jobs.reset_dispatcher()


@pytest.fixture(autouse=True)
def test_actor():
    """Act as a workspace owner by default. Without an actor, services deny every write."""
    from core.access import Actor, set_actor

    actor = Actor(user_id=None, email="test-owner@example.test", display_name="Test owner", role="owner")
    set_actor(actor)
    yield actor
    set_actor(None)


@pytest.fixture
def database_url(isolated_environment: str) -> str:
    return isolated_environment


@pytest.fixture
def migrated_db(database_url: str) -> str:
    """A database upgraded to the latest Alembic revision."""
    command.upgrade(alembic_config(database_url), "head")
    return database_url
