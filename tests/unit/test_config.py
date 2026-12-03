import pytest

from config import PROJECT_ROOT, load_settings
from core.exceptions import ConfigurationError
from core.security import mask_database_url


def test_defaults_resolve_sqlite_inside_storage(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL")
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    settings = load_settings()
    assert settings.database_url == f"sqlite:///{tmp_path / 'research_room.db'}"
    assert settings.is_sqlite


def test_relative_sqlite_path_resolved_against_project_root(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///storage/x.db")
    assert load_settings().database_url == f"sqlite:///{PROJECT_ROOT / 'storage' / 'x.db'}"


def test_postgres_url_passed_through(monkeypatch):
    url = "postgresql+psycopg://u:p@db:5432/rr"
    monkeypatch.setenv("DATABASE_URL", url)
    assert load_settings().database_url == url


def test_invalid_environment_rejected(monkeypatch):
    monkeypatch.setenv("APP_ENV", "staging-ish")
    with pytest.raises(ConfigurationError):
        load_settings()


def test_invalid_log_level_rejected(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "LOUD")
    with pytest.raises(ConfigurationError):
        load_settings()


def test_production_refuses_sqlite(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ConfigurationError):
        load_settings()


def test_ai_key_never_in_repr(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-very-secret")
    settings = load_settings()
    assert settings.ai_configured
    assert "sk-test-very-secret" not in repr(settings)


def test_ai_not_configured_when_blank(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "   ")
    assert not load_settings().ai_configured


def test_ai_defaults(monkeypatch):
    s = load_settings()
    assert s.ai_provider == "openai" and s.provider.base_url is None
    assert (s.ai_timeout_seconds, s.ai_max_retries) == (60.0, 2)
    assert not s.ai_ready and not s.ai_pricing_configured


def test_groq_provider_reads_its_own_key_and_model(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "Groq")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    monkeypatch.setenv("OPENAI_MODEL", "openai-model")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-secret")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    s = load_settings()
    assert s.ai_provider == "groq"
    assert s.ai_api_key == "gsk-test-secret" and s.ai_model == "openai/gpt-oss-120b"
    assert s.provider.base_url == "https://api.groq.com/openai/v1"
    assert s.ai_ready
    assert "gsk-test-secret" not in repr(s)


def test_groq_not_ready_with_only_openai_credentials(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "groq")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    monkeypatch.setenv("OPENAI_MODEL", "m")
    assert not load_settings().ai_ready


def test_google_provider_reads_its_own_key_and_model(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "Google")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-groq")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-secret")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-flash-lite-latest")
    s = load_settings()
    assert s.ai_provider == "google" and s.provider.label == "Google AI Studio"
    assert s.ai_api_key == "gemini-test-secret" and s.ai_model == "gemini-flash-lite-latest"
    assert s.provider.base_url == "https://generativelanguage.googleapis.com/v1beta/openai/"
    assert s.provider.api == "chat" and s.ai_ready
    assert "gemini-test-secret" not in repr(s)


def test_google_not_ready_with_only_groq_credentials(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "google")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-groq")
    monkeypatch.setenv("GROQ_MODEL", "m")
    assert not load_settings().ai_ready


def test_responses_providers_keep_the_responses_api(monkeypatch):
    for key in ("openai", "groq"):
        monkeypatch.setenv("AI_PROVIDER", key)
        assert load_settings().provider.api == "responses"


def _google_main(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "google")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-secret")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-flash-lite-latest")


def test_fallback_provider_reads_its_own_key_and_model(monkeypatch):
    _google_main(monkeypatch)
    monkeypatch.setenv("AI_FALLBACK_PROVIDER", "Groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-fallback-secret")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    s = load_settings()
    assert (s.ai_provider, s.ai_fallback_provider) == ("google", "groq")
    assert s.ai_api_key == "gemini-test-secret" and s.ai_fallback_api_key == "gsk-fallback-secret"
    assert s.ai_fallback_model == "openai/gpt-oss-120b" and s.fallback.label == "Groq"
    assert s.ai_fallback_cooldown_seconds == 60.0
    assert "gsk-fallback-secret" not in repr(s) and "gemini-test-secret" not in repr(s)


def test_no_fallback_by_default(monkeypatch):
    _google_main(monkeypatch)
    s = load_settings()
    assert s.ai_fallback_provider is None and s.fallback is None and s.ai_fallback_api_key is None


@pytest.mark.parametrize("value, message", [
    ("somecloud", "AI_FALLBACK_PROVIDER must be one of"),
    ("google", "different from AI_PROVIDER"),
    ("groq", "needs GROQ_API_KEY and GROQ_MODEL"),
])
def test_bad_fallback_settings_refused(monkeypatch, value, message):
    _google_main(monkeypatch)
    monkeypatch.setenv("AI_FALLBACK_PROVIDER", value)
    with pytest.raises(ConfigurationError, match=message):
        load_settings()


def test_unknown_provider_rejected(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "somecloud")
    with pytest.raises(ConfigurationError):
        load_settings()


def test_ai_numeric_settings_parsed(monkeypatch):
    monkeypatch.setenv("AI_TIMEOUT_SECONDS", "15")
    monkeypatch.setenv("AI_MAX_RETRIES", "0")
    monkeypatch.setenv("AI_INPUT_COST_PER_MILLION", "1.25")
    monkeypatch.setenv("AI_OUTPUT_COST_PER_MILLION", "10")
    s = load_settings()
    assert (s.ai_timeout_seconds, s.ai_max_retries) == (15.0, 0)
    assert s.ai_pricing_configured


@pytest.mark.parametrize("name,value", [
    ("AI_TIMEOUT_SECONDS", "soon"),
    ("AI_TIMEOUT_SECONDS", "0"),
    ("AI_MAX_RETRIES", "-1"),
    ("AI_MAX_RETRIES", "2.5"),
    ("AI_INPUT_COST_PER_MILLION", "-3"),
])
def test_invalid_ai_numbers_rejected(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError):
        load_settings()


def test_ready_requires_key_and_model(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    assert not load_settings().ai_ready
    monkeypatch.setenv("OPENAI_MODEL", "m")
    assert load_settings().ai_ready


def test_mask_database_url_hides_password():
    masked = mask_database_url("postgresql://user:hunter2@host/db")
    assert "hunter2" not in masked
    assert "user" in masked and "host" in masked


def test_streamlit_secrets_are_promoted_before_reading(monkeypatch):
    """Hosted platforms supply settings as Streamlit secrets; they must reach load_settings."""
    import config as cfg

    def fake_promote():
        import os
        os.environ["DATABASE_URL"] = "postgresql+psycopg://u@secrets-host/db"
        os.environ["APP_ENV"] = "development"

    monkeypatch.setattr(cfg, "_load_streamlit_secrets", fake_promote)
    monkeypatch.delenv("DATABASE_URL")
    assert load_settings().database_url == "postgresql+psycopg://u@secrets-host/db"
