"""Application configuration.

All configuration is read from environment variables (optionally loaded from a
local ``.env`` file). Nothing secret is hardcoded. Use :func:`get_settings` to
obtain the cached settings object.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

from core.exceptions import ConfigurationError

PROJECT_ROOT = Path(__file__).resolve().parent

VALID_ENVIRONMENTS = {"development", "test", "production"}
VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
VALID_AUTH_MODES = {"local", "oidc"}
VALID_FILE_STORAGE = {"local", "supabase"}
DEFAULT_SQLITE_FILENAME = "research_room.db"


@dataclass(frozen=True)
class AIProvider:
    """An OpenAI-compatible endpoint, reached with the OpenAI SDK.

    ``api`` is the request shape the endpoint supports: ``"responses"`` (the Responses API)
    or ``"chat"`` (Chat Completions, for providers without the Responses API).
    """

    key: str
    label: str
    base_url: str | None
    api_key_env: str
    model_env: str
    api: str = "responses"


AI_PROVIDERS: dict[str, AIProvider] = {
    "openai": AIProvider("openai", "OpenAI", None, "OPENAI_API_KEY", "OPENAI_MODEL"),
    # Groq's OpenAI-compatible endpoint; Responses API + strict structured outputs
    # verified live on 2026-11-27 (see docs/reviews/milestone-03.md).
    "groq": AIProvider("groq", "Groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY", "GROQ_MODEL"),
    # Google AI Studio (Gemini). Its OpenAI-compatible endpoint has no Responses API (404),
    # so it uses Chat Completions. Strict tools, structured output and streaming verified
    # live on 2026-12-03 with gemini-flash-lite-latest.
    "google": AIProvider("google", "Google AI Studio", "https://generativelanguage.googleapis.com/v1beta/openai/",
                         "GEMINI_API_KEY", "GEMINI_MODEL", api="chat"),
}
DEFAULT_AI_PROVIDER = "openai"


@dataclass(frozen=True)
class Settings:
    app_env: str
    database_url: str
    storage_dir: Path
    log_level: str
    ai_provider: str = DEFAULT_AI_PROVIDER
    ai_api_key: str | None = None
    ai_model: str | None = None
    # Optional backup provider, used when the main one is rate-limited or unavailable.
    ai_fallback_provider: str | None = None
    ai_fallback_api_key: str | None = field(default=None, repr=False)
    ai_fallback_model: str | None = None
    ai_fallback_cooldown_seconds: float = 60.0
    ai_timeout_seconds: float = 60.0
    ai_max_retries: int = 2
    # Prices are deployment configuration, not code: they change over time.
    # When unset, token usage is still logged but cost is recorded as unknown.
    ai_input_cost_per_million: float | None = None
    ai_output_cost_per_million: float | None = None
    # The backup provider's prices (SR-07). When unset, a backup call is charged at the highest
    # configured price, never as free.
    ai_fallback_input_cost_per_million: float | None = None
    ai_fallback_output_cost_per_million: float | None = None
    # Optional daily caps (UTC day). Each AI call first reserves its largest possible usage, so
    # parallel calls can't take the total past a cap (P0 T11).
    ai_daily_token_limit: int | None = None
    ai_daily_cost_limit_usd: float | None = None
    # Per-person share of the daily caps, and the part kept free before anyone may borrow
    # beyond their share (PRODUCT_AUDIT.md §C8.2, D-28). A share of 1.0 turns shares off.
    ai_user_daily_share: float = 0.40
    ai_shared_reserve: float = 0.25
    # Per-person request limits (D-28). RATE_LIMITS_ENABLED=false switches them off.
    rate_limits_enabled: bool = True
    ai_requests_per_10_minutes: int = 30
    uploads_per_hour: int = 20
    # Optional; OpenAlex works without a key on a small shared daily budget.
    openalex_api_key: str | None = None
    max_upload_mb: int = 25
    log_format: str = "text"
    # Authentication: "local" (development only) or "oidc" (Supabase Auth sign-in tokens; required in production).
    auth_mode: str = "local"
    local_user_email: str = "local-owner@research-room.local"
    # First sign-in with this email becomes owner when no owner exists yet (oidc mode).
    bootstrap_admin_email: str | None = None
    # API (AI-native Phase 0): Supabase Auth issues the tokens the API accepts.
    # SUPABASE_URL locates the project's signing keys (JWKS); SUPABASE_JWT_SECRET is only
    # for projects still on the legacy shared-secret (HS256) signing.
    supabase_url: str | None = None
    supabase_jwt_secret: str | None = None
    # Sign-in methods whose emails are trusted. Default: Google only, so nobody can create
    # an email/password account with someone else's address and inherit their role.
    supabase_auth_providers: tuple[str, ...] = ("google",)
    api_cors_origins: tuple[str, ...] = ()
    # Where uploaded documents are kept (Phase 3): "local" (STORAGE_DIR on this machine) or
    # "supabase" (Supabase Storage, a private bucket; survives restarts and redeploys).
    file_storage: str = "local"
    supabase_secret_key: str | None = None  # server-side only; never sent to a browser
    supabase_storage_bucket: str = "documents"
    # Background work (Phase 4): agent runs and scheduled jobs are queued in the database and
    # run by a worker inside the API process. The poller (which picks up queued, scheduled and
    # orphaned work) is off in tests, which drain the queue themselves.
    worker_enabled: bool = True
    worker_concurrency: int = 2  # jobs at once; the AI provider's per-minute limit is the real cap
    # Shared secret for the nightly trigger (POST /api/v1/schedules/discovery). Unset: refused.
    cron_secret: str | None = None
    # The account the nightly Discovery agent acts as (it needs the editor role or higher).
    # Unset: the earliest active owner.
    discovery_run_as: str | None = None
    # Search by meaning (Phase 6): "none" (keyword search only) or "supabase" (Supabase's
    # built-in gte-small model, run by the `embed` Edge Function in supabase/functions/embed).
    embeddings_provider: str = "none"
    embeddings_url: str | None = None      # default: <SUPABASE_URL>/functions/v1/embed
    embeddings_secret: str | None = None   # shared with the function (its EMBED_SECRET)
    # Automatic full texts: when a source is registered, look for a legitimate open-access copy
    # (OpenAlex locations, arXiv; Unpaywall when UNPAYWALL_EMAIL is set) and attach it as a
    # document. Off in tests, which never touch the network.
    fulltext_fetch: bool = True
    unpaywall_email: str | None = None     # Unpaywall asks callers to identify with an email

    @property
    def embeddings_ready(self) -> bool:
        return self.embeddings_provider != "none" and bool(self.embeddings_url and self.embeddings_secret)

    @property
    def documents_dir(self) -> Path:
        return self.storage_dir / "documents"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def provider(self) -> AIProvider:
        return AI_PROVIDERS[self.ai_provider]

    @property
    def ai_configured(self) -> bool:
        """True when an API key is present. Never exposes the key itself."""
        return bool(self.ai_api_key)

    @property
    def ai_ready(self) -> bool:
        """True when both a key and a model are configured for the active provider."""
        return bool(self.ai_api_key and self.ai_model)

    @property
    def fallback(self) -> AIProvider | None:
        return AI_PROVIDERS[self.ai_fallback_provider] if self.ai_fallback_provider else None

    @property
    def ai_pricing_configured(self) -> bool:
        return self.ai_input_cost_per_million is not None and self.ai_output_cost_per_million is not None

    def __repr__(self) -> str:  # keep secrets out of logs and tracebacks
        return (
            f"Settings(app_env={self.app_env!r}, database_url=<redacted>, "
            f"storage_dir={str(self.storage_dir)!r}, log_level={self.log_level!r}, "
            f"ai_provider={self.ai_provider!r}, ai_configured={self.ai_configured}, "
            f"ai_model={self.ai_model!r}, ai_fallback_provider={self.ai_fallback_provider!r}, "
            f"ai_fallback_model={self.ai_fallback_model!r}, file_storage={self.file_storage!r})"
        )


def _resolve_storage_dir(raw: str) -> Path:
    path = Path(raw).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


def _resolve_database_url(raw: str | None, storage_dir: Path) -> str:
    """Return a usable SQLAlchemy URL.

    Relative SQLite file paths are resolved against the project root so the
    application behaves the same regardless of the working directory.
    """
    if not raw:
        return f"sqlite:///{storage_dir / DEFAULT_SQLITE_FILENAME}"

    prefix = "sqlite:///"
    if raw.startswith(prefix) and raw != "sqlite:///:memory:":
        db_path = Path(raw[len(prefix):])
        if not db_path.is_absolute():
            return f"{prefix}{PROJECT_ROOT / db_path}"
    return raw


def _env(name: str) -> str | None:
    return os.getenv(name, "").strip() or None


def load_settings(env_file: Path | None = None) -> Settings:
    """Build settings from the environment. Raises ConfigurationError on bad values."""
    load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)

    app_env = os.getenv("APP_ENV", "development").strip().lower()
    if app_env not in VALID_ENVIRONMENTS:
        raise ConfigurationError(
            f"APP_ENV must be one of {sorted(VALID_ENVIRONMENTS)}, got {app_env!r}"
        )

    log_level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    if log_level not in VALID_LOG_LEVELS:
        raise ConfigurationError(
            f"LOG_LEVEL must be one of {sorted(VALID_LOG_LEVELS)}, got {log_level!r}"
        )

    storage_dir = _resolve_storage_dir(os.getenv("STORAGE_DIR", "storage").strip() or "storage")
    database_url = _resolve_database_url(os.getenv("DATABASE_URL", "").strip(), storage_dir)

    if app_env == "production" and database_url.startswith("sqlite"):
        raise ConfigurationError("Production requires a PostgreSQL DATABASE_URL, not SQLite.")

    auth_mode = (_env("AUTH_MODE") or "local").lower()
    if auth_mode not in VALID_AUTH_MODES:
        raise ConfigurationError(f"AUTH_MODE must be one of {sorted(VALID_AUTH_MODES)}, got {auth_mode!r}")
    if app_env == "production" and auth_mode != "oidc":
        raise ConfigurationError("Production requires AUTH_MODE=oidc (real sign-in); local mode is for development.")

    file_storage = (_env("FILE_STORAGE") or "local").lower()
    if file_storage not in VALID_FILE_STORAGE:
        raise ConfigurationError(f"FILE_STORAGE must be one of {sorted(VALID_FILE_STORAGE)}, got {file_storage!r}")
    supabase_url = (_env("SUPABASE_URL") or "").rstrip("/") or None
    if file_storage == "supabase" and not (supabase_url and _env("SUPABASE_SECRET_KEY")):
        raise ConfigurationError("FILE_STORAGE=supabase needs SUPABASE_URL and SUPABASE_SECRET_KEY.")

    embeddings_provider = (_env("EMBEDDINGS_PROVIDER") or "none").lower()
    if embeddings_provider not in ("none", "supabase"):
        raise ConfigurationError(f"EMBEDDINGS_PROVIDER must be none or supabase, got {embeddings_provider!r}")

    provider_key = (_env("AI_PROVIDER") or DEFAULT_AI_PROVIDER).lower()
    if provider_key not in AI_PROVIDERS:
        raise ConfigurationError(f"AI_PROVIDER must be one of {sorted(AI_PROVIDERS)}, got {provider_key!r}")
    provider = AI_PROVIDERS[provider_key]

    fallback_key = (_env("AI_FALLBACK_PROVIDER") or "").lower() or None
    fallback = None
    if fallback_key:
        if fallback_key not in AI_PROVIDERS:
            raise ConfigurationError(
                f"AI_FALLBACK_PROVIDER must be one of {sorted(AI_PROVIDERS)}, got {fallback_key!r}")
        if fallback_key == provider_key:
            raise ConfigurationError("AI_FALLBACK_PROVIDER must be different from AI_PROVIDER.")
        fallback = AI_PROVIDERS[fallback_key]
        if not (_env(fallback.api_key_env) and _env(fallback.model_env)):
            raise ConfigurationError(
                f"AI_FALLBACK_PROVIDER={fallback_key} needs {fallback.api_key_env} and {fallback.model_env}.")

    return Settings(
        app_env=app_env,
        database_url=database_url,
        storage_dir=storage_dir,
        log_level=log_level,
        ai_provider=provider_key,
        ai_api_key=_env(provider.api_key_env),
        ai_model=_env(provider.model_env),
        ai_fallback_provider=fallback_key,
        ai_fallback_api_key=_env(fallback.api_key_env) if fallback else None,
        ai_fallback_model=_env(fallback.model_env) if fallback else None,
        ai_fallback_cooldown_seconds=_number("AI_FALLBACK_COOLDOWN_SECONDS", float, 60.0, minimum=0),
        ai_timeout_seconds=_number("AI_TIMEOUT_SECONDS", float, 60.0, minimum=1),
        ai_max_retries=_number("AI_MAX_RETRIES", int, 2, minimum=0),
        ai_input_cost_per_million=_number("AI_INPUT_COST_PER_MILLION", float, None, minimum=0),
        ai_output_cost_per_million=_number("AI_OUTPUT_COST_PER_MILLION", float, None, minimum=0),
        ai_fallback_input_cost_per_million=_number("AI_FALLBACK_INPUT_COST_PER_MILLION", float, None, minimum=0),
        ai_fallback_output_cost_per_million=_number("AI_FALLBACK_OUTPUT_COST_PER_MILLION", float, None, minimum=0),
        ai_daily_token_limit=_number("AI_DAILY_TOKEN_LIMIT", int, None, minimum=1),
        ai_daily_cost_limit_usd=_number("AI_DAILY_COST_LIMIT_USD", float, None, minimum=0),
        ai_user_daily_share=_fraction("AI_USER_DAILY_SHARE", 0.40, minimum=0.05, maximum=1.0),
        ai_shared_reserve=_fraction("AI_SHARED_RESERVE", 0.25, minimum=0.0, maximum=0.9),
        rate_limits_enabled=(_env("RATE_LIMITS_ENABLED") or "true").lower() not in ("false", "0", "no", "off"),
        ai_requests_per_10_minutes=_number("AI_REQUESTS_PER_10_MINUTES", int, 30, minimum=1),
        uploads_per_hour=_number("UPLOADS_PER_HOUR", int, 20, minimum=1),
        openalex_api_key=_env("OPENALEX_API_KEY"),
        max_upload_mb=_number("MAX_UPLOAD_MB", int, 25, minimum=1),
        log_format="json" if (_env("LOG_FORMAT") or "").lower() == "json" else "text",
        auth_mode=auth_mode,
        local_user_email=_env("LOCAL_USER_EMAIL") or "local-owner@research-room.local",
        bootstrap_admin_email=_env("BOOTSTRAP_ADMIN_EMAIL"),
        supabase_url=supabase_url,
        supabase_jwt_secret=_env("SUPABASE_JWT_SECRET"),
        supabase_auth_providers=_csv("SUPABASE_AUTH_PROVIDERS", lower=True) or ("google",),
        api_cors_origins=_csv("API_CORS_ORIGINS"),
        file_storage=file_storage,
        supabase_secret_key=_env("SUPABASE_SECRET_KEY"),
        supabase_storage_bucket=_env("SUPABASE_STORAGE_BUCKET") or "documents",
        worker_enabled=(_env("WORKER_ENABLED") or ("false" if app_env == "test" else "true")).lower()
        in ("1", "true", "yes", "on"),
        worker_concurrency=_number("WORKER_CONCURRENCY", int, 2, minimum=1),
        cron_secret=_env("CRON_SECRET"),
        discovery_run_as=(_env("DISCOVERY_RUN_AS") or "").lower() or None,
        embeddings_provider=embeddings_provider,
        embeddings_url=_env("EMBEDDINGS_URL") or (f"{supabase_url}/functions/v1/embed" if supabase_url else None),
        embeddings_secret=_env("EMBEDDINGS_SECRET"),
        fulltext_fetch=(_env("FULLTEXT_FETCH") or ("false" if app_env == "test" else "true")).lower()
        in ("1", "true", "yes", "on"),
        unpaywall_email=_env("UNPAYWALL_EMAIL"),
    )


def _csv(name: str, *, lower: bool = False) -> tuple[str, ...]:
    """Comma-separated values; trailing slashes trimmed (URLs), optionally lower-cased."""
    parts = (p.strip().rstrip("/") for p in (os.getenv(name) or "").split(","))
    return tuple(p.lower() if lower else p for p in parts if p)


def _number(name: str, kind: type, default, *, minimum: float):
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = kind(raw)
    except ValueError:
        raise ConfigurationError(f"{name} must be a {kind.__name__}, got {raw!r}") from None
    if value < minimum:
        raise ConfigurationError(f"{name} must be at least {minimum}, got {value}")
    return value


def _fraction(name: str, default: float, *, minimum: float, maximum: float) -> float:
    value = _number(name, float, default, minimum=minimum)
    if value > maximum:
        raise ConfigurationError(f"{name} must be at most {maximum}, got {value}")
    return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()


def reset_settings_cache() -> None:
    """Clear cached settings (used by tests after changing the environment)."""
    get_settings.cache_clear()
