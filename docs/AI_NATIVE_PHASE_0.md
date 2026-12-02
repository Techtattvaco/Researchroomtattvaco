# AI-native Phase 0 — foundations and agent test run

Status: complete on branch `phase-0-foundations` (2026-12-02). Not yet merged to `main` and not yet
applied to Supabase; see "Before merging".

Phase 0 sets up the backend the new web app (Next.js) will use, and proves that one agent can call
real Research Room services as tools, with every step recorded and every permission enforced.

## What was built

| Part | Where | What it does |
|---|---|---|
| HTTP API | `api/main.py` | FastAPI over the existing services: 16 endpoints under `/api/v1` (research sessions, plans, source search, agents, proposals). Every request runs as the signed-in person, so the same role checks apply as in the Streamlit app. Interactive docs at `/api/v1/docs`. |
| Sign-in for the API | `api/auth.py` | Accepts Supabase Auth access tokens (ES256/RS256 via the project's JWKS, or legacy HS256). Checks signature, expiry, audience and issuer, then resolves the email with the same rule as today: only people an admin has added get in, and the role comes from Research Room's `users` table, never from the token. Only trusted sign-in methods are accepted (default: Google), so nobody can create an email/password account with an owner's address. |
| Agent runtime | `agents/runtime.py` | The agent loop: strict tool schemas, argument validation, step/token/time limits, wrap-up warning, a final finish-only turn so runs end with a report, stop switch, and a recorded step for every model call and tool call. |
| Scout agent | `agents/scout.py`, `prompts/scout_agent.py` | Searches OpenAlex and proposes sources for a research session. |
| Proposals | `services/proposal_service.py` | Agents propose; people approve or reject. Approving registers the source through the same service a person uses, with provenance marked "agent-proposed". |
| Tool calling | `integrations/openai_client.py`, `services/llm_service.py` | `generate_with_tools` (Responses API) and `run_tool_step`, which applies the existing daily budget and logs every agent model call to `ai_usage_logs`. |
| Database | `migrations/versions/0010_agent_runtime.py` | New tables `agent_runs`, `agent_steps`, `agent_proposals`; row-level security enabled on PostgreSQL. |

## Guardrails (enforced in code, not left to the prompt)

- **Agents act as the person who started them.** Tools call the permission-checked services; a run must
  execute as its creator. Viewers cannot start agents or review proposals.
- **Agents only propose.** Proposals are stored as unreviewed; nothing is registered, accepted or
  verified without a person.
- **No invented sources.** The Scout can only propose works its own searches returned in that run. Retracted
  works and sources already in the session are refused.
- **Limits per run:** 10 model turns, 40,000 tokens, 90 seconds; at most 4 searches and 5 proposals.
  One active run per person (runs stuck for over 10 minutes no longer count).
- **Every run ends with a report.** A warning when limits are near, a final turn that offers only
  `finish`, and one grace turn if the time or token limit is reached first.
- **Only tools offered on a turn can run.** Invalid arguments and unknown tools are returned to the
  model as errors, never executed. Unexpected crashes fail the run without leaking details.
- **Recorded, not narrated.** The finish step stores the real proposal count beside the model's summary
  (a live run once claimed four proposals when three were recorded). Interfaces must show the
  recorded proposals, never the model's account of them.
- **Visibility:** a run is visible to the person who started it and to admins.

## Live findings (Groq `openai/gpt-oss-120b`, OpenAlex)

1. **Tool calling works.** A two-tool test passed 6/6 through both the Responses API and Chat
   Completions (~3 s, ~1,500 tokens each). The runtime uses the Responses API.
2. **Groq rejects tools combined with a JSON output format** (HTTP 400). Agents therefore end by calling a
   `finish` tool whose arguments are the strictly validated report.
3. **The current Groq key is limited to 8,000 tokens per minute** (free tier, from Groq's rate-limit
   headers). An agent re-sends its whole conversation each turn, so runs hit this limit: individual turns
   waited 25–40 s. This is the main constraint on agents today. See "Decisions".
4. **Prompt rules are not enough.** On a niche question the Scout ignored "2–4 searches", made 8, and ran
   out of steps. The search limit, final turn and grace turn are now enforced in code.
5. **Final behaviour, measured live over the API:**
   - Well-covered question (monsoon and the Malabar pepper trade): completed, 3 relevant proposals,
     3 gaps noted, ~24,000 tokens, 95 s (mostly rate-limit waiting).
   - Thin question (Konkan boat-builders and steam shipping): completed in 21 s, 11,000 tokens,
     **no proposals** and three specific gaps, instead of stretching for weak matches.
   - Approving a proposal over HTTP registered the source with "agent-proposed" provenance.

## Running it locally

```bash
pip install -r requirements.txt
# Development: AUTH_MODE=local acts as the local owner (refused in production).
uvicorn api.main:app --reload --port 8000
open http://localhost:8000/api/v1/docs
```

Example: start the Scout for session 1 and review what it proposed.

```bash
curl -X POST localhost:8000/api/v1/research/sessions/1/agents/scout -H 'Content-Type: application/json' -d '{"max_proposals": 3}'
curl "localhost:8000/api/v1/research/sessions/1/proposals?status=unreviewed"
curl -X POST localhost:8000/api/v1/proposals/<id>/approve
```

## Tests

`tests/integration/test_agents.py` (28 tests: runtime, Scout, limits, stop, permissions, proposals) and
`tests/integration/test_api.py` (24 tests: token verification, roles over HTTP, the Scout end to end, CORS).
They use a scripted fake model and a fake catalogue, so they make no network calls. Full suite: 447 passed.

## Before merging to `main`

The live Streamlit app deploys from `main` and requires the database to be at the latest revision.
Merging without upgrading Supabase would make it show "Database not initialised".

1. Upgrade Supabase to revision 0010 (`alembic upgrade head`). The change only adds three tables, and the
   Streamlit app ignores them.
2. Then merge. The Streamlit app is otherwise unaffected.

## Decisions needed

1. **Groq plan.** The 8,000 tokens-per-minute limit makes agent runs slow and caps how many can run.
   Moving to Groq's paid Developer tier raises the limits substantially (check the console for the exact
   figures); the alternative is a different provider for agents.
2. **Supabase Auth with Google (Phase 1 setup).** The API's sign-in check is built and tested with locally
   minted tokens, but not yet against real Supabase tokens, because Supabase Auth isn't configured. Phase 1
   needs: Google enabled as a provider in Supabase Auth, the Supabase callback URL added to the Google
   OAuth client, and `SUPABASE_URL` set for the API.

## Next: Phase 1

Next.js app with Supabase sign-in and Research Studio; "Run research" (Planner + Scout) with live
streaming (server-sent events) and a run timeline; API hosting (Render or Railway) and the web app on
Vercel.
