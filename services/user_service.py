"""People, roles and sign-in resolution (Milestone 9).

Roles are assigned by admins inside Research Room. Signing in with the identity
provider proves who someone is; it never grants access by itself — an admin must
have added that email first (or it is the configured bootstrap owner).

Authentication modes (AUTH_MODE):
- ``local``  development only: a single local owner identity, clearly labelled.
- ``oidc``   Streamlit's built-in OpenID Connect sign-in (``st.login``); the
  provider (Google, Microsoft, Okta, …) is configured in .streamlit/secrets.toml.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from config import get_settings
from core.access import ROLE_RANK, Actor, current_actor, requires
from core.database import session_scope
from core.enums import MemberRole
from core.exceptions import ResearchRoomError
from core.models import AuditLog, User
from repositories import audit_repository as audit
from services.evidence_service import RuleViolation
from services.research_service import NotFoundError

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
LOCAL_DISPLAY_NAME = "Local developer"
PRIVILEGED = {MemberRole.OWNER.value, MemberRole.ADMIN.value}


class NotSignedIn(ResearchRoomError):
    user_message = "Please sign in."


class AccessNotGranted(ResearchRoomError):
    def __init__(self, email: str, reason: str):
        self.email = email
        super().__init__(reason)

    @property
    def user_message(self) -> str:  # type: ignore[override]
        return str(self)


@dataclass(frozen=True)
class UserItem:
    id: int
    email: str
    display_name: str
    role: str
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


def _item(u: User) -> UserItem:
    return UserItem(u.id, u.email, u.display_name, u.role, u.is_active, u.last_login_at, u.created_at)


def _actor(u: User) -> Actor:
    return Actor(u.id, u.email, u.display_name, u.role)


def _norm(email: str) -> str:
    return (email or "").strip().lower()


def _touch_login(u: User) -> None:
    now = datetime.now(timezone.utc)
    last = u.last_login_at.replace(tzinfo=timezone.utc) if u.last_login_at and u.last_login_at.tzinfo is None else u.last_login_at
    if last is None or now - last > timedelta(hours=1):
        u.last_login_at = now


# --- Sign-in resolution -------------------------------------------------------------------


def resolve_local_actor() -> Actor:
    settings = get_settings()
    if settings.app_env == "production":
        raise AccessNotGranted("", "Local sign-in is disabled in production.")
    email = _norm(settings.local_user_email)
    with session_scope() as s:
        user = s.scalars(select(User).where(func.lower(User.email) == email)).first()
        if user is None:
            user = User(email=email, display_name=LOCAL_DISPLAY_NAME, role=MemberRole.OWNER.value)
            s.add(user)
            s.flush()
            audit.record(s, "user.local_created", "user", user.id, {"email": email}, actor_id=user.id)
        if not user.is_active:
            raise AccessNotGranted(email, "The local account has been deactivated.")
        _touch_login(user)
        return _actor(user)


def resolve_oidc_actor(email: str | None, name: str | None = None) -> Actor:
    if not email:
        raise NotSignedIn("No signed-in identity.")
    email = _norm(email)
    settings = get_settings()
    with session_scope() as s:
        user = s.scalars(select(User).where(func.lower(User.email) == email)).first()
        if user is None:
            has_owner = s.scalar(select(func.count()).select_from(User).where(
                User.role == MemberRole.OWNER.value, User.is_active.is_(True))) > 0
            bootstrap = _norm(settings.bootstrap_admin_email or "")
            if bootstrap and email == bootstrap and not has_owner:
                user = User(email=email, display_name=(name or email)[:200], role=MemberRole.OWNER.value)
                s.add(user)
                s.flush()
                audit.record(s, "user.bootstrap_owner", "user", user.id, {"email": email}, actor_id=user.id)
            else:
                raise AccessNotGranted(email, f"{email} has not been given access to this workspace. "
                                              "Ask a Research Room admin to add you.")
        if not user.is_active:
            raise AccessNotGranted(email, f"Access for {email} has been deactivated. Contact an admin.")
        if name and user.display_name == user.email:
            user.display_name = name[:200]
        _touch_login(user)
        return _actor(user)


# --- Administration (admins assign roles) -----------------------------------------------------


@requires("users.manage")
def list_users() -> list[UserItem]:
    with session_scope() as s:
        return [_item(u) for u in s.scalars(select(User).order_by(User.is_active.desc(), User.email))]


def _check_can_manage(target_role: str | None, new_role: str | None) -> None:
    """Admins manage researchers, editors and viewers; only owners manage owners and admins."""
    actor = current_actor()
    if actor.role == MemberRole.OWNER.value:
        return
    if (target_role in PRIVILEGED) or (new_role in PRIVILEGED):
        raise RuleViolation("Only an owner can add, change or deactivate owners and admins.")


def _active_owner_count(s) -> int:
    return s.scalar(select(func.count()).select_from(User).where(
        User.role == MemberRole.OWNER.value, User.is_active.is_(True))) or 0


@requires("users.manage")
def add_user(email: str, display_name: str, role: MemberRole) -> int:
    email = _norm(email)
    if not EMAIL_RE.match(email):
        raise RuleViolation("Enter a valid email address.")
    display_name = (display_name or "").strip() or email
    _check_can_manage(None, role.value)
    with session_scope() as s:
        if s.scalars(select(User).where(func.lower(User.email) == email)).first() is not None:
            raise RuleViolation(f"{email} already has an account.")
        user = User(email=email, display_name=display_name[:200], role=role.value)
        s.add(user)
        s.flush()
        audit.record(s, "user.added", "user", user.id, {"email": email, "role": role.value})
        return user.id


@requires("users.manage")
def change_role(user_id: int, role: MemberRole) -> None:
    actor = current_actor()
    with session_scope() as s:
        user = s.get(User, user_id)
        if user is None:
            raise NotFoundError(f"User {user_id} not found")
        if user.role == role.value:
            return
        _check_can_manage(user.role, role.value)
        if user.id == actor.user_id and ROLE_RANK[role.value] < ROLE_RANK[user.role]:
            raise RuleViolation("You cannot lower your own role; ask another owner or admin.")
        if user.role == MemberRole.OWNER.value and user.is_active and _active_owner_count(s) <= 1:
            raise RuleViolation("This is the last owner. Make someone else an owner first.")
        before = user.role
        user.role = role.value
        audit.record(s, "user.role_changed", "user", user.id, {"email": user.email, "before": before,
                                                              "after": role.value})


@requires("users.manage")
def set_active(user_id: int, active: bool) -> None:
    actor = current_actor()
    with session_scope() as s:
        user = s.get(User, user_id)
        if user is None:
            raise NotFoundError(f"User {user_id} not found")
        if user.is_active == active:
            return
        _check_can_manage(user.role, None)
        if not active and user.id == actor.user_id:
            raise RuleViolation("You cannot deactivate your own account.")
        if not active and user.role == MemberRole.OWNER.value and _active_owner_count(s) <= 1:
            raise RuleViolation("This is the last owner. Make someone else an owner first.")
        user.is_active = active
        audit.record(s, "user.activated" if active else "user.deactivated", "user", user.id, {"email": user.email})


# --- Audit trail -----------------------------------------------------------------------------


@dataclass(frozen=True)
class AuditEntry:
    id: int
    created_at: datetime
    actor: str
    action: str
    entity_type: str
    entity_id: int | None
    details: dict


@requires("audit.view")
def audit_entries(limit: int = 200, action_prefix: str | None = None, actor_id: int | None = None) -> list[AuditEntry]:
    with session_scope() as s:
        stmt = (select(AuditLog, User.display_name, User.email)
                .outerjoin(User, User.id == AuditLog.actor_id)
                .order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(min(limit, 1000)))
        if action_prefix:
            stmt = stmt.where(AuditLog.action.startswith(action_prefix))
        if actor_id is not None:
            stmt = stmt.where(AuditLog.actor_id == actor_id)
        return [AuditEntry(a.id, a.created_at, (f"{name} <{email}>" if email else "system"), a.action,
                           a.entity_type, a.entity_id, dict(a.details or {}))
                for a, name, email in s.execute(stmt).all()]


def my_profile() -> UserItem | None:
    """The signed-in person's own account (no extra permission needed)."""
    actor = current_actor()
    if actor is None or actor.user_id is None:
        return None
    with session_scope() as s:
        user = s.get(User, actor.user_id)
        return _item(user) if user else None
