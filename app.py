"""Research Room — Streamlit entry point.

Run with:  streamlit run app.py
"""

import streamlit as st

from config import get_settings
from core.access import PermissionDeniedError
from core.exceptions import ConfigurationError
from core.logging_config import configure_logging
from services.workspace_service import get_system_health
from ui.demo import SESSION_KEY as SAMPLE_SESSION_KEY
from ui.demo import samples_allowed
from ui.layout import PRODUCT_NAME, sidebar_brand
from ui.session import ensure_actor
from ui.status import label_for
from ui.theme import apply_theme
from core.enums import MemberRole

st.set_page_config(page_title=PRODUCT_NAME, page_icon="🎞️", layout="wide")
apply_theme()

try:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
except ConfigurationError as exc:
    st.error(f"**Configuration error** — {exc}\n\nCheck your `.env` file against `.env.example`.")
    st.stop()

# Identity is resolved afresh on every run; nothing carries over from a previous run in this thread.
actor = None
if get_system_health().ready:
    actor = ensure_actor(reset=True)
    if actor is None:
        st.stop()

if samples_allowed():
    with st.sidebar:
        st.toggle(
            "Show sample content",
            key=SAMPLE_SESSION_KEY,
            help="Design preview only. Adds clearly stamped placeholder items to each page. "
            "Nothing is saved, and samples are never available in production.",
        )

if actor is not None:
    with st.sidebar:
        st.markdown(f"**{actor.display_name}**  \n{label_for(MemberRole, actor.role)}"
                    + (" · read-only" if actor.role == MemberRole.VIEWER.value else ""))
        if settings.auth_mode == "local":
            st.caption("Local development identity — no sign-in. Use AUTH_MODE=oidc for real accounts.")
        else:
            st.button("Sign out", on_click=st.logout, key="sign_out")

sidebar_brand()

system_pages = []
if actor is not None and actor.can("users.manage"):
    system_pages.append(st.Page("app_pages/team.py", title="Team & access", icon=":material/group:"))
if actor is not None and actor.can("system.view"):
    system_pages.append(st.Page("app_pages/administration.py", title="Administration", icon=":material/settings:"))
system_pages.append(st.Page("app_pages/account.py", title="My account", icon=":material/account_circle:"))

PAGES = {
    "Workspace": [
        st.Page("app_pages/dashboard.py", title="Dashboard", icon=":material/space_dashboard:", default=True),
        st.Page("app_pages/discovery.py", title="Discovery Feed", icon=":material/explore:"),
        st.Page("app_pages/research_studio.py", title="Research Studio", icon=":material/travel_explore:"),
        st.Page("app_pages/idea_lab.py", title="Idea Lab", icon=":material/movie:"),
    ],
    "Knowledge": [
        st.Page("app_pages/knowledge_library.py", title="Knowledge Library", icon=":material/local_library:"),
        st.Page("app_pages/projects.py", title="Projects", icon=":material/folder_open:"),
        st.Page("app_pages/evidence_centre.py", title="Evidence Centre", icon=":material/fact_check:"),
    ],
    "System": system_pages,
}

try:
    st.navigation(PAGES).run()
except PermissionDeniedError as exc:  # services enforce roles; show the refusal instead of a crash
    st.error(f"**Not permitted.** {exc.user_message}")
