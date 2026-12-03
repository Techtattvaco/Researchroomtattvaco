"""Database engine, sessions and schema status.

Schema changes are managed exclusively by Alembic (see ``migrations/``).
``Base.metadata.create_all()`` is deliberately not used by the application.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from config import PROJECT_ROOT, get_settings
from core.exceptions import DatabaseError

ALEMBIC_INI = PROJECT_ROOT / "alembic.ini"


def _enable_sqlite_foreign_keys(dbapi_connection, _record) -> None:
    # SQLite does not enforce foreign keys unless asked to, per connection.
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@lru_cache(maxsize=4)
def get_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_settings().database_url
    connect_args: dict = {}
    if url.startswith("sqlite"):
        # The API serves requests (and the worker runs jobs) on several threads.
        connect_args["check_same_thread"] = False
        if url.startswith("sqlite:///") and url != "sqlite:///:memory:":
            db_dir = Path(url[len("sqlite:///"):]).parent
            try:
                db_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise DatabaseError(f"Cannot create SQLite directory {db_dir}: {exc.strerror}") from exc

    try:
        engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
    except ImportError as exc:  # e.g. PostgreSQL URL without psycopg installed
        raise DatabaseError(f"Database driver not installed: {exc.name}") from exc
    except ArgumentError as exc:
        raise DatabaseError("DATABASE_URL is not a valid SQLAlchemy URL") from exc
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    return engine


@lru_cache(maxsize=4)
def _session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(database_url), expire_on_commit=False)


def reset_engine_cache() -> None:
    """Dispose cached engines and session factories (used by tests)."""
    _session_factory.cache_clear()
    get_engine.cache_clear()


@contextmanager
def session_scope(database_url: str | None = None) -> Iterator[Session]:
    """Transactional session: commits on success, rolls back on error."""
    session = _session_factory(database_url)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_connection(database_url: str | None = None) -> None:
    """Raise DatabaseError if the database cannot be reached."""
    try:
        with get_engine(database_url).connect() as conn:
            conn.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise DatabaseError(f"Cannot connect to database: {exc.__class__.__name__}") from exc


@dataclass(frozen=True)
class SchemaStatus:
    current_revision: str | None
    head_revision: str | None
    # False when the database is at a revision this code has no migration for: it was
    # upgraded by a newer release that isn't deployed here yet.
    current_known: bool = True

    @property
    def is_initialized(self) -> bool:
        return self.current_revision is not None

    @property
    def is_up_to_date(self) -> bool:
        return self.current_revision is not None and self.current_revision == self.head_revision

    @property
    def is_ahead(self) -> bool:
        """The database is newer than this code (a migration applied before its code deployed)."""
        return self.current_revision is not None and not self.current_known

    @property
    def is_compatible(self) -> bool:
        """Safe to run this code: up to date, or ahead. Migrations only add (expand first,
        never drop in the same release), so older code keeps working on a newer schema. A
        database *behind* the code is not compatible: the code may need tables it lacks."""
        return self.is_up_to_date or self.is_ahead


def get_schema_status(database_url: str | None = None) -> SchemaStatus:
    """Compare the database's Alembic revision with the latest migration."""
    from alembic.config import Config
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    head = script.get_current_head()
    try:
        with get_engine(database_url).connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
    except SQLAlchemyError as exc:
        raise DatabaseError(f"Cannot read schema revision: {exc.__class__.__name__}") from exc
    return SchemaStatus(current_revision=current, head_revision=head,
                        current_known=current is None or _known_revision(script, current))


def _known_revision(script, revision: str) -> bool:
    try:
        return script.get_revision(revision) is not None
    except Exception:  # alembic raises for a revision id it has no file for
        return False
