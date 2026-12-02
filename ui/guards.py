"""Page-level guards: database readiness, and loading + error handling for data calls."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from core.exceptions import ResearchRoomError
from core.logging_config import get_logger
from services.workspace_service import get_system_health
from ui.components import error_state, loading

T = TypeVar("T")
log = get_logger("ui.guards")


def require_database() -> None:
    """Stop the page with an actionable error unless the database is ready."""
    health = get_system_health()
    if not health.database_reachable:
        error_state(
            "Database unavailable",
            health.error or "The database could not be reached.",
            "Check `DATABASE_URL` in your `.env` file.",
        )
        st.stop()
    if not health.schema_compatible:  # behind or uninitialised; a newer database is fine
        error_state(
            "Database not initialised" if health.schema_current is None else "Database schema out of date",
            f"Current revision: `{health.schema_current or 'none'}` · expected: `{health.schema_head}`.",
            "Run `alembic upgrade head` from the project root, then reload this page.",
        )
        st.stop()
    from ui.session import ensure_actor

    if ensure_actor() is None:
        st.stop()


def load(fn: Callable[..., T], *args, label: str = "Loading…", **kwargs) -> T:
    """Run a service call with a loading state; on failure show an error state and stop."""
    try:
        with loading(label):
            return fn(*args, **kwargs)
    except (ResearchRoomError, SQLAlchemyError) as exc:
        log.exception("Failed to load data via %s", getattr(fn, "__name__", fn))
        error_state(
            "Could not load data",
            f"{exc.__class__.__name__}. The rest of the workspace is unaffected.",
            "Reload the page. If the problem continues, check the application logs.",
        )
        st.stop()
