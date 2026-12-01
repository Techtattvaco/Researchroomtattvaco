"""Streamlit smoke tests: the app and every page render without exceptions,
with and without design-preview samples, and with the database in each state."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from config import PROJECT_ROOT
from ui.demo import SESSION_KEY

PAGES_DIR = PROJECT_ROOT / "app_pages"
PAGE_FILES = sorted(PAGES_DIR.glob("*.py"))
DATA_PAGES = [p for p in PAGE_FILES if p.stem != "settings"]
TIMEOUT = 30


def _run(path: Path, samples: bool = False) -> AppTest:
    at = AppTest.from_file(str(path), default_timeout=TIMEOUT)
    if samples:
        at.session_state[SESSION_KEY] = True
    at.run()
    return at


def _all_markdown(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


def test_all_pages_present():
    assert {p.stem for p in PAGE_FILES} == {
        "dashboard", "discovery", "research_studio", "idea_lab",
        "knowledge_library", "projects", "evidence_centre", "administration", "account", "team",
    }


def test_app_entrypoint_runs_with_sample_toggle(migrated_db):
    at = _run(PROJECT_ROOT / "app.py")
    assert not at.exception
    assert any("Dashboard" in t.value for t in at.title)
    assert [t.label for t in at.sidebar.toggle] == ["Show sample content"]


def test_production_hides_sample_toggle(migrated_db, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@localhost:1/none")
    from config import reset_settings_cache
    reset_settings_cache()
    at = _run(PROJECT_ROOT / "app.py")
    assert not at.exception
    assert len(at.sidebar.toggle) == 0


@pytest.mark.parametrize("samples", [False, True], ids=["real", "samples"])
@pytest.mark.parametrize("page", PAGE_FILES, ids=lambda p: p.stem)
def test_page_renders(migrated_db, page, samples):
    at = _run(page, samples)
    assert not at.exception, at.exception


@pytest.mark.parametrize("page", DATA_PAGES, ids=lambda p: p.stem)
def test_data_pages_show_setup_error_when_unmigrated(database_url, page):
    at = _run(page)
    assert not at.exception
    assert any("alembic upgrade head" in e.value for e in at.error)


@pytest.mark.parametrize("page", DATA_PAGES, ids=lambda p: p.stem)
def test_no_sample_content_unless_enabled(migrated_db, page):
    html = _all_markdown(_run(page))
    assert "rr-sample-stamp" not in html
    assert "Design preview" not in html


@pytest.mark.parametrize("page", DATA_PAGES, ids=lambda p: p.stem)
def test_samples_are_stamped_and_bannered(migrated_db, page):
    html = _all_markdown(_run(page, samples=True))
    assert "Design preview" in html


def test_dashboard_empty_workspace_has_no_fabricated_data(migrated_db):
    html = _all_markdown(_run(PAGES_DIR / "dashboard.py"))
    assert "No research sessions yet" in html
    assert "No projects yet" in html
    assert "Nothing waiting for review" in html


def test_admin_connection_test_disabled_without_ai_config(migrated_db):
    at = _run(PAGES_DIR / "administration.py")
    [button] = [b for b in at.button if b.label == "Test connection"]
    assert button.disabled
    assert "No AI calls yet" in _all_markdown(at)


def test_admin_connection_test_end_to_end_with_fake_client(migrated_db, monkeypatch):
    """Exercises button → service → usage log → UI, with a fake provider."""
    from config import reset_settings_cache
    from integrations.llm import LLMResult, LLMUsage
    from prompts.health_check import HealthCheckOutput

    class Fake:
        provider = "fake"

        def generate_structured(self, **kw):
            return LLMResult(HealthCheckOutput(status="ok"), "fake-model", "r1", LLMUsage(9, 3, 12), 5)

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-never-shown")
    monkeypatch.setenv("OPENAI_MODEL", "fake-model")
    reset_settings_cache()
    monkeypatch.setattr("services.llm_service.build_default_client", lambda settings=None: Fake())

    at = _run(PAGES_DIR / "administration.py")
    [button] = [b for b in at.button if b.label == "Test connection"]
    assert not button.disabled
    button.click().run()
    assert not at.exception
    assert any("Connected" in s.value and "cost unknown" in s.value for s in at.success)
    assert "sk-test-never-shown" not in _all_markdown(at)
    assert len(at.dataframe) == 1


def _by_label(elements, label):
    [element] = [e for e in elements if e.label == label]
    return element


def test_research_studio_form_creates_session(migrated_db):
    from services import research_service

    at = _run(PAGES_DIR / "research_studio.py")
    _by_label(at.text_input, "Research title *").input("Monsoon ports")
    _by_label(at.text_area, "Main research question *").input("How did monsoon timing shape trade?")
    _by_label(at.button, "Create research").click().run()
    assert not at.exception, at.exception
    [(sid, title)] = research_service.session_choices()
    assert title == "Monsoon ports"
    assert at.query_params["session"] == [str(sid)] or at.query_params["session"] == str(sid)
    assert any("Monsoon ports" in m.value for m in at.markdown)


def test_new_research_stepper_has_no_stale_milestone_labels(migrated_db):
    """Every workflow step is built; none may say 'Not yet available' or name a milestone."""
    text = _all_markdown(_run(PAGES_DIR / "research_studio.py"))
    assert "Research input" in text and "Dossier" in text
    assert "Not yet available" not in text
    assert "Milestone" not in text


def test_research_studio_form_validation_message(migrated_db):
    at = _run(PAGES_DIR / "research_studio.py")
    _by_label(at.text_input, "Research title *").input("Ok title")
    _by_label(at.button, "Create research").click().run()
    assert not at.exception
    assert any("Research question" in e.value for e in at.error)


def test_research_studio_reopens_session_from_url(migrated_db):
    from schemas.research import ResearchInput
    from services import research_service

    sid = research_service.create_session(ResearchInput(title="Reopen me", research_question="A real question?"))
    at = AppTest.from_file(str(PAGES_DIR / "research_studio.py"), default_timeout=TIMEOUT)
    at.query_params["session"] = str(sid)
    at.run()
    assert not at.exception
    assert any("Reopen me" in m.value for m in at.markdown)
    gen = _by_label(at.button, "Generate research plan")
    assert gen.disabled, "AI not configured in tests → planner disabled"


def _open_session(sid: int) -> AppTest:
    at = AppTest.from_file(str(PAGES_DIR / "research_studio.py"), default_timeout=TIMEOUT)
    at.query_params["session"] = str(sid)
    at.run()
    assert not at.exception, at.exception
    return at


def test_session_opens_on_plan_tab_then_find_sources_after_acceptance(migrated_db):
    from core.database import session_scope
    from core.enums import PlanReviewStatus
    from core.models import ResearchPlan
    from schemas.research import ResearchInput
    from services import research_service

    sid = research_service.create_session(ResearchInput(title="Tabs", research_question="Where next?"))
    assert _open_session(sid).tabs[0].label == "Plan"
    assert _open_session(sid).session_state[f"session_tabs_{sid}"] == "Plan"

    with session_scope() as s:  # an accepted plan, as if generated and reviewed
        s.add(ResearchPlan(research_session_id=sid, version=1, plan={"search_themes": ["monsoon"]},
                           review_status=PlanReviewStatus.ACCEPTED.value))
    at = _open_session(sid)
    assert at.session_state[f"session_tabs_{sid}"] == "Find sources"
    assert any("Plan accepted" in s.value for s in at.success)


def test_next_find_sources_button_switches_tab(migrated_db):
    from schemas.research import ResearchInput
    from services import research_service

    sid = research_service.create_session(ResearchInput(title="Jump", research_question="Where next?"))
    at = _open_session(sid)
    assert at.session_state[f"session_tabs_{sid}"] == "Plan"
    _by_label(at.button, "Next: find sources →").click().run()
    assert not at.exception, at.exception
    assert at.session_state[f"session_tabs_{sid}"] == "Find sources"


def test_research_studio_search_and_add_source(migrated_db, monkeypatch):
    from integrations.sources.openalex import OpenAlexProvider
    from integrations.sources.base import HttpResponse
    from schemas.research import ResearchInput
    from services import research_service, source_service
    from tests.fixtures.openalex import HEADERS_OK, search_body, work

    fake = OpenAlexProvider(http_get=lambda *a: HttpResponse(200, HEADERS_OK, search_body([work(1)])))
    monkeypatch.setattr("services.source_service.get_provider", lambda key="openalex": fake)
    sid = research_service.create_session(ResearchInput(title="Ports", research_question="A real question?"))

    at = AppTest.from_file(str(PAGES_DIR / "research_studio.py"), default_timeout=TIMEOUT)
    at.query_params["session"] = str(sid)
    at.run()
    _by_label(at.text_input, "Search query").input("monsoon trade")
    _by_label(at.button, "Search").click().run()
    assert not at.exception, at.exception
    assert "Test work 1" in _all_markdown(at)
    _by_label(at.button, "Add to research").click().run()
    assert not at.exception, at.exception
    assert source_service.registered_keys(sid) == {("openalex", "W1000000001")}
    assert "Added to this research" in _all_markdown(at)


def test_projects_page_creates_project(migrated_db):
    from services import project_service

    at = _run(PAGES_DIR / "projects.py")
    _by_label(at.text_input, "Project title *").input("Coastal series")
    _by_label(at.button, "Create project").click().run()
    assert not at.exception
    assert project_service.project_choices()[0][1] == "Coastal series"
