"""Read access to the source registry (spec §08)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select

from core.access import requires
from core.database import session_scope
from core.models import SourceRegistryEntry


@dataclass(frozen=True)
class RegistryEntryView:
    name: str
    organization: str | None
    country: str | None
    category: str | None
    website_url: str | None
    access_status: str
    capabilities: list[str]
    terms_notes: str | None
    last_checked_at: datetime | None


@requires("system.view")
def registry_entries() -> list[RegistryEntryView]:
    with session_scope() as s:
        return [
            RegistryEntryView(e.name, e.organization, e.country, e.source_category, e.website_url,
                              e.access_status, list(e.supported_capabilities or []), e.terms_notes,
                              e.last_checked_at)
            for e in s.scalars(select(SourceRegistryEntry).order_by(SourceRegistryEntry.name))
        ]
