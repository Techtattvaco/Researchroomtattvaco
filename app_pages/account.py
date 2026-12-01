"""My account — for everyone: profile, what your role can do, AI availability.

Shows nothing about the system's configuration (database, provider, model,
usage). Those live on the admin-only Administration page.
"""

import streamlit as st

from config import get_settings
from core.access import PERMISSION_DESCRIPTIONS, PERMISSIONS, ROLE_RANK, current_actor
from core.enums import MemberRole
from services import llm_service, user_service
from ui.components import card_html, status_badge
from ui.guards import load, require_database
from ui.layout import page_header, section_heading
from ui.status import label_for

page_header("My account", "Your profile, your access and AI availability.", eyebrow="System")
require_database()
actor = current_actor()
settings = get_settings()
profile = load(user_service.my_profile)

section_heading("Profile")
meta = [actor.email]
if profile and profile.last_login_at:
    meta.append(f"Last sign-in {profile.last_login_at:%d %b %Y %H:%M} UTC")
st.markdown(card_html(actor.display_name, badges=[(label_for(MemberRole, actor.role), "accent")], meta=meta),
            unsafe_allow_html=True)
if settings.auth_mode == "oidc":
    st.button("Sign out", on_click=st.logout, key="account_sign_out")
else:
    st.caption("Local development identity: there is no sign-in to sign out of.")

st.write("")
section_heading("Your access")
allowed = [PERMISSION_DESCRIPTIONS[p] for p, need in PERMISSIONS.items() if ROLE_RANK[actor.role] >= ROLE_RANK[need]]
st.markdown("- Read everything in this workspace\n" + "".join(f"- {a.capitalize()}\n" for a in allowed))
if actor.role != MemberRole.OWNER.value:
    st.caption("Need more access? Ask a workspace admin; roles are assigned under Team & access.")

st.write("")
section_heading("AI assistance")
status = llm_service.ai_status(settings)
badge = {"available": ("Available", "success"), "limit_reached": ("Daily limit reached", "warning"),
         "not_configured": ("Not configured", "neutral")}[status.state]
col1, col2 = st.columns([1, 4], vertical_alignment="center")
with col1:
    status_badge(*badge)
col2.markdown(status.message)
st.caption("AI drafts plans, extracts candidate claims and proposes creative directions. "
           "Everything it produces is labelled and needs human review.")
