"""Controlled vocabularies used by the data model.

Values are stored as plain strings with database CHECK constraints (portable
across SQLite and PostgreSQL). Vocabularies marked "spec" come directly from the
product documentation; the rest are initial choices recorded in
docs/reviews/milestone-01.md and may be revised via migration.
"""

from enum import StrEnum


class ClaimStatus(StrEnum):  # spec §05.3
    UNSUPPORTED = "unsupported"
    PENDING_REVIEW = "pending_review"
    SUPPORTED = "supported"
    DISPUTED = "disputed"
    CONTRADICTED = "contradicted"
    WITHDRAWN = "withdrawn"


class ConfidenceLevel(StrEnum):  # spec §05.4
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNASSESSED = "unassessed"


class EvidenceRelationship(StrEnum):  # spec §04 claim_evidence
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    CONTEXTUALIZES = "contextualizes"
    PARTIALLY_SUPPORTS = "partially_supports"


class AccessStatus(StrEnum):  # spec §08.6
    DISCOVERED = "discovered"
    METADATA_AVAILABLE = "metadata_available"
    FULL_TEXT_ACCESSIBLE = "full_text_accessible"
    RESTRICTED = "restricted"
    INACCESSIBLE = "inaccessible"
    REMOVED = "removed"
    ACCESS_UNKNOWN = "access_unknown"


class SourceType(StrEnum):  # spec §05.5 classification
    PRIMARY = "primary"
    SECONDARY = "secondary"
    TERTIARY = "tertiary"
    COMMUNITY_ORAL = "community_oral"
    UNCLASSIFIED = "unclassified"


class MemberRole(StrEnum):  # spec §10.3
    OWNER = "owner"
    ADMIN = "admin"
    RESEARCHER = "researcher"
    EDITOR = "editor"
    VIEWER = "viewer"


class ProductionFormat(StrEnum):  # spec §00 5.4 Idea Lab formats
    FEATURE_FILM = "feature_film"
    LIMITED_SERIES = "limited_series"
    MULTI_SEASON_SERIES = "multi_season_series"
    DOCUMENTARY = "documentary"
    DOCUSERIES = "docuseries"
    ANTHOLOGY = "anthology"
    SHORT_FILM = "short_film"
    UNDECIDED = "undecided"


class TaskPriority(StrEnum):  # spec Task Tracker
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


# --- Initial choices (not enumerated in the spec) -------------------------


class ProjectStatus(StrEnum):
    ACTIVE = "active"
    ON_HOLD = "on_hold"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class ResearchSessionStatus(StrEnum):
    DRAFT = "draft"
    PLANNING = "planning"
    IN_PROGRESS = "in_progress"
    UNDER_REVIEW = "under_review"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class TaskStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class ClaimType(StrEnum):
    FACTUAL = "factual"
    INTERPRETATION = "interpretation"
    CONTEXTUAL = "contextual"


class LocatorType(StrEnum):
    PAGE = "page"
    SECTION = "section"
    PARAGRAPH = "paragraph"
    TIMESTAMP = "timestamp"
    ARCHIVAL_REFERENCE = "archival_reference"
    URL_FRAGMENT = "url_fragment"
    OTHER = "other"


class RetrievalStatus(StrEnum):
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"


class ExtractionStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class DossierStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    PUBLISHED = "published"
    SUPERSEDED = "superseded"


class CreativeStatus(StrEnum):
    EXPLORING = "exploring"
    IN_DEVELOPMENT = "in_development"
    SHORTLISTED = "shortlisted"
    PARKED = "parked"
    REJECTED = "rejected"


class DiscoveryStatus(StrEnum):
    CANDIDATE = "candidate"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    ARCHIVED = "archived"


class SourceDependencyType(StrEnum):  # spec §05.8 — shared origins
    DERIVED_FROM = "derived_from"        # summarises, translates or reworks the other source
    REPEATS = "repeats"                  # reproduces it (e.g. syndicated press release)
    SAME_ORIGINAL = "same_original"      # both come from one underlying original


class ClaimOrigin(StrEnum):
    MANUAL = "manual"
    AI_EXTRACTED = "ai_extracted"


class ResearchDepth(StrEnum):
    QUICK_SCAN = "quick_scan"
    STANDARD = "standard"
    DEEP_INVESTIGATION = "deep_investigation"


class PlanReviewStatus(StrEnum):
    UNREVIEWED = "unreviewed"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class AIRunStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REFUSED = "refused"


class AgentRunStatus(StrEnum):  # AI-native Phase 0: one agent run
    QUEUED = "queued"
    RUNNING = "running"
    STOP_REQUESTED = "stop_requested"
    STOPPED = "stopped"
    COMPLETED = "completed"
    FAILED = "failed"


class AgentStepKind(StrEnum):
    MODEL_CALL = "model_call"
    TOOL_CALL = "tool_call"
    FINISH = "finish"
    ERROR = "error"
    NOTE = "note"


class AgentProposalKind(StrEnum):
    SOURCE = "source"
    EVIDENCE = "evidence"            # Reader: a verbatim quote from a document passage (Phase 3)
    CLAIM = "claim"                  # Analyst: a claim supported by approved evidence
    CONTRADICTION = "contradiction"  # Analyst: two pieces of evidence that disagree
    DOSSIER_SECTION = "dossier_section"  # Writer: narrative from verified claims, sentence by sentence (Phase 5)


class AgentProposalStatus(StrEnum):  # agents propose; people decide
    UNREVIEWED = "unreviewed"
    APPROVED = "approved"
    REJECTED = "rejected"


class JobStatus(StrEnum):  # AI-native Phase 4: one unit of background work
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class DiscoveryKind(StrEnum):  # what a Discovery Feed candidate is
    SOURCE = "source"    # a newly published work relevant to active research
    SUBJECT = "subject"  # a new subject idea, backed by works the agent found


class FullTextStatus(StrEnum):  # automatic open-access full text for a source
    QUEUED = "queued"
    FETCHED = "fetched"            # a copy was downloaded and attached as a document
    NOT_AVAILABLE = "not_available"  # no open-access copy listed, or none could be downloaded
    FAILED = "failed"              # an unexpected error; can be retried


class CopilotRole(StrEnum):  # AI-native Phase 2: who wrote a Copilot message
    PERSON = "person"
    COPILOT = "copilot"


class CopilotMessageStatus(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"


class EpistemicLabel(StrEnum):  # spec §00.7 — what kind of knowledge an element is
    VERIFIED_FACT = "verified_fact"
    SUPPORTED_INTERPRETATION = "supported_interpretation"
    UNVERIFIED_CLAIM = "unverified_claim"
    CREATIVE_HYPOTHESIS = "creative_hypothesis"
    FICTIONAL_INVENTION = "fictional_invention"


ACTIVE_SESSION_STATUSES = (
    ResearchSessionStatus.DRAFT,
    ResearchSessionStatus.PLANNING,
    ResearchSessionStatus.IN_PROGRESS,
    ResearchSessionStatus.UNDER_REVIEW,
)
