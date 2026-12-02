# AI-native Phase 1: new app shell and Run research

Status: complete on `main` (2026-12-02). The API is live on Render. The web app is ready for
Vercel (see `docs/DEPLOY_WEB_AND_API.md`).

Phase 1 adds the Next.js web app. A researcher signs in with Google and states a question. One
click then drafts a research plan and runs the Scout, and the progress is shown live. The
researcher reviews the Scout's shortlist. The Streamlit app keeps working on the same database.

## What was built

| Part | Where | What it does |
|---|---|---|
| Web app | `web/` (Next.js 16, React 19, Tailwind 4, `@supabase/ssr`) | Google sign-in through Supabase Auth, a navigation bar, a session list, a new-session form, and the Research Studio session page. |
| Sign-in | `web/src/proxy.ts`, `web/src/app/auth/*` | `proxy.ts` (the Next 16 name for middleware) verifies and refreshes the session and sends signed-out visitors to `/login?next=…`. The callback refuses off-site redirects. The API checks the token again on every call. |
| Calling the API | `web/src/lib/api.ts`, `web/src/app/actions.ts` | Server Components and Server Actions call the API from the server with the person's Supabase token. The browser never talks to the API. |
| Research Studio | `web/src/app/research/[id]/` | Shows the session details and the plan, which can be generated, accepted or rejected. It also has a **Run research** panel with a live timeline and a Stop button, the proposals to review (approve or reject), and the registered sources. |
| One-click Run research | `agents/scout.py:start_research`, `POST /research/sessions/{id}/agents/research` | One run with one timeline. It uses the latest plan, unless there is none or it was rejected; in that case it drafts a new one, which is stored unreviewed. If drafting fails, it searches from the question. The Scout then proposes sources. |
| Background runs | `agents/runtime.py:execute_in_background`, `record_note` | Runs execute on an in-process thread, and the timeline is written step by step. Preparation steps such as drafting the plan appear as notes. A stop request during preparation stops the run before the agent starts. |
| Live progress | `GET /agent-runs/{id}/events` (server-sent events), relayed by `web/src/app/api/runs/[id]/events/route.ts` | The stream sends `step`, `run` and `done` events and closes after `done`. Runs cut off by a restart end with `done {stale: true}`. The relay attaches the token on the server, so the token never appears in a URL or the browser. |
| Hosting | `render.yaml`, `web/vercel.json` | The API runs on Render (Singapore), the web app on Vercel (Seoul, `icn1`), and the database is Supabase (Seoul). API docs are switched off in production. |

## Tests

- **Python:** `pytest`, 458 passing. New tests cover background runs, the event stream (order, privacy, sign-in, stale runs), Run research (drafting a plan, reusing one, a failed plan, a stop during preparation), and production docs being off.
- **Browser:** run `cd web && npm run test:e2e` (Playwright, 5 journeys). It starts `tests/e2e/server.py`, a stand-in Supabase Auth with a test signing key, together with the real API on a throwaway SQLite database and a scripted fake model. It also starts a production build of the web app pointed at that server. Neither the web app nor the API has a test-only sign-in shortcut; the tests sign in with sessions signed by the test key. The journeys are:
  - signed-out visitors are sent to sign in;
  - an email nobody added is refused;
  - a viewer can read but not start research;
  - a researcher goes from question to live run, approves a proposal, and sees the source registered;
  - an owner accepts a plan.

## Known limits (planned)

- **Runs live inside the API process.** A restart or redeploy cuts off a run in progress, and the page says so. Phase 4 moves runs to a durable worker.
- **Render free plan.** The service sleeps after 15 minutes idle, and the first request then waits about 30–60 seconds.
- **Groq free tier.** It allows 8,000 tokens per minute, which slows runs down.
- **Pages not yet moved.** Evidence, library, projects, team and administration are still only in the Streamlit app, which the navigation links to (`NEXT_PUBLIC_CLASSIC_APP_URL`). Phase 5 moves them.

## Next: Phase 2 (Copilot)

A chat per research session that answers from that session's stored evidence and claims, using
the existing keyword search. Answers stream as they are written (the plan suggests the Vercel AI
SDK). **Done when** every sentence of an answer links to stored evidence, or the answer says
"not found".

Starting points:

- **API:** add a streaming chat endpoint next to the agent endpoints in `api/main.py`. Reuse
  `current_request_actor` and `acting_as`, and follow the SSE pattern of `run_events`.
- **Retrieval:** the evidence and claim services in `services/` already enforce permissions. The
  Copilot must read through them, never through repositories directly.
- **Model:** `integrations/openai_client.py`. Streaming isn't implemented yet (`generate_with_tools`
  and `generate_structured` are single-shot). Log every call in `ai_usage_logs` through
  `LLMService`, as agents do.
- **Web app:** add a Copilot panel to `web/src/app/research/[id]/`, and keep the token on the server
  through the relay pattern in `web/src/app/api/runs/[id]/events/route.ts`.
- **Browser tests:** extend `tests/e2e/server.py`'s `ScriptedModel` and add a journey to
  `web/e2e/`.
- **Read first:** `web/AGENTS.md`, which says to read the bundled Next.js docs in
  `web/node_modules/next/dist/docs/`, because Next 16 differs from older versions.
