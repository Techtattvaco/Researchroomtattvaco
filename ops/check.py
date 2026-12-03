"""Pre-flight check for a Research Room deployment.

    python -m ops.check

Prints PASS / WARN / FAIL lines; exits 1 if anything FAILs. Run it after
deploying or upgrading, before sending users to the app.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import PROJECT_ROOT

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"


def run_checks() -> list[tuple[str, str, str]]:
    results: list[tuple[str, str, str]] = []

    def add(status, name, detail):
        results.append((status, name, detail))

    try:
        from config import load_settings
        settings = load_settings()
        add(PASS, "configuration", f"APP_ENV={settings.app_env}, AUTH_MODE={settings.auth_mode}")
    except Exception as exc:  # ConfigurationError and friends
        add(FAIL, "configuration", str(exc))
        return results

    from core.database import check_connection, get_schema_status
    from core.exceptions import DatabaseError
    from core.security import mask_database_url

    try:
        check_connection(settings.database_url)
        add(PASS, "database", mask_database_url(settings.database_url))
        status = get_schema_status(settings.database_url)
        if status.is_up_to_date:
            add(PASS, "schema", f"at latest revision {status.head_revision}")
        elif status.is_ahead:
            add(WARN, "schema", f"at {status.current_revision}, newer than this code ({status.head_revision}): "
                                "deploy the latest code")
        else:
            add(FAIL, "schema", f"at {status.current_revision}, latest is {status.head_revision}: run alembic upgrade head")
    except DatabaseError as exc:
        add(FAIL, "database", str(exc))

    if settings.app_env == "production" and settings.is_sqlite:
        add(FAIL, "database engine", "production must use PostgreSQL")

    if settings.file_storage == "supabase":
        from integrations.file_store import FileStoreError, build_file_store

        try:
            private = build_file_store(settings).bucket_is_private()
            add(PASS if private else FAIL, "document storage",
                f"Supabase Storage bucket {settings.supabase_storage_bucket!r}"
                + ("" if private else " is PUBLIC: make it private in Supabase → Storage"))
        except FileStoreError as exc:
            add(FAIL, "document storage", exc.user_message)
    else:
        try:
            settings.documents_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=settings.documents_dir):
                pass
            add(PASS, "storage", f"writable: {settings.storage_dir}")
        except OSError as exc:
            add(FAIL, "storage", f"{settings.storage_dir} not writable: {exc}")

    if settings.auth_mode == "oidc":
        secrets = PROJECT_ROOT / ".streamlit" / "secrets.toml"
        add(PASS if secrets.exists() else FAIL, "sign-in secrets",
            ".streamlit/secrets.toml present" if secrets.exists() else ".streamlit/secrets.toml missing ([auth] section)")
        add(PASS if importlib.util.find_spec("authlib") else FAIL, "Authlib",
            "installed" if importlib.util.find_spec("authlib") else "missing: pip install 'Authlib>=1.3.2'")
        if secrets.exists() and secrets.stat().st_mode & 0o077:
            add(WARN, "secrets permissions", "secrets.toml is readable by other users; chmod 600 it")
    else:
        add(WARN if settings.app_env == "development" else FAIL, "sign-in",
            "local development identity (no sign-in) — never expose this on a network")

    env_file = PROJECT_ROOT / ".env"
    if env_file.exists() and env_file.stat().st_mode & 0o077:
        add(WARN, ".env permissions", ".env is readable by other users; chmod 600 it")

    if settings.ai_ready:
        add(PASS, "AI provider", f"{settings.provider.label} · {settings.ai_model}")
    else:
        add(WARN, "AI provider", "not configured: AI features will be disabled")
    if settings.ai_ready and settings.fallback:
        add(PASS, "AI fallback", f"{settings.fallback.label} · {settings.ai_fallback_model} "
                                 "(used when the main provider is rate-limited or unavailable)")
    if settings.ai_ready and not (settings.ai_daily_token_limit or settings.ai_daily_cost_limit_usd):
        add(WARN, "AI spend cap", "no daily cap: set AI_DAILY_TOKEN_LIMIT and/or AI_DAILY_COST_LIMIT_USD")

    backups = Path(os.environ.get("RR_BACKUP_DIR", PROJECT_ROOT / "backups"))
    latest = max((p for p in backups.glob("research-room-*") if p.is_dir()), default=None)
    if latest is None:
        add(WARN, "backups", f"none found in {backups}: schedule `python -m ops.backup create`")
    else:
        when = datetime.strptime(latest.name.removeprefix("research-room-"), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        age = datetime.now(timezone.utc) - when
        add(PASS if age < timedelta(hours=26) else WARN, "backups", f"latest {latest.name} ({age.days}d old)")
    return results


def main() -> int:
    results = run_checks()
    for status, name, detail in results:
        print(f"{status:4}  {name:20} {detail}")
    failed = any(s == FAIL for s, _, _ in results)
    print("\nRESULT: " + ("FAIL" if failed else "OK"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
