"""Roles, permissions and the current actor (spec §10.3: enforce in services, not only the UI).

- Roles are ranked: viewer < researcher < editor < admin < owner. Each permission
  names the lowest role allowed.
- The current actor lives in a context variable, set once per page run by app.py
  (and by tests). With no actor set, every permission check is DENIED — secure by
  default, so a forgotten identity can never become full access.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from typing import TypeVar

from core.enums import MemberRole
from core.exceptions import ResearchRoomError

ROLE_RANK = {MemberRole.VIEWER.value: 0, MemberRole.RESEARCHER.value: 1, MemberRole.EDITOR.value: 2,
             MemberRole.ADMIN.value: 3, MemberRole.OWNER.value: 4}

# permission -> minimum role
PERMISSIONS: dict[str, str] = {
    # Research work: sessions, sources, documents, evidence, claims, links, AI assistance, ideation.
    "research.write": MemberRole.RESEARCHER.value,
    # Editorial decisions: verify claims as supported/disputed/contradicted, accept/reject plans,
    # shortlist ideas, save dossier versions.
    "editorial.decide": MemberRole.EDITOR.value,
    "projects.write": MemberRole.RESEARCHER.value,
    "projects.status": MemberRole.ADMIN.value,
    "users.manage": MemberRole.ADMIN.value,
    "settings.manage": MemberRole.ADMIN.value,
    # Read system configuration, AI usage, provider details and health checks.
    "system.view": MemberRole.ADMIN.value,
    "audit.view": MemberRole.ADMIN.value,
    # Set a person's share of the daily AI budget (PRODUCT_AUDIT.md §C8.2: owners only).
    "budget.manage": MemberRole.OWNER.value,
}

PERMISSION_DESCRIPTIONS = {
    "research.write": "create and edit research, sources, evidence and claims; use AI assistance",
    "editorial.decide": "verify claims, accept plans, shortlist ideas and save dossiers",
    "projects.write": "create projects and organise research into them",
    "projects.status": "change project status",
    "users.manage": "add people and assign roles",
    "settings.manage": "run AI connection tests and manage settings",
    "system.view": "view system configuration, AI usage and health",
    "audit.view": "read the audit trail",
    "budget.manage": "set a person's share of the daily AI budget",
}


class PermissionDeniedError(ResearchRoomError):
    def __init__(self, permission: str, role: str | None):
        self.permission, self.role = permission, role
        need = PERMISSIONS.get(permission, "?")
        super().__init__(
            f"Your role ({role or 'not signed in'}) cannot {PERMISSION_DESCRIPTIONS.get(permission, permission)}. "
            f"This needs the {need} role or higher; ask an admin."
        )

    @property
    def user_message(self) -> str:  # type: ignore[override]
        return str(self)


@dataclass(frozen=True)
class Actor:
    user_id: int | None
    email: str
    display_name: str
    role: str

    def can(self, permission: str) -> bool:
        required = PERMISSIONS[permission]
        return self.role in ROLE_RANK and ROLE_RANK[self.role] >= ROLE_RANK[required]


_current: ContextVar[Actor | None] = ContextVar("research_room_actor", default=None)


def set_actor(actor: Actor | None) -> None:
    _current.set(actor)


def current_actor() -> Actor | None:
    return _current.get()


@contextmanager
def acting_as(actor: Actor):
    token = _current.set(actor)
    try:
        yield actor
    finally:
        _current.reset(token)


def can(permission: str) -> bool:
    actor = _current.get()
    return actor is not None and actor.can(permission)


def require(permission: str) -> Actor:
    if permission not in PERMISSIONS:
        raise KeyError(f"Unknown permission {permission!r}")
    actor = _current.get()
    if actor is None or not actor.can(permission):
        raise PermissionDeniedError(permission, actor.role if actor else None)
    return actor


F = TypeVar("F", bound=Callable)


def requires(permission: str) -> Callable[[F], F]:
    """Decorator for service functions that change data."""
    if permission not in PERMISSIONS:
        raise KeyError(f"Unknown permission {permission!r}")

    def decorate(fn: F) -> F:
        @wraps(fn)
        def wrapper(*args, **kwargs):
            require(permission)
            return fn(*args, **kwargs)

        wrapper.required_permission = permission  # type: ignore[attr-defined]
        return wrapper  # type: ignore[return-value]

    return decorate
