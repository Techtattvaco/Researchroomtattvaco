"""Research dossier v1 — compiled deterministically from recorded data (spec §09).

Sections are assembled from the session, the accepted plan (labelled as AI-drafted,
researcher-accepted), claims, evidence, citations and the citation audit. Unverified
material is never presented as fact. The only AI-written prose is the labelled
"Narrative" section: Writer-agent text an editor accepted, every sentence citing claims
that were supported when accepted, and flagged if a claim later loses that status.
Each save creates a new immutable version (spec §09.6).
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select

from core.database import session_scope
from core.enums import DossierStatus, PlanReviewStatus
from core.models import Dossier, ResearchPlan, ResearchSession
from core.access import requires
from repositories import audit_repository as audit
from services import evidence_service, idea_service, proposal_service, research_service, source_service
from services.citation_audit_service import CRITICAL, WARNING, audit_session
from services.citation_service import locator_text

DOSSIER_FORMAT = "research-room-dossier-v1"


def _md(text: str | None) -> str:
    """Neutralise characters that would change Markdown structure in user/AI-supplied text."""
    if not text:
        return ""
    out = text.replace("\\", "\\\\")
    for ch in ("*", "_", "`", "[", "]", "<", ">", "#", "|"):
        out = out.replace(ch, "\\" + ch)
    return " ".join(out.split())


def _accepted_plan(session_id: int):
    with session_scope() as s:
        plan = s.scalars(
            select(ResearchPlan)
            .where(ResearchPlan.research_session_id == session_id,
                   ResearchPlan.review_status == PlanReviewStatus.ACCEPTED.value)
            .order_by(ResearchPlan.version.desc()).limit(1)
        ).first()
        return (dict(plan.plan), plan.version, plan.model) if plan else None


def build_markdown(session_id: int, *, version: int | None = None,
                   generated_at: datetime | None = None) -> str:
    detail = research_service.get_session(session_id)
    claims = evidence_service.session_claims(session_id)
    sources = source_service.session_sources(session_id)
    report = audit_session(session_id)
    plan = _accepted_plan(session_id)
    generated_at = generated_at or datetime.now(timezone.utc)

    footnotes: list[str] = []
    note_index: dict[int, int] = {}

    def cite(citation) -> str:
        if citation.id not in note_index:
            footnotes.append(_md(citation.citation_text))
            note_index[citation.id] = len(footnotes)
        return f"[^{note_index[citation.id]}]"

    def evidence_lines(claim, relationships) -> list[str]:
        lines = []
        cites_by_evidence = {c.evidence_id: c for c in claim.citations}
        for link in claim.links_of(*relationships):
            ev = link.evidence
            loc = locator_text(ev.locator_type, ev.locator_value) or "no locator"
            ref = cite(cites_by_evidence[ev.id]) if ev.id in cites_by_evidence else ""
            label = link.relationship.replace("_", " ")
            lines.append(f"  - *{label}* — “{_md(ev.excerpt)}” ({_md(ev.source_title)}, {_md(loc)}){ref}")
            if link.reviewer_notes:
                lines.append(f"    - Reviewer note: {_md(link.reviewer_notes)}")
        return lines

    def claim_block(claim) -> list[str]:
        head = f"- **{_md(claim.claim_text)}**"
        meta = [f"status: {claim.verification_status.replace('_', ' ')}",
                f"confidence: {claim.confidence_level}"]
        if claim.origin == "ai_extracted":
            meta.append("claim text AI-extracted, reviewed by researcher"
                        if claim.verification_status != "pending_review" else "claim text AI-extracted, not yet reviewed")
        lines = [f"{head} _({'; '.join(meta)})_"]
        if claim.confidence_rationale:
            lines.append(f"  - Rationale: {_md(claim.confidence_rationale)}")
        return lines

    L: list[str] = []
    L += [f"# {_md(detail.title)} — Research Dossier", ""]
    status_line = "Draft" + (f" · version {version}" if version else " · unsaved preview")
    L += [f"> {status_line} · compiled {generated_at:%d %B %Y %H:%M} UTC by Research Room "
          f"({DOSSIER_FORMAT}).",
          "> Compiled automatically from recorded claims, evidence and citations. No AI wrote this text,"
          " except sections explicitly labelled as AI-drafted; AI-assisted elements are labelled where they"
          " appear.", ""]
    if not report.passed:
        L += ["> **Citation audit: critical issues outstanding.** This dossier is not ready to rely on. "
              "See *Evidence audit* below.", ""]

    L += ["## Research question", "", _md(detail.research_question), ""]
    scope = [("Purpose", detail.purpose), ("Geographic focus", detail.geographic_scope),
             ("Historical period", detail.historical_period),
             ("Subject categories", ", ".join(detail.subject_categories) or None),
             ("Project", detail.project_title)]
    L += [f"- **{k}:** {_md(v)}" for k, v in scope if v] + [""]

    L += ["## Research objectives", ""]
    if plan:
        content, plan_version, model = plan
        L += [f"_From research plan v{plan_version}, drafted by AI ({_md(model)}) and accepted by the researcher._", ""]
        L += [f"- {_md(o)}" for o in content.get("objectives", [])] + [""]
        L += ["**Supporting questions**", ""] + [f"- {_md(q)}" for q in content.get("supporting_questions", [])] + [""]
    else:
        L += ["_No research plan has been accepted for this research._", ""]

    inspected = [s for s in sources if s.access_status not in ("discovered", "metadata_available", "access_unknown")]
    L += ["## Scope and methodology", "",
          f"- Sources registered: {len(sources)} ({len(inspected)} recorded as inspected or accessible; "
          f"{len(sources) - len(inspected)} known from catalogue metadata only).",
          f"- Claims recorded: {report.claims_total} · supported: {report.claims_supported} · "
          f"unverified: {report.claims_unverified}.",
          f"- Citations: {report.citations_total}. AI second-opinion support checks run on "
          f"{report.links_ai_checked} of {report.links_total} evidence links.",
          "- Discovery used OpenAlex catalogue search where noted in the source register. Search results "
          "were treated as leads, not evidence.", ""]

    supported = [c for c in claims if c.verification_status == "supported"]
    disputed = [c for c in claims if c.verification_status in ("disputed", "contradicted")]
    open_claims = [c for c in claims if c.verification_status in ("unsupported", "pending_review")]
    withdrawn = [c for c in claims if c.verification_status == "withdrawn"]

    L += ["## Verified claims", ""]
    if supported:
        for c in supported:
            L += claim_block(c) + evidence_lines(c, ("supports", "partially_supports", "contextualizes"))
        L.append("")
    else:
        L += ["_No claims have been verified as supported yet._", ""]

    sections = proposal_service.approved_dossier_sections(session_id)
    if sections:
        status_of = {c.id: c.verification_status for c in claims}
        L += ["## Narrative", "",
              "> **AI-drafted narrative, accepted by an editor.** Written by the Writer agent from the verified "
              "claims above; every sentence names the claims it rests on. It adds no facts of its own.", ""]
        for sec in sections:
            L += [f"### {_md(sec.payload.get('heading'))}", ""]
            parts = []
            for sentence in sec.payload.get("sentences", []):
                ids = sentence.get("claim_ids", [])
                lapsed = [c for c in ids if status_of.get(c) != "supported"]
                text = f"{_md(sentence.get('text'))} _(claims {', '.join(map(str, ids))})_"
                if lapsed:  # a claim lost its verified status after the section was accepted
                    text += f" **[check: claim {', '.join(map(str, lapsed))} is no longer verified]**"
                parts.append(text)
            L += [" ".join(parts), ""]

    L += ["## Contradictions and disputed accounts", ""]
    if disputed:
        L += ["_Both accounts are preserved. Where the disagreement is unresolved, it is stated as unresolved._", ""]
        for c in disputed:
            L += claim_block(c) + evidence_lines(c, ("supports", "partially_supports", "contradicts", "contextualizes"))
        L.append("")
    else:
        L += ["_No disputed or contradicted claims recorded._", ""]

    L += ["## Open claims — not verified", "",
          "_These claims are recorded but not verified. They must not be presented as fact._", ""]
    if open_claims:
        for c in open_claims:
            L += claim_block(c)
        L.append("")
    else:
        L += ["_None._", ""]
    if withdrawn:
        L += ["**Withdrawn claims** (kept for the record)", ""] + [f"- ~~{_md(c.claim_text)}~~" for c in withdrawn] + [""]

    L += ["## Research gaps and uncertainties", ""]
    gaps = []
    if plan:
        gaps += [f"- {_md(u)} _(from accepted plan)_" for u in plan[0].get("known_uncertainties", [])]
    gaps += [f"- No verified evidence yet for: {_md(c.claim_text)}" for c in open_claims if not c.links]
    L += (gaps or ["_None recorded._"]) + [""]

    L += ["## Cultural and ethical considerations", ""]
    notes = plan[0].get("sensitivity_notes", []) if plan else []
    L += ([f"- {_md(n)} _(from accepted plan)_" for n in notes] or ["_None recorded._"]) + [""]

    L += ["## Evidence audit", "",
          f"- Result: **{'passed — no critical issues' if report.passed else f'{len(report.critical)} critical issue(s)'}**; "
          f"{sum(i.severity == WARNING for i in report.issues)} warning(s).", ""]
    for i in report.issues:
        if i.severity in (CRITICAL, WARNING):
            L.append(f"- **{i.severity.upper()}** — {_md(i.message)} _(claim: {_md(i.claim_text[:120])})_")
    L += ["", f"_{_md(report.notes[0])}_", ""]

    L += ["## Source register", ""]
    if sources:
        for s in sources:
            bits = [_md(s.author), _md(s.publication_date), _md(s.publisher)]
            L.append(f"- **{_md(s.title)}** — {', '.join(b for b in bits if b)} · access: "
                     f"{s.access_status.replace('_', ' ')}" + (f" · DOI {_md(s.doi)}" if s.doi else ""))
    else:
        L.append("_No sources registered._")
    L.append("")

    ideas = idea_service.session_ideas(session_id, ["shortlisted", "in_development"])
    L += ["## Creative directions", "",
          "> **Creative content — not historical record.** Concepts were drafted with AI from the verified "
          "claims above and selected by the team. Only elements marked *grounded in verified research* "
          "rest on supported claims; everything else is interpretation, hypothesis or invention.", ""]
    if ideas:
        for idea in ideas:
            L += [f"### {_md(idea.title)}", "",
                  f"_{_md(idea.format.replace('_', ' '))} · {idea.creative_status.replace('_', ' ')} · story "
                  f"opportunity {idea.score}/100 ({_md(idea.band)}; editorial aid, not a commercial prediction)_", ""]
            if idea.logline:
                L += [f"**Logline:** {_md(idea.logline)}", ""]
            for label, heading in (("verified_fact", "Grounded in verified research"),
                                   ("supported_interpretation", "Interpretation of verified research"),
                                   ("unverified_claim", "Not established (disputed or unverified)"),
                                   ("creative_hypothesis", "Creative hypothesis"),
                                   ("fictional_invention", "Fictional invention")):
                items = [e for e in idea.elements if e.effective_label == label]
                if items:
                    L.append(f"- **{heading}**")
                    for e in items:
                        refs = f" _(claims {', '.join(str(c.id) for c in e.claims)})_" if e.claims else ""
                        L.append(f"  - {_md(e.text)}{refs}")
            if idea.sensitivity_notes:
                L.append(f"- **Sensitivity:** {_md(' · '.join(idea.sensitivity_notes))}")
            if idea.editorial_note:
                L.append(f"- **Editorial note:** {_md(idea.editorial_note)}")
            L.append("")
    else:
        L += ["_No concepts have been shortlisted._", ""]

    L += ["## Limitations", "",
          "- Only evidence recorded in Research Room is reflected here; absence of a claim is not evidence of absence.",
          "- Confidence levels are editorial judgements with written rationales, not probabilities.",
          "- Research access does not establish adaptation or production rights; legal review is required "
          "before production use.", ""]
    if len(sources) - len(inspected):
        L.append(f"- {len(sources) - len(inspected)} registered source(s) are known only from catalogue metadata.")
        L.append("")

    if footnotes:
        L += ["## Bibliography", ""] + [f"[^{n}]: {text}" for n, text in enumerate(footnotes, start=1)] + [""]
    return "\n".join(L)


@dataclass(frozen=True)
class DossierItem:
    id: int
    version: int
    title: str
    status: str
    change_summary: str | None
    created_at: datetime


@requires("editorial.decide")
def save_dossier(session_id: int, change_summary: str | None = None) -> DossierItem:
    detail = research_service.get_session(session_id)
    with session_scope() as s:
        version = (s.scalar(select(func.max(Dossier.version)).where(Dossier.research_session_id == session_id)) or 0) + 1
    content = build_markdown(session_id, version=version)
    with session_scope() as s:
        d = Dossier(research_session_id=session_id, title=f"{detail.title} — Research Dossier",
                    content_markdown=content, version=version, status=DossierStatus.DRAFT.value,
                    change_summary=(change_summary or "").strip() or None)
        s.add(d)
        s.flush()
        audit.record(s, "dossier.saved", "dossier", d.id,
                     {"research_session_id": session_id, "version": version})
        return DossierItem(d.id, d.version, d.title, d.status, d.change_summary, d.created_at)


def session_dossiers(session_id: int) -> list[DossierItem]:
    with session_scope() as s:
        return [DossierItem(d.id, d.version, d.title, d.status, d.change_summary, d.created_at)
                for d in s.scalars(select(Dossier).where(Dossier.research_session_id == session_id)
                                   .order_by(Dossier.version.desc()))]


def dossier_content(dossier_id: int) -> str:
    with session_scope() as s:
        d = s.get(Dossier, dossier_id)
        if d is None:
            raise research_service.NotFoundError(f"Dossier {dossier_id} not found")
        return d.content_markdown


# --- Library (Milestone 7) ------------------------------------------------------------

@dataclass(frozen=True)
class DossierRecord:
    id: int
    research_session_id: int
    session_title: str
    version: int
    title: str
    status: str
    change_summary: str | None
    created_at: datetime
    content: str


def get_dossier(dossier_id: int) -> DossierRecord:
    with session_scope() as s:
        d = s.get(Dossier, dossier_id)
        if d is None:
            raise research_service.NotFoundError(f"Dossier {dossier_id} not found")
        rs = s.get(ResearchSession, d.research_session_id)
        return DossierRecord(d.id, d.research_session_id, rs.title if rs else "", d.version, d.title, d.status,
                             d.change_summary, d.created_at, d.content_markdown)


def compare_with_previous(dossier_id: int) -> tuple[int | None, str]:
    """(previous_version, unified diff) — what changed since the previous saved version."""
    current = get_dossier(dossier_id)
    with session_scope() as s:
        prev = s.scalars(select(Dossier).where(Dossier.research_session_id == current.research_session_id,
                                               Dossier.version < current.version)
                         .order_by(Dossier.version.desc()).limit(1)).first()
        if prev is None:
            return None, ""
        prev_version, prev_content = prev.version, prev.content_markdown

    def body(text: str) -> list[str]:
        # Ignore the header lines that always differ (version number, compile time).
        return [ln for ln in text.splitlines() if not ln.startswith("> Draft · version")]

    diff = difflib.unified_diff(body(prev_content), body(current.content),
                                fromfile=f"version {prev_version}", tofile=f"version {current.version}",
                                lineterm="", n=1)
    return prev_version, "\n".join(diff)
