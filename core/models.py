"""SQLAlchemy ORM models — the full core data model from spec §04.

Design notes
- Status vocabularies are VARCHAR + named CHECK constraints (portable; see core/enums.py).
- All timestamps are timezone-aware and set in UTC by the application.
- A naming convention gives every constraint a deterministic name, which keeps
  Alembic migrations stable across SQLite and PostgreSQL.
- Link tables cascade on delete; evidence and sources are never cascaded away by
  claim changes (spec §04.4: do not delete evidence because a claim is disputed).
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator, UserDefinedType

from core.enums import (
    AccessStatus,
    AgentProposalKind,
    AgentProposalStatus,
    AgentRunStatus,
    AgentStepKind,
    AIRunStatus,
    ClaimOrigin,
    ClaimStatus,
    ClaimType,
    ConfidenceLevel,
    CopilotMessageStatus,
    CopilotRole,
    CreativeStatus,
    DiscoveryKind,
    DiscoveryStatus,
    DossierStatus,
    EvidenceRelationship,
    ExtractionStatus,
    FullTextStatus,
    JobStatus,
    LocatorType,
    PlanReviewStatus,
    MemberRole,
    ProductionFormat,
    ProjectStatus,
    ResearchDepth,
    ResearchSessionStatus,
    RetrievalStatus,
    SourceDependencyType,
    SourceType,
    TaskPriority,
    TaskStatus,
)

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enum_check(column: str, enum_cls: type[StrEnum], name: str | None = None) -> CheckConstraint:
    values = ", ".join(f"'{member.value}'" for member in enum_cls)
    return CheckConstraint(f"{column} IN ({values})", name=name or f"{column}_valid")


def score_check(column: str) -> CheckConstraint:
    return CheckConstraint(
        f"{column} IS NULL OR ({column} >= 0 AND {column} <= 100)", name=f"{column}_range"
    )


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TimestampMixin(CreatedAtMixin):
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


def fk(target: str, ondelete: str = "RESTRICT") -> ForeignKey:
    return ForeignKey(target, ondelete=ondelete)


# --- Identity & access ------------------------------------------------------


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (enum_check("role", MemberRole),)

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    # Authentication will use a vetted external provider (Milestone 9).
    # No password storage is implemented here.
    external_auth_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    # Workspace role, assigned by an admin (spec §10.3). Enforced in the service layer.
    role: Mapped[str] = mapped_column(String(32), default=MemberRole.VIEWER.value)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Team(CreatedAtMixin, Base):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))


class TeamMember(CreatedAtMixin, Base):
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "user_id"), enum_check("role", MemberRole))

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(fk("teams.id", "CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(fk("users.id", "CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(32), default=MemberRole.VIEWER.value)


# --- Projects & research ----------------------------------------------------


class Project(TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        enum_check("project_type", ProductionFormat),
        enum_check("status", ProjectStatus),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    project_type: Mapped[str] = mapped_column(String(32), default=ProductionFormat.UNDECIDED.value)
    status: Mapped[str] = mapped_column(String(32), default=ProjectStatus.ACTIVE.value, index=True)
    owner_id: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"), index=True)


class ProjectMember(Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id"), enum_check("role", MemberRole))

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(fk("projects.id", "CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(fk("users.id", "CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(32), default=MemberRole.VIEWER.value)


class ResearchSession(TimestampMixin, Base):
    __tablename__ = "research_sessions"
    __table_args__ = (
        enum_check("status", ResearchSessionStatus),
        enum_check("desired_depth", ResearchDepth),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(fk("projects.id", "SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    research_question: Mapped[str] = mapped_column(Text)
    purpose: Mapped[str | None] = mapped_column(Text)
    geographic_scope: Mapped[str | None] = mapped_column(String(300))
    historical_period: Mapped[str | None] = mapped_column(String(300))
    subject_categories: Mapped[list[Any]] = mapped_column(default=list)
    desired_depth: Mapped[str] = mapped_column(String(32), default=ResearchDepth.STANDARD.value)
    status: Mapped[str] = mapped_column(
        String(32), default=ResearchSessionStatus.DRAFT.value, index=True
    )
    created_by: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"), index=True)


class ResearchPlan(CreatedAtMixin, Base):
    """A versioned research plan. AI-generated plans are unreviewed until a person decides."""

    __tablename__ = "research_plans"
    __table_args__ = (
        UniqueConstraint("research_session_id", "version"),
        enum_check("review_status", PlanReviewStatus),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    research_session_id: Mapped[int] = mapped_column(
        fk("research_sessions.id", "CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    plan: Mapped[dict[str, Any]] = mapped_column()
    integrity_warnings: Mapped[list[Any]] = mapped_column(default=list)
    is_ai_generated: Mapped[bool] = mapped_column(default=True)
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_name: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[int | None] = mapped_column(Integer)
    ai_usage_log_id: Mapped[int | None] = mapped_column(fk("ai_usage_logs.id", "SET NULL"))
    review_status: Mapped[str] = mapped_column(
        String(32), default=PlanReviewStatus.UNREVIEWED.value
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ResearchTask(CreatedAtMixin, Base):
    __tablename__ = "research_tasks"
    __table_args__ = (
        enum_check("status", TaskStatus),
        enum_check("priority", TaskPriority),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    research_session_id: Mapped[int] = mapped_column(
        fk("research_sessions.id", "CASCADE"), index=True
    )
    task_type: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default=TaskStatus.PENDING.value, index=True)
    priority: Mapped[str] = mapped_column(String(32), default=TaskPriority.MEDIUM.value)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Sources & documents ----------------------------------------------------


class Source(TimestampMixin, Base):
    __tablename__ = "sources"
    __table_args__ = (
        enum_check("source_type", SourceType),
        enum_check("access_status", AccessStatus),
        enum_check("fulltext_status", FullTextStatus),
        UniqueConstraint("provider", "external_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(500))
    author: Mapped[str | None] = mapped_column(String(500))
    publisher: Mapped[str | None] = mapped_column(String(500))
    # Free text: historical sources often have partial dates ("c. 1857", "1920s").
    publication_date: Mapped[str | None] = mapped_column(String(64))
    source_type: Mapped[str] = mapped_column(String(32), default=SourceType.UNCLASSIFIED.value)
    source_url: Mapped[str | None] = mapped_column(Text)
    archive_reference: Mapped[str | None] = mapped_column(String(500))
    access_status: Mapped[str] = mapped_column(
        String(32), default=AccessStatus.ACCESS_UNKNOWN.value, index=True
    )
    access_date: Mapped[date | None] = mapped_column(Date)
    provenance_notes: Mapped[str | None] = mapped_column(Text)
    # Where the record came from (e.g. "openalex" + its work id); null for manual entry.
    provider: Mapped[str | None] = mapped_column(String(50))
    external_id: Mapped[str | None] = mapped_column(String(200))
    doi: Mapped[str | None] = mapped_column(String(255), index=True)
    # Automatic open-access full text: status, where the copy came from, and why when none was found.
    fulltext_status: Mapped[str | None] = mapped_column(String(16))
    fulltext_url: Mapped[str | None] = mapped_column(Text)
    fulltext_note: Mapped[str | None] = mapped_column(Text)
    fulltext_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SourceDependency(CreatedAtMixin, Base):
    """``source_id`` depends on ``depends_on_source_id`` (spec §05.8): not independent corroboration."""

    __tablename__ = "source_dependencies"
    __table_args__ = (
        UniqueConstraint("source_id", "depends_on_source_id"),
        enum_check("dependency_type", SourceDependencyType),
        CheckConstraint("source_id <> depends_on_source_id", name="not_self"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(fk("sources.id", "CASCADE"), index=True)
    depends_on_source_id: Mapped[int] = mapped_column(fk("sources.id", "CASCADE"), index=True)
    dependency_type: Mapped[str] = mapped_column(String(32))
    notes: Mapped[str | None] = mapped_column(Text)


class SourceQualityAssessment(CreatedAtMixin, Base):
    """Editorial source-quality assessment (spec §05.7). An aid, not a probability of truth.

    History is kept: each assessment is a new row; the latest one is current.
    """

    __tablename__ = "source_quality_assessments"
    __table_args__ = (
        CheckConstraint("authority BETWEEN 0 AND 25", name="authority_range"),
        CheckConstraint("methodology BETWEEN 0 AND 25", name="methodology_range"),
        CheckConstraint("relevance BETWEEN 0 AND 20", name="relevance_range"),
        CheckConstraint("corroboration BETWEEN 0 AND 20", name="corroboration_range"),
        CheckConstraint("context BETWEEN 0 AND 10", name="context_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(fk("sources.id", "CASCADE"), index=True)
    research_session_id: Mapped[int | None] = mapped_column(fk("research_sessions.id", "SET NULL"))
    authority: Mapped[int] = mapped_column(Integer)       # authority and provenance /25
    methodology: Mapped[int] = mapped_column(Integer)     # evidence and methodology /25
    relevance: Mapped[int] = mapped_column(Integer)       # /20
    corroboration: Mapped[int] = mapped_column(Integer)   # independent corroboration /20
    context: Mapped[int] = mapped_column(Integer)         # date and context /10
    rationale: Mapped[str] = mapped_column(Text)

    @property
    def total(self) -> int:
        return self.authority + self.methodology + self.relevance + self.corroboration + self.context


class SessionSource(CreatedAtMixin, Base):
    """A source registered to a research session, with how it was found."""

    __tablename__ = "session_sources"
    __table_args__ = (UniqueConstraint("research_session_id", "source_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    research_session_id: Mapped[int] = mapped_column(
        fk("research_sessions.id", "CASCADE"), index=True
    )
    source_id: Mapped[int] = mapped_column(fk("sources.id"), index=True)
    discovery_query: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)


class SourceSnapshot(Base):
    __tablename__ = "source_snapshots"
    __table_args__ = (enum_check("retrieval_status", RetrievalStatus),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(fk("sources.id"), index=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    content_hash: Mapped[str | None] = mapped_column(String(128), index=True)
    storage_reference: Mapped[str | None] = mapped_column(Text)
    retrieval_status: Mapped[str] = mapped_column(String(32))
    notes: Mapped[str | None] = mapped_column(Text)


class Document(CreatedAtMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        enum_check("extraction_status", ExtractionStatus),
        UniqueConstraint("source_id", "content_hash"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(fk("sources.id"), index=True)
    # Original filename for display only; the file is stored under its content hash.
    filename: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str | None] = mapped_column(String(200))
    storage_path: Mapped[str] = mapped_column(Text)
    extraction_status: Mapped[str] = mapped_column(
        String(32), default=ExtractionStatus.PENDING.value
    )
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    page_count: Mapped[int | None] = mapped_column(Integer)
    extraction_error: Mapped[str | None] = mapped_column(Text)
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    uploaded_in_session_id: Mapped[int | None] = mapped_column(fk("research_sessions.id", "SET NULL"))


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (UniqueConstraint("document_id", "chunk_index"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(fk("documents.id", "CASCADE"), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    text_content: Mapped[str] = mapped_column(Text)
    page_number: Mapped[int | None] = mapped_column(Integer)  # physical PDF page, 1-based
    # Printed page label from the PDF (e.g. "xii", "214") when it differs from the physical page.
    page_label: Mapped[str | None] = mapped_column(String(32))
    section_reference: Mapped[str | None] = mapped_column(String(500))
    # Approximate (whitespace word count); not a model tokenizer count.
    token_count: Mapped[int | None] = mapped_column(Integer)
    char_count: Mapped[int | None] = mapped_column(Integer)


# --- Claims, evidence, citations -------------------------------------------


class Claim(TimestampMixin, Base):
    __tablename__ = "claims"
    __table_args__ = (
        enum_check("claim_type", ClaimType),
        enum_check("verification_status", ClaimStatus),
        enum_check("confidence_level", ConfidenceLevel),
        # Spec §05.4: confidence must include a rationale once assessed.
        CheckConstraint(
            "confidence_level = 'unassessed' OR "
            "(confidence_rationale IS NOT NULL AND confidence_rationale <> '')",
            name="confidence_requires_rationale",
        ),
        enum_check("origin", ClaimOrigin),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    research_session_id: Mapped[int] = mapped_column(
        fk("research_sessions.id", "CASCADE"), index=True
    )
    claim_text: Mapped[str] = mapped_column(Text)
    claim_type: Mapped[str] = mapped_column(String(32), default=ClaimType.FACTUAL.value)
    verification_status: Mapped[str] = mapped_column(
        String(32), default=ClaimStatus.UNSUPPORTED.value, index=True
    )
    confidence_level: Mapped[str] = mapped_column(
        String(32), default=ConfidenceLevel.UNASSESSED.value
    )
    confidence_rationale: Mapped[str | None] = mapped_column(Text)
    # Spec §10.6: identify AI-generated content. AI-extracted claims link to their usage log.
    origin: Mapped[str] = mapped_column(String(32), default=ClaimOrigin.MANUAL.value)
    ai_usage_log_id: Mapped[int | None] = mapped_column(fk("ai_usage_logs.id", "SET NULL"))


class Evidence(CreatedAtMixin, Base):
    __tablename__ = "evidence"
    __table_args__ = (enum_check("locator_type", LocatorType),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(fk("sources.id"), index=True)
    document_chunk_id: Mapped[int | None] = mapped_column(
        fk("document_chunks.id", "SET NULL"), index=True
    )
    excerpt: Mapped[str] = mapped_column(Text)
    captured_in_session_id: Mapped[int | None] = mapped_column(
        fk("research_sessions.id", "SET NULL"), index=True
    )
    locator_type: Mapped[str | None] = mapped_column(String(32))
    locator_value: Mapped[str | None] = mapped_column(String(500))
    evidence_type: Mapped[str | None] = mapped_column(String(64))
    notes: Mapped[str | None] = mapped_column(Text)


class ClaimEvidence(CreatedAtMixin, Base):
    __tablename__ = "claim_evidence"
    __table_args__ = (
        UniqueConstraint("claim_id", "evidence_id"),
        enum_check("relationship_type", EvidenceRelationship),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    claim_id: Mapped[int] = mapped_column(fk("claims.id", "CASCADE"), index=True)
    # RESTRICT: evidence outlives claim edits and cannot be silently removed.
    evidence_id: Mapped[int] = mapped_column(fk("evidence.id"), index=True)
    relationship_type: Mapped[str] = mapped_column(String(32))
    reviewer_notes: Mapped[str | None] = mapped_column(Text)
    # Optional AI second opinion on whether the excerpt supports the claim (advisory only).
    ai_assessment: Mapped[dict[str, Any] | None] = mapped_column()
    ai_usage_log_id: Mapped[int | None] = mapped_column(fk("ai_usage_logs.id", "SET NULL"))
    ai_assessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Citation(CreatedAtMixin, Base):
    __tablename__ = "citations"

    id: Mapped[int] = mapped_column(primary_key=True)
    claim_id: Mapped[int] = mapped_column(fk("claims.id", "CASCADE"), index=True)
    source_id: Mapped[int] = mapped_column(fk("sources.id"), index=True)
    evidence_id: Mapped[int | None] = mapped_column(fk("evidence.id", "SET NULL"), index=True)
    locator: Mapped[str | None] = mapped_column(String(500))
    citation_text: Mapped[str] = mapped_column(Text)
    citation_style: Mapped[str | None] = mapped_column(String(64))


# --- Outputs ----------------------------------------------------------------


class Dossier(TimestampMixin, Base):
    __tablename__ = "dossiers"
    __table_args__ = (
        UniqueConstraint("research_session_id", "version"),
        enum_check("status", DossierStatus),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    research_session_id: Mapped[int] = mapped_column(fk("research_sessions.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    content_markdown: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default=DossierStatus.DRAFT.value)
    # Added beyond the §04 table to satisfy §09.6 versioning (author + changes).
    created_by: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"))
    change_summary: Mapped[str | None] = mapped_column(Text)


class Idea(TimestampMixin, Base):
    __tablename__ = "ideas"
    __table_args__ = (
        enum_check("format", ProductionFormat),
        enum_check("creative_status", CreativeStatus),
        score_check("score"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(fk("projects.id", "SET NULL"), index=True)
    research_session_id: Mapped[int | None] = mapped_column(
        fk("research_sessions.id", "SET NULL"), index=True
    )
    title: Mapped[str] = mapped_column(String(300))
    logline: Mapped[str | None] = mapped_column(Text)
    synopsis: Mapped[str | None] = mapped_column(Text)
    format: Mapped[str] = mapped_column(String(32), default=ProductionFormat.UNDECIDED.value)
    creative_status: Mapped[str] = mapped_column(
        String(32), default=CreativeStatus.EXPLORING.value
    )
    # Cinematic opportunity score (spec §11.3), computed in code from ``content`` — an editorial aid.
    score: Mapped[int | None] = mapped_column(Integer)
    # Concept body: story elements with epistemic labels and claim references, score breakdown,
    # format suitability, sensitivity notes. Labels are re-checked against claims when displayed.
    content: Mapped[dict[str, Any] | None] = mapped_column()
    integrity_warnings: Mapped[list[Any]] = mapped_column(default=list)
    is_ai_generated: Mapped[bool] = mapped_column(default=False)
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_name: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[int | None] = mapped_column(Integer)
    ai_usage_log_id: Mapped[int | None] = mapped_column(fk("ai_usage_logs.id", "SET NULL"))
    editorial_note: Mapped[str | None] = mapped_column(Text)


class IdeaClaim(Base):
    __tablename__ = "idea_claims"
    __table_args__ = (UniqueConstraint("idea_id", "claim_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    idea_id: Mapped[int] = mapped_column(fk("ideas.id", "CASCADE"), index=True)
    claim_id: Mapped[int] = mapped_column(fk("claims.id", "CASCADE"), index=True)
    relationship_type: Mapped[str | None] = mapped_column(String(64))
    notes: Mapped[str | None] = mapped_column(Text)


class DiscoveryItem(CreatedAtMixin, Base):
    __tablename__ = "discovery_items"
    __table_args__ = (
        enum_check("status", DiscoveryStatus),
        enum_check("kind", DiscoveryKind),
        score_check("relevance_score"),
        score_check("novelty_score"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(100), index=True)
    relevance_score: Mapped[int | None] = mapped_column(Integer)
    novelty_score: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(32), default=DiscoveryStatus.CANDIDATE.value, index=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Phase 4: candidates proposed by the Discovery agent. Older rows leave these empty.
    kind: Mapped[str | None] = mapped_column(String(16))
    rationale: Mapped[str | None] = mapped_column(Text)
    # The catalogue works behind the candidate (ids, titles, years) exactly as the search returned them.
    payload: Mapped[dict[str, Any] | None] = mapped_column()
    run_id: Mapped[int | None] = mapped_column(fk("agent_runs.id", "SET NULL"), index=True)
    research_session_id: Mapped[int | None] = mapped_column(fk("research_sessions.id", "SET NULL"))
    reviewed_by: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"))
    review_note: Mapped[str | None] = mapped_column(Text)
    result_ref: Mapped[str | None] = mapped_column(String(200))  # e.g. the source registered on approval


# --- Registry & audit -------------------------------------------------------


class SourceRegistryEntry(Base):
    __tablename__ = "source_registry_entries"
    __table_args__ = (enum_check("access_status", AccessStatus),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(300), unique=True)
    organization: Mapped[str | None] = mapped_column(String(300))
    country: Mapped[str | None] = mapped_column(String(100), index=True)
    source_category: Mapped[str | None] = mapped_column(String(100))
    website_url: Mapped[str | None] = mapped_column(Text)
    access_status: Mapped[str] = mapped_column(String(32), default=AccessStatus.ACCESS_UNKNOWN.value)
    # Only capabilities that have actually been tested (spec §08.7).
    supported_capabilities: Mapped[list[Any]] = mapped_column(default=list)
    terms_notes: Mapped[str | None] = mapped_column(Text)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AIUsageLog(CreatedAtMixin, Base):
    """One row per AI call, successful or not (spec §03.5, §10.6).

    Records which model and exact prompt version produced an output, plus token
    usage and cost. Prompt text and model output are deliberately not stored here.
    """

    __tablename__ = "ai_usage_logs"
    __table_args__ = (
        enum_check("status", AIRunStatus),
        CheckConstraint("cost_usd IS NULL OR cost_usd >= 0", name="cost_non_negative"),
        Index("ix_ai_usage_logs_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    operation: Mapped[str] = mapped_column(String(100), index=True)
    provider: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(100))
    prompt_name: Mapped[str] = mapped_column(String(100))
    prompt_version: Mapped[int] = mapped_column(Integer)
    prompt_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32))
    error_type: Mapped[str | None] = mapped_column(String(100))
    response_id: Mapped[str | None] = mapped_column(String(200))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    total_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column()
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    research_session_id: Mapped[int | None] = mapped_column(
        fk("research_sessions.id", "SET NULL"), index=True
    )
    actor_id: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"))
    # True when the call went beyond the person's daily share, using unused capacity (§C8.2).
    budget_borrowed: Mapped[bool | None] = mapped_column(Boolean)


class AIBudgetReservation(CreatedAtMixin, Base):
    """An AI call in flight: its largest possible usage, held against the daily caps until the
    call is recorded (P0 T11, §C8.2). Deleted when the call ends; ignored once expired (a
    process that died mid-call frees its reservation that way)."""

    __tablename__ = "ai_budget_reservations"
    __table_args__ = (Index("ix_ai_budget_reservations_expires_at", "expires_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"), index=True)
    tokens: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AIBudgetOverride(CreatedAtMixin, Base):
    """An owner's setting of one person's share of the daily AI budget (§C8.2), with a reason
    and an optional expiry. Changes are audited."""

    __tablename__ = "ai_budget_overrides"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(fk("users.id", "CASCADE"), unique=True)
    share: Mapped[float] = mapped_column()
    reason: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    set_by: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"))


class RateLimitEvent(CreatedAtMixin, Base):
    """One counted request (an AI-starting request or an upload) for per-person rate limits
    (P0 T12, D-28). Rows older than the longest window are deleted as new ones arrive."""

    __tablename__ = "rate_limit_events"
    __table_args__ = (Index("ix_rate_limit_events_actor_kind_created", "actor_id", "kind", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(fk("users.id", "CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))


class AuditLog(CreatedAtMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_entity", "entity_type", "entity_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(100))
    entity_type: Mapped[str] = mapped_column(String(100))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict[str, Any] | None] = mapped_column()


# --- Agents (AI-native Phase 0) ---------------------------------------------------------


class AgentRun(TimestampMixin, Base):
    """One run of an agent on behalf of a person.

    The run acts with the role of ``created_by`` (its tools are the permission-checked
    services), stays within its limits, and stops when asked. Agents only propose;
    nothing they produce is accepted or verified without a person.
    """

    __tablename__ = "agent_runs"
    __table_args__ = (
        enum_check("status", AgentRunStatus),
        CheckConstraint("max_steps > 0", name="max_steps_positive"),
        CheckConstraint("max_tokens > 0", name="max_tokens_positive"),
        CheckConstraint("max_seconds > 0", name="max_seconds_positive"),
        Index("ix_agent_runs_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    agent: Mapped[str] = mapped_column(String(100))
    prompt_name: Mapped[str] = mapped_column(String(100))
    prompt_version: Mapped[int] = mapped_column(Integer)
    prompt_hash: Mapped[str] = mapped_column(String(64))
    goal: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default=AgentRunStatus.QUEUED.value)
    research_session_id: Mapped[int | None] = mapped_column(
        fk("research_sessions.id", "SET NULL"), index=True
    )
    created_by: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"), index=True)
    max_steps: Mapped[int] = mapped_column(Integer)
    max_tokens: Mapped[int] = mapped_column(Integer)
    max_seconds: Mapped[int] = mapped_column(Integer)
    steps_used: Mapped[int] = mapped_column(Integer, default=0)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float | None] = mapped_column()
    summary: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentStep(CreatedAtMixin, Base):
    """One recorded step of a run: a model call, a tool call, the finish, or an error.

    ``data`` holds tool names, arguments and short results for the run timeline. Prompt
    text and raw model output are not stored (same rule as ai_usage_logs).
    """

    __tablename__ = "agent_steps"
    __table_args__ = (enum_check("kind", AgentStepKind), UniqueConstraint("run_id", "seq"))

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(fk("agent_runs.id", "CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32))
    tool_name: Mapped[str | None] = mapped_column(String(100))
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    ai_usage_log_id: Mapped[int | None] = mapped_column(fk("ai_usage_logs.id", "SET NULL"))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)


class AgentProposal(TimestampMixin, Base):
    """Something an agent suggests, waiting for a person to approve or reject it."""

    __tablename__ = "agent_proposals"
    __table_args__ = (
        enum_check("kind", AgentProposalKind),
        enum_check("status", AgentProposalStatus),
        Index("ix_agent_proposals_session_status", "research_session_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(fk("agent_runs.id", "CASCADE"), index=True)
    research_session_id: Mapped[int | None] = mapped_column(fk("research_sessions.id", "CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), default=AgentProposalStatus.UNREVIEWED.value)
    title: Mapped[str] = mapped_column(String(1000))
    rationale: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    reviewed_by: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    # Set when an approved proposal has been applied (e.g. the registered source id).
    result_ref: Mapped[str | None] = mapped_column(String(200))


# --- Copilot (AI-native Phase 2) ----------------------------------------------------------


class CopilotMessage(CreatedAtMixin, Base):
    """One message in a person's Copilot conversation about a research session.

    Each conversation is private to the person who had it. A Copilot answer stores only the
    sentences that passed the grounding check (each cites stored evidence or claims, or says
    "not found"), plus a snapshot of the records it cited. ``data`` holds those sentences,
    the cited records, what was searched and how many sentences were removed.
    """

    __tablename__ = "copilot_messages"
    __table_args__ = (
        enum_check("role", CopilotRole),
        enum_check("status", CopilotMessageStatus),
        Index("ix_copilot_messages_session_person", "research_session_id", "created_by", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    research_session_id: Mapped[int] = mapped_column(fk("research_sessions.id", "CASCADE"))
    created_by: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"))
    role: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default=CopilotMessageStatus.COMPLETED.value)
    content: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    ai_usage_log_id: Mapped[int | None] = mapped_column(fk("ai_usage_logs.id", "SET NULL"))


# --- Background work (AI-native Phase 4) ------------------------------------------------------


class Job(TimestampMixin, Base):
    """One unit of background work, kept in the database so it survives restarts.

    ``kind`` names a registered handler (``agents.jobs``); ``params`` holds everything needed to
    rebuild the work from scratch, so a job queued before a restart still runs after it. A job
    acts as ``actor`` (a snapshot; the role is re-read from ``users`` when it runs). While it
    runs, the worker that claimed it (``locked_by``) refreshes ``heartbeat_at``; a running job
    whose heartbeat stops was cut off and is recovered by the next worker.
    """

    __tablename__ = "jobs"
    __table_args__ = (
        enum_check("status", JobStatus),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        Index("ix_jobs_status_run_after", "status", "run_after"),
        UniqueConstraint("dedupe_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.QUEUED.value)
    run_id: Mapped[int | None] = mapped_column(fk("agent_runs.id", "SET NULL"), index=True)
    params: Mapped[dict[str, Any]] = mapped_column(default=dict)
    actor: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # Set for work that must happen at most once per key (e.g. "discovery:2026-12-02").
    dedupe_key: Mapped[str | None] = mapped_column(String(100))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=2)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    locked_by: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    # The current claim's lease (P0 T7, SR-14): a new token on every claim, renewed by the
    # heartbeat. Every write a job makes first checks it still holds an unexpired lease.
    lease_token: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class JobAttempt(Base):
    """One claim of a job by a worker, and how it ended (running, succeeded, failed, lost: the
    worker lost its lease and stopped without writing, cut_off: recovered after expiry)."""

    __tablename__ = "job_attempts"
    __table_args__ = (UniqueConstraint("job_id", "attempt"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(fk("jobs.id", "CASCADE"), index=True)
    attempt: Mapped[int] = mapped_column(Integer)
    lease_token: Mapped[str] = mapped_column(String(64))
    worker: Mapped[str | None] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(16), default="running")
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Search by meaning (AI-native Phase 6) ------------------------------------------------------


class _PgVector(UserDefinedType):
    cache_ok = True

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **kw) -> str:
        return f"vector({self.dimensions})"


class Vector(TypeDecorator):
    """A fixed-length float vector: pgvector's ``vector(n)`` on PostgreSQL (similarity search in
    the database), a JSON list elsewhere (SQLite: similarity computed in Python)."""

    impl = JSON
    cache_ok = True

    def __init__(self, dimensions: int) -> None:
        super().__init__()
        self.dimensions = dimensions

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(_PgVector(self.dimensions))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return "[" + ",".join(f"{float(x):.7g}" for x in value) + "]"
        return [float(x) for x in value]

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, str):
            return [float(x) for x in value.strip("[]").split(",") if x]
        return [float(x) for x in value]


EMBEDDING_DIMENSIONS = 384


class Embedding(Base):
    """The meaning of one searchable record, as a vector (evidence, claim, document passage or
    source). ``content_hash`` is the hash of the text that was embedded, so a record is embedded
    again only when its text changes. Rows are derived data: safe to delete and rebuild."""

    __tablename__ = "embeddings"
    __table_args__ = (
        UniqueConstraint("kind", "ref_id"),
        Index("ix_embeddings_session_kind", "research_session_id", "kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    ref_id: Mapped[int] = mapped_column(Integer)
    research_session_id: Mapped[int | None] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class EvalRun(CreatedAtMixin, Base):
    """One run of a live quality suite (``python -m ops.eval_agents``) against the real model:
    how many test cases passed, and what it cost. Shown on the Admin page, so quality and cost
    are tracked release by release."""

    __tablename__ = "eval_runs"
    __table_args__ = (Index("ix_eval_runs_suite_created", "suite", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    suite: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(100))
    prompts: Mapped[dict[str, Any]] = mapped_column(default=dict)  # prompt name -> version
    cases: Mapped[int] = mapped_column(Integer)
    passed: Mapped[int] = mapped_column(Integer)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float | None] = mapped_column()
    git_commit: Mapped[str | None] = mapped_column(String(40))
    details: Mapped[dict[str, Any]] = mapped_column(default=dict)  # per-case outcomes, for the record


# --- Deep research (research briefs) ------------------------------------------------------------


class ResearchBrief(CreatedAtMixin, Base):
    """A short cited report from a Deep research run, built only from quotes the Reader copied word
    for word from documents in that run. A draft: the quotes are unreviewed evidence proposals until
    a person approves them. ``data`` holds the checked sections (each sentence with its quote ids),
    a snapshot of the cited quotes, and how many sentences were removed for lacking a citation."""

    __tablename__ = "research_briefs"
    __table_args__ = (Index("ix_research_briefs_session_created", "research_session_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    research_session_id: Mapped[int] = mapped_column(fk("research_sessions.id", "CASCADE"))
    run_id: Mapped[int | None] = mapped_column(fk("agent_runs.id", "SET NULL"))
    created_by: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"))
    title: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text)  # the checked brief as text, with [Q<id>] markers
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    ai_usage_log_id: Mapped[int | None] = mapped_column(fk("ai_usage_logs.id", "SET NULL"))


class AIClaimSuggestion(CreatedAtMixin, Base):
    """One batch of AI-suggested claims for an excerpt, stored when the model returns them (CR-04).

    Claims are imported by this row's id and a candidate's position, never from text the browser
    sends, so an "AI-extracted" label always matches what the model actually suggested. Each
    candidate keeps its claim text, type, relationship, quoted basis and notes. ``imported``
    lists the positions already imported, so a candidate can be imported only once."""

    __tablename__ = "ai_claim_suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    evidence_id: Mapped[int] = mapped_column(fk("evidence.id", "CASCADE"), index=True)
    research_session_id: Mapped[int | None] = mapped_column(fk("research_sessions.id", "CASCADE"))
    ai_usage_log_id: Mapped[int | None] = mapped_column(fk("ai_usage_logs.id", "SET NULL"))
    created_by: Mapped[int | None] = mapped_column(fk("users.id", "SET NULL"))
    candidates: Mapped[list[Any]] = mapped_column(default=list)
    imported: Mapped[list[Any]] = mapped_column(default=list)
