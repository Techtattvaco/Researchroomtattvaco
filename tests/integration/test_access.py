"""Milestone 9: roles enforced in services, admin-managed access, sign-in resolution, audit actor."""

import importlib

import pytest
from streamlit.testing.v1 import AppTest

from config import PROJECT_ROOT, load_settings, reset_settings_cache
from core.access import PERMISSIONS, Actor, PermissionDeniedError, acting_as, can, require, set_actor
from core.database import session_scope
from core.enums import MemberRole
from core.exceptions import ConfigurationError
from core.models import AuditLog, Claim, User
from schemas.evidence import ClaimInput, VerificationInput
from schemas.research import ProjectInput, ResearchInput
from services import evidence_service, project_service, research_service, user_service
from services.evidence_service import RuleViolation


def make_user(email, role, active=True) -> Actor:
    with session_scope() as s:
        u = User(email=email, display_name=email.split("@")[0], role=role, is_active=active)
        s.add(u)
        s.flush()
        return Actor(u.id, u.email, u.display_name, u.role)


# --- Permission core ---------------------------------------------------------------------

@pytest.mark.parametrize("role,allowed", [
    ("viewer", set()),
    ("researcher", {"research.write", "projects.write"}),
    ("editor", {"research.write", "projects.write", "editorial.decide"}),
    ("admin", set(PERMISSIONS)),  # includes system.view
    ("owner", set(PERMISSIONS)),
])
def test_permission_matrix(role, allowed):
    actor = Actor(1, "x@y.z", "x", role)
    assert {p for p in PERMISSIONS if actor.can(p)} == allowed


def test_no_actor_means_denied():
    set_actor(None)
    assert not can("research.write")
    with pytest.raises(PermissionDeniedError, match="not signed in"):
        require("research.write")


def test_unknown_role_is_denied():
    assert not Actor(1, "x@y.z", "x", "superuser").can("research.write")


GUARDED = {
    "services.research_service": {"create_session": "research.write", "generate_plan": "research.write",
                                  "review_plan": "editorial.decide"},
    "services.project_service": {"create_project": "projects.write", "assign_session": "projects.write",
                                 "set_project_status": "projects.status"},
    "services.source_service": {"search": "research.write", "register_candidate": "research.write"},
    "services.evidence_service": {"classify_source": "research.write", "add_evidence": "research.write",
                                  "create_claim": "research.write", "link_evidence": "research.write",
                                  "set_verification": "research.write", "unlink_evidence": "research.write",
                                  "edit_claim_text": "research.write"},
    "services.ai_assist_service": {"extract_claims": "research.write", "import_candidates": "research.write",
                                   "check_support": "research.write"},
    "services.document_service": {"upload_document": "research.write", "evidence_from_chunk": "research.write",
                                  "delete_document": "editorial.decide"},
    "services.source_quality_service": {"add_dependency": "research.write", "remove_dependency": "research.write",
                                        "assess_quality": "research.write"},
    "services.dossier_service": {"save_dossier": "editorial.decide"},
    "services.idea_service": {"generate_concepts": "research.write", "create_agent_concept": "research.write", "set_creative_status": "editorial.decide"},
    "services.llm_service": {"check_connection": "settings.manage", "usage_summary": "system.view",
                             "recent_usage": "system.view", "today_usage": "system.view"},
    "services.registry_service": {"registry_entries": "system.view"},
    "services.workspace_service": {"admin_system_health": "system.view", "health_checks": "system.view"},
    "services.user_service": {"list_users": "users.manage", "add_user": "users.manage", "change_role": "users.manage",
                              "set_active": "users.manage", "audit_entries": "audit.view"},
    "services.proposal_service": {"propose_source": "research.write", "propose_evidence": "research.write",
                                  "propose_claim": "research.write", "propose_contradiction": "research.write",
                                  "propose_dossier_section": "research.write",
                                  "approve": "research.write",
                                  "reject": "research.write"},
    "agents.runtime": {"create_run": "research.write", "execute_run": "research.write",
                       "request_stop": "research.write", "execute_in_background": "research.write",
                       "record_note": "research.write"},
    "agents.reader": {"start_reader": "research.write"},
    "agents.analyst": {"start_analyst": "research.write"},
    "agents.writer": {"start_writer": "research.write"},
    "agents.ideation": {"start_ideation": "research.write"},
    "agents.scout": {"run_scout": "research.write", "start_scout": "research.write",
                     "start_research": "research.write"},
}


@pytest.mark.parametrize("module", sorted(GUARDED))
def test_every_write_operation_is_guarded(module):
    """Regression guard: removing a permission check from a service fails this test."""
    mod = importlib.import_module(module)
    for name, perm in GUARDED[module].items():
        assert getattr(getattr(mod, name), "required_permission", None) == perm, f"{module}.{name}"


# --- Roles across real services ----------------------------------------------------------

def test_viewer_is_read_only(migrated_db):
    viewer = make_user("v@example.test", "viewer")
    with acting_as(viewer):
        with pytest.raises(PermissionDeniedError, match="viewer"):
            research_service.create_session(ResearchInput(title="Nope", research_question="Can I create this?"))
        with pytest.raises(PermissionDeniedError):
            project_service.create_project(ProjectInput(title="Nope"))
        assert research_service.session_choices() == [], "reading is allowed"


def test_researcher_cannot_make_editorial_decisions(migrated_db):
    researcher = make_user("r@example.test", "researcher")
    editor = make_user("e@example.test", "editor")
    with acting_as(researcher):
        sid = research_service.create_session(ResearchInput(title="Ports", research_question="How did winds shape trade?"))
        cid = evidence_service.create_claim(ClaimInput(research_session_id=sid, claim_text="Ships left in late August."))
        with pytest.raises(PermissionDeniedError, match="editor"):
            evidence_service.set_verification(VerificationInput(claim_id=cid, status="supported",
                                                                confidence="unassessed"))
        evidence_service.set_verification(VerificationInput(claim_id=cid, status="withdrawn", confidence="unassessed"))
        from services import dossier_service
        with pytest.raises(PermissionDeniedError):
            dossier_service.save_dossier(sid)
    with acting_as(editor):
        from services import dossier_service
        assert dossier_service.save_dossier(sid).version == 1


def test_audit_records_the_actor(migrated_db):
    researcher = make_user("r@example.test", "researcher")
    with acting_as(researcher):
        sid = research_service.create_session(ResearchInput(title="Ports", research_question="How did winds shape trade?"))
    with session_scope() as s:
        entry = s.query(AuditLog).filter_by(action="research_session.created", entity_id=sid).one()
        assert entry.actor_id == researcher.user_id


# --- Admin-managed access -----------------------------------------------------------------

def test_admin_manages_staff_but_not_owners_or_admins(migrated_db):
    owner = make_user("o@example.test", "owner")
    admin = make_user("a@example.test", "admin")
    with acting_as(admin):
        uid = user_service.add_user("New.Person@Example.test", "New Person", MemberRole.RESEARCHER)
        user_service.change_role(uid, MemberRole.EDITOR)
        with pytest.raises(RuleViolation, match="Only an owner"):
            user_service.add_user("boss@example.test", "", MemberRole.ADMIN)
        with pytest.raises(RuleViolation, match="Only an owner"):
            user_service.change_role(owner.user_id, MemberRole.VIEWER)
        with pytest.raises(RuleViolation, match="Only an owner"):
            user_service.change_role(uid, MemberRole.OWNER)
        with pytest.raises(RuleViolation, match="already has an account"):
            user_service.add_user("new.person@example.test", "", MemberRole.VIEWER)
        with pytest.raises(RuleViolation, match="valid email"):
            user_service.add_user("not-an-email", "", MemberRole.VIEWER)
    [u] = [x for x in user_service.list_users() if x.id == uid]
    assert (u.email, u.role) == ("new.person@example.test", "editor")
    with acting_as(owner):
        user_service.change_role(uid, MemberRole.ADMIN)


def test_owner_safety_rules(migrated_db):
    owner = make_user("o@example.test", "owner")
    with acting_as(owner):
        with pytest.raises(RuleViolation, match="own role"):
            user_service.change_role(owner.user_id, MemberRole.ADMIN)
        with pytest.raises(RuleViolation, match="own account"):
            user_service.set_active(owner.user_id, False)
        second = user_service.add_user("o2@example.test", "", MemberRole.OWNER)
        user_service.set_active(second, False)
        user_service.set_active(second, True)
    with acting_as(Actor(second, "o2@example.test", "o2", "owner")):
        user_service.change_role(owner.user_id, MemberRole.ADMIN)  # two owners, so one may be lowered
    roles = {u.email: u.role for u in user_service.list_users()}
    assert roles == {"o@example.test": "admin", "o2@example.test": "owner"}


def test_last_owner_cannot_be_deactivated_by_another_owner(migrated_db):
    a = make_user("a@example.test", "owner")
    b = make_user("b@example.test", "owner")
    with acting_as(a):
        user_service.set_active(b.user_id, False)          # b deactivated; a is the last active owner
        user_service.set_active(b.user_id, True)
        user_service.change_role(b.user_id, MemberRole.ADMIN)
    with acting_as(Actor(b.user_id, b.email, b.display_name, "owner")):  # stale session still claiming owner
        with pytest.raises(RuleViolation, match="last owner"):
            user_service.set_active(a.user_id, False)


def test_non_admin_cannot_manage_or_read_audit(migrated_db):
    editor = make_user("e@example.test", "editor")
    with acting_as(editor):
        with pytest.raises(PermissionDeniedError):
            user_service.add_user("x@example.test", "", MemberRole.VIEWER)
        with pytest.raises(PermissionDeniedError):
            user_service.audit_entries()


def test_audit_entries_show_who(migrated_db):
    admin = make_user("a@example.test", "admin")
    with acting_as(admin):
        user_service.add_user("x@example.test", "", MemberRole.VIEWER)
        [entry] = user_service.audit_entries(action_prefix="user.added")
    assert entry.actor == "a <a@example.test>" and entry.details["role"] == "viewer"


# --- Sign-in resolution ------------------------------------------------------------------

def test_local_identity_is_an_owner(migrated_db):
    actor = user_service.resolve_local_actor()
    assert actor.role == "owner" and actor.email == "local-owner@research-room.local" and actor.user_id
    assert user_service.resolve_local_actor().user_id == actor.user_id


def test_oidc_requires_admin_granted_access(migrated_db):
    with pytest.raises(user_service.NotSignedIn):
        user_service.resolve_oidc_actor(None)
    with pytest.raises(user_service.AccessNotGranted, match="Ask a Research Room admin"):
        user_service.resolve_oidc_actor("stranger@example.test", "Stranger")
    make_user("member@example.test", "researcher")
    actor = user_service.resolve_oidc_actor("MEMBER@example.test", "Member Name")
    assert actor.role == "researcher"
    make_user("gone@example.test", "editor", active=False)
    with pytest.raises(user_service.AccessNotGranted, match="deactivated"):
        user_service.resolve_oidc_actor("gone@example.test")


def test_bootstrap_owner_only_when_no_owner(migrated_db, monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "Founder@Example.test")
    reset_settings_cache()
    actor = user_service.resolve_oidc_actor("founder@example.test", "Founder")
    assert actor.role == "owner"
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "second@example.test")
    reset_settings_cache()
    with pytest.raises(user_service.AccessNotGranted):
        user_service.resolve_oidc_actor("second@example.test")


def test_auth_configuration(monkeypatch):
    assert load_settings().auth_mode == "local"
    monkeypatch.setenv("AUTH_MODE", "magic")
    with pytest.raises(ConfigurationError):
        load_settings()
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    with pytest.raises(ConfigurationError, match="AUTH_MODE=oidc"):
        load_settings()
    monkeypatch.setenv("AUTH_MODE", "oidc")
    assert load_settings().auth_mode == "oidc"


# --- UI ----------------------------------------------------------------------------------

def _set_local_role(role):
    actor = user_service.resolve_local_actor()
    with session_scope() as s:
        s.get(User, actor.user_id).role = role


def test_viewer_in_app_sees_read_only_and_refusals(migrated_db):
    _set_local_role("viewer")
    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    sidebar = " ".join(m.value for m in at.sidebar.markdown)
    assert "Viewer" in sidebar and "read-only" in sidebar
    at.switch_page("app_pages/research_studio.py").run()
    assert not at.exception, at.exception
    [btn] = [b for b in at.button if b.label == "Create research"]
    assert btn.disabled, "create is disabled for viewers (and refused by the service if attempted)"
    assert any("read-only" in c.value for c in at.caption)
    assert research_service.session_choices() == []


def test_team_page_for_owner(migrated_db):
    at = AppTest.from_file(str(PROJECT_ROOT / "app_pages" / "team.py"), default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    [email] = [t for t in at.text_input if t.label == "Email *"]
    email.input("writer@example.test")
    [b] = [b for b in at.button if b.label == "Add person"]
    b.click().run()
    assert not at.exception, at.exception
    assert any(u.email == "writer@example.test" and u.role == "viewer" for u in user_service.list_users())
    assert len(at.dataframe) == 1, "audit trail visible to owner"


def test_team_page_refused_for_editor(migrated_db):
    _set_local_role("editor")
    at = AppTest.from_file(str(PROJECT_ROOT / "app_pages" / "team.py"), default_timeout=30)
    at.run()
    assert not at.exception
    assert any("Only admins and owners" in e.value for e in at.error)



# --- My account vs Administration (researchers must not see system details) ---------------

def test_researcher_cannot_read_system_details(migrated_db):
    from services import llm_service, registry_service, workspace_service

    researcher = make_user("r@example.test", "researcher")
    with acting_as(researcher):
        for fn in (llm_service.usage_summary, llm_service.recent_usage, llm_service.today_usage,
                   registry_service.registry_entries, workspace_service.admin_system_health,
                   workspace_service.health_checks):
            with pytest.raises(PermissionDeniedError):
                fn()
        assert user_service.my_profile().email == "r@example.test"


def test_ai_status_reveals_only_availability(migrated_db, monkeypatch):
    from dataclasses import replace
    from services import llm_service

    s = load_settings()
    assert llm_service.ai_status(s).state == "not_configured"
    ready = replace(s, ai_api_key="k", ai_model="m")
    st_ = llm_service.ai_status(ready)
    assert st_.state == "available" and "m" not in st_.message.split()
    capped = replace(ready, ai_daily_token_limit=1)
    from core.database import session_scope
    from core.models import AIUsageLog
    with session_scope() as db:
        db.add(AIUsageLog(operation="x", provider="p", model="secret-model", prompt_name="p", prompt_version=1,
                          prompt_hash="h", status="succeeded", total_tokens=5))
    status = llm_service.ai_status(capped)
    assert status.state == "limit_reached" and "secret-model" not in status.message and "5" not in status.message


def test_account_page_for_researcher_shows_no_system_details(migrated_db):
    _set_local_role("researcher")
    at = AppTest.from_file(str(PROJECT_ROOT / "app_pages" / "account.py"), default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert "Researcher" in text and "Your access" in [h.value for h in at.subheader]
    for leak in ("sqlite", "postgresql", "Groq", "OpenAlex", "tokens", "Schema revision"):
        assert leak not in text, f"My account must not show {leak!r}"


def test_administration_refused_for_researcher(migrated_db):
    _set_local_role("researcher")
    at = AppTest.from_file(str(PROJECT_ROOT / "app_pages" / "administration.py"), default_timeout=30)
    at.run()
    assert not at.exception
    assert any("Only admins and owners" in e.value for e in at.error)
    assert not any("sqlite" in m.value for m in at.markdown)


def test_navigation_hides_admin_pages_from_researchers(migrated_db):
    _set_local_role("researcher")
    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    with pytest.raises(Exception):
        at.switch_page("app_pages/administration.py").run()


def test_navigation_shows_admin_pages_to_owner(migrated_db):
    """Counterpart of the researcher test: the same switch succeeds for an owner."""
    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=30)
    at.run()
    at.switch_page("app_pages/administration.py").run()
    assert not at.exception, at.exception
    assert any(t.value == "Administration" for t in at.title)
    assert "Health checks" in [h.value for h in at.subheader]
