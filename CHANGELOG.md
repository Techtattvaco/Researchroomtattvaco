# Changelog

All notable changes to Research Room are recorded here.

## [Unreleased] — P0 batch 3 (AI budget and rate limits)

Tasks T10, T11 and T12 of the P0 plan (`docs/PRODUCT_AUDIT.md` §C8.3). **Adds migration 0020 (additive).** Apply it to Supabase, after a verified backup and after 0018 and 0019, *before* this is merged and deployed: the API refuses a database that is behind the code.

### Fixed
- **The cost cap counts every provider** (SR-07). A call to the backup provider is now priced: at its own prices (`AI_FALLBACK_INPUT_COST_PER_MILLION`, `AI_FALLBACK_OUTPUT_COST_PER_MILLION`) or, if those aren't set, at the highest configured price. Previously backup calls counted as $0. With no prices set at all, cost stays unknown, as before.
- **Parallel AI calls can no longer push usage past the daily cap.** Each call reserves its largest possible usage before it starts, in the same locked transaction as the check, and the reservation is replaced by the actual usage when the call is recorded. A failed call releases its reservation, and a reservation left by a crash expires after 10 minutes.
- **AI usage records now show who made the call.** The person column was never filled in before.

### Added
- **Per-person share of the daily AI budget** (D-32).
  - Each person may use up to 40% of each daily cap (`AI_USER_DAILY_SHARE`).
  - Beyond that, a person may borrow unused capacity while 25% of the cap stays free for others (`AI_SHARED_RESERVE`). Borrowed calls are marked in the usage log.
  - Owners can set a person's share, with a reason and an optional expiry (`GET`/`POST /api/v1/users/{id}/ai-share`). Changes are audited. A share of 1.0 turns the share off for that person.
- **Per-person rate limits** (D-28).
  - At most 30 AI requests per person in any 10 minutes (`AI_REQUESTS_PER_10_MINUTES`) and 20 uploads per hour (`UPLOADS_PER_HOUR`).
  - A refused request gets HTTP 429, a plain message saying when to try again, and a `Retry-After` header.
  - Only one agent can run at a time in a research session, as well as one per person (as before).
  - Work done by background jobs, automatic full-text downloads and the nightly Discovery run isn't counted.
  - `RATE_LIMITS_ENABLED=false` turns the new limits off. The one-run-per-person rule stays on.
- Tables `ai_budget_reservations`, `ai_budget_overrides` and `rate_limit_events`, and the column `ai_usage_logs.budget_borrowed`. Row-level security is enabled on the new tables on PostgreSQL.

## [Unreleased] — P0 batch 2 (AI claim import, job fencing, upload limit)

Tasks T6, T7 and T9 of the P0 plan (`docs/PRODUCT_AUDIT.md` §C8.3). **Adds migrations 0018 and 0019 (additive).** Apply them to Supabase, after a verified backup, *before* this is merged and deployed: the API refuses a database that is behind the code.

### Fixed
- **AI-extracted claims can't be forged** (CR-04).
  - "Suggest claims" now stores the model's suggestions on the server.
  - Importing picks them by suggestion and position, so the claim text, basis and AI usage record come from storage, never from the browser.
  - The basis is checked again on the server, and each suggestion can be imported only once, all in one transaction.
  - A page from before this change gets a clear "out of date, reload" message.
- **A background job that lost its lease can no longer overwrite the job or its run** (SR-14).
  - Each claim of a job gets a lease, renewed by the heartbeat, and every claim is recorded in a new attempt history.
  - The job's own writes check the lease inside the same transaction, holding the job row; this covers its result, failing its run, and the agent's timeline and status. Recovery waits for such a transaction to finish.
  - Agents also check their lease before each model call, so a worker that lost its lease stops without writing anything more.
- **Oversized requests are refused before they are read** (SR-11). A request over the upload limit is refused with a clear message, whether or not it states its size, before any of the file is parsed. Previously the whole file was read first.

### Added
- Tables `ai_claim_suggestions` and `job_attempts`; columns `jobs.lease_token` and `jobs.lease_expires_at`. Row-level security is enabled on both new tables on PostgreSQL.

## [Unreleased] — P0 batch 1 (trust fixes and Postgres CI)

P0 build authorised on 2026-12-04 (`docs/PRODUCT_AUDIT.md` §C9.1). Tasks T1–T5 of the P0 plan (§C8.3). No migrations.

### Fixed
- **A verified claim no longer stays "supported" when contradicting evidence is linked** (CR-01). It goes back to pending review with its confidence cleared, and the change is recorded in the audit trail. The dossier and Idea Lab then treat it as unverified. This covers manual links, approved Analyst proposals and imported AI claims.
- **"Not found…" sentences can no longer carry uncited facts** (CR-02). In the Copilot and the research brief, a gap sentence must only name what is missing: one short phrase with no numbers, commas or second statement. Anything else needs a citation or is removed. The Copilot and brief prompts describe the rule (copilot_answer v2, research_brief v2).
- **AI claims need a real basis** (CR-03). The quoted basis must be at least 8 words, or a whole sentence of the excerpt, for Analyst proposals, "Suggest claims" and import. Contradiction bases only need to be exact quotes. The Analyst and claim-extraction prompts describe the rule (analyst_agent v2, claim_extraction v4).
- **Secrets are masked in logs** (SR-01). Log redaction is now switched on at startup and covers library logs. It also recognises Google and Supabase keys, JWTs and `key=` values. `LOG_FORMAT=json` now works.
- Live run streams wrote times as `+00:00` while the same data from the API used `Z`. They now match. This only showed on PostgreSQL.

### Added
- **CI runs the full test suite on PostgreSQL 17 with pgvector** (SR-04), alongside SQLite.

## [Unreleased] — Product audit

### Added
- `docs/PRODUCT_AUDIT.md`, for approval. No code changes.
  - **Part A, product alignment review:**
    - vision alignment and a full capability matrix;
    - research agent operating spec, India-first source strategy and research quality benchmark;
    - revised architecture on the current stack;
    - roadmap P0–P4, with Cultural Intelligence, Video Intelligence and Geographic Research in scope;
    - decision register.
  - **Part B, codebase audit:** verified findings with file references.
  - **Part C, final architecture and implementation readiness:**
    - the research pipeline as a resumable state machine, with contracts for all 17 stages;
    - a shared data and entity model with no automatic merges;
    - evidence and source governance rules R1–R7;
    - a cross-module integration map;
    - the evaluation spec, separating automated metrics from expert judgements;
    - a migration and compatibility plan, the final roadmap and an approval register.
  - **Part C version 3.1:**
    - four separate source fields;
    - run checkpoints and three readiness levels, with story leads as a separate run;
    - leases, fencing and attempt history;
    - redesigned fingerprints that never merge claims;
    - end-to-end enforcement for restricted knowledge, with a canary test;
    - scoped visibility for entities;
    - a deterministic evidence grade with worked examples;
    - P0 extended (rate limits, cost cap, upload limit, configuration checks, backup and rollback);
    - blockers and a readiness verdict.
  - New verified findings SR-14 and SR-15.
  - **Part C version 3.2:**
    - citation classes: drafts may cite proposals, finals may not;
    - six independently evaluated permissions, deny-first, checked at read time, with immediate consent withdrawal;
    - evidence grade completed (tier ranks, eligibility per evidence item, contradiction comparisons, 16 examples);
    - release boundaries B-1 to B-3;
    - a configurable AI budget share;
    - a provisional P0 estimate, with blockers U-03, U-07, U-08 and U-10.
  - **Part C version 3.3 (for sign-off):**
    - consent scope as a controlled list of the six permissions; creative-use consent is separate from AI-processing consent;
    - publication and commercial use fail closed: unknown rights deny (version 3.2 allowed publication with unknown rights);
    - every job transaction locks and re-checks its lease before committing, with behaviour defined for lease loss before, during and after a transaction;
    - budget reservations under a database lock in P0, deferrable only under D-32's conditions;
    - proposed acceptance tests for consent, rights, lease loss and concurrent budget checks (none written or run);
    - sign-off register split into architecture approval, P0 authorisation, owner decisions with owners, and operational blockers with required actions.
  - **P0 execution plan (§C8.3):** 16 ordered tasks, each with files, dependencies, migrations, tests, rollback and verification. It also records the gate check: P0 is not yet authorised, so no code has been written.
- The task tracker lists the P0 items, phases and open decisions.

## [Unreleased] — Deep research

### Added
- **Deep research:** one click in the Research Studio runs a durable background pipeline, with every stage on one live timeline:
  1. plan;
  2. the Scout finds open-access sources, accepted automatically with a note saying so;
  3. their full texts are downloaded;
  4. code picks the most relevant passages and a structured call copies exact quotes, each checked word for word, as unreviewed evidence proposals;
  5. a **research brief** is written in which every sentence cites a quote or says "Not found in the sources read". Uncited sentences are removed in code.
- **The brief in the Research Studio:** sections with quote chips; each quote shown with its source, page and current review status; a link to the review inbox. Endpoints: `POST /research/sessions/{id}/agents/deep` and `GET /research/sessions/{id}/briefs`.
- **Prompts** `research_brief` v1 and `quote_extraction` v1. **Migration 0017:** `research_briefs` (row-level security on PostgreSQL). Additive.

### Changed
- **Passage search** (Reader and Deep research): when no passage contains every word, the passages containing the most of the words are returned instead of nothing.
- **Reader prompt** v2: describes the new search, and asks the Reader to quote as soon as it has read a relevant passage.
- **Malformed tool calls** rejected by the provider (`tool_use_failed`) are retried once, as malformed structured output already was.
- The live progress stream judges a run "cut off" by its latest activity, not its start time, so long runs keep streaming.
## [Unreleased] — Google AI Studio provider and automatic fallback

### Added
- **Google AI Studio as an AI provider:** `AI_PROVIDER=google` with `GEMINI_API_KEY` and `GEMINI_MODEL`. Google's OpenAI-compatible endpoint has no Responses API, so a new client (`integrations/chat_client.py`) uses Chat Completions and translates the agents' conversation history. Gemini's thought signatures are sent back on each tool-calling turn. Thinking tokens are counted as output, so the daily budget and cost stay accurate. Every call still goes through `services/llm_service.py`. Groq and OpenAI are unchanged; switching provider is one setting.
- **Live check on Google `gemini-flash-lite-latest`** (2026-12-03, throwaway database): research plan suite 5/5, Copilot suite 8/8, and a Scout run that searched, proposed 3 works from its own results and finished in 3 turns. Several larger Gemini models answered 503 "high demand" at the time, and `gemini-2.5-flash` has been retired (404).
- **Automatic fallback between providers:** `AI_FALLBACK_PROVIDER` (for example Google first, then Groq). When the main provider is rate-limited or unavailable (429, 503, timeouts, connection errors), `LLMService` repeats the same call on the backup. Refusals, invalid output, a wrong key or model, and the daily budget never switch provider. Every attempt is logged in `ai_usage_logs` under the provider that made it. After such a failure the backup is tried first for `AI_FALLBACK_COOLDOWN_SECONDS` (default 60). A streamed answer falls back only before any text was sent. A backup call's cost is logged as unknown, because configured prices are the main provider's.
- **Agent runs can change provider mid-run.** Gemini rejects tool calls in history that have no thought signature (HTTP 400, verified live), so calls made by another provider get Google's documented placeholder. Gemini's field is removed before history is sent to a Responses API provider.
- **Live check of fallback** (throwaway database): a Scout run went Google → Groq (simulated 503 on turn 2) → Google, and completed with 3 proposals from its own searches. All 5 calls were logged.
- `render.yaml` now uses Google AI Studio first with Groq as the backup. `ops.check` shows the backup provider.
- **Tests:** 47 offline tests for the new client, fallback, provider settings and client choice. Python suite: 517 passed (after the Streamlit tests were removed in 0.18.0).

## [0.18.0-dev] — 2026-12-03 — Streamlit retired

The web app (Vercel) and API (Render) are now the whole product. The last version with the Streamlit app is the git tag `streamlit-final`.

### Removed
- **The Streamlit app:** `app.py`, `app_pages/`, `ui/`, `.streamlit/config.toml` and the Streamlit devcontainer.
- **The "Classic app" link** in the web app's navigation, and the `NEXT_PUBLIC_CLASSIC_APP_URL` setting.
- **Streamlit-only tests:** the page tests (`test_app_smoke.py`, `test_*_ui.py`, `test_components.py`, `test_status.py`, `test_demo.py`) and the page tests in `test_access.py` and `test_idea_service.py`. The rules those pages enforced are still covered by the service, API and browser tests.
- **Dependencies:** `streamlit` and `Authlib` (used only by Streamlit's sign-in), and the 17 packages only they pulled in (among them pandas, pyarrow and altair).

### Changed
- **The container image** (`Dockerfile`, `ops/entrypoint.sh`) now runs the API on port 8000, with its health check on `/api/v1/health`. Render doesn't use the image, so the live API is unaffected.
- **`ops.check`** checks that the API can verify sign-in tokens (`SUPABASE_URL`). It no longer looks for `.streamlit/secrets.toml` and Authlib.
- **`config.py`** no longer reads Streamlit secrets. Settings come only from environment variables or `.env`.
- **CI** runs pyflakes on the remaining app folders.
- **Docs:**
  - The README, `docs/DEPLOYMENT.md` and `docs/DEPLOY_WEB_AND_API.md` describe the web app and API.
  - `docs/SECURITY_REVIEW.md` has a note on which of its findings are now historical.
  - `docs/TASK_TRACKER.md` lists the AI-native phases.

### Fixed
- **Document uploads would have broken without Streamlit:** `python-multipart`, which FastAPI needs for uploads, was installed only because Streamlit depended on it. It is now a direct dependency.
- **Wrong test count in 0.17.0:** that entry listed 20 browser tests; there are 19.

### Tests
- **Python suite:** 470 passed, run in a fresh environment without Streamlit installed and rebased onto the automatic full-text change.
- **Web:** type check, lint and production build pass.
- **Browser tests:** 19 passed.

## [Unreleased] — Automatic open-access full texts

### Added
- **Full texts fetched automatically:** when a source is registered (a Scout or Discovery proposal approved, or added by hand), a background job looks for a legitimate open-access copy (OpenAlex locations, arXiv, and Unpaywall when `UNPAYWALL_EMAIL` is set) and attaches it as a document through the normal upload path. The Reader can read it straight away. Only copies the catalogues list as open access are used.
- **Safe downloads:** only http/https; every host, including redirects, must be a public internet address; size cap (`MAX_UPLOAD_MB`); timeouts; only real PDFs are accepted. Journal landing pages are followed to their PDF through the standard `citation_pdf_url` tag.
- **Status on each source** in the Research Studio ("Full text attached", with the copy's origin and licence; "No open-access copy", with the reason), plus a **Find full text** / **Look again** button. Endpoint: `POST /research/sessions/{id}/sources/{source_id}/fulltext`.
- **Migration 0016:** `fulltext_status`, `fulltext_url`, `fulltext_note` and `fulltext_checked_at` on `sources`. Additive.
- **New settings:** `FULLTEXT_FETCH` (default on; off in tests) and `UNPAYWALL_EMAIL` (optional).
- **Live check** against OpenAlex: 2 of 4 open-access works on the Indian Ocean trade were fetched and read automatically (an 18-page journal article and a 159-page sourcebook). The other 2 publishers refuse automated downloads (HTTP 403).

## [0.17.0-dev] — 2026-12-03 — AI-native Phase 6: search by meaning, quality and cost

Details, first live results and the remaining set-up: `docs/AI_NATIVE_PHASE_6.md`.

### Added
- **Search by meaning:** evidence, claims, document passages and sources are embedded with Supabase's built-in `gte-small` model (new Edge Function `supabase/functions/embed`, protected by a shared secret) and searched with pgvector. Indexing runs in the background and embeds only new or changed text. It falls back to keyword search whenever it's off or unavailable.
- **Library search in the web app:** keyword matches plus matches by meaning (labelled "similar meaning").
- **Copilot retrieval** adds records that match the question's meaning in large sessions. The grounding check is unchanged.
- **Quality tracking:** `python -m ops.eval_agents [--record]` runs live benchmark suites (copilot, plan, search) in an isolated database and records results. A new CI workflow (`checks.yml`) runs pyflakes, the Python suite, web type-check and lint, and the browser tests on every PR.
- **Cost dashboard** on the Admin page: tokens per day, usage by feature, cost when prices are configured, recorded quality runs, and search-index status with "Index now".
- **Migration 0015:** the `vector` extension, and the `embeddings` and `eval_runs` tables (row-level security on PostgreSQL). Additive.
- **New settings:** `EMBEDDINGS_PROVIDER`, `EMBEDDINGS_SECRET`, `EMBEDDINGS_URL`.
- **Tests:** 15 Python tests and 2 browser journeys. Python suite: 594 passed. Browser tests: 20 passed.

## [0.16.0-dev] — 2026-12-03 — AI-native Phase 5: Writer, Ideation, and every page in the web app

Details and release steps: `docs/AI_NATIVE_PHASE_5.md`.

### Added
- **Writer agent:** drafts dossier narrative from verified claims only. Every sentence cites the claims it rests on, checked in code. Editors accept sections into a labelled "Narrative" part of the dossier, and a sentence is flagged if a cited claim later loses its verified status. Migration 0014 is additive.
- **Ideation agent:** develops Idea Lab concepts one at a time. An element labelled "verified fact" must cite a supported claim, or the concept is refused.
- **Web app pages:**
  - Dossier (with saved versions and downloads) and the Idea Lab.
  - Projects, Team & access (with the audit trail), Administration, My account, the Knowledge library, and dashboard figures.
  - The rest of the Evidence Centre: verifying claims, editing, linking and unlinking, AI claim suggestions and support checks, adding evidence and claims by hand, source classification, quality and shared origins, and the citation audit with research gaps.

### Changed
- `user_service.list_users` is now permission-checked in the service (`users.manage`).
- Service validation errors return 422 with a readable message, where they used to return 500.

### Fixed
- A missing import in `integrations/sources/base.py`, flagged by pyflakes.

## [0.15.0-dev] — 2026-12-03 — AI-native Phase 4: background worker and nightly Discovery

Details, live check and release steps: `docs/AI_NATIVE_PHASE_4.md`.

### Added
- **Durable background work:** agent runs are jobs in a new `jobs` table, run by a worker inside the API, so they survive restarts and redeploys. A run cut off before it started is queued again; one cut off part-way is marked failed with a clear message. Jobs run as their person, with the role read again when they run. `execute_in_background` keeps its signature but now needs plain-JSON inputs, and its `prepare=` argument is gone (use a job handler).
- **Nightly Discovery agent:** proposes newly published sources for active research and subject ideas backed by works it found, as unreviewed candidates in the Discovery Feed. Only works returned by its own searches can be proposed; retracted and already-known works are refused; nightly limits apply.
- **Discovery Feed in the web app** (`/discovery`): editors approve or reject candidates, can add an approved source straight to a session, and can run Discovery now with the live timeline.
- **Nightly trigger:** `POST /api/v1/schedules/discovery`, protected by `CRON_SECRET` and run once per date, called by the GitHub Actions workflow `nightly-discovery.yml` (02:00 IST).
- **Migration 0013:** the `jobs` table (row-level security on PostgreSQL) and new nullable columns on `discovery_items`. Additive, so apply it before merging.
- **New settings:** `WORKER_ENABLED`, `WORKER_CONCURRENCY`, `CRON_SECRET`, `DISCOVERY_RUN_AS`.
- **Tests:** 27 new Python tests and 2 browser journeys. Python suite: 559 passed. Browser tests: 11 passed.

## [Unreleased]

### Fixed
- **No outage when a migration is applied before its code is deployed.** The Streamlit app, the API health check and `ops.check` now accept a database that is *ahead* of the running code (at a revision the code doesn't know). They report it as a warning, while a database *behind* the code still blocks. Previously any mismatch stopped the Streamlit app, so either release order caused downtime. The release order is documented in `docs/DEPLOY_WEB_AND_API.md`.

## [0.14.0-dev] — 2026-12-02 — AI-native Phase 3: documents, Reader and Analyst

Details, release steps and limits: `docs/AI_NATIVE_PHASE_3.md`.

### Added
- **Documents in Supabase Storage (optional):** set `FILE_STORAGE=supabase` to keep uploaded files in a private bucket, so they survive restarts and redeploys and both the Streamlit app and the API see them. Local storage stays the default. `python -m ops.copy_files_to_storage` copies existing local files across, and the pre-flight check fails if the bucket is public.
- **Reader agent:** searches and reads the session's documents and proposes word-for-word quotes, with the passage's own page or paragraph locator. Quotes are checked in code, and only passages it found in that run can be quoted.
- **Analyst agent:** proposes claims from recorded evidence, with a word-for-word basis checked for each excerpt, and flags contradictions between pieces of evidence. Approved claims are AI-extracted and pending review; agents never verify.
- **Proposal kinds:** evidence, claim and contradiction, alongside source (migration 0012, additive). Approving uses the same checked service functions a person uses.
- **API:** upload, list and download documents; passage search; evidence and claims; Reader and Analyst runs; and a cross-session review inbox (`GET /proposals`). Storage failures return 503.
- **Web app:** an Evidence Centre per session, with uploads, the Reader and Analyst on a live timeline, proposals, evidence, claims and known contradictions. Also a review inbox page and a Review link in the navigation. Uploads go straight from the browser to the API, so the 4.5 MB request limit on Vercel doesn't apply.
- Tests: the Python suite passes, and 9 browser journeys pass, 2 of them new.

## [0.13.0-dev] — 2026-12-02 — AI-native Phase 2: Research Copilot

On branch `phase-2-copilot`. Details, live check and limits: `docs/AI_NATIVE_PHASE_2.md`.

### Added
- **Research Copilot:** a chat for each research session that answers only from the session's evidence and claims. Answers stream sentence by sentence, with citation chips that open the cited excerpt and its locator.
- **Grounding check in code:** every sentence must cite a record given to the model that turn, or say "Not found in this session's evidence". Other sentences and invented ids are removed on the server, so they're never shown or stored. When nothing matches, no model call is made.
- **Streaming model calls:** `stream_text` in the OpenAI-compatible client and `LLMService`, with the same budget check and usage logging as other calls.
- **API:** `GET /research/sessions/{id}/copilot` and `POST /research/sessions/{id}/copilot/messages` (server-sent events).
- **Migration 0011:** adds `copilot_messages` (private per person and session), with row-level security on PostgreSQL.
- **Prompt:** `copilot_answer` v1.
- **Tests:** 38 new Python tests and 2 browser journeys. Python suite: 496 passed. Browser tests: 7 passed.

## [0.12.0-dev] — 2026-12-02 — AI-native Phase 1: web app and Run research

Details and the Phase 2 handoff: `docs/AI_NATIVE_PHASE_1.md`. Deployment: `docs/DEPLOY_WEB_AND_API.md`.

### Added
- **Next.js web app (`web/`):** Google sign-in through Supabase Auth, a navigation bar, a session list, a new-session form, and the Research Studio session page with the plan, Run research, proposal review and sources.
- **One-click Run research:** drafts a plan if there is no usable one, then runs the Scout, on one live timeline. The drafted plan is stored unreviewed.
- **Live progress:** server-sent events from `GET /agent-runs/{id}/events`, relayed by the web app so the sign-in token stays on the server.
- **Background runs:** `POST …/agents/scout` accepts `wait: false`, and the new `POST …/agents/research` always runs in the background.
- **Hosting:** a Render blueprint for the API (Singapore) and the Vercel region (Seoul, next to the database). The API docs are off in production.
- **Browser tests (Playwright):** 5 journeys run against a stand-in Supabase Auth and a fake model. Run them with `cd web && npm run test:e2e`.
- Python suite: 458 passed.

## [0.11.0-dev] — 2026-12-02 — AI-native Phase 0: API and agent runtime

Merged to `main`. Details, live findings and next steps: `docs/AI_NATIVE_PHASE_0.md`.

### Added
- **HTTP API (FastAPI)** over the existing services, with 16 endpoints under `/api/v1`. Every request runs as the signed-in person, so the existing role checks apply.
- **Supabase Auth token verification:**
  - JWKS (ES256/RS256) or legacy HS256 signing.
  - Roles still come from Research Room's users table.
  - Only Google sign-in is trusted by default.
- **Agent runtime:**
  - Strict tool schemas and per-run limits on steps, tokens and time.
  - A wrap-up warning, a finish-only final turn and a grace turn, so every run ends with a report.
  - A stop switch, and a recorded step for every model call and tool call.
- **Scout agent:** searches OpenAlex and proposes sources. It can only propose works its own searches returned, and search and proposal limits are enforced in code.
- **Agent proposals:** agents propose, and people approve or reject. Approving registers the source with "agent-proposed" provenance.
- **Tool calling:** Responses API, verified live on Groq `openai/gpt-oss-120b`. Every agent turn is budget-checked and logged in `ai_usage_logs`.
- **Migration 0010:** adds `agent_runs`, `agent_steps` and `agent_proposals`, with row-level security on PostgreSQL.
- `fastapi`, `uvicorn` and `PyJWT[crypto]` added to the requirements.
- 55 new tests. Full suite: 447 passed.

### Found live
- Groq rejects tool calling combined with a JSON output format, so agents end with a validated `finish` tool call instead.
- The current Groq key allows 8,000 tokens per minute, which is the main limit on agent speed.

## [0.10.2] — 2026-12-01 — Split Settings into My account and Administration

### Changed
- **Settings showed system details to every role.** It is now two pages:
  - **My account** (everyone): your profile, what your role allows, a sign-out button, and whether AI assistance is available. It shows no system details.
  - **Administration** (admins and owners only): system status, AI configuration, connection test, source providers, AI usage, and a new Health checks section.
- **Enforced in services, not just the UI.** A new `system.view` permission (admin) guards AI usage, registry entries, admin system health and health checks. A researcher calling them directly gets a permission error. `llm_service.ai_status()` tells everyone only whether AI is available, not limit or usage figures.
- Navigation hides Administration and Team & access from roles that can't use them.

## [0.10.1] — 2026-12-01 — First deployment to Supabase

### Fixed
- **`alembic upgrade head` failed when `DATABASE_URL` contained `%`.** This happens with passwords containing `%`, and with any URL-encoded character such as `%40`. Alembic's config parser treats `%` as special. `migrations/env.py` now escapes it. Found while connecting to Supabase; a regression test fails without the fix and passes with it.

### Verified
- **Supabase (PostgreSQL 17.12, session pooler, `sslmode=require`):**
  - All 9 migrations applied, and the pre-flight database checks pass.
  - The local data copy validated on all 26 tables.
  - Row-level security is enabled on all 27 tables, so Supabase's public Data API can't reach them. The app connects as the table owner and is unaffected.
- **Google sign-in (OIDC) verified live:**
  - The client and redirect URI were accepted by Google.
  - The first sign-in created the bootstrap owner, and the first team member was added in Team & access.
- `Authlib` was added to `requirements.txt` and `requirements.lock`. The Dockerfile now installs it from the lock file.

## [0.10.0] — 2026-12-01 — Milestone 10: Production readiness (release candidate)

### Added
- **PostgreSQL verified on a live server (16):**
  - All 9 migrations upgrade, fully downgrade and re-upgrade, with no drift from the models (26 tables, 42 CHECK constraints, 41 foreign keys).
  - **The full test suite runs on PostgreSQL** via `RR_TEST_POSTGRES_URL`, which refuses any database whose name doesn't end in `_test`.
  - `psycopg[binary]` added.
- **`ops/data_migration.py`** copies SQLite to PostgreSQL in one transaction:
  - preserves IDs, marks timestamps as UTC and resets sequences;
  - **validates row counts and content checksums for every table**;
  - refuses non-empty targets or mismatched revisions, and has a dry-run mode.
  - A real run on workspace data matched on all 26 tables, and the migrated database worked in the app.
- **`ops/backup.py`** creates and verifies backups, with retention:
  - SQLite online backup with an integrity check, or `pg_dump` with the password passed through the environment;
  - a documents archive and a checksummed manifest; folders mode 700, files 600.
  - A PostgreSQL dump-and-restore round trip matched on all 26 tables.
- **`ops/check.py`** pre-flight check (PASS/WARN/FAIL) covering configuration, database, schema, storage, sign-in, secrets permissions, AI, spend cap and backup age.
- **Daily AI spend cap** (CF-09): `AI_DAILY_TOKEN_LIMIT` and `AI_DAILY_COST_LIMIT_USD`, checked before each call. Refused calls are logged, and Settings shows today's usage.
- **Document deletion** (CF-14), for editors, with a reason:
  - passages are removed; **evidence is kept** with its excerpt and locator;
  - the file is removed when no other record uses it; audited.
- **Portable document storage:** new uploads record `documents/<sha256>.<ext>` relative to `STORAGE_DIR`, and older absolute paths still resolve after a move.
- **Migration `0009`:** PostgreSQL trigram (GIN, `pg_trgm`) indexes for search. **Library search over 50,000 passages went from 630 ms to 8.5 ms**, with the index use confirmed in the query plan. It does nothing on SQLite.
- **Log redaction** of provider keys, bearer tokens, `key=value` secrets and URL passwords, including in tracebacks. `LOG_FORMAT=json` is optional.
- **Container image** (`Dockerfile`, `.dockerignore`, `ops/entrypoint.sh`):
  - non-root user, production Streamlit settings (generic error messages for users), `pg_dump` included, and a health check;
  - **refuses to start if the pre-flight check fails**; `RUN_MIGRATIONS=1` is optional.
  - Verified: built, run against PostgreSQL, Docker health "healthy", pages rendered, backup created and verified inside the container, and production with local sign-in refused.
- **`requirements.lock`** (CF-06): the exact tested versions.
- **`docs/DEPLOYMENT.md`** and **`docs/SECURITY_REVIEW.md`**.

### Fixed
- **Migration `0003` seed insert failed on a live PostgreSQL.** `psycopg` sends text-typed parameters, which PostgreSQL won't cast to JSON or `timestamptz`. The insert now uses explicit casts on PostgreSQL only (on SQLite, `CAST AS JSON` would store 0). The earlier offline SQL test couldn't catch this.
- **The AI model name in the research-plan header** was inserted into HTML unescaped. It is now escaped.
- **A test contained the first 9 characters of the real Groq key.** It was replaced with a fake value, caches were cleared, and the project and image were rescanned.
- **An environment-dependent test** ("missing driver" used `psycopg`, now installed) uses a driver that is never installed.
- **bandit findings** (SQL identifier construction, `subprocess` hardening) were resolved; bandit is now clean.

### Security
- `pip-audit`: no known vulnerabilities in 65 packages. `bandit` and `pyflakes` are clean.
- Cross-site request and cross-origin protection are set explicitly; `backups/` is git-ignored.

### Migration notes
- Run `alembic upgrade head` (adds `0009`; it does nothing on SQLite).
- Install `psycopg[binary]` for PostgreSQL, or use `requirements.lock`.

### Before 1.0
- Verify OIDC sign-in with your real identity provider (CF-16).
- **Rotate the Groq API key**, which was shared in a chat transcript during development.
- Set a daily AI cap in production.

## [0.9.0] — 2026-12-01 — Milestone 9: Projects and collaboration (access control)

### Added
- **Admin-managed roles.** Owner, admin, editor, researcher and viewer, assigned by admins on a new **Team & access** page that is visible only to admins and owners.
  - Admins can add people and change researcher, editor and viewer roles. Only owners can manage owners and admins.
  - Safeguards: the last owner can't be removed or deactivated, and nobody can lower their own role or deactivate their own account. Every change is audited.
- **Authorization enforced in the service layer** (spec §10.3, `core/access.py`):
  - 27 write operations carry `@requires(...)`.
  - Claim verification as supported, disputed or contradicted additionally requires the editor role.
  - **Deny by default:** with no identity, every write is refused.
  - A regression test lists every guarded function and its permission.
- **Editorial separation of duties.** Researchers gather and record; editors make the editorial calls (verification, plan acceptance, idea shortlisting, dossier saving).
- **Sign-in boundary** (`services/user_service.py`, `ui/session.py`):
  - `AUTH_MODE=local` (development) provides a labelled local owner.
  - `AUTH_MODE=oidc` uses Streamlit's `st.login` with any OpenID Connect provider. Signing in never grants access: the email must have been added by an admin, apart from the one-time `BOOTSTRAP_ADMIN_EMAIL` owner. Deactivated accounts are refused.
  - Production refuses to start without `oidc`.
- **Identity on every page run:** resolved afresh in `app.py`, and in the database guard every page uses.
- **The audit trail records the actor automatically.** Admins can filter it by action type and person on the Team page.
- **Role-aware interface:** the sidebar shows the person and their role ("read-only" for viewers). Create and generate buttons are disabled with an explanation where the role can't use them. Any refusal from a service is shown as "Not permitted", not a crash.
- Migration `0008`: `users.role` (CHECK, default viewer) and `users.last_login_at`.
- 33 new tests, covering the permission matrix, deny-by-default, the guard registry, role behaviour across services, admin rules, owner safety, sign-in resolution, the bootstrap owner, configuration, and UI as viewer, owner and editor.

### Changed
- The Settings page's AI connection test is limited to admins.
- The page-inventory smoke test now includes *Team & access*.

### Not included (decisions)
- **Research is shared with everyone who has access.** Per-research privacy is deferred (CF-15), not half-implemented: partial read filtering would give a false sense of privacy.
- **Not verified against a real identity provider,** because none is configured. The OIDC path is covered by tests through its resolution logic.

### Migration notes
- Run `alembic upgrade head`. Existing users default to *viewer*. In local mode, a local owner account is created on first run.

## [0.8.0] — 2026-12-01 — Milestone 8: Creative intelligence

### Added
- **Idea Lab, now working** (`services/idea_service.py`, prompt `creative_ideation` v5):
  - Generates 1–4 **distinct** creative directions from a research session's **verified** claims.
  - Only *supported* and *disputed* claims are offered to the model, each with its id and status.
  - Generation is refused until at least one claim is supported.
- **Concept content:**
  - Title, logline and synopsis.
  - Suitability (high, medium or low) for **all seven formats**; the schema requires each one.
  - **Story elements, each with an epistemic label** (verified fact, supported interpretation, unverified claim, creative hypothesis, fictional invention) and the claim ids it relies on.
  - Sensitivity notes.
- **Story-opportunity scoring** (spec §11.3):
  - Eight dimensions with the spec's maxima, **clamped in code** (out-of-range values are flagged).
  - The **total is computed in code**, never taken from the model.
  - Shown with the spec's band and labelled "editorial aid, not a commercial prediction". A breakdown table is included.
- **Integrity guards** (in code, not only the prompt):
  - Claim ids the model was not given are removed and flagged.
  - **Labels are re-checked against current claim statuses every time a concept is shown.** An element only displays as a verified fact or supported interpretation while it cites a *supported* claim; otherwise it is downgraded to "unverified", with the reason shown ("relies on a disputed claim", "no longer supported").
- **Evidence-linked concepts:** `idea_claims` rows for every referenced claim, and AI provenance on each idea (model, prompt version, usage-log link).
- **Editorial decisions:** exploring, in development, shortlisted, parked or rejected, with a note. Audited.
- **Dossier "Creative directions" section** (spec §09). It includes shortlisted and in-development concepts only, under a **"Creative content — not historical record"** banner. Elements are grouped by their re-checked label, and grounded elements carry claim references.
- **Live evaluation** `creative_ideation_v5.json`. It separates **hard checks** (no unknown claim ids, no unsafe displayed labels, all formats, no links) from **quality tolerances** (model mislabels caught by the guard ≤ 10%, clamped scores reported).
- Migration `0007`: concept content, integrity warnings, AI provenance and editorial note on `ideas`.
- `pyflakes` added as a development check.

### Changed
- **`creative_ideation` went through v1–v5 during live evaluation:**
  - v1 hit Groq's default output limit, so an explicit `max_output_tokens` and a concision rule were added.
  - v2 skipped formats, so v3 made format suitability one required field per format.
  - v3 cited a disputed claim as an interpretation, so v4 made the disputed-claim rule explicit.
  - v4 exceeded score maxima in some runs, so v5 states each score's range in the schema.
  - **v5 then passed 3/3 consecutive runs with zero mislabels and zero clamped scores.**
- The client gives a clear message when a provider rejects output for exceeding its length limit.

### Fixed
- **A missing `label_for` import** in `ui/components.py` would have crashed the first concept rendered. The new UI test caught it, and a `pyflakes` scan of the whole codebase found no other undefined names.

### Verified live (2026-12-01)
- **Full live evaluation: 16/16 passed** on Groq `openai/gpt-oss-120b`.
- **End to end in a real browser** (scratch database): 3 concepts generated in 12 s from one supported claim, the only "verified fact" in each being that claim; one concept shortlisted with a note; the dossier preview shows it under *Creative directions* with the banner.

### Migration notes
- Run `alembic upgrade head`. Existing ideas get `is_ai_generated = false` and `integrity_warnings = []`.

## [0.7.0] — 2026-12-01 — Milestone 7: Knowledge Library

### Added
- **Unified library search** (`services/library_search_service.py`) across sources, claims, evidence, document passages, dossiers, ideas and projects:
  - Every word must match, in any of the searched fields.
  - Escaped, parameterised `ILIKE`, portable to PostgreSQL.
  - Snippets with safe highlighting; each result shows its research context and locator.
  - At most 50 results per type, with a notice when results are cut off.
- **Filters:** project, research session, content type, claim status and source access status.
- **Dossier library:** open any saved version, download it, and see **changes since the previous version** as a unified diff. Volatile header lines are ignored.
- **Project organisation:** a project detail view (research sessions, dossier versions, ideas), status changes, and adding or removing research from a project. All changes are audited.
- **Claim corrections** (CF-10):
  - **Edit wording:** a reason is required, and a reviewed claim is **reset to pending review** with its confidence cleared, because the evidence was judged against the old wording.
  - **Unlink evidence:** a reason is required, and the link's citation is removed. The action is **refused if it would leave the claim's current status without the evidence it needs**; the status must be changed first. Evidence itself is never deleted.
- **Source dependencies** (CF-01, spec §05.8):
  - A source can be recorded as deriving from, repeating, or sharing an original with another source.
  - Origin groups are computed transitively, including through sources outside the research.
  - The citation audit now warns when a supported claim's sources all **share one origin**: repetition is not independent corroboration.
- **Source-quality assessment** (CF-02, spec §05.7):
  - Five dimensions with the spec's weights (authority 25, methodology 25, relevance 20, corroboration 20, context 10), plus a required rationale.
  - History is kept and the latest assessment shows on the source.
  - It is an editorial aid, kept separate from claim confidence.
- **Shared search helper** (`repositories/search_utils.py`); document passage search now uses it too.
- Migration `0006`: the `source_dependencies` and `source_quality_assessments` tables.

### Fixed
- **Late-binding lambda in the Evidence Centre.** The shared-origin selector's `format_func` captured the loop variable, so with several sources it could raise `KeyError` when the selection changed. It now binds the value at definition time; this was caught by the new UI tests.
- **Search highlights** used the browser's default yellow outside the passage viewer. They now use the theme's muted gold everywhere.

### Migration notes
- Run `alembic upgrade head`. New tables only.

## [0.6.0] — 2026-12-01 — Milestone 6: Document intelligence

### Added
- **Document upload** (PDF, DOCX) on any source registered to the research, from the Evidence Centre's *Sources & evidence* tab:
  - The file type is detected from the **content**, not the extension.
  - Size is limited by `MAX_UPLOAD_MB` (default 25; Streamlit's `server.maxUploadSize` is set to match).
  - Files are stored privately as `STORAGE_DIR/documents/<sha256>.<ext>` (mode 600, atomic write). The uploaded filename is kept for display only and is never used as a path.
  - Duplicate uploads to the same source are detected by content hash.
- **Extraction** (`integrations/documents/extract.py`):
  - **PDF (PyMuPDF):** text blocks per page, with hyphenation repaired. Locators use the document's **printed page labels** where defined (e.g. `214 (PDF page 1)`, roman numerals in front matter).
  - **DOCX (python-docx):** headings become sections, and paragraphs are numbered (e.g. `Trade · ¶ 3–4`).
  - Chunks never cross a page and stay within 1,200 characters, below the evidence limit, so a whole passage can be recorded.
- **Honest failures,** recorded on the document with the reason: a scanned PDF with no text layer ("OCR is not supported yet"), a password-protected PDF, a damaged file, more than 2,000 pages, or a DOCX zip bomb. A parser crash is contained and logged.
- **A new *Documents* tab:**
  - Lists documents with their status.
  - Passages can be browsed and searched: every word must match, with escaped and parameterised LIKE and safe highlighting.
  - **"Use as evidence"** saves an excerpt that **must be copied verbatim** from the passage (it can be shortened, not reworded). The locator is filled in from the passage, and the evidence links to the passage (`document_chunk_id`).
- **Automatic access update.** A successful extraction moves a not-yet-inspected source to *full text accessible*, recorded in the audit trail with the reason. A failed extraction does not.
- **Audit trail:** `document.uploaded`, `document.extracted` and `document.extraction_failed`.
- The Research Studio's *Retrieval* step now reflects uploaded documents.
- Migration `0005`:
  - On `documents`: `content_hash` (unique per source), `size_bytes`, `page_count`, `extraction_error`, `extracted_at`, `uploaded_in_session_id`.
  - On `document_chunks`: `page_label`, `char_count`.
- Dependencies: `pymupdf`, `python-docx`.

### Verified
- **Real upload in a browser**, using a labelled synthetic PDF on a scratch database: stored by hash with mode 600; 2 passages labelled pages 214 and 215; search highlighted the term; evidence was saved with locator `214 (PDF page 1)` and linked to its passage; the source moved to *full text accessible* with an audited reason.
- 26 new tests. All test documents are generated in memory, including scanned, encrypted, labelled and multi-section files.

### Migration notes
- Run `alembic upgrade head`. All new columns are nullable.

## [0.5.0] — 2026-11-29 — Milestone 5: Evidence Centre

### Added
- **Evidence Centre, now working:** per-session tabs for Sources & evidence, Claims, Contradictions, Citation audit and Research gaps. It shares the selected session with the Research Studio, including the `?session=` URL.
- **Source classification.** Each source gets a type (primary, secondary, tertiary, community/oral) and an access status. A reason is required, and before/after values are audited.
- **Evidence capture:**
  - Short excerpts only, capped at 1,500 characters per spec §05.11.
  - A locator is **required** (page, section, paragraph, timestamp, archival reference…).
  - Evidence can only come from sources registered to the research.
- **Claims:** entered by hand, or AI-extracted.
- **Claim–evidence links** (supports, partially supports, contextualises, contradicts):
  - Contradicting links require a note on the exact point of disagreement.
  - Supporting links generate a **citation** built only from recorded source metadata plus the locator.
- **Verification rules, enforced in the service layer:**
  - *Supported* requires supporting evidence with a locator, and is **refused while contradicting evidence is linked**, so contradictions can't be hidden.
  - *Disputed* requires evidence on both sides; *contradicted* requires contradicting evidence; *pending review* requires at least one link.
  - Any confidence rating requires a written rationale.
  - Every change is audited.
- **AI claim extraction** (`claim_extraction` v3) from a single excerpt:
  - Each candidate must quote its basis **verbatim**. The code verifies the quote is really in the excerpt, and candidates that fail are flagged and not pre-selected.
  - Imported claims are labelled **AI-extracted**, start as *pending review*, and link to their usage-log row.
- **AI second opinion** (`evidence_support` v1) on any claim–evidence link: supports, partially supports, contradicts or insufficient, with a rationale. It is advisory only and never changes a claim or a link.
- **Citation audit:**
  - **Critical** (per spec §11.2): supported without evidence; hidden contradiction; supported only by inaccessible or removed sources; disputed without both sides.
  - **Warnings:** source not recorded as inspected; missing locator or citation; retracted source; confidence unassessed.
  - **Notes:** single-source support; AI disagrees with the recorded relationship.
- **Research dossier v1**, in a new Research Studio *Dossier* tab:
  - Compiled **from recorded data only; no AI writes dossier text.**
  - Sections: verified claims with footnoted citations; contradictions with both sides; **"Open claims — not verified"**; gaps; cultural and ethical notes; evidence audit; source register; limitations; bibliography.
  - Shows a critical-issue banner when the audit fails.
  - Saved as immutable versions and downloadable as `.md`.
- **Live evaluation datasets** for the new prompts (`evidence_prompts_v3.json`, using synthetic passages).
- Migration `0004`:
  - `claims.origin` and `ai_usage_log_id`
  - `claim_evidence.ai_assessment`, `ai_usage_log_id` and `ai_assessed_at`
  - `citations.evidence_id`
  - `evidence.captured_in_session_id`

### Changed
- **`claim_extraction` v1 → v2 → v3**, driven by live evaluation:
  - v1 paraphrased its "verbatim" basis and extracted claims from front matter.
  - v2 dropped attribution, turning "he complained that X" into "X".
  - v3 fixes both, and the evaluation now checks attribution.
- **OpenAI-compatible client:** one bounded retry for a provider's transient structured-output generation failure (Groq `json_validate_failed`, HTTP 400). Other 400 errors are still not retried.
- The Research Studio stepper now reflects real progress for Evidence, Verification and Dossier.

### Verified live (2026-11-29)
- **Full live evaluation: 14/14 passed** on Groq `openai/gpt-oss-120b` (planner 5, extraction 3, support check 4, version checks 2).
- **End to end in a real browser,** on a scratch database with a clearly labelled synthetic test source: classify → record evidence → live AI extraction (attribution kept) → import → live AI second opinion → verify as supported → audit passes → dossier v1 saved.

### Migration notes
- Run `alembic upgrade head`. Existing claims get `origin = 'manual'`.

## [0.4.0] — 2026-11-27 — Milestone 4: Research engine

### Added
- **Research sessions.** The Research Studio form now creates sessions. Inputs are validated with clear messages; subject categories, depth and an optional project are saved. Sessions can be reopened from a selector or a bookmarkable `?session=<id>` URL.
- **Projects.** The Projects page can now create projects, including the format.
- **AI research planner** (`research_plan` v1). The model returns objectives, supporting questions, search themes, source priorities, known uncertainties, cultural and ethical considerations, and a suggested workflow.
  - Plans are stored **versioned**, labelled **AI-generated** and **Unreviewed**, with model, prompt version and a link to the usage-log row.
  - The researcher accepts or rejects each plan; accepting moves the session to In progress.
  - The prompt forbids naming specific works, URLs, DOIs, archive references and quotations, and asks for questions rather than asserted facts.
  - An **integrity check** flags web addresses, DOIs, ISBNs, "et al.", author-year citations and long quotations. Flagged content is shown to the reviewer as a warning, not silently removed.
- **Source provider interface** (`integrations/sources/base.py`). Providers declare only tested capabilities. HTTP is injectable, with backoff on 429/5xx that honours `Retry-After` (capped).
- **OpenAlex provider** (CC0 data, no key required):
  - Results are normalised: authors, venue, DOI, open-access URL, licence, retraction flag, and an abstract preview rebuilt from the inverted index.
  - The remaining daily budget is shown.
  - The optional `OPENALEX_API_KEY` is supported.
  - No email or personal data is sent.
- **Source registration** from search results:
  - Sources are recorded with provenance: provider, ID, query and time; "the work itself has not been inspected"; open-access link; licence; retraction warning.
  - Access status is **`metadata_available`** and type is **`unclassified`**, because a search result is not evidence and classification is a researcher's call.
  - Duplicates are detected by provider ID, then by DOI across providers. One source can be shared across sessions.
- **Audit trail** entries for: project created; session created; plan generated, accepted and rejected; source registered; source linked to session.
- **Source registry** seeded with OpenAlex, including the verified terms and the date checked. Settings shows the registry and the OpenAlex key status.
- **Evaluation harness** (CF-07):
  - `tests/evaluation/datasets/research_plan_v1.json` holds 5 benchmark cases (historical, contested accounts, sensitive community, geography, social history).
  - Live policy and structure checks run with `pytest -m live tests/evaluation`. The live marker is excluded from the default run.
- Migration `0003`: `research_plans`, `session_sources`, provider identity columns on `sources`, and research-session categories and depth. It includes server defaults for existing rows, a hand-added CHECK constraint, and a portable seed INSERT (tested on SQLite and in PostgreSQL offline mode).
- `requests` is now an explicit dependency.

### Changed
- The Discovery Feed now explains that source search for a specific question lives in the Research Studio. Proactive subject discovery remains a later milestone.
- The Milestone 2 test asserting that Research Studio and Projects buttons were disabled was removed and replaced by tests of the real flows.

### Verified live (2026-11-27)
- **Planner benchmark:** 5/5 cases passed on Groq `openai/gpt-oss-120b`, taking 3–13 s each.
- **End to end in a real browser,** using a scratch database: create session → generate plan (live Groq) → accept → search a plan theme (live OpenAlex, 18,196 matches) → add a source → provenance shown. No exceptions occurred and the key was not exposed.

### Migration notes
- Run `alembic upgrade head`. Existing sessions get `subject_categories = []` and `desired_depth = 'standard'`.

## [0.3.1] — 2026-11-27 — Groq provider and live verification

### Added
- `AI_PROVIDER` setting (`openai` | `groq`). Groq is used through its OpenAI-compatible endpoint, with the same client, Responses API request shape, structured outputs, retries and error handling.
- `GROQ_API_KEY` and `GROQ_MODEL`. Each provider reads its own key and model, so switching provider never sends one provider's key to the other.
- The Settings page shows the active provider and its endpoint.

### Verified
- **Live acceptance check passed** (M3-09). Settings → Test connection reached Groq `openai/gpt-oss-120b`: valid strict structured output, 914 ms, 198 input / 58 output tokens, logged in `ai_usage_logs`.
- In a direct probe, both `openai/gpt-oss-120b` and `openai/gpt-oss-20b` produced schema-valid output for both the health-check schema and a nested research-plan schema. `qwen/qwen3.8-27b` was rejected by the account's tier limit (1,000 output tokens per minute) and is not recommended at this tier.

### Changed (breaking for `.env` files)
- `OPENAI_TIMEOUT_SECONDS`, `OPENAI_MAX_RETRIES` and `OPENAI_*_COST_PER_MILLION` were renamed to `AI_TIMEOUT_SECONDS`, `AI_MAX_RETRIES` and `AI_INPUT_COST_PER_MILLION` / `AI_OUTPUT_COST_PER_MILLION`, because they apply to whichever provider is active.
- `Settings.openai_*` properties became `ai_*`, and `SystemHealth` reports `ai_provider`, `ai_configured` and `ai_model`.

## [0.3.0] — 2026-11-27 — Milestone 3: OpenAI integration

### Added
- `integrations/llm.py`: a provider-neutral `LLMClient` interface with typed `LLMResult` and `LLMUsage`. Services depend on this, not on the OpenAI SDK.
- `integrations/openai_client.py`: the OpenAI implementation, built on the Responses API with strict JSON-schema structured outputs.
  - Requests are sent with `store=false`.
  - Refusals, truncated or incomplete responses, and schema mismatches are detected.
  - SDK errors map to Research Room types: `AIConfigurationError`, `AIAuthenticationError`, `AIRateLimitError`, `AIServiceError`, `AIResponseError` and `AIRefusalError`.
- **Retry policy:** the SDK's exponential backoff for connection errors, timeouts, 429 and 5xx, configured through `OPENAI_MAX_RETRIES` and `OPENAI_TIMEOUT_SECONDS`. Authentication errors are not retried.
- `prompts/`: versioned `PromptTemplate`s with strict variable checking and a content hash covering instructions, input template, output schema and token cap. `prompts/versions.lock.json` and a test make any prompt change without a version bump fail CI. Regenerate the lock with `python -m prompts.lock`.
- First template: `health_check` v1.
- `services/llm_service.py`: `LLMService.run()` is the single entry point for AI calls. It logs every call, including failures and refusals.
- `ai_usage_logs` table (migration `0002`). It stores provider, model, prompt name, version and hash, status, error type, tokens, cost, latency and optional research session. Prompt text and model output are not stored.
- **Cost tracking from configured prices only** (`OPENAI_INPUT_COST_PER_MILLION`, `OPENAI_OUTPUT_COST_PER_MILLION`). When prices are unset, cost is recorded as unknown rather than estimated from built-in figures.
- **Settings page:** AI configuration status, a **Test connection** button (enabled only when a key and model are set), usage totals and a recent-calls table.
- 43 new tests, for 168 in total. They include the real OpenAI SDK driven against simulated HTTP responses.

### Changed
- `openai>=3.0,<4` added to `requirements.txt`. The SDK uses `httpx2` as its HTTP layer.
- `.env.example` documents the new AI settings. There is deliberately no default model.

### Migration notes
- Run `alembic upgrade head` to create `ai_usage_logs`.

### Known limitations
- **Not verified against the live OpenAI API.** No API key was available during development. The client was tested end to end through the real SDK with simulated HTTP responses. The first live check is Settings → Test connection.
- No AI features are user-facing yet besides the connection test. The research planner arrives in Milestone 4.

## [0.2.0] — 2026-11-27 — Milestone 2: Complete UI foundation

### Added
- Full layouts for all eight pages, each built around its real workflow:
  - **Dashboard:** pending evidence reviews, recent dossiers, saved discoveries.
  - **Discovery Feed:** working category and status filters.
  - **Research Studio:** seven-step workflow stepper and research input form.
  - **Idea Lab:** knowledge-label legend, format filter, scoring framework.
  - **Knowledge Library:** counts plus tabs for each content type.
  - **Projects:** status filter.
  - **Evidence Centre:** claims, sources, contradictions, citation audit and research gaps.
- Component library (spec §06.5): research, project, discovery, dossier and idea cards; source card with citation block; claim panel with evidence excerpts and locators; workflow stepper; score meter; knowledge-label legend; loading, empty, error and roadmap states. Each component has a pure, unit-tested HTML builder.
- `ui/status.py`: a text label and style for every value of every controlled vocabulary.
- `EpistemicLabel` vocabulary for verified fact, supported interpretation, unverified claim, creative hypothesis and fictional invention (spec §00.7).
- Read-only `services/library_service.py` and `repositories/library_repository.py`, returning view models from `schemas/views.py`.
- `ui/guards.py`: a shared database-readiness guard and a `load()` helper that adds a loading state and an error state to every data call.
- **Design-preview sample content.** A sidebar toggle shows placeholder items, each stamped SAMPLE, with a banner on every page. Samples are off by default, never stored, never counted in statistics, unavailable in production, and make no real-world factual claims.
- 85 new tests, for 125 in total.

### Changed
- `WorkspaceOverview` now holds headline counts only. Lists come from the library service.
- Controls for features that aren't built yet are disabled, with a note naming the milestone that delivers them.

### Fixed
- A PostgreSQL `DATABASE_URL` without the driver installed, or a malformed URL, crashed the app. It now raises `DatabaseError` and shows the "Database unavailable" state.

### Known limitations
- No content can be created from the UI yet. Creation arrives with Milestones 4–8.
- The Citation audit and Research gaps tabs are roadmap placeholders until Milestone 5.

## [0.1.0] — 2026-11-27 — Milestone 1: Foundation

### Added
- Python 3.11 project with a Streamlit entry point (`app.py`) and grouped sidebar navigation for all eight modules.
- Dark Cinematic Editorial theme: Streamlit theme config plus `ui/theme.py`, with serif headings and the palette from spec §06.
- Reusable UI components: page header, stat card, panel, empty state, error state, status badge (always text-labelled) and a "not yet implemented" roadmap block.
- Environment-based configuration (`config.py`, `.env.example`) with validation. Production refuses SQLite, and secrets are kept out of `repr` and the UI.
- SQLAlchemy 2.x engine and session layer, with SQLite foreign-key enforcement and schema status checks.
- The full core data model from spec §04 (21 tables), with named CHECK constraints for every controlled vocabulary.
- Alembic setup and initial migration `0001`. Batch mode is on for SQLite, and the migration renders clean PostgreSQL DDL.
- Dashboard backed by real database counts and recent records, with clear setup and error states.
- Read-only Settings diagnostics: environment, masked database URL, schema revision and OpenAI configuration status.
- A 40-test suite covering config, database constraints, migrations (including a drift check), services and Streamlit page smoke tests.

### Migration notes
- New installs: run `alembic upgrade head` before starting the app.

### Known limitations
- Discovery, Research Studio, Idea Lab, Knowledge Library, Projects and Evidence Centre are labelled placeholders only.
- No authentication yet. `users` and `teams` tables exist, but no login is implemented (Milestone 9).
- OpenAI is not integrated yet (Milestone 3).
