"""Research Studio — the core research loop (spec §02.2).

Working in Milestone 4: create and reopen research sessions, generate an AI
research plan (stored as unreviewed until accepted), search OpenAlex, and
register sources with provenance. Retrieval, evidence and dossiers follow in
Milestones 5–6.
"""

from html import escape

import streamlit as st
from pydantic import ValidationError

from config import get_settings
from core.access import can
from core.enums import PlanReviewStatus, ResearchDepth, ResearchSessionStatus
from core.exceptions import AIError, ResearchRoomError
from integrations.sources.base import SourceProviderError
from schemas.research import ResearchInput, first_error
from services import document_service, dossier_service, evidence_service, library_service, project_service, research_service, source_service
from ui import demo
from ui.components import (
    badge_html,
    card_html,
    empty_state,
    plan_html,
    render_cards,
    research_card_html,
    search_result_html,
    session_source_html,
    workflow_stepper,
)
from ui.guards import load, require_database
from ui.layout import page_header, section_heading
from ui.status import badge_for, label_for

SUBJECT_CATEGORIES = [
    "History", "Culture", "Geography", "Society", "Traditions",
    "Communities", "Science", "Politics", "Economy", "Arts",
]
NEW = "__new__"
ACTIVE_KEY = "rs_active_session"


def _html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def _set_active(session_id: int | None) -> None:
    st.session_state[ACTIVE_KEY] = session_id
    if session_id is None:
        st.query_params.pop("session", None)
    else:
        st.query_params["session"] = str(session_id)


def _active_session_id(choices: dict[int, str]) -> int | None:
    if ACTIVE_KEY not in st.session_state:
        raw = st.query_params.get("session")
        st.session_state[ACTIVE_KEY] = int(raw) if raw and raw.isdigit() and int(raw) in choices else None
    active = st.session_state[ACTIVE_KEY]
    return active if active in choices else None


page_header(
    "Research Studio",
    "Turn a question into a plan, sources, checked claims and a cited dossier.",
    eyebrow="Workspace",
)
require_database()
settings = get_settings()

choices = dict(load(research_service.session_choices))
active_id = _active_session_id(choices)

options = [NEW] + list(choices)
picked = st.selectbox(
    "Research session",
    options,
    index=options.index(active_id) if active_id in options else 0,
    format_func=lambda v: "＋ Start new research" if v == NEW else choices[v],
)
if (picked if picked != NEW else None) != active_id:
    _set_active(None if picked == NEW else picked)
    st.rerun()


# --- New research ------------------------------------------------------------------

def render_new_research() -> None:
    workflow_stepper([
        ("Research input", "current", None),
        ("Research plan", "upcoming", None),
        ("Discovery", "upcoming", None),
        ("Retrieval", "upcoming", "Upload PDF/DOCX in Evidence Centre"),
        ("Evidence extraction", "upcoming", "Evidence Centre"),
        ("Verification", "upcoming", "Evidence Centre"),
        ("Dossier", "upcoming", None),
    ])
    projects = dict(load(project_service.project_choices))
    form_col, guide_col = st.columns([3, 2], gap="large")
    with form_col:
        section_heading("New research")
        with st.form("research_input", border=False):
            title = st.text_input("Research title *", placeholder="A short working title")
            question = st.text_area("Main research question *", height=100,
                                    placeholder="What do you want to find out? Be as specific as you can.")
            purpose = st.text_area("Purpose", height=70,
                                   placeholder="What is this research for? e.g. development of a limited series")
            c1, c2 = st.columns(2)
            geography = c1.text_input("Geographic focus", placeholder="Region, city or community")
            period = c2.text_input("Historical period", placeholder="e.g. 1850–1900")
            categories = st.multiselect("Subject categories", SUBJECT_CATEGORIES)
            depth = st.select_slider("Desired depth", [d.value for d in ResearchDepth],
                                     value=ResearchDepth.STANDARD.value,
                                     format_func=lambda v: label_for(ResearchDepth, v))
            project = st.selectbox("Project", [None] + list(projects),
                                   format_func=lambda v: "No project" if v is None else projects[v])
            submitted = st.form_submit_button("Create research", type="primary", disabled=not can("research.write"))
        if not can("research.write"):
            st.caption("Your role is read-only here. Ask an admin for the researcher role to create research.")
        if submitted:
            try:
                data = ResearchInput(
                    title=title, research_question=question, purpose=purpose,
                    geographic_scope=geography, historical_period=period,
                    subject_categories=categories, desired_depth=depth, project_id=project,
                )
            except ValidationError as exc:
                st.error(first_error(exc))
            else:
                new_id = research_service.create_session(data)
                _set_active(new_id)
                st.rerun()
    with guide_col:
        section_heading("How research works here")
        st.markdown(
            "1. **Question.** You define what you want to know and why.\n"
            "2. **Plan.** AI drafts supporting questions, search themes and source priorities. "
            "You accept or reject it.\n"
            "3. **Sources.** Found through tested providers and recorded with provenance.\n"
            "4. **Evidence.** Excerpts with exact locators: page, section, timestamp.\n"
            "5. **Verification.** Corroboration, contradictions and a written rationale.\n"
            "6. **Dossier.** Every important claim carries a citation."
        )
        st.caption("A search result or an AI summary is never treated as evidence. "
                   "Sources that cannot be inspected are labelled as such.")

    sessions = load(library_service.list_sessions)
    if demo.samples_enabled():
        sessions += demo.SAMPLE_SESSIONS
    if sessions:
        st.write("")
        section_heading(f"All research sessions ({len(sessions)})")
        render_cards(sessions, research_card_html, columns=2)


# --- Existing research ---------------------------------------------------------------

TABS = ["Plan", "Find sources", "Registered sources", "Dossier"]


def _tabs_key(session_id: int) -> str:
    return f"session_tabs_{session_id}"


def _open_tab(session_id: int, tab: str) -> None:
    st.session_state[_tabs_key(session_id)] = tab


def render_plan_section(session_id: int, plan) -> None:
    section_heading("Research plan")
    if plan is None:
        st.caption("Generate a plan to get supporting questions, search themes and source priorities. "
                   "The plan is a starting point, not findings.")
    else:
        _html(
            f'{badge_html("AI-generated", "accent")} '
            f'{badge_html(*badge_for(PlanReviewStatus, plan.review_status))} '
            f'<span class="rr-meta">&nbsp;Version {plan.version} · {escape(plan.model or "unknown model")} · '
            f'{escape(plan.prompt or "")} · {plan.created_at:%d %b %Y %H:%M} UTC</span>'
        )
        if plan.integrity_warnings:
            st.warning(
                "**Check before relying on this plan.** The planner is instructed not to cite specific "
                "works, but the following look like citations or links and may be invented:\n\n"
                + "\n".join(f"- {w}" for w in plan.integrity_warnings)
            )
        _html(card_html("Plan", extra_html=plan_html(plan.plan)))

    ai_ready = settings.ai_ready and can("research.write")
    c1, c2, c3, _ = st.columns([2, 2, 2, 3])
    label = "Generate research plan" if plan is None else "Generate new version"
    if c1.button(label, type="primary" if plan is None else "secondary", disabled=not ai_ready,
                 key=f"gen_{session_id}"):
        try:
            with st.spinner("Drafting a research plan…"):
                research_service.generate_plan(session_id)
            st.rerun()
        except AIError as exc:
            st.error(f"**Plan could not be generated** ({exc.__class__.__name__}): {exc.user_message}")
    if plan is not None and plan.review_status == PlanReviewStatus.UNREVIEWED and can("editorial.decide"):
        if c2.button("Accept plan", key=f"accept_{plan.id}"):
            research_service.review_plan(plan.id, PlanReviewStatus.ACCEPTED)
            st.rerun()
        if c3.button("Reject plan", key=f"reject_{plan.id}"):
            research_service.review_plan(plan.id, PlanReviewStatus.REJECTED)
            st.rerun()
    if plan is not None and plan.review_status == PlanReviewStatus.UNREVIEWED and not can("editorial.decide"):
        st.caption("An editor or admin accepts the plan. You can still find sources now.")
    if not ai_ready:
        st.caption("AI is not configured. Ask an admin to set up the AI provider.")
    if plan is not None and plan.review_status == PlanReviewStatus.ACCEPTED:
        st.success("Plan accepted. Next step: find sources for this research.")
    st.button("Next: find sources →", key=f"to_find_{session_id}", on_click=_open_tab,
              args=(session_id, "Find sources"),
              type="primary" if plan is not None and plan.review_status == PlanReviewStatus.ACCEPTED else "secondary")


def render_discovery_section(session_id: int, plan) -> None:
    section_heading("Find sources")
    st.caption("Searches OpenAlex, an open (CC0) catalogue of scholarly works. Results are leads: "
               "only catalogue metadata is seen, and nothing here counts as evidence.")
    themes = (plan.plan.get("search_themes") or []) if plan else []
    query_key = f"query_{session_id}"
    if themes:
        chosen = st.pills("Search themes from the plan", themes, key=f"themes_{session_id}")
        if chosen and st.session_state.get(f"last_theme_{session_id}") != chosen:
            st.session_state[f"last_theme_{session_id}"] = chosen
            st.session_state[query_key] = chosen
    q_col, b_col = st.columns([5, 1], vertical_alignment="bottom")
    query = q_col.text_input("Search query", key=query_key, placeholder="Keywords, e.g. monsoon trade Malabar")
    results_key = f"results_{session_id}"
    if b_col.button("Search", key=f"search_{session_id}", width="stretch"):
        if not query.strip():
            st.error("Enter a search query.")
        else:
            try:
                with st.spinner("Searching OpenAlex…"):
                    st.session_state[results_key] = source_service.search(query)
            except SourceProviderError as exc:
                st.error(f"**Search failed** ({exc.__class__.__name__}): {exc.user_message}")

    response = st.session_state.get(results_key)
    if response is None:
        return
    total = f"{response.total_count:,}" if response.total_count is not None else "unknown"
    budget = (f" · remaining OpenAlex budget today: ${response.budget_remaining_usd:.3f}"
              if response.budget_remaining_usd is not None else "")
    st.caption(f"Showing {len(response.results)} of {total} matches for “{response.query}”{budget}")
    for notice in response.notices:
        st.caption(f"ℹ️ {notice}")
    if not response.results:
        empty_state("No matches", "Try broader or different keywords.")
        return
    registered = source_service.registered_keys(session_id)
    for c in response.results:
        is_added = (c.provider, c.external_id) in registered
        _html(search_result_html(c, registered=is_added))
        if not is_added and st.button("Add to research", key=f"add_{session_id}_{c.external_id}"):
            source_service.register_candidate(session_id, c, response.query)
            st.toast(f"Added: {c.title[:80]}")
            st.rerun()


def render_sources_section(session_id: int) -> None:
    sources = source_service.session_sources(session_id)
    section_heading(f"Registered sources ({len(sources)})")
    if not sources:
        empty_state("No sources yet", "Add search results to register them with their provenance.")
        return
    for v in sources:
        _html(session_source_html(v))
        with st.expander("Provenance"):
            st.text(v.provenance_notes or "No provenance recorded.")


def render_session(session_id: int) -> None:
    try:
        detail = research_service.get_session(session_id)
    except ResearchRoomError:
        _set_active(None)
        st.rerun()
    plan = research_service.latest_plan(session_id)
    has_sources = bool(source_service.session_sources(session_id))
    has_evidence = bool(evidence_service.session_evidence(session_id))
    has_documents = any(d.status == "completed" for d in document_service.session_documents(session_id))
    claims = evidence_service.session_claims(session_id)
    verified = any(c.verification_status in ("supported", "disputed", "contradicted") for c in claims)
    has_dossier = bool(dossier_service.session_dossiers(session_id))
    plan_state = "done" if plan and plan.review_status == PlanReviewStatus.ACCEPTED else "current"
    workflow_stepper([
        ("Research input", "done", None),
        ("Research plan", plan_state, label_for(PlanReviewStatus, plan.review_status) if plan else None),
        ("Discovery", "done" if has_sources else ("current" if plan_state == "done" else "upcoming"),
         "Find sources tab below"),
        ("Retrieval", "done" if has_documents else ("current" if has_sources else "upcoming"),
         "Upload PDF/DOCX in Evidence Centre"),
        ("Evidence extraction", "done" if has_evidence else ("current" if has_sources else "upcoming"),
         "Evidence Centre"),
        ("Verification", "done" if verified else ("current" if claims else "upcoming"), "Evidence Centre"),
        ("Dossier", "done" if has_dossier else ("current" if verified else "upcoming"), None),
    ])
    _html(card_html(
        detail.title,
        detail.research_question,
        badges=[badge_for(ResearchSessionStatus, detail.status), badge_for(ResearchDepth, detail.desired_depth)]
        + [(c, "neutral") for c in detail.subject_categories],
        meta=[detail.project_title and f"Project: {detail.project_title}", detail.geographic_scope,
              detail.historical_period],
        footer=[f"Purpose: {detail.purpose}" if detail.purpose else None,
                f"Created {detail.created_at:%d %b %Y}"],
    ))
    # Open on the tab for the current step; the person can still switch freely.
    if plan_state != "done":
        step_tab = "Plan"
    elif not has_sources:
        step_tab = "Find sources"
    else:
        step_tab = "Dossier" if verified else "Registered sources"
    st.session_state.setdefault(_tabs_key(session_id), step_tab)
    plan_tab, find_tab, sources_tab, dossier_tab = st.tabs(TABS, key=_tabs_key(session_id), on_change="rerun")
    with plan_tab:
        render_plan_section(session_id, plan)
    with find_tab:
        render_discovery_section(session_id, plan)
    with sources_tab:
        render_sources_section(session_id)
        st.caption("Next: open the **Evidence Centre** (sidebar) to record evidence and verify claims for this research.")
    with dossier_tab:
        render_dossier_section(session_id, detail.title)
    st.caption("Scanned PDFs (no text layer) need OCR, which is not supported yet.")


def _slug(text: str) -> str:
    return "".join(ch if ch.isalnum() else "-" for ch in text.lower()).strip("-")[:60] or "dossier"


def render_dossier_section(session_id: int, title: str) -> None:
    section_heading("Research dossier")
    st.caption("Compiled from recorded claims, evidence, citations and the citation audit. No AI writes "
               "dossier text; verified, disputed and unverified material are kept in separate sections.")
    preview_key = f"dossier_preview_{session_id}"
    c1, c2 = st.columns([1, 3])
    if c1.button("Compile preview", key=f"compile_{session_id}"):
        st.session_state[preview_key] = dossier_service.build_markdown(session_id)
    preview = st.session_state.get(preview_key)
    if preview:
        with st.form(f"save_dossier_{session_id}", border=False):
            summary = st.text_input("What changed in this version? (optional)")
            if st.form_submit_button("Save as new version", type="primary"):
                saved = dossier_service.save_dossier(session_id, summary)
                st.session_state.pop(preview_key, None)
                st.toast(f"Saved dossier version {saved.version}")
                st.rerun()
        st.download_button("Download preview (.md)", preview, file_name=f"{_slug(title)}-preview.md",
                           mime="text/markdown", key=f"dl_preview_{session_id}")
        with st.container(border=True):
            st.markdown(preview)
    versions = dossier_service.session_dossiers(session_id)
    if versions:
        st.write("")
        section_heading(f"Saved versions ({len(versions)})")
        for d in versions:
            v1, v2 = st.columns([4, 1], vertical_alignment="center")
            v1.markdown(f"**Version {d.version}** · {d.created_at:%d %b %Y %H:%M} UTC"
                        + (f" — {d.change_summary}" if d.change_summary else ""))
            v2.download_button("Download", dossier_service.dossier_content(d.id),
                               file_name=f"{_slug(title)}-v{d.version}.md", mime="text/markdown",
                               key=f"dl_{d.id}")


if active_id is None:
    render_new_research()
else:
    render_session(active_id)
