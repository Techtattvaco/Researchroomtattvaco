"""Administration — system status, AI configuration and usage, source providers, health.

Owners and admins only. Reading these details is enforced in the services
(permission ``system.view``); this page only displays what they return.
Secrets are never displayed: the database password is masked and the AI API
key is reported only as configured / not configured.
"""

import streamlit as st

from config import get_settings
from core.access import current_actor
from core.enums import AccessStatus
from core.exceptions import AIError
from prompts import REGISTRY
from services import llm_service, registry_service
from services.workspace_service import admin_system_health, health_checks
from ui.components import empty_state, stat_card, status_badge
from ui.guards import load, require_database
from ui.layout import page_header, section_heading
from ui.status import badge_for

page_header("Administration", "System status, AI configuration, usage and health.", eyebrow="System")
require_database()
actor = current_actor()
if not actor.can("system.view"):
    st.error("Only admins and owners can view system administration.")
    st.stop()

health = load(admin_system_health)
settings = get_settings()
is_admin = actor.can("settings.manage")


def row(label: str, value: str, badge: tuple[str, str] | None = None) -> None:
    left, mid, right = st.columns([2, 4, 2])
    left.markdown(f"**{label}**")
    mid.markdown(value)
    if badge:
        with right:
            status_badge(*badge)


# --- System -------------------------------------------------------------------

section_heading("System status")
row("Environment", f"`{health.app_env}`")
row(
    "Database",
    f"{health.database_backend} · `{health.database_url_display}`",
    ("Connected", "success") if health.database_reachable else ("Unreachable", "error"),
)
if health.schema_up_to_date:
    schema_badge = ("Up to date", "success")
elif health.schema_ahead:
    schema_badge = ("Newer than this app: deploy pending", "warning")
elif health.schema_current is None:
    schema_badge = ("Not initialised", "warning")
else:
    schema_badge = ("Migration pending", "warning")
row(
    "Schema revision",
    f"current `{health.schema_current or 'none'}` · latest `{health.schema_head}`",
    schema_badge,
)

# --- AI -----------------------------------------------------------------------

st.write("")
section_heading("AI configuration")
provider = settings.provider
row(
    "Provider",
    f"{provider.label}" + (f" · `{provider.base_url}`" if provider.base_url else ""),
)
row(
    "API key",
    "Configured" if settings.ai_configured else f"Not set. Add `{provider.api_key_env}` to `.env`.",
    ("Configured", "success") if settings.ai_configured else ("Missing", "warning"),
)
row(
    "Model",
    f"`{settings.ai_model}`" if settings.ai_model else f"Not set. Add `{provider.model_env}` to `.env`.",
    ("Set", "success") if settings.ai_model else ("Missing", "warning"),
)
row(
    "Requests",
    f"Timeout {settings.ai_timeout_seconds:g}s · up to {settings.ai_max_retries} automatic "
    "retries with backoff (connection errors, timeouts, rate limits, server errors)",
)
if settings.ai_pricing_configured:
    row(
        "Pricing",
        f"${settings.ai_input_cost_per_million:g} input · "
        f"${settings.ai_output_cost_per_million:g} output per million tokens",
        ("Configured", "success"),
    )
else:
    row(
        "Pricing",
        "Not set. Tokens are logged, but cost is recorded as unknown. Set "
        "`AI_INPUT_COST_PER_MILLION` and `AI_OUTPUT_COST_PER_MILLION` from your provider's price list.",
        ("Unknown", "neutral"),
    )
if settings.ai_daily_token_limit or settings.ai_daily_cost_limit_usd:
    used_tokens, used_cost = llm_service.today_usage()
    limits = []
    if settings.ai_daily_token_limit:
        limits.append(f"{used_tokens:,} of {settings.ai_daily_token_limit:,} tokens")
    if settings.ai_daily_cost_limit_usd:
        limits.append(f"${used_cost:.4f} of ${settings.ai_daily_cost_limit_usd:.2f}")
    row("Daily limit (UTC)", "Today: " + " · ".join(limits))
else:
    row("Daily limit (UTC)", "None set. Set `AI_DAILY_TOKEN_LIMIT` and/or `AI_DAILY_COST_LIMIT_USD` to cap usage.",
        ("Uncapped", "warning"))
row(
    "Prompt templates",
    " · ".join(f"`{t.name}` v{t.version}" for t in REGISTRY.values()),
)

test_col, result_col = st.columns([1, 3], vertical_alignment="center")
with test_col:
    clicked = st.button(
        "Test connection",
        disabled=not (settings.ai_ready and health.ready and is_admin),
        help="Sends one minimal structured-output request and logs its usage.",
    )
with result_col:
    if not is_admin:
        st.caption("Only admins can run the connection test.")
    elif not settings.ai_ready:
        st.caption("Set an API key and model to enable the connection test.")
    elif not health.ready:
        st.caption("The database must be ready before AI calls can be logged.")
if clicked:
    try:
        with st.spinner(f"Contacting {provider.label}…"):
            run = llm_service.check_connection()
        cost = f"${run.cost_usd:.6f}" if run.cost_usd is not None else "cost unknown (pricing not set)"
        st.success(
            f"Connected. Model `{run.model}` returned valid structured output in "
            f"{run.latency_ms} ms · {run.usage.input_tokens} input / {run.usage.output_tokens} output tokens · {cost}."
        )
    except AIError as exc:
        st.error(f"**Connection test failed** ({exc.__class__.__name__}): {exc.user_message}")

# --- Sources ------------------------------------------------------------------

st.write("")
section_heading("Source providers")
for entry in load(registry_service.registry_entries):
    row(
        entry.name,
        f"{entry.organization or ''} · capabilities tested: "
        f"{', '.join(entry.capabilities) or 'none'} · last checked "
        f"{entry.last_checked_at:%d %b %Y}" if entry.last_checked_at else entry.name,
        badge_for(AccessStatus, entry.access_status),
    )
    if entry.terms_notes:
        st.caption(entry.terms_notes)
row(
    "OpenAlex API key",
    "Configured" if settings.openalex_api_key else
    "Not set (optional). Keyless use shares $0.10/day per network; add `OPENALEX_API_KEY` for $1/day.",
    ("Configured", "success") if settings.openalex_api_key else ("Optional", "neutral"),
)

# --- Usage --------------------------------------------------------------------

st.write("")
section_heading("AI usage")
summary = load(llm_service.usage_summary)
c1, c2, c3, c4 = st.columns(4)
with c1:
    stat_card("AI calls", summary.calls, f"{summary.succeeded} succeeded")
with c2:
    stat_card("Input tokens", f"{summary.input_tokens:,}")
with c3:
    stat_card("Output tokens", f"{summary.output_tokens:,}")
with c4:
    if summary.cost_usd is None:
        stat_card("Recorded cost", "—", "No priced calls yet")
    else:
        note = f"{summary.unpriced_calls} call(s) unpriced" if summary.unpriced_calls else "All calls priced"
        stat_card("Recorded cost", f"${summary.cost_usd:.4f}", note)

recent = load(llm_service.recent_usage)
if recent:
    st.dataframe(
        [
            {
                "Time (UTC)": r.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                "Operation": r.operation,
                "Prompt": r.prompt,
                "Model": r.model,
                "Status": r.status,
                "Error": r.error_type or "",
                "Input tokens": r.input_tokens,
                "Output tokens": r.output_tokens,
                "Cost (USD)": r.cost_usd,
                "Latency (ms)": r.latency_ms,
            }
            for r in recent
        ],
        hide_index=True,
        width="stretch",
    )
else:
    empty_state("No AI calls yet", "Every AI call, including failures, is logged here.")


# --- Health ------------------------------------------------------------------

st.write("")
section_heading("Health checks")
st.caption("The same checks as `python -m ops.check`, run now on this server.")
HEALTH_BADGE = {"PASS": ("Pass", "success"), "WARN": ("Warning", "warning"), "FAIL": ("Fail", "error")}
for status, name, detail in load(health_checks):
    row(name.capitalize(), detail, HEALTH_BADGE.get(status, (status, "neutral")))
