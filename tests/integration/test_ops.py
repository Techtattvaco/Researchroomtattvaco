"""Backups, log redaction and the pre-flight check."""

import json
import logging
import os
import stat
import tarfile

import pytest

from core.logging_config import JsonFormatter, RedactingFilter, redact
from ops import backup, check
from services import document_service, research_service, source_service
from integrations.sources.openalex import normalize_work
from schemas.research import ResearchInput
from tests.fixtures.documents import PORT_TEXT, make_pdf
from tests.fixtures.openalex import work


# --- Redaction -----------------------------------------------------------------------------

@pytest.mark.parametrize("raw,secret", [
    ("calling with gsk_FAKEtestvalue0123456789", "FAKEtestvalue0123456789"),
    ("key sk-proj-abcdefghijklmnopqrstu failed", "abcdefghijklmnopqrstu"),
    ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload", "eyJhbGciOiJIUzI1NiJ9"),
    ("postgresql+psycopg://rr:hunter2secret@db:5432/rr", "hunter2secret"),
    ("GET /works?api_key=abc123def456&search=x", "abc123def456"),
    # SR-01: key formats the original patterns missed
    ("google key AIzaSyA1b2C3d4E5f6G7h8I9j0KlMnOpQrStUv rejected", "SyA1b2C3d4E5f6G7h8I9j0KlMnOpQrStUv"),
    ("POST https://x.googleapis.com/v1/models?key=SECRETVALUE123", "SECRETVALUE123"),
    ("supabase sb_secret_abcDEF1234567890xyz failed", "abcDEF1234567890xyz"),
    ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk", "dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
])
def test_redact_masks_secrets(raw, secret):
    assert secret not in redact(raw)


def test_filter_redacts_args_and_tracebacks():
    record = logging.LogRecord("research_room.x", logging.ERROR, __file__, 1, "token %s", ("gsk_abcdefghijklmnopq",), None)
    try:
        raise RuntimeError("leaked postgresql://u:pw12345@h/db")
    except RuntimeError:
        import sys
        record.exc_info = sys.exc_info()
    RedactingFilter().filter(record)
    text = record.getMessage()
    assert "abcdefghijklmnopq" not in text and "pw12345" not in text and "RuntimeError" in text


def test_ordinary_text_is_left_alone():
    text = "job 12 dedupe_key=deep:7 finished; token count 900; Calicut in AIzawl district"
    assert redact(text) == text


def test_app_startup_installs_redaction_on_app_root_and_library_loggers(monkeypatch):
    """SR-01: the filter was defined but never installed. Startup installs it, and library
    loggers (here httpx, through the root handler) are masked too."""
    import io

    from api.main import create_app
    from core import logging_config

    monkeypatch.setattr(logging_config, "_CONFIGURED", False)
    app_logger = logging.getLogger("research_room")
    saved = list(app_logger.handlers), app_logger.propagate
    stream = io.StringIO()
    root_handler = logging.StreamHandler(stream)
    logging.getLogger().addHandler(root_handler)
    try:
        create_app()
        assert any(isinstance(f, RedactingFilter) for h in app_logger.handlers for f in h.filters)
        assert any(isinstance(f, RedactingFilter) for f in root_handler.filters)
        logging.getLogger("httpx").warning("HTTP request: GET https://api.example/v1?key=AIzaSyA1b2C3d4E5f6G7h8I9j0KlMnOpQrStUv")
        assert "AIzaSy" not in stream.getvalue() and "key=***" in stream.getvalue()
    finally:
        logging.getLogger().removeHandler(root_handler)
        for h in app_logger.handlers[len(saved[0]):]:
            app_logger.removeHandler(h)
        app_logger.propagate = saved[1]


def test_json_formatter():
    record = logging.LogRecord("research_room.x", logging.INFO, __file__, 1, "hello", (), None)
    data = json.loads(JsonFormatter().format(record))
    assert data["level"] == "INFO" and data["message"] == "hello" and data["ts"].endswith("+00:00")


# --- Backups -----------------------------------------------------------------------------

import shutil

_needs_pg_dump = pytest.mark.skipif(
    bool(os.environ.get("RR_TEST_POSTGRES_URL")) and shutil.which("pg_dump") is None,
    reason="PostgreSQL backups need pg_dump (PostgreSQL client tools); verified in the container image",
)

@pytest.fixture
def workspace(migrated_db):
    sid = research_service.create_session(ResearchInput(title="Ports", research_question="How did winds shape trade?"))
    src = source_service.register_candidate(sid, normalize_work(work(1)), "q").source_id
    document_service.upload_document(sid, src, "a.pdf", make_pdf([PORT_TEXT]))
    return sid


@_needs_pg_dump
def test_backup_create_verify_and_contents(workspace, tmp_path):
    path = backup.create(tmp_path / "backups")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o700
    manifest = backup.verify(path)
    assert manifest["row_counts"]["research_sessions"] == 1 and manifest["row_counts"]["document_chunks"] == 1
    db_file = "database.pgdump" if manifest["database"] == "postgresql" else "database.sqlite3"
    assert manifest["schema_revision"] and set(manifest["files"]) == {db_file, "documents.tar.gz"}
    with tarfile.open(path / "documents.tar.gz") as tar:
        assert any(m.name.endswith(".pdf") for m in tar.getmembers())
    for f in path.iterdir():
        assert stat.S_IMODE(os.stat(f).st_mode) == 0o600


@_needs_pg_dump
def test_verify_detects_tampering(workspace, tmp_path):
    path = backup.create(tmp_path / "backups")
    with open(path / "documents.tar.gz", "ab") as fh:
        fh.write(b"tampered")
    with pytest.raises(backup.BackupError, match="checksum"):
        backup.verify(path)


def test_retention_keeps_newest(workspace, tmp_path):
    dest = tmp_path / "backups"
    for stamp in ("20260101T000000Z", "20260102T000000Z", "20260103T000000Z"):
        (dest / f"research-room-{stamp}").mkdir(parents=True)
    removed = backup.prune(dest, keep=2)
    assert [p.name for p in removed] == ["research-room-20260101T000000Z"]


def test_pg_dump_password_not_in_argv(tmp_path):
    argv, env = backup.pg_dump_command("postgresql+psycopg://rr:s3cret@db.internal:5433/rr", tmp_path / "x")
    assert "s3cret" not in " ".join(argv) and env["PGPASSWORD"] == "s3cret"
    assert "--host=db.internal" in argv and "--port=5433" in argv and argv[-1] == "rr"
    assert argv[0].endswith("pg_dump")


def test_backup_refuses_unmigrated(database_url, tmp_path):
    with pytest.raises(backup.BackupError, match="migrate first"):
        backup.create(tmp_path / "b")


# --- Pre-flight check ----------------------------------------------------------------------

def test_check_flags_unmigrated_and_production_risks(database_url, monkeypatch):
    results = {name: (status, detail) for status, name, detail in check.run_checks()}
    assert results["schema"][0] == "FAIL"
    assert results["sign-in"][0] == "FAIL", "APP_ENV=test with local sign-in is not acceptable outside development"


def test_check_passes_on_migrated_dev(migrated_db, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    results = {name: status for status, name, _ in check.run_checks()}
    assert results["schema"] == "PASS" and results["database"] == "PASS" and results["storage"] == "PASS"
    assert results["sign-in"] == "WARN"
