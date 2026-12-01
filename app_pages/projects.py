"""Projects — research organised by production (spec §00 5.6)."""

import streamlit as st
from pydantic import ValidationError

from core.access import can
from core.enums import ProductionFormat, ProjectStatus, ResearchSessionStatus
from schemas.research import ProjectInput, first_error
from services import library_service as library
from services import project_service, research_service
from ui import demo
from ui.components import empty_state, project_card_html, render_cards
from ui.guards import load, require_database
from ui.layout import page_header, section_heading
from ui.status import label_for

page_header(
    "Projects",
    "Organise research by film, series, documentary or development project.",
    eyebrow="Knowledge",
)
require_database()

with st.expander("＋ New project", expanded=False):
    with st.form("new_project", border=False, clear_on_submit=True):
        title = st.text_input("Project title *")
        project_type = st.selectbox("Format", [f.value for f in ProductionFormat],
                                    index=[f.value for f in ProductionFormat].index("undecided"),
                                    format_func=lambda v: label_for(ProductionFormat, v))
        description = st.text_area("Description", height=80)
        submitted = st.form_submit_button("Create project", type="primary", disabled=not can("projects.write"))
    if submitted:
        try:
            data = ProjectInput(title=title, project_type=project_type, description=description)
        except ValidationError as exc:
            st.error(first_error(exc))
        else:
            project_service.create_project(data)
            st.toast(f"Project created: {data.title}")
            st.rerun()

status = st.segmented_control(
    "Status",
    [s.value for s in ProjectStatus],
    format_func=lambda v: label_for(ProjectStatus, v),
    default=ProjectStatus.ACTIVE.value,
)

projects = load(library.list_projects)
if demo.samples_enabled():
    projects += demo.SAMPLE_PROJECTS
if status:
    projects = [p for p in projects if p.status == status]

section_heading(f"{label_for(ProjectStatus, status) if status else 'All'} projects ({len(projects)})")
if projects:
    render_cards(projects, project_card_html, columns=2)
else:
    empty_state(
        "No projects here",
        "Projects link research sessions, dossiers and creative concepts to a production.",
        "Create one above, then add research sessions to it from the project page.",
    )

# --- Project detail and organisation (Milestone 7) ------------------------------------

all_projects = {pid: title for pid, title, _ in project_service.all_projects()}
if all_projects:
    st.write("")
    section_heading("Organise a project")
    pid = st.selectbox("Project", list(all_projects), format_func=lambda v: all_projects[v], key="proj_detail")
    detail = project_service.project_detail(pid)
    s1, s2 = st.columns([1, 3], vertical_alignment="bottom")
    new_status = s1.selectbox("Status", [s.value for s in ProjectStatus],
                              index=[s.value for s in ProjectStatus].index(detail.status),
                              format_func=lambda v: label_for(ProjectStatus, v), key=f"proj_status_{pid}")
    if new_status != detail.status and s2.button("Update status", key=f"proj_status_btn_{pid}"):
        project_service.set_project_status(pid, ProjectStatus(new_status))
        st.rerun()

    st.caption(f"{len(detail.sessions)} research session{'s' if len(detail.sessions) != 1 else ''} · "
               f"{detail.idea_count} idea{'s' if detail.idea_count != 1 else ''}")
    for rs in detail.sessions:
        r1, r2 = st.columns([5, 1], vertical_alignment="center")
        r1.markdown(f"**{rs.title}** · {label_for(ResearchSessionStatus, rs.status)} · "
                    f"{rs.dossier_versions} dossier version{'s' if rs.dossier_versions != 1 else ''}")
        if r2.button("Remove", key=f"proj_rm_{pid}_{rs.id}", help="Move this research out of the project"):
            project_service.assign_session(rs.id, None)
            st.rerun()
    in_project = {rs.id for rs in detail.sessions}
    others = {sid: title for sid, title in research_service.session_choices() if sid not in in_project}
    if others:
        a1, a2 = st.columns([5, 1], vertical_alignment="bottom")
        add_id = a1.selectbox("Add research to this project", list(others), format_func=lambda v: others[v],
                              key=f"proj_add_{pid}")
        if a2.button("Add", key=f"proj_add_btn_{pid}"):
            project_service.assign_session(add_id, pid)
            st.rerun()
