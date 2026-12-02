"""Database connection, schema status, and constraint enforcement."""

import pytest
from sqlalchemy.exc import IntegrityError

from core.database import check_connection, get_schema_status, session_scope
from core.enums import ClaimStatus, ConfidenceLevel, EvidenceRelationship
from core.exceptions import DatabaseError
from core.models import Claim, ClaimEvidence, Evidence, Project, ResearchSession, Source


def test_connection_succeeds(database_url):
    check_connection()


def test_connection_failure_raises_database_error():
    with pytest.raises(DatabaseError):
        check_connection("sqlite:////nonexistent-dir-xyz/forbidden/db.sqlite")


def test_missing_driver_raises_database_error():
    with pytest.raises(DatabaseError, match="driver not installed"):
        check_connection("postgresql+pg8000://u@localhost/rr")  # pg8000 is deliberately not a dependency


def test_malformed_url_raises_database_error():
    with pytest.raises(DatabaseError):
        check_connection("not a url")


def test_unmigrated_database_reports_not_initialised(database_url):
    status = get_schema_status()
    assert status.current_revision is None
    assert status.head_revision is not None
    assert not status.is_initialized


def test_migrated_database_reports_up_to_date(migrated_db):
    assert get_schema_status().is_up_to_date


def _session_with_claim(session, **claim_kwargs):
    rs = ResearchSession(title="t", research_question="q?")
    session.add(rs)
    session.flush()
    claim = Claim(research_session_id=rs.id, claim_text="c", **claim_kwargs)
    session.add(claim)
    session.flush()
    return rs, claim


def test_round_trip_and_defaults(migrated_db):
    with session_scope() as s:
        project = Project(title="Monsoon Archive")
        s.add(project)
        s.flush()
        rs = ResearchSession(project_id=project.id, title="t", research_question="q?")
        s.add(rs)
        s.flush()
        assert project.status == "active"
        assert project.project_type == "undecided"
        assert rs.status == "draft"
        assert rs.created_at.tzinfo is not None


def test_foreign_keys_enforced_on_sqlite(migrated_db):
    with pytest.raises(IntegrityError), session_scope() as s:
        s.add(Claim(research_session_id=9999, claim_text="orphan"))


def test_invalid_claim_status_rejected(migrated_db):
    with pytest.raises(IntegrityError), session_scope() as s:
        _session_with_claim(s, verification_status="probably_true")


def test_confidence_requires_rationale(migrated_db):
    with pytest.raises(IntegrityError), session_scope() as s:
        _session_with_claim(s, confidence_level=ConfidenceLevel.HIGH)


def test_confidence_with_rationale_accepted(migrated_db):
    with session_scope() as s:
        _, claim = _session_with_claim(
            s,
            verification_status=ClaimStatus.SUPPORTED,
            confidence_level=ConfidenceLevel.MEDIUM,
            confidence_rationale="Two independent primary sources agree.",
        )
        assert claim.id is not None


def test_evidence_survives_claim_deletion(migrated_db):
    """Spec §04.4: evidence is not deleted when a claim is removed or disputed."""
    with session_scope() as s:
        _, claim = _session_with_claim(s)
        source = Source(title="District Gazetteer, 1909")
        s.add(source)
        s.flush()
        ev = Evidence(source_id=source.id, excerpt="...", locator_type="page", locator_value="42")
        s.add(ev)
        s.flush()
        s.add(ClaimEvidence(claim_id=claim.id, evidence_id=ev.id,
                            relationship_type=EvidenceRelationship.SUPPORTS))
        s.flush()
        ev_id = ev.id
        s.delete(claim)

    with session_scope() as s:
        assert s.get(Evidence, ev_id) is not None
        assert s.query(ClaimEvidence).count() == 0


def test_source_with_evidence_cannot_be_deleted(migrated_db):
    with pytest.raises(IntegrityError), session_scope() as s:
        source = Source(title="s")
        s.add(source)
        s.flush()
        s.add(Evidence(source_id=source.id, excerpt="x"))
        s.flush()
        s.delete(source)
        s.flush()


def _stamp(database_url, revision):
    from sqlalchemy import create_engine, text

    with create_engine(database_url).begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = :r"), {"r": revision})


def test_database_ahead_of_code_is_compatible(migrated_db):
    """A migration applied before its code is deployed must not stop the running app."""
    _stamp(migrated_db, "9999_from_a_newer_release")
    status = get_schema_status()
    assert status.is_ahead and status.is_compatible and not status.is_up_to_date


def test_database_behind_code_is_not_compatible(migrated_db):
    from alembic.script import ScriptDirectory
    from tests.conftest import alembic_config

    script = ScriptDirectory.from_config(alembic_config(migrated_db))
    previous = script.get_revision(script.get_current_head()).down_revision
    _stamp(migrated_db, previous)
    status = get_schema_status()
    assert not status.is_ahead and not status.is_compatible
