"""Research sessions and AI research plans.

Plans produced by the model are stored as AI-generated and *unreviewed*. They are
plans (questions and directions), never findings, and an integrity check flags
anything that looks like a specific citation the model may have invented.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select

from core.database import session_scope
from core.enums import PlanReviewStatus, ResearchDepth, ResearchSessionStatus
from core.exceptions import ResearchRoomError
from core.models import Project, ResearchPlan, ResearchSession
from core.access import requires
from prompts import RESEARCH_PLAN
from repositories import audit_repository as audit
from schemas.research import ResearchInput
from services.llm_service import LLMService
from services import rate_limit_service

DEPTH_PROMPT_TEXT = {
    ResearchDepth.QUICK_SCAN: "quick scan",
    ResearchDepth.STANDARD: "standard",
    ResearchDepth.DEEP_INVESTIGATION: "deep investigation",
}


class NotFoundError(ResearchRoomError):
    user_message = "That record no longer exists."


@dataclass(frozen=True)
class SessionDetail:
    id: int
    title: str
    research_question: str
    purpose: str | None
    geographic_scope: str | None
    historical_period: str | None
    subject_categories: list[str]
    desired_depth: str
    status: str
    project_title: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class PlanView:
    id: int
    research_session_id: int
    version: int
    plan: dict[str, Any]
    integrity_warnings: list[str]
    is_ai_generated: bool
    model: str | None
    prompt: str | None
    review_status: str
    created_at: datetime
    reviewed_at: datetime | None


# --- Integrity check ------------------------------------------------------------

_PATTERNS = [
    (re.compile(r"https?://|www\.", re.I), "contains a web address"),
    (re.compile(r"\b10\.\d{4,9}/\S+"), "contains something that looks like a DOI"),
    (re.compile(r"\bdoi\s*:", re.I), "mentions a DOI"),
    (re.compile(r"\bISBN\b", re.I), "mentions an ISBN"),
    (re.compile(r"[\"“][^\"”]{25,}[\"”]"), "contains a long quotation"),
    (re.compile(r"\bet al\.?", re.I), "contains an author-style citation (et al.)"),
    (re.compile(r"\(\s*[A-Z][a-z]+,?\s+(1[5-9]|20)\d{2}\s*\)"), "contains an author–year citation"),
]


def find_integrity_issues(plan: dict[str, Any]) -> list[str]:
    """Flag content the planner was told not to produce (possible fabricated sources)."""
    issues: list[str] = []

    def walk(value, path: str) -> None:
        if isinstance(value, str):
            for pattern, reason in _PATTERNS:
                if pattern.search(value):
                    issues.append(f"{path} {reason}: “{value[:120]}”")
        elif isinstance(value, list):
            for i, item in enumerate(value, start=1):
                walk(item, f"{path} #{i}")
        elif isinstance(value, dict):
            for key, item in value.items():
                walk(item, f"{path} › {key.replace('_', ' ')}" if path else key.replace("_", " ").capitalize())

    walk(plan, "")
    return issues


# --- Sessions -------------------------------------------------------------------


@requires("research.write")
def create_session(data: ResearchInput) -> int:
    with session_scope() as s:
        if data.project_id is not None and s.get(Project, data.project_id) is None:
            raise NotFoundError(f"Project {data.project_id} not found")
        rs = ResearchSession(
            project_id=data.project_id,
            title=data.title,
            research_question=data.research_question,
            purpose=data.purpose,
            geographic_scope=data.geographic_scope,
            historical_period=data.historical_period,
            subject_categories=data.subject_categories,
            desired_depth=data.desired_depth.value,
            status=ResearchSessionStatus.DRAFT.value,
        )
        s.add(rs)
        s.flush()
        audit.record(s, "research_session.created", "research_session", rs.id, {"title": rs.title})
        return rs.id


def get_session(session_id: int) -> SessionDetail:
    with session_scope() as s:
        rs = s.get(ResearchSession, session_id)
        if rs is None:
            raise NotFoundError(f"Research session {session_id} not found")
        project = s.get(Project, rs.project_id) if rs.project_id else None
        return SessionDetail(
            rs.id, rs.title, rs.research_question, rs.purpose, rs.geographic_scope,
            rs.historical_period, list(rs.subject_categories or []), rs.desired_depth, rs.status,
            project.title if project else None, rs.created_at, rs.updated_at,
        )


def session_choices() -> list[tuple[int, str]]:
    with session_scope() as s:
        rows = s.execute(
            select(ResearchSession.id, ResearchSession.title).order_by(ResearchSession.updated_at.desc())
        ).all()
        return [(r.id, r.title) for r in rows]


def _set_status_if(s, rs: ResearchSession, status: ResearchSessionStatus, *, only_from: set[str]) -> None:
    if rs.status in only_from:
        rs.status = status.value


# --- Plans ----------------------------------------------------------------------


def _plan_view(p: ResearchPlan) -> PlanView:
    return PlanView(
        p.id, p.research_session_id, p.version, dict(p.plan), list(p.integrity_warnings or []),
        p.is_ai_generated, p.model,
        f"{p.prompt_name} v{p.prompt_version}" if p.prompt_name else None,
        p.review_status, p.created_at, p.reviewed_at,
    )


@requires("research.write")
def generate_plan(session_id: int, llm: LLMService | None = None) -> PlanView:
    """Ask the model for a plan and store it as a new, unreviewed version."""
    detail = get_session(session_id)
    rate_limit_service.count(rate_limit_service.AI)  # P0 T12: per-person rate limit
    run = (llm or LLMService()).run(
        RESEARCH_PLAN,
        operation="research_plan",
        research_session_id=session_id,
        title=detail.title,
        question=detail.research_question,
        purpose=detail.purpose or "Not specified",
        geography=detail.geographic_scope or "Not specified",
        period=detail.historical_period or "Not specified",
        categories=", ".join(detail.subject_categories) or "Not specified",
        depth=DEPTH_PROMPT_TEXT[ResearchDepth(detail.desired_depth)],
    )
    plan = run.output.model_dump()
    with session_scope() as s:
        latest = s.scalar(
            select(func.max(ResearchPlan.version)).where(ResearchPlan.research_session_id == session_id)
        ) or 0
        record = ResearchPlan(
            research_session_id=session_id,
            version=latest + 1,
            plan=plan,
            integrity_warnings=find_integrity_issues(plan),
            is_ai_generated=True,
            model=run.model,
            prompt_name=run.prompt_name,
            prompt_version=run.prompt_version,
            ai_usage_log_id=run.usage_log_id,
        )
        s.add(record)
        rs = s.get(ResearchSession, session_id)
        _set_status_if(s, rs, ResearchSessionStatus.PLANNING, only_from={ResearchSessionStatus.DRAFT.value})
        s.flush()
        audit.record(s, "research_plan.generated", "research_plan", record.id,
                     {"research_session_id": session_id, "version": record.version,
                      "model": run.model, "integrity_warnings": len(record.integrity_warnings)})
        return _plan_view(record)


def latest_plan(session_id: int) -> PlanView | None:
    with session_scope() as s:
        plan = s.scalars(
            select(ResearchPlan).where(ResearchPlan.research_session_id == session_id)
            .order_by(ResearchPlan.version.desc()).limit(1)
        ).first()
        return _plan_view(plan) if plan else None


@requires("editorial.decide")
def review_plan(plan_id: int, decision: PlanReviewStatus) -> PlanView:
    if decision == PlanReviewStatus.UNREVIEWED:
        raise ValueError("A review decision must be accepted or rejected")
    with session_scope() as s:
        plan = s.get(ResearchPlan, plan_id)
        if plan is None:
            raise NotFoundError(f"Plan {plan_id} not found")
        plan.review_status = decision.value
        plan.reviewed_at = datetime.now(timezone.utc)
        if decision == PlanReviewStatus.ACCEPTED:
            rs = s.get(ResearchSession, plan.research_session_id)
            _set_status_if(s, rs, ResearchSessionStatus.IN_PROGRESS,
                           only_from={ResearchSessionStatus.DRAFT.value, ResearchSessionStatus.PLANNING.value})
        audit.record(s, f"research_plan.{decision.value}", "research_plan", plan.id,
                     {"research_session_id": plan.research_session_id, "version": plan.version})
        s.flush()
        return _plan_view(plan)
