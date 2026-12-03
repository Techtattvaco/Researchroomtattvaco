"""Agent runtime, Scout agent and proposals, with a scripted fake model and a fake catalogue.

No network: the model is a FakeToolClient that plays back scripted turns, and the source
provider returns fixed results. The live behaviour against Groq is recorded in
docs/AI_NATIVE_PHASE_0.md.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from agents import runtime
from agents.runtime import AgentDefinition, Limits, Tool, create_run, execute_run, get_run, strict_schema
from agents.scout import SCOUT, run_scout
from config import load_settings
from core.access import Actor, PermissionDeniedError, acting_as
from core.database import session_scope
from core.enums import AgentProposalStatus
from core.exceptions import AIRateLimitError
from core.models import AgentRun, AIUsageLog, SessionSource, User
from integrations.llm import LLMUsage, ToolCall, ToolTurn
from integrations.sources.base import SearchResponse, SourceCandidate
from schemas.research import ResearchInput
from services import proposal_service, research_service, source_service
from services.evidence_service import RuleViolation
from services.llm_service import LLMService
from services.research_service import NotFoundError

# --- Fakes ------------------------------------------------------------------------------------


def call(name: str, args: dict | str, cid: str | None = None) -> ToolCall:
    return ToolCall(cid or f"c_{name}", name, args if isinstance(args, str) else json.dumps(args))


FINISH = call("finish", {"summary": "Searched and proposed.", "queries_tried": ["monsoon trade"], "gaps": []})


class FakeToolClient:
    """Plays back scripted turns. Each turn: a list of ToolCalls, a text string, an exception,
    or a callable run just before the turn (for side effects such as requesting a stop)."""

    provider = "fake"

    def __init__(self, turns, tokens: int = 1000):
        self.turns = list(turns)
        self.tokens = tokens
        self.requests: list[dict] = []

    plan: dict | Exception | None = None  # what generate_structured returns (research plans)

    def generate_structured(self, *, schema, **kwargs):
        from integrations.llm import LLMResult

        if isinstance(self.plan, Exception):
            raise self.plan
        assert self.plan is not None, "this test did not expect a structured call"
        return LLMResult(schema.model_validate(self.plan), "fake-model", "r", LLMUsage(900, 100, 1000), 5)

    def generate_with_tools(self, **kwargs) -> ToolTurn:
        self.requests.append({**kwargs, "input_items": list(kwargs["input_items"])})  # snapshot
        turn = self.turns.pop(0)
        while callable(turn):
            turn()
            turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        usage = LLMUsage(self.tokens - 100, 100, self.tokens)
        if isinstance(turn, str):
            return ToolTurn((), turn, (), "fake-model", "r", usage, 5)
        items = tuple({"type": "function_call", "call_id": c.call_id, "name": c.name, "arguments": c.arguments}
                      for c in turn)
        return ToolTurn(tuple(turn), None, items, "fake-model", "r", usage, 5)


def candidate(n: int, **kw) -> SourceCandidate:
    return SourceCandidate(provider="openalex", external_id=f"W{n}", title=f"Work {n}", publication_year=2000 + n,
                           authors=("A. Author",), cited_by_count=10 * n, **kw)


class FakeProvider:
    key, name, capabilities = "openalex", "Fake", frozenset({"search"})

    def __init__(self, results):
        self.results = results
        self.queries: list[str] = []

    def search(self, query, limit=10):
        self.queries.append(query)
        return SearchResponse(query=query, results=tuple(self.results[:limit]), total_count=len(self.results))


@pytest.fixture
def ai(monkeypatch, migrated_db):
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GROQ_MODEL", "fake-model")
    monkeypatch.setenv("AI_PROVIDER", "groq")
    return load_settings()


@pytest.fixture
def catalogue(monkeypatch):
    provider = FakeProvider([candidate(1), candidate(2), candidate(3, is_retracted=True)])
    monkeypatch.setattr(source_service, "get_provider", lambda key="openalex": provider)
    return provider


@pytest.fixture
def session_id(migrated_db):
    return research_service.create_session(ResearchInput(title="Monsoon", research_question="How did monsoons shape trade?"))


def llm(ai, turns, **kw) -> tuple[LLMService, FakeToolClient]:
    client = FakeToolClient(turns, **kw)
    return LLMService(client, ai), client


def steps(run_id):
    return get_run(run_id).steps


def make_user(email, role) -> Actor:
    with session_scope() as s:
        u = User(email=email, display_name=email.split("@")[0], role=role)
        s.add(u)
        s.flush()
        return Actor(u.id, u.email, u.display_name, u.role)


# --- Scout: the happy path ----------------------------------------------------------------------


def test_scout_searches_proposes_and_finishes(ai, catalogue, session_id):
    service, client = llm(ai, [
        [call("search_sources", {"query": "monsoon trade"})],
        [call("propose_source", {"source_id": "W2", "reason": "Directly about monsoon trade."})],
        [FINISH],
    ])
    result = run_scout(session_id, llm=service)

    assert result.status == "completed", result.error
    assert result.report["queries_tried"] == ["monsoon trade"]
    assert catalogue.queries == ["monsoon trade"]
    [p] = proposal_service.list_proposals(research_session_id=session_id)
    assert (p.title, p.status, p.run_id) == ("Work 2", "unreviewed", result.run_id)
    assert source_service.session_sources(session_id) == [], "proposing never registers by itself"

    run = get_run(result.run_id)
    assert [s.kind for s in run.steps] == ["model_call", "tool_call", "model_call", "tool_call", "model_call", "finish"]
    assert run.steps[-1].data["recorded"] == {"proposals": 1}
    assert (run.steps_used, run.tokens_used) == (3, 3000)
    assert run.prompt == f"scout_agent v{SCOUT.template.version}"
    with session_scope() as s:
        logs = s.scalars(select(AIUsageLog)).all()
        assert [log.operation for log in logs] == ["agent:scout"] * 3, "every model turn is usage-logged"
        assert s.get(AgentRun, result.run_id).prompt_hash == SCOUT.fingerprint
    first = client.requests[0]
    assert "How did monsoons shape trade?" in first["input_items"][0]["content"]
    assert [t.name for t in first["tools"]] == ["search_sources", "propose_source", "finish"]


def test_search_results_returned_to_model_are_compact(ai, catalogue, session_id):
    service, client = llm(ai, [[call("search_sources", {"query": "q"})], [FINISH]])
    run_scout(session_id, llm=service)
    output = json.loads(client.requests[1]["input_items"][-1]["output"])
    assert output["results"][0] == {"id": "W1", "title": "Work 1", "year": 2001, "by": "A. Author", "cited": 10}
    assert output["results"][2]["retracted"] is True


# --- Scout: guardrails enforced in code -----------------------------------------------------------


def _tool_errors(run_id):
    return [s.data["result"] for s in steps(run_id) if s.kind == "tool_call" and "error" in s.data["result"]]


def test_scout_cannot_propose_a_source_it_did_not_see(ai, catalogue, session_id):
    service, _ = llm(ai, [[call("propose_source", {"source_id": "W999", "reason": "Invented."})], [FINISH]])
    result = run_scout(session_id, llm=service)
    assert result.status == "completed"
    assert proposal_service.list_proposals(research_session_id=session_id) == []
    assert "Only propose ids returned by search_sources" in _tool_errors(result.run_id)[0]


def test_scout_cannot_propose_retracted_or_already_registered(ai, catalogue, session_id):
    source_service.register_candidate(session_id, candidate(1), "manual")
    service, _ = llm(ai, [
        [call("search_sources", {"query": "q"})],
        [call("propose_source", {"source_id": "W3", "reason": "r"}, "a"),
         call("propose_source", {"source_id": "W1", "reason": "r"}, "b")],
        [FINISH],
    ])
    result = run_scout(session_id, llm=service)
    errors = _tool_errors(result.run_id)
    assert any("retracted" in e for e in errors) and any("already registered" in e for e in errors)
    assert proposal_service.list_proposals(research_session_id=session_id) == []


def test_scout_respects_proposal_limit(ai, catalogue, session_id):
    service, _ = llm(ai, [
        [call("search_sources", {"query": "q"})],
        [call("propose_source", {"source_id": "W1", "reason": "r"}, "a"),
         call("propose_source", {"source_id": "W2", "reason": "r"}, "b")],
        [FINISH],
    ])
    result = run_scout(session_id, max_proposals=1, llm=service)
    assert len(proposal_service.list_proposals(research_session_id=session_id)) == 1
    assert any("Proposal limit reached" in e for e in _tool_errors(result.run_id))


def test_invalid_arguments_and_unknown_tools_are_returned_not_executed(ai, catalogue, session_id):
    service, _ = llm(ai, [
        [call("search_sources", "{not json"), call("delete_everything", {}, "x"),
         call("search_sources", {"query": "q", "extra": 1}, "y")],
        [FINISH],
    ])
    result = run_scout(session_id, llm=service)
    errors = _tool_errors(result.run_id)
    assert len(errors) == 3
    assert "Invalid arguments" in errors[0] and "Unknown tool" in errors[1] and "Invalid arguments" in errors[2]
    assert catalogue.queries == []


def test_invalid_finish_report_is_returned_then_corrected(ai, catalogue, session_id):
    service, _ = llm(ai, [[call("finish", {"summary": "missing fields"})], [FINISH]])
    result = run_scout(session_id, llm=service)
    assert result.status == "completed"
    assert any("Invalid report" in e for e in _tool_errors(result.run_id))


# --- Runtime: limits, stop, failures -------------------------------------------------------------


def test_step_limit_fails_the_run_but_keeps_proposals(ai, catalogue, session_id):
    service, _ = llm(ai, [
        [call("search_sources", {"query": "q"})],
        [call("propose_source", {"source_id": "W1", "reason": "r"})],
        [call("search_sources", {"query": "again"})],
        [FINISH],
    ])
    result = run_scout(session_id, llm=service, limits=Limits(max_steps=3, max_tokens=99_999, max_seconds=60))
    assert result.status == "failed" and "Step limit reached (3 steps)" in result.error
    assert len(proposal_service.list_proposals(research_session_id=session_id)) == 1, "partial work is kept"


def test_agent_is_warned_to_wrap_up_before_its_last_steps(ai, catalogue, session_id):
    service, client = llm(ai, [[call("search_sources", {"query": "q"})], [call("search_sources", {"query": "r"})],
                               [FINISH]])
    result = run_scout(session_id, llm=service, limits=Limits(max_steps=5, max_tokens=99_999, max_seconds=60))
    assert result.status == "completed"
    assert any(s.kind == "note" and "wrap up" in s.data["message"] for s in steps(result.run_id))
    assert "call `finish`" in client.requests[2]["input_items"][-1]["content"]
    assert "wrap" not in json.dumps(client.requests[1]["input_items"]), "no warning while plenty remains"


def test_final_turn_offers_only_finish_so_runs_end_with_a_report(ai, catalogue, session_id):
    service, client = llm(ai, [[call("search_sources", {"query": "q"})],
                               [call("search_sources", {"query": "r"})], [FINISH]])
    result = run_scout(session_id, llm=service, limits=Limits(max_steps=3, max_tokens=99_999, max_seconds=60))
    assert result.status == "completed"
    assert [t.name for t in client.requests[2]["tools"]] == ["finish"]
    assert [t.name for t in client.requests[1]["tools"]] == ["search_sources", "propose_source", "finish"]
    assert "final turn" in client.requests[2]["input_items"][-1]["content"]


def test_tools_not_offered_on_the_final_turn_are_not_run(ai, catalogue, session_id):
    service, _ = llm(ai, [[call("search_sources", {"query": "q"})], [call("search_sources", {"query": "sneaky"})]])
    result = run_scout(session_id, llm=service, limits=Limits(max_steps=2, max_tokens=99_999, max_seconds=60))
    assert catalogue.queries == ["q"], "the final-turn search must not execute"
    assert result.status == "failed"
    assert any("Unknown tool" in e for e in _tool_errors(result.run_id))


def test_search_limit_is_enforced_in_code(ai, catalogue, session_id):
    from agents.scout import MAX_SEARCHES

    searches = [call("search_sources", {"query": f"q{i}"}, f"s{i}") for i in range(MAX_SEARCHES + 2)]
    service, _ = llm(ai, [searches, [FINISH]])
    result = run_scout(session_id, llm=service)
    assert len(catalogue.queries) == MAX_SEARCHES
    assert sum("Search limit reached" in e for e in _tool_errors(result.run_id)) == 2


def test_token_limit_gives_one_finish_only_grace_turn(ai, catalogue, session_id):
    service, client = llm(ai, [[call("search_sources", {"query": "q"})], [call("search_sources", {"query": "r"})],
                               [FINISH]], tokens=1000)
    result = run_scout(session_id, llm=service, limits=Limits(max_steps=10, max_tokens=1500, max_seconds=60))
    assert result.status == "completed", "the run still ends with a report"
    assert [t.name for t in client.requests[2]["tools"]] == ["finish"]
    assert any("Token limit reached" in s.data.get("message", "") for s in steps(result.run_id) if s.kind == "note")


def test_breaching_a_limit_again_after_the_grace_turn_fails(ai, catalogue, session_id):
    service, _ = llm(ai, [[call("search_sources", {"query": "q"})], [call("search_sources", {"query": "r"})],
                          "No report, sorry."], tokens=1000)
    result = run_scout(session_id, llm=service, limits=Limits(max_steps=10, max_tokens=1500, max_seconds=60))
    assert result.status == "failed" and "Token limit reached" in result.error


def test_stop_before_next_turn_stops_the_run(ai, catalogue, session_id):
    service, _ = llm(ai, [[call("search_sources", {"query": "q"})], [FINISH]])
    run_id = create_run(SCOUT, goal="g", research_session_id=session_id)

    real_search = source_service.search

    def search_then_stop(*a, **kw):
        runtime.request_stop(run_id)
        return real_search(*a, **kw)

    source_service.search = search_then_stop
    try:
        result = execute_run(SCOUT, run_id, llm=service, variables={
            "title": "t", "question": "q", "themes": "-", "registered": "-", "max_proposals": "5"})
    finally:
        source_service.search = real_search
    assert result.status == "stopped"
    assert steps(run_id)[-1].data["message"] == "Stopped by a person."


def test_ai_failure_fails_the_run_with_a_safe_message(ai, catalogue, session_id):
    service, _ = llm(ai, [AIRateLimitError("Rate limit or quota exceeded")])
    result = run_scout(session_id, llm=service)
    assert result.status == "failed"
    assert steps(result.run_id)[-1].data["type"] == "AIRateLimitError"
    with session_scope() as s:
        assert s.scalars(select(AIUsageLog)).one().status == "failed"


def test_agent_that_never_finishes_is_nudged_once_then_failed(ai, catalogue, session_id):
    service, client = llm(ai, ["I am done.", "Really done."])
    result = run_scout(session_id, llm=service)
    assert result.status == "failed" and "without a final report" in result.error
    assert "Call the `finish` tool" in client.requests[1]["input_items"][-1]["content"]


def test_unexpected_tool_crash_fails_run_without_leaking_details(ai, session_id):
    from pydantic import BaseModel, ConfigDict

    class NoArgs(BaseModel):
        model_config = ConfigDict(extra="forbid")

    def boom(ctx, args):
        raise RuntimeError("secret internal detail")

    agent = AgentDefinition("crashy", SCOUT.template, (Tool("boom", "crashes", NoArgs, boom),))
    service, _ = llm(ai, [[call("boom", {})], [FINISH]])
    run_id = create_run(agent, goal="g", research_session_id=session_id)
    result = execute_run(agent, run_id, llm=service, variables={
        "title": "t", "question": "q", "themes": "-", "registered": "-", "max_proposals": "5"})
    assert result.status == "failed" and "internal error" in result.error
    assert "secret" not in json.dumps([s.data for s in steps(run_id)])


# --- Permissions and visibility --------------------------------------------------------------------


def test_viewer_cannot_start_agents_or_review_proposals(ai, catalogue, session_id):
    viewer = make_user("v@example.test", "viewer")
    with acting_as(viewer):
        with pytest.raises(PermissionDeniedError):
            run_scout(session_id, llm=llm(ai, [[FINISH]])[0])
        with pytest.raises(PermissionDeniedError):
            proposal_service.approve(1)


def test_run_executes_only_as_the_person_who_started_it(ai, catalogue, session_id):
    a, b = make_user("a@example.test", "researcher"), make_user("b@example.test", "researcher")
    with acting_as(a):
        run_id = create_run(SCOUT, goal="g", research_session_id=session_id)
    with acting_as(b):
        with pytest.raises(Exception, match="as the person who started it"):
            execute_run(SCOUT, run_id, llm=llm(ai, [[FINISH]])[0], variables={})


def test_runs_are_visible_to_their_owner_and_admins_only(ai, catalogue, session_id):
    a, b = make_user("a@example.test", "researcher"), make_user("b@example.test", "researcher")
    admin = make_user("admin@example.test", "admin")
    with acting_as(a):
        result = run_scout(session_id, llm=llm(ai, [[FINISH]])[0])
        assert get_run(result.run_id).status == "completed"
    with acting_as(b):
        with pytest.raises(NotFoundError):
            get_run(result.run_id)
        assert runtime.list_runs() == []
        with pytest.raises(NotFoundError):
            runtime.request_stop(result.run_id)
    with acting_as(admin):
        assert [r.id for r in runtime.list_runs()] == [result.run_id]


def test_one_active_run_per_person_ignores_stale_runs(ai, session_id):
    a = make_user("a@example.test", "researcher")
    with acting_as(a):
        run_id = create_run(SCOUT, goal="g", research_session_id=session_id)
        assert runtime.count_active_runs(a.user_id) == 1
        with session_scope() as s:
            s.get(AgentRun, run_id).created_at = runtime._now() - runtime.STALE_AFTER * 2
        assert runtime.count_active_runs(a.user_id) == 0


# --- Proposals: people decide -----------------------------------------------------------------------


def _proposed(ai, catalogue, session_id, ids=("W1",)):
    calls = [call("propose_source", {"source_id": i, "reason": f"Because {i}."}, i) for i in ids]
    run_scout(session_id, llm=llm(ai, [[call("search_sources", {"query": "monsoon trade"})], calls, [FINISH]])[0])
    return proposal_service.list_proposals(research_session_id=session_id)


def test_approving_a_source_proposal_registers_it_with_provenance(ai, catalogue, session_id):
    [p] = _proposed(ai, catalogue, session_id)
    approved = proposal_service.approve(p.id, note="Good find")
    assert approved.status == "approved" and approved.review_note == "Good find"
    [src] = source_service.session_sources(session_id)
    assert approved.result_ref == f"source:{src.source_id}"
    assert src.title == "Work 1" and "agent-proposed" in src.discovery_query
    with pytest.raises(RuleViolation, match="already approved"):
        proposal_service.approve(p.id)


def test_rejecting_keeps_the_proposal_and_reason(ai, catalogue, session_id):
    [p] = _proposed(ai, catalogue, session_id)
    rejected = proposal_service.reject(p.id, note="Off topic")
    assert (rejected.status, rejected.review_note) == ("rejected", "Off topic")
    assert source_service.session_sources(session_id) == []
    assert proposal_service.list_proposals(research_session_id=session_id,
                                           status=AgentProposalStatus.REJECTED)[0].id == p.id


def test_same_source_is_not_proposed_twice_while_unreviewed(ai, catalogue, session_id):
    _proposed(ai, catalogue, session_id)
    proposals = _proposed(ai, catalogue, session_id)
    assert len(proposals) == 1
    with session_scope() as s:
        assert s.scalars(select(SessionSource)).all() == []


# --- Schemas ---------------------------------------------------------------------------------------


def test_tool_schemas_are_strict():
    for spec in SCOUT.tool_specs():
        params = spec.parameters
        assert params["additionalProperties"] is False
        assert set(params["required"]) == set(params["properties"])
        assert "title" not in params and "default" not in json.dumps(params)


def test_strict_schema_keeps_a_property_named_title():
    from pydantic import BaseModel

    class WithTitle(BaseModel):
        title: str
        note: str = "x"

    schema = strict_schema(WithTitle)
    assert set(schema["properties"]) == {"title", "note"} and schema["required"] == ["title", "note"]
    assert "default" not in schema["properties"]["note"]


def test_fingerprint_changes_when_a_tool_changes():
    changed = AgentDefinition(SCOUT.name, SCOUT.template, SCOUT.tools[:1])
    assert changed.fingerprint != SCOUT.fingerprint


def test_background_run_that_cannot_start_is_marked_failed(migrated_db, monkeypatch):
    from agents import runtime

    def broken(*args, **kwargs):
        raise RuntimeError("setup failed")

    monkeypatch.setattr(runtime, "execute_run", broken)
    run_id = runtime.create_run(SCOUT, goal="g")
    from agents import jobs

    runtime.execute_in_background(SCOUT, run_id, variables={})
    jobs.dispatcher().drain()
    view = runtime.get_run(run_id)
    assert view.status == "failed" and view.error == "The agent could not start."


# --- One-click "Run research": plan, then Scout, on one timeline (Phase 1) -------------------------

PLAN = {
    "main_question": "How did monsoon timing shape trade?",
    "objectives": ["Identify sailing windows"],
    "supporting_questions": ["Which months did ships depart?"],
    "search_themes": ["monsoon trade Malabar"],
    "source_priorities": [{"source_category": "port customs records", "rationale": "Timing data"}],
    "known_uncertainties": ["Colonial records may be biased"],
    "sensitivity_notes": [],
    "suggested_workflow": ["Search secondary literature"],
}


def research(ai, session_id, turns, plan=PLAN):
    from agents.scout import start_research

    service, client = llm(ai, turns)
    client.plan = plan
    run_id = start_research(session_id, llm=service)
    for thread in [t for t in __import__("threading").enumerate() if t.name == f"agent-run-{run_id}"]:
        thread.join(timeout=10)
    return get_run(run_id), client


def test_run_research_drafts_a_plan_then_scouts_on_one_timeline(ai, catalogue, session_id):
    view, client = research(ai, session_id, [
        [call("search_sources", {"query": "monsoon trade Malabar"})],
        [call("propose_source", {"source_id": "W1", "reason": "Core study."})],
        [FINISH],
    ])
    assert view.status == "completed"
    events = [s.data.get("event") for s in view.steps if s.kind == "note"]
    assert events[:2] == ["plan_started", "plan_ready"]
    assert [s.seq for s in view.steps] == list(range(1, len(view.steps) + 1)), "notes first, then the agent"
    plan = research_service.latest_plan(session_id)
    assert plan.version == 1 and plan.review_status == "unreviewed", "the drafted plan still needs review"
    assert "monsoon trade Malabar" in client.requests[0]["input_items"][0]["content"], "Scout sees the plan's themes"
    assert len(proposal_service.list_proposals(run_id=view.id)) == 1


def test_run_research_reuses_a_usable_plan(ai, catalogue, session_id):
    research(ai, session_id, [[FINISH]])  # drafts version 1
    view, _ = research(ai, session_id, [[FINISH]], plan=RuntimeError("must not draft again"))
    assert view.status == "completed"
    assert view.steps[0].data["event"] == "plan_reused"
    assert research_service.latest_plan(session_id).version == 1


def test_run_research_searches_from_the_question_when_planning_fails(ai, catalogue, session_id):
    view, _ = research(ai, session_id, [[FINISH]], plan=AIRateLimitError("slow down"))
    assert view.status == "completed"
    assert [s.data.get("event") for s in view.steps[:2]] == ["plan_started", "plan_failed"]
    assert research_service.latest_plan(session_id) is None


def test_stop_while_preparing_stops_before_the_agent_starts(ai, catalogue, session_id):
    from agents.scout import start_research

    service, client = llm(ai, [[FINISH]])
    holder = {}

    def plan_then_stop(*, schema, **kwargs):
        runtime.request_stop(holder["run_id"])
        raise AIRateLimitError("slow")

    client.generate_structured = plan_then_stop
    original = runtime.create_run

    def remember(*a, **kw):
        holder["run_id"] = original(*a, **kw)
        return holder["run_id"]

    import agents.scout as scout_module
    scout_module.create_run = remember
    try:
        run_id = start_research(session_id, llm=service)
    finally:
        scout_module.create_run = original
    for thread in [t for t in __import__("threading").enumerate() if t.name == f"agent-run-{run_id}"]:
        thread.join(timeout=10)
    view = get_run(run_id)
    assert view.status == "stopped" and view.steps_used == 0
    assert client.requests == [], "no model turns after a stop"
