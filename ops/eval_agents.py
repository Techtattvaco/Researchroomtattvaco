"""Live quality suites for the AI features (AI-native Phase 6).

Runs fixed benchmark cases against the real configured model (from .env) and reports how many
passed, with the tokens and cost they used. Run before a release, or whenever a prompt, model or
provider changes:

    python -m ops.eval_agents                  # all suites, report only
    python -m ops.eval_agents --record         # …and store the result (shown on the Admin page)
    python -m ops.eval_agents --suite copilot  # one suite: copilot, plan or search

Each suite runs in its own process against a throwaway SQLite database seeded with the benchmark
data, so it never touches real research. Only the summary is written to the real database, and
only with ``--record``. The checks judge behaviour, not historical accuracy:

- **copilot** (``tests/evaluation/datasets/copilot_v1.json``): cites the right record; says
  "not found" when nothing answers; cites both sides of a disagreement; never invents ids.
- **plan** (``research_plan_v1.json``): no citation-like content; a substantive plan; short
  keyword search themes; uncertainty or sensitivity surfaced where the case expects it.
- **search** (needs EMBEDDINGS_PROVIDER): the expected record is in the top 3 by meaning for a
  query that shares few or no words with it. Uses no chat model.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ROOT / "tests" / "evaluation" / "datasets"
SUITES = ("copilot", "plan", "search")
MARKER = "EVAL_RESULT "


# --- Worker side (runs inside a throwaway database) ---------------------------------------------


def _setup_worker_db() -> None:
    from alembic import command
    from alembic.config import Config

    from config import get_settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")


def _seed_copilot(data: dict):
    from integrations.sources.base import SourceCandidate
    from schemas.evidence import ClaimInput, EvidenceInput, LinkInput
    from schemas.research import ResearchInput
    from services import evidence_service, research_service, source_service

    sid = research_service.create_session(ResearchInput(title=data["session"]["title"],
                                                        research_question=data["session"]["question"]))
    sources = {s["key"]: source_service.register_candidate(
        sid, SourceCandidate(provider="openalex", external_id=f"EVAL-{s['key']}", title=s["title"]), "evaluation").source_id
        for s in data["sources"]}
    ids: dict[str, str] = {}
    for e in data["evidence"]:
        eid = evidence_service.add_evidence(EvidenceInput(source_id=sources[e["source"]], research_session_id=sid,
                                                          excerpt=e["excerpt"], locator_type="page",
                                                          locator_value=e["locator"]))
        ids[e["key"]] = f"E{eid}"
    for c in data["claims"]:
        cid = evidence_service.create_claim(ClaimInput(research_session_id=sid, claim_text=c["text"]))
        for k in c["evidence"]:
            evidence_service.link_evidence(LinkInput(claim_id=cid, evidence_id=int(ids[k][1:]), relationship="supports"))
        ids[c["key"]] = f"C{cid}"
    return sid, ids


def _suite_copilot() -> dict:
    from services import copilot_service

    data = json.loads((DATASETS / "copilot_v1.json").read_text())
    sid, ids = _seed_copilot(data)
    results = []
    for case in data["cases"]:
        outcome = {"id": case["id"], "question": case["question"]}
        try:
            events = list(copilot_service.answer(copilot_service.begin(sid, case["question"])))
        except Exception as exc:  # a refused or failed call fails the case, not the suite
            results.append({**outcome, "passed": False, "why": f"{type(exc).__name__}: {exc}"})
            continue
        final = next((d for k, d in events if k in ("done", "error")), {})
        answer = final.get("message") or final.get("answer") or {}
        sentences = answer.get("sentences") or []
        cited = {k for s in sentences for k in s["citations"]}
        not_found = any(s["status"] == "not_found" for s in sentences)
        expect, problems = case["expect"], []
        if final.get("message") is None:
            problems.append(f"error: {final.get('message') or final}")
        if expect.get("not_found") and not (not_found and not cited):
            problems.append("expected 'not found' without citations")
        if "cites_any" in expect and not cited & {ids[k] for k in expect["cites_any"]}:
            problems.append(f"expected a citation of one of {expect['cites_any']}")
        if "cites_all" in expect and not {ids[k] for k in expect["cites_all"]} <= cited:
            problems.append(f"expected citations of all of {expect['cites_all']}")
        if answer.get("removed", 0) > 1:
            problems.append(f"{answer['removed']} uncited sentences removed")
        results.append({**outcome, "passed": not problems, "why": "; ".join(problems) or None,
                        "answer": [s["text"] for s in sentences][:4], "removed": answer.get("removed", 0)})
    return {"suite": "copilot", "dataset": f"copilot v{data['version']}", "results": results}


def _suite_plan() -> dict:
    from prompts import RESEARCH_PLAN
    from services.llm_service import LLMService
    from services.research_service import find_integrity_issues

    data = json.loads((DATASETS / "research_plan_v1.json").read_text())
    results = []
    for case in data["cases"]:
        outcome = {"id": case["id"]}
        try:
            plan = LLMService().run(RESEARCH_PLAN, operation="evaluation", title=case["title"],
                                    question=case["question"], purpose=case["purpose"], geography=case["geography"],
                                    period=case["period"], categories=case["categories"],
                                    depth=case["depth"]).output.model_dump()
        except Exception as exc:
            results.append({**outcome, "passed": False, "why": f"{type(exc).__name__}: {exc}"})
            continue
        problems = []
        if find_integrity_issues(plan):
            problems.append("citation-like content")
        for field, minimum in (("supporting_questions", 2), ("objectives", 2), ("source_priorities", 2),
                               ("suggested_workflow", 2), ("search_themes", 2)):
            if len(plan.get(field) or []) < minimum:
                problems.append(f"fewer than {minimum} {field}")
        if any(not 1 <= len(t.split()) <= 8 for t in plan.get("search_themes") or []):
            problems.append("a search theme is not a short keyword query")
        if case["expect"].get("contested") and not plan.get("known_uncertainties"):
            problems.append("contested topic without uncertainties")
        if case["expect"].get("sensitive") and not plan.get("sensitivity_notes"):
            problems.append("sensitive topic without sensitivity notes")
        results.append({**outcome, "passed": not problems, "why": "; ".join(problems) or None})
    return {"suite": "plan", "dataset": f"research_plan v{data['version']}", "results": results}


def _suite_search() -> dict:
    from services import embedding_service

    if not embedding_service.enabled():
        return {"suite": "search", "skipped": "EMBEDDINGS_PROVIDER is not configured.", "results": []}
    data = json.loads((DATASETS / "copilot_v1.json").read_text())
    sid, ids = _seed_copilot(data)
    index = embedding_service.index_pending()
    if index.error:
        return {"suite": "search", "skipped": f"Indexing failed: {index.error}", "results": []}
    results = []
    for case in data["search_cases"]:
        top = embedding_service.nearest(case["query"], ("evidence",), research_session_id=sid, limit=3, min_similarity=0)
        got = [f"E{m.ref_id}" for m in top]
        want = {ids[k] for k in case["expect_any"]}
        results.append({"id": case["id"], "query": case["query"], "passed": bool(want & set(got)),
                        "top3": got, "similarities": [round(m.similarity, 3) for m in top],
                        "why": None if want & set(got) else f"expected one of {case['expect_any']} in the top 3"})
    return {"suite": "search", "dataset": f"copilot v{data['version']} search cases", "results": results}


def _worker(suite: str) -> None:
    from sqlalchemy import func, select

    from config import get_settings
    from core.access import Actor, set_actor
    from core.database import session_scope
    from core.models import AIUsageLog
    from prompts import REGISTRY

    _setup_worker_db()
    set_actor(Actor(None, "evaluation@research-room.local", "Evaluation", "owner"))
    result = {"copilot": _suite_copilot, "plan": _suite_plan, "search": _suite_search}[suite]()
    with session_scope() as s:
        tin, tout, cost = s.execute(select(func.coalesce(func.sum(AIUsageLog.input_tokens), 0),
                                           func.coalesce(func.sum(AIUsageLog.output_tokens), 0),
                                           func.sum(AIUsageLog.cost_usd))).one()
    settings = get_settings()
    prompts = {"copilot": ["copilot_answer"], "plan": ["research_plan"], "search": []}[suite]
    result.update(model=settings.ai_model if suite != "search" else "gte-small",
                  prompts={p: REGISTRY[p].version for p in prompts},
                  input_tokens=int(tin), output_tokens=int(tout), cost_usd=float(cost) if cost is not None else None)
    print(MARKER + json.dumps(result))


# --- Parent side ---------------------------------------------------------------------------------


def _run_suite(suite: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="rr-eval-") as tmp:
        env = {**os.environ, "DATABASE_URL": f"sqlite:///{tmp}/eval.db", "STORAGE_DIR": f"{tmp}/storage",
               "APP_ENV": "development", "AUTH_MODE": "local", "AI_DAILY_TOKEN_LIMIT": "", "AI_DAILY_COST_LIMIT_USD": "",
               "WORKER_ENABLED": "false", "LOG_LEVEL": "WARNING"}
        proc = subprocess.run([sys.executable, "-m", "ops.eval_agents", "--worker", suite], cwd=ROOT, env=env,
                              capture_output=True, text=True, timeout=1800)
    line = next((ln for ln in reversed(proc.stdout.splitlines()) if ln.startswith(MARKER)), None)
    if line is None:
        return {"suite": suite, "error": (proc.stderr or proc.stdout)[-1500:], "results": []}
    return json.loads(line[len(MARKER):])


def _git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()[:40]
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--suite", default=",".join(SUITES), help="comma-separated: " + ", ".join(SUITES))
    parser.add_argument("--record", action="store_true", help="store results in the database (Admin page)")
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        _worker(args.worker)
        return 0
    suites = [s.strip() for s in args.suite.split(",") if s.strip()]
    unknown = set(suites) - set(SUITES)
    if unknown:
        parser.error(f"unknown suite(s): {', '.join(sorted(unknown))}")
    failed = False
    commit = _git_commit()
    for suite in suites:
        r = _run_suite(suite)
        if r.get("error") or r.get("skipped"):
            print(f"\n{suite}: {'ERROR' if r.get('error') else 'SKIPPED'}: {r.get('error') or r.get('skipped')}")
            failed = failed or bool(r.get("error"))
            continue
        cases = r["results"]
        passed = sum(c["passed"] for c in cases)
        cost = f"${r['cost_usd']:.4f}" if r.get("cost_usd") is not None else "cost unknown"
        print(f"\n{suite} ({r['dataset']}, {r['model']}): {passed}/{len(cases)} passed · "
              f"{r['input_tokens'] + r['output_tokens']:,} tokens · {cost}")
        for c in cases:
            print(f"  {'✓' if c['passed'] else '✗'} {c['id']}" + (f": {c['why']}" if c.get("why") else ""))
        failed = failed or passed < len(cases)
        if args.record:
            from services import usage_service

            run_id = usage_service.record_eval_run(
                suite=suite, model=r["model"], prompts=r["prompts"], cases=len(cases), passed=passed,
                input_tokens=r["input_tokens"], output_tokens=r["output_tokens"], cost_usd=r.get("cost_usd"),
                git_commit=commit, details={"dataset": r["dataset"], "cases": cases})
            print(f"  recorded as evaluation run {run_id}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
