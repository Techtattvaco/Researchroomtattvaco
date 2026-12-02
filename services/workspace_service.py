"""Workspace headline counts and system health, consumed by the Dashboard and Settings.

Every number returned here comes from the database. Nothing is sampled or
fabricated; an empty workspace reports zeros.
"""

from __future__ import annotations

from dataclasses import dataclass

from config import get_settings
from core.access import requires
from core.database import check_connection, get_schema_status, session_scope
from core.exceptions import DatabaseError
from core.logging_config import get_logger
from core.security import mask_database_url
from repositories import workspace_repository as repo

log = get_logger("workspace_service")


@dataclass(frozen=True)
class WorkspaceOverview:
    active_projects: int = 0
    active_research_sessions: int = 0
    claims_pending_review: int = 0
    dossiers: int = 0
    discoveries_awaiting_review: int = 0


@dataclass(frozen=True)
class SystemHealth:
    app_env: str
    database_backend: str
    database_url_display: str
    database_reachable: bool
    schema_current: str | None
    schema_head: str | None
    ai_provider: str
    ai_configured: bool
    ai_model: str | None
    error: str | None = None
    schema_ahead: bool = False  # database upgraded by a newer release not deployed here yet

    @property
    def schema_up_to_date(self) -> bool:
        return self.schema_current is not None and self.schema_current == self.schema_head

    @property
    def schema_compatible(self) -> bool:
        """Up to date, or ahead of this code (see ``SchemaStatus.is_compatible``)."""
        return self.schema_up_to_date or self.schema_ahead

    @property
    def ready(self) -> bool:
        return self.database_reachable and self.schema_compatible


def get_system_health() -> SystemHealth:
    settings = get_settings()
    reachable, current, head, error, ahead = False, None, None, None, False
    try:
        check_connection()
        reachable = True
        status = get_schema_status()
        current, head, ahead = status.current_revision, status.head_revision, status.is_ahead
        if ahead:
            log.warning("Database is at revision %s, newer than this code's %s; deploy the latest code.",
                        current, head)
    except DatabaseError as exc:
        log.warning("Database health check failed: %s", exc)
        error = str(exc)

    return SystemHealth(
        app_env=settings.app_env,
        database_backend="SQLite" if settings.is_sqlite else settings.database_url.split(":", 1)[0],
        database_url_display=mask_database_url(settings.database_url),
        database_reachable=reachable,
        schema_current=current,
        schema_head=head,
        ai_provider=settings.provider.label,
        ai_configured=settings.ai_configured,
        ai_model=settings.ai_model,
        error=error,
        schema_ahead=ahead,
    )


@requires("system.view")
def admin_system_health() -> SystemHealth:
    """Full system details (database address, provider) for admins.

    ``get_system_health`` stays unguarded because every page uses its readiness
    flags; pages must only DISPLAY its details through this function.
    """
    return get_system_health()


@requires("system.view")
def health_checks() -> list[tuple[str, str, str]]:
    """The pre-flight checks (ops.check) as (status, name, detail) rows."""
    from ops.check import run_checks

    return run_checks()


def get_workspace_overview() -> WorkspaceOverview:
    """Headline counts. Caller must ensure the schema is migrated."""
    with session_scope() as session:
        return WorkspaceOverview(
            active_projects=repo.count_active_projects(session),
            active_research_sessions=repo.count_active_research_sessions(session),
            claims_pending_review=repo.count_claims_pending_review(session),
            dossiers=repo.count_dossiers(session),
            discoveries_awaiting_review=repo.count_discoveries_awaiting_review(session),
        )
