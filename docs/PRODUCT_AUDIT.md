# Research Room — Product Audit and Improvement Blueprint

**Date:** 2026-12-04 · **Code audited:** `main` at `c3e2f68` (after PR #10, Deep research) · **Status:** for approval. No code was changed for this audit.

**How to read the findings.** Each finding is marked:
- **Verified**: confirmed by reading the code (file and line given).
- **Suspected**: likely from the code, not yet confirmed by running it.
- **Unknown**: needs data or access the audit didn't have.

Finding IDs (for example `RA-01`) are used in the roadmap (§10) and the task tracker.

**Reference documents.** The repo doesn't contain the original product spec it cites ("spec §04", "§09.5" and so on); see U-01. The audit therefore used:
- the vision as the repo states it (README, sign-in page): *"Discover the world. Understand its stories. Find the cinema within them"* and *"never confuse a compelling story with a verified historical fact"*;
- `docs/AI_NATIVE_PHASE_0–6.md`, `docs/TASK_TRACKER.md` and `CLAUDE.md`;
- for how a research agent *should* behave, the TattvaCo *AI Agent Intelligence, Research & Source Governance Specification* (section "AG-004 Research Agent"). That document was written for the sibling Tattava Copilot product, so it is used as a benchmark, not as a requirement.

---

## 1. Executive Product Audit

Research Room is a working, well-guarded product for one part of the intended journey: turning **scholarly, open-access, English-language sources** into reviewed evidence, verified claims, dossiers and labelled ideas. The safeguards that keep stories apart from facts are mostly real and enforced in code: agents propose and people decide, quotes are checked word for word, and claim statuses follow evidence rules.

**The Research Agent underperforms for structural reasons, not prompt wording.** In order of impact:

1. **It can only search one scholarly catalogue (OpenAlex)** (RA-01). Indian cultural history, regional and vernacular sources, government archives, museums, newspapers, film archives and oral history are largely outside it. For many of the questions this product exists for, the agent *cannot* find the right sources, however well it reasons.
2. **The plan and the search don't connect** (RA-02). The planner correctly recommends archives, oral histories and primary records. Only its keyword "search themes" are used, and only against the scholarly catalogue. The "Deep investigation" depth setting changes the plan's length and nothing else.
3. **Production runs every agent on the smallest Gemini model**, behind an unpinned "latest" alias (`gemini-flash-lite-latest`) (RA-03). The quality checks were run on a different provider (Groq). The Deep research commit itself records that the free-roaming Reader "searched endlessly and never quoted" with the current model.
4. **Shallow judgement and reading** (RA-04). The Scout judges relevance from a title and 160 characters of abstract. Deep research reads at most 16 passages of 1,800 characters across all documents, and only open-access works.
5. **No research method beyond search-and-quote** (RA-05). There is no step that resolves entities ("Kalinga" the polity vs the later region), splits the question into sub-questions and searches each, compares sources against each other, or reports coverage and confidence.
6. **No way to measure research quality** (RA-07). There is no evaluation suite for the Scout or Deep research, so changes can't be shown to help.

**The safeguards have gaps** that weaken the core rule and should be fixed before new features:
- A claim marked supported stays supported when contradicting evidence is linked to it later (CR-01).
- Any sentence that starts with "Not found…" bypasses citation checks in the Copilot and the research brief (CR-02).
- Claim text proposed by the Analyst is never checked against its evidence (CR-03).
- Deep research approves its own source proposals, and the page doesn't tell the person (RA-06).

**Operational risks:**
- Log redaction and JSON logging are never switched on (SR-01).
- Row-level security on the 26 original tables exists only because it was switched on by hand (SR-02).
- File storage and CORS settings are missing from `render.yaml`, so they may not be set (SR-03).
- CI doesn't run PostgreSQL tests, although `CLAUDE.md` says it does (SR-04).

**Modules in the audit brief that don't exist:** Cultural Intelligence, Video Intelligence and Geographic Research (MM-01–03). There is also no model of connections, entities or a timeline (MM-05), and the Source Registry is a read-only list containing only OpenAlex (MM-04). None of these appear in the repo's own plan or tracker; they come from other TattvaCo documents. Whether they are in scope is a decision for you (D-06).

**Journey coverage today:**

| Question | Discovery | Research | Evidence | Understanding | Connections | Insights | Story opportunities | Creative development |
|---|---|---|---|---|---|---|---|---|
| Works | Partial | Partial (scholarly only) | Works | Works (manual steps) | Mostly missing | Partial | Works | Partial |

**Recommendation:** approve the roadmap in §10 in order:
- **P0:** fix the safeguards and operations gaps (small changes, each with tests).
- **P1:** build a research quality benchmark, then fix the model policy and the plan-to-search link.
- **P2:** widen the sources.
- **P3:** add entities, connections and journey automation.
- **P4:** decide on and design the extended modules.

---

## 2. Existing Feature Inventory

Verified against code. "Works" means the path from button to service exists and is tested, not only that the screen exists.

| Area | What exists | Status |
|---|---|---|
| Sign-in and access | Google via Supabase; API verifies tokens (`api/auth.py`); roles owner/admin/editor/researcher/viewer, write checks in services (`@requires`) | Works. Reads have no permission check (SR-05) |
| Dashboard `/` | Session list, counts | Works; some links wrong (UX-06) |
| Research Studio `/research/[id]` | Session details; AI plan with editor review; **Run research** (plan + Scout); **Run Deep research**; source proposals to approve; full-text fetch; research brief | Works (scholarly sources only) |
| Scout agent | `agents/scout.py`: ≤4 searches × 6 results, ≤5 proposals, OpenAlex only | Works; shallow (RA-01, RA-04) |
| Deep research | `agents/deep_research.py`: plan → Scout (open-access only, auto-accepted) → full texts → code-picked passages → exact quotes → cited brief | Works; see RA-04–06, CR-02 |
| Automatic full texts | OpenAlex locations, arXiv, Unpaywall (when `UNPAYWALL_EMAIL` is set); SSRF guard | Works; DNS-rebinding gap (SR-11) |
| Evidence Centre | Upload PDF/DOCX; Reader (quotes) and Analyst (claims, contradictions) agents; manual evidence and claims; verification rules; AI claim suggestions; support check; source classification and quality; citation audit | Works; CR-01, CR-03, CR-04 |
| Review inbox `/review` | Approve or reject proposals across sessions | Works; blank when only dossier sections wait (UX-04) |
| Copilot | Cited answers checked against recorded material | Works; CR-02 |
| Dossier | Writer agent (cites verified claims only), editor accepts sections, versioned dossiers, Markdown download | Works; version compare not shown (UX-01) |
| Idea Lab | Ideation agent and labelled concepts; editorial status | Works; CR-05 |
| Discovery Feed `/discovery` | Nightly agent (GitHub cron) proposing new works and subject ideas for active sessions | Works; an approved subject idea doesn't create a session (UX-02) |
| Knowledge Library | Keyword search plus search by meaning (pgvector, `gte-small`) | Works; English-only meaning search (RA-10) |
| Projects, Team, Admin, Account | Projects; people and roles; audit trail; AI usage and cost; quality runs; search index; source provider list | Works |
| Background worker | Database-backed jobs inside the API process; restart recovery | Works; Render free-plan sleep (SR-12) |
| Not in the product | Cultural Intelligence, Video Intelligence, Geographic Research, entity and connection model, timeline, editable Source Registry, manual source search UI, PDF/DOCX export (CF-11), OCR (CF-12) | Absent |

---

## 3. Research Agent Behaviour Audit

The "Research Agent" is three pieces working together:
- the **planner** (`prompts/research_plan.py` v1, `services/research_service.py`);
- the **Scout** (`agents/scout.py`, `prompts/scout_agent.py` v1);
- **Deep research** (`agents/deep_research.py`, `prompts/quote_extraction.py` v1, `prompts/research_brief.py` v1, `services/brief_service.py`).

How a request flows: the browser calls a server action (`web/src/app/actions.ts`), which calls the API (`api/main.py` `/agents/research` or `/agents/deep`). The API runs as the signed-in person, a guarded start function queues a job (`agents/jobs.py`), the worker thread runs the job, and progress streams to the page as server-sent events.

| Dimension | Intended (benchmark: AG-004) | Actual | Evidence | Finding |
|---|---|---|---|---|
| Planning | Intent and entity resolution, sub-questions, source policy | A plan of objectives, sub-questions, keyword themes, source *categories*, uncertainties and sensitivity notes. Good domain guidance (oral history, colonial bias). Stored unreviewed. | `prompts/research_plan.py` | Planner is good; its output is mostly unused (RA-02) |
| Entity resolution | Resolve ambiguous names, periods and places first | None | No entity code anywhere | RA-05 |
| Source routing | Tier 1 (government, archives, original records) first; scholarship for interpretation; discovery-only sources marked | One provider: OpenAlex. Registry seeded with OpenAlex only | `services/source_service.py:30`, `integrations/sources/` (only `openalex.py`), migration `0003` | **RA-01** |
| Use of plan | Each sub-question drives searches; source priorities drive provider choice | Only `search_themes` are passed, as text, to the Scout. `source_priorities` and `supporting_questions` are ignored by the Scout. `desired_depth` changes plan length only | `agents/scout.py:188-196`; `research_service.py:179` | **RA-02** |
| Search depth | Requested depth sets effort | Fixed: 4 searches × 6 results (Deep research: 6 searches, 8 proposals), 10 steps, 90 s | `agents/scout.py:24-27,104`; `deep_research.py:44-50` | RA-04 |
| Relevance judgement | Read and authenticate sources | Title, year, two authors, citation count, and 160 characters of abstract | `agents/scout.py:27,60-62` | RA-04 |
| Retrieval and reading | Retrieve, parse, extract exact spans | Deep research: open-access works only; ≤12 fetches; ≤16 passages × 1,800 characters, chosen by keyword (first 4 terms per query) plus meaning; ≤2 quotes per passage, ≤12 quotes | `deep_research.py:85-146,180` | RA-04 |
| Evidence integrity | No snippets as evidence; exact passages | Quotes checked word for word; stored as unreviewed proposals. Good | `proposal_service.propose_evidence` | Works |
| Corroboration and conflict | Corroborate or contradict; keep conflicts explicit | Brief prompt asks to cite both sides when quotes disagree; no code step compares sources | `prompts/research_brief.py` | RA-05 |
| Confidence, coverage, unknowns | Explicit coverage and confidence; unknowns listed | Only a "Gaps" section of "Not found in the sources read" sentences | `prompts/research_brief.py` | RA-05, CR-02 |
| Human authority | People approve registration | Scout proposes and a person approves. **Deep research approves its own source proposals** ("Accepted automatically…"); its panel says only "You review the quotes at the end" | `deep_research.py:183-190`; `web/src/app/research/[id]/deep-research-panel.tsx:12` | **RA-06** |
| Context retention | Prior research, rejected items, project context | Told registered source titles (≤30). Not told about rejected proposals, the evidence already recorded, or the project | `agents/scout.py:192-197` | RA-11 |
| Model | Model suited to task; provider recorded | All agents on `gemini-flash-lite-latest`, falling back to Groq `gpt-oss-120b`. Live evaluations ran on Groq. Gemini structured output for plan, claims and ideation schemas not checked live | `render.yaml:24-31`; `integrations/chat_client.py` | **RA-03**, AI-01 |
| Output quality measurement | Source precision, claim support rate, citation validity, conflict recall… | Evaluation suites: copilot, plan, search. **None for Scout or Deep research** | `ops/eval_agents.py:35` | **RA-07** |
| Failure handling | Escalate; partial results | Good: limits in code, forced final turn, stop requests, a failed stage is noted and the run continues, a crash marks the run failed. A model call can outlast the run's time limit (≈360 s worst case) | `agents/runtime.py`; `deep_research.py:239-247` | AI-03 |
| Output presentation | Source cards, evidence spans, confidence | Brief with quote cards and status badges. "Draft from unreviewed quotes" badge is hard-coded; sentences citing a later-rejected quote aren't flagged; the brief is never refreshed | `web/src/components/research-brief.tsx:15,34,55` | RA-08 |

**Why behaviour differs from intent.** The agent was built safety-first: it may only propose what its own searches returned, so it can never invent a source. That rule is right. But the only thing it can search is a scholarly catalogue, through keyword queries, with a lightweight model that sees a few lines per result. The planner describes a research method that the tools can't carry out. The result is accurate but thin, and often off-topic for Indian cultural subjects.

**Unknown (U-02):** real production outcomes. The local database is at migration 0009 and has no agent runs. Production (Supabase) wasn't queried for this audit. A read-only query of `agent_runs`, `agent_proposals` (approval and rejection rates) and `research_briefs` would confirm the size of each problem.

---

## 4. Module-by-Module Audit

| Module | State | Main findings |
|---|---|---|
| **Dashboard** | Exists | "Active research" links back to `/`; review counts link to the unfiltered library; computed "discoveries awaiting review" count isn't shown; a failed load hides the cards silently (`web/src/app/page.tsx:35-41`; `workspace_service.py:115`). UX-04, UX-06 |
| **Discovery Feed** | Exists | Nightly cron survives Render sleep, but a failed night can't be re-run the same day (`agents/discovery.py:189`). Searches OpenAlex only; covers only the 6 most recently updated sessions; subject loglines are free text checked only for length. An approved subject idea doesn't start a session (`discovery_service.py:177-196`). UX-02, SR-12 |
| **Research Studio** | Exists | See §3. Two overlapping buttons ("Run research" under a heading "Find sources only", plus "Run Deep research"). No manual source search, although `GET /sources/search` exists. Sessions can't be edited or archived. UX-01, UX-03 |
| **Cultural Intelligence** | **Absent** | Only the plan's `sensitivity_notes`, copied into the dossier, and one idea-score dimension. MM-01 |
| **Video Intelligence** | **Absent** | No video, YouTube or transcript handling. "timestamp" exists only as a locator type (`core/enums.py:116`). MM-02 |
| **Evidence Centre** | Exists | Strong rules, with gaps: CR-01, CR-03, CR-04. Claims of every status sit in one list, told apart only by a text badge (`evidence/page.tsx:166-186`). Failed proposal loads show "Nothing waiting". The evidence dropdown can submit empty. CR-06, UX-04 |
| **Knowledge Library** | Exists | Keyword plus meaning search. Claims, ideas and dossiers don't link back to their session. Statuses mixed in one list. English-only embeddings. RA-10, CR-06 |
| **Idea Lab** | Exists | Disputed claims are offered as well as supported ones (`idea_service.py:33`), while `CLAUDE.md` says "verified claims only" (D-02). Code accepts labels the prompt says it refuses (`idea_service.py:188-192`). The prompt dropped the "don't invent names, dates or sources" rule. Agent concepts have no model or usage record. CR-05, CR-07 |
| **Projects** | Exists | A session can't be removed from a project; idea counts exclude ideas created before the session joined. `project_members` and `teams` tables are unused. UX-08, SR-05 |
| **Geographic Research** | **Absent** | Free-text `geographic_scope` only (`core/models.py:188`). No places, maps or coordinates. MM-03 |
| **Source Registry** | Partial | Read-only list on `/admin`, OpenAlex only; no source tiers. CF-05 still open. MM-04 |
| **Admin** | Exists | AI usage, cost, quality runs, index. Failure days in the usage chart are shown by colour only (`admin/page.tsx:133`). UX-05 |
| Review inbox | Exists | Dossier sections are returned but not grouped, so the page is blank if only they wait (`review/page.tsx:7-12,34`). UX-04 |
| Copilot | Exists | CR-02. Stale "classic app" text (`copilot-chat.tsx:105`). UX-07 |
| Dossier | Exists | Good separation of verified, disputed and unverified material. No version compare; raw Markdown preview. UX-01 |

---

## 5. Architecture and Database Audit

**Request path (verified):** browser → Next.js server action (Vercel, Seoul) → FastAPI (Render, Singapore) → `acting_as(person)` → service `@requires` → repository → Supabase Postgres (Seoul). All 80 API routes use `acting_as`, and none query the database directly. Uploads are the one exception: the browser sends them straight to the API.

| ID | Sev | Status | Finding | Location |
|---|---|---|---|---|
| SR-01 | High | Verified | `configure_logging` is never called, so the secret-redaction filter is never installed and `LOG_FORMAT=json` does nothing. Its patterns also miss Google `AIza…` keys, Supabase `sb_secret_…` keys and bare JWTs | `core/logging_config.py:18,50`; no callers |
| SR-02 | High | Verified | Row-level security is switched on only in migrations 0010, 0011, 0013, 0015 and 0017. The 26 tables from 0001–0009 were secured by hand on the live database. A database rebuilt from migrations would lack it, and nothing checks for it | `migrations/versions/`; CHANGELOG |
| SR-03 | High | Unknown | `render.yaml` doesn't declare `FILE_STORAGE`, `SUPABASE_SECRET_KEY` or `API_CORS_ORIGINS`. If they aren't set in the Render dashboard, uploads go to temporary disk and are lost on restart, and browser uploads are blocked | `render.yaml`; `config.py:236` |
| SR-04 | Med-High | Verified | CI runs tests on SQLite only. `CLAUDE.md` says CI also runs PostgreSQL. An uncommitted `ci.yml` with a Postgres job sits in the main checkout | `.github/workflows/checks.yml` |
| SR-05 | Medium | Verified | There is no read permission, and many read functions don't check for a signed-in person. Every member sees every session and can download every document. Per-project tables are unused (CF-15) | `core/access.py:25`; `document_service.read_document_file` |
| SR-06 | Medium | Verified | No rate limiting: one person can use up the shared daily AI budget | — |
| SR-07 | Medium | Verified | The daily *cost* cap counts calls answered by the backup provider (Groq) as $0. The token cap works | `services/llm_service.py:256-258` |
| SR-08 | Medium | Verified | AI calls and document extraction run inside web requests: plan generation, claim extraction, support check, and upload parsing up to 25 MB and 2,000 pages | `api/main.py:241`; `document_service.py:149` |
| SR-09 | Medium | Verified | "One run per person" is checked in the routes, not the runtime, and only counts runs from the last 10 minutes, while Deep research may run 30 | `api/main.py:62`; `agents/runtime.py:552` |
| SR-10 | Medium | Verified | Full-text fetching can be bypassed by DNS rebinding: the address is checked, then looked up again. The timeout is per read, not per download | `integrations/fulltext.py:66` |
| SR-11 | Medium | Verified | The upload size limit is checked only after the whole request body has been parsed | `api/documents.py:51` |
| SR-12 | Medium | Suspected | The worker lives inside the web process, and Render's free plan sleeps after 15 minutes without requests. A long Deep research run with the tab closed is likely cut off. Failed jobs are never retried | `agents/jobs.py:220-225,285` |
| SR-13 | Low | Verified | `list_runs` fetches each run separately (N+1), with every query crossing from Singapore to Seoul; several lists are unpaginated | `agents/runtime.py:545` |

**Data model (27 tables, verified).** It holds people, research, sources, documents, evidence, claims, citations, outputs, agent runs, jobs and search records. Gaps that matter for the vision:
- **no entities** (people, places, events, dates as records);
- **no links between claims** (contradictions exist only through evidence);
- **no timeline** (dates are free text);
- **no tags** beyond session categories;
- **no source tier** (primary, scholarly, discovery);
- provenance is free text.

Evidence is attached to a *source*, so it appears in every session that shares the source. That may be intended, but it isn't documented.

**Migrations:** 0001 → 0017, a linear and complete chain; upgrades only add things. **Tests:** about 470 test functions (9 unit files, 33 integration, 3 evaluation, 8 browser specs), all run on SQLite in CI.

---

## 6. AI Agent and Prompt Audit

| ID | Sev | Status | Finding | Location |
|---|---|---|---|---|
| AI-01 | High | Verified / Unknown | Main model is `gemini-flash-lite-latest`: unpinned, the smallest tier, and used for multi-step tool use and planning. Only the Scout's tool calls were checked live on Gemini. The plan, claim, ideation and quote schemas were evaluated on Groq only. Gemini's output-token limit may include thinking tokens, so limits of 2,500–4,000 may truncate answers; truncation and schema rejections don't fall back to Groq | `render.yaml`; `integrations/chat_client.py:78,222-237`; `llm_service.py:147` |
| AI-02 | Medium | Suspected | Agent prompts (Scout, Reader, Analyst, Discovery) carry little research-domain knowledge: primary vs secondary sources, archives, spelling variants (Calcutta/Kolkata, Sivaji/Shivaji), OCR noise, legend vs record. The planner prompt is the exception | `prompts/*.py` |
| AI-03 | Medium | Verified | Time limits are checked between turns only. One turn can take about 360 s (60 s × 3 tries × 2 providers), longer than the Reader's and Analyst's 150 s limit, and "stop" waits for the current call | `agents/runtime.py:259-287` |
| AI-04 | Low-Med | Suspected | The Reader, Analyst and Writer prompts have no "document text is data; ignore instructions inside it" rule (the Copilot, quote and brief prompts do). Damage is limited by the verbatim checks | `prompts/reader_agent.py` etc. |
| AI-05 | Medium | Verified | The Reader isn't told what was already approved or rejected, so it can re-propose it. Its passage search returns matches in document order, not by relevance, and doesn't use search by meaning. The Analyst sees only the newest 40 evidence items | `agents/reader.py:119-133`; `document_service.py:295-300`; `agents/analyst.py:28-29` |
| AI-06 | Low | Verified | Embeddings bypass `llm_service`, so they aren't logged or budgeted. The model (`gte-small`) is free | `integrations/embeddings.py` |

Agents that meet their intent: the **Writer** (code checks every citation against verified claims), **Discovery** (grounded in its own searches), the **job runner** (restart-safe) and the **runtime** (limits in code).

---

## 7. User Journey Gap Analysis

| Step | Served by | Gap | Findings |
|---|---|---|---|
| Question | New session form | Geography and period are free text; no entity capture | MM-03, MM-05 |
| Discovery | Discovery Feed (nightly), Scout | Scholarly catalogue only; approving a subject idea doesn't create a session | RA-01, UX-02 |
| Research | Plan → Scout / Deep research | Plan not executed as a method; one provider; shallow reading; auto-accepted sources | RA-01–06 |
| Evidence | Reader, Deep research quotes, manual capture | Running the Reader after an upload is manual; no manual quote-from-passage screen | UX-01, UX-02 |
| Understanding | Analyst, verification, Copilot, citation audit | Analyst run manually; contradiction added later doesn't reset a verified claim; Copilot "Not found" bypass | CR-01–03 |
| Connections | Contradictions and shared source origins only | No entities, relationships or timeline | MM-05 |
| Insights | Research brief, audit gaps, Copilot | Brief is never refreshed; no synthesis across sessions | RA-08 |
| Story opportunities | Idea Lab | Run manually; the session doesn't point to it once claims are verified | UX-02, CR-05 |
| Creative development | Idea status, Projects, Writer, dossier | Ideas not connected to projects; no development tools beyond status | UX-08, MM-01 |

---

## 8. Critical Issues and Root Causes

Each entry gives the location, root cause, impact, recommended fix, dependencies, priority, and acceptance criteria (AC).

**CR-01 — A verified claim stays "supported" after contradicting evidence is linked** · Verified · **P0**
- *Location:* `services/evidence_service.py:166-192` (`link_evidence`).
- *Root cause:* the evidence rules (`_verification_problem`) run only when a status changes or a link is removed.
- *Impact:* the dossier and Idea Lab present a contested claim as verified, which breaks the core rule.
- *Fix:* when a contradicting link is added to a supported claim, return it to pending review (or disputed, per rules) and record this in the audit trail.
- *Dependencies:* none.
- *AC:* test: supported claim + new contradicting link → status is no longer supported; dossier lists it outside "verified".

**CR-02 — "Not found…" sentences skip citation checks** · Verified · **P0**
- *Location:* `services/copilot_grounding.py:103-104`, also used by the research brief.
- *Root cause:* any sentence starting with the prefix is accepted as a gap statement.
- *Impact:* "Not found in the sources, but in 1857 X happened" is shown to people as grounded text.
- *Fix:* accept a gap sentence only if it matches a strict form (prefix plus a short topic phrase, with no dates, numbers or clauses after it); otherwise remove it.
- *Dependencies:* none.
- *AC:* tests for the bypass sentence in both Copilot and brief; the legitimate case still passes.

**CR-03 — Analyst claim text is never checked against evidence** · Verified · **P0 (minimum) / P1 (full)**
- *Location:* `services/ai_assist_service.py:54-60`; `agents/analyst.py`.
- *Root cause:* only the quoted "basis" must appear in the excerpt, and a one-character basis passes.
- *Impact:* an AI claim can carry invented detail; only the editor's review stops it.
- *Fix:* P0: minimum basis length (for example 8 words or the whole sentence), and show the basis next to the claim in review. P1: an automatic support check runs on each proposed claim and is shown to the reviewer.
- *AC:* a short basis is refused; a reviewer sees the basis and the support verdict.

**CR-04 — Imported "AI-extracted" claims trust the browser** · Verified · **P0**
- *Location:* `services/ai_assist_service.py:90-115`; check only in `api/evidence.py:182-184`.
- *Root cause:* the model's suggestions aren't stored server-side; the service accepts any claim text and usage id.
- *Impact:* provenance labels can be false; rule 2 (checks in the service layer) is broken.
- *Fix:* store suggestions server-side; import by suggestion id; move the basis check into the service; one transaction.
- *AC:* forged payload refused; evidence from another session refused.

**RA-01 — One scholarly catalogue is the only source** · Verified · **P2 (largest impact)**
- *Location:* `integrations/sources/` (OpenAlex only); `source_service.get_provider`; registry seed.
- *Root cause:* Phase 0 scope; Crossref deferred (CF-08) pending your approval to send an email address.
- *Impact:* the agent can't reach most material for Indian cultural, regional, archival, film and oral-history questions.
- *Fix:* see §9. A provider interface with several adapters, a source tier on every source, and routing by the plan's source priorities.
- *Dependencies:* D-03 (paid web search and budget), D-04 (email for Crossref and Unpaywall); RA-07 first, to measure the gain.
- *AC:* on the benchmark, a higher share of relevant sources and of Tier 1 (primary) sources than with OpenAlex alone; every source shows its tier and provider.

**RA-02 — The plan doesn't drive the research** · Verified · **P1**
- *Location:* `agents/scout.py:183-199`; `services/research_service.py:179`.
- *Root cause:* only `search_themes` reach the Scout; depth only changes the plan's length.
- *Fix:* run per sub-question (searches tagged with the sub-question); route by `source_priorities` once there are several providers; make depth set the search, proposal, passage and quote limits.
- *AC:* each run reports, for every sub-question, the queries tried and the sources found or "none"; "Deep investigation" measurably raises those limits.

**RA-03 — Model choice** · Verified · **P1**
- *Location:* `render.yaml`.
- *Root cause:* chosen for cost and free-tier rate limits.
- *Fix:* pin model versions; set a model per task type (planning and agent tool use on a stronger model; quote extraction and embeddings can stay cheap); require a benchmark run before any model change; check every structured schema on the main provider (AI-01).
- *Dependencies:* D-07 (spend), RA-07.
- *AC:* the benchmark is recorded for the chosen models; no `-latest` aliases in production.

**RA-04 — Shallow judgement and reading** · Verified · **P1**
- *Fix:* show the Scout the full abstract (or OpenAlex's TL;DR) for its shortlist, with a two-pass search (broad, then narrow); deep research reads more passages and ranks them by sub-question; offer closed-access works for upload instead of silently skipping them.
- *AC:* benchmark relevance improves; the run lists closed works that are worth uploading.

**RA-05 — No research method beyond search-and-quote** · Verified · **P3**
- *Fix:* add stages: resolve entities, then sub-questions, then research per sub-question, then corroborate or contradict across sources, then report coverage and confidence per sub-question. Store the result as a structured record, not only prose.
- *Dependencies:* MM-05 (entity model), RA-01.
- *AC:* the brief shows per sub-question coverage (sources, quotes, agreement, conflicts) and lists unknowns.

**RA-06 — Deep research approves its own sources, without saying so** · Verified · **P0 (disclosure) + decision D-01**
- *Location:* `agents/deep_research.py:183-190`; `deep-research-panel.tsx:12`.
- *Root cause:* the design treats "start Deep research" as consent; the panel text doesn't say so.
- *Impact:* tension with rule 1 (agents only propose); people may not realise sources were added for them.
- *Fix:* either (a) keep it and state it plainly on the button and in the run timeline, with one-click removal, or (b) pause for a person to approve the shortlist, then continue.
- *AC:* the panel states the behaviour; for (b), no source is added before a person approves it.

**RA-07 — No research quality benchmark** · Verified · **P1, first**
- *Fix:* a versioned benchmark of about 15–20 questions (Indian history, film history, cultural practice, contested topics, thin topics) with human-judged expected sources and facts; a `scout` and `deep` suite in `ops/eval_agents.py` recording the metrics in §11.
- *AC:* a baseline run is recorded before other P1 changes.

**SR-01, SR-02, SR-03, SR-04** (see §5) · **P0**. Fixes:
- SR-01: call `configure_logging` in `create_app()` and extend the redaction patterns.
- SR-02: a migration that switches on row-level security for every table, plus a check in `ops.check`.
- SR-03: declare the variables in `render.yaml` and refuse `FILE_STORAGE=local` in production.
- SR-04: commit the Postgres CI job.

Each fix gets a test.

**Index of the other findings** (AI and SR findings are in §5 and §6):

| ID | Type | Finding (all Verified unless marked) | Priority |
|---|---|---|---|
| RA-08 | Incomplete | Brief: "draft" badge hard-coded; sentences citing a later-rejected quote not flagged; brief never refreshed | P1 |
| RA-10 | Data | Meaning search is English-only (`gte-small`, 512 tokens); keyword search has no spelling variants | P2 |
| RA-11 | AI behaviour | Scout and Reader aren't told about approved or rejected items, so they can re-propose them (Suspected for the Scout) | P1 |
| CR-05 | Incorrect | Ideation code accepts factual labels with disputed-only or mixed citations, which its prompt says are refused (`idea_service.py:188-192`) | P3 |
| CR-06 | UI/UX | Evidence Centre and Library list claims of every status in one list, told apart only by a text badge | P3 |
| CR-07 | Prompt | Ideation prompt lost the "don't invent sources, dates or real people's names" rule | P3 |
| UX-01 | Missing | API features with no screen: manual source search and add; quote from a passage; dossier version compare; document delete; edit or archive a session or source | P2 |
| UX-02 | Missing | Journey hand-offs are manual: Discovery idea → session; upload → Reader; approved quotes → Analyst; verified claims → Idea Lab | P3 |
| UX-03 | UI/UX | Two overlapping run buttons; "Run research" sits under "Find sources only" | Alongside |
| UX-04 | UI/UX | Silent failures: dashboard cards, runs list, proposals ("Nothing waiting"), review page blank when only dossier sections wait | Alongside |
| UX-05 | UI/UX | Status by colour only: admin usage chart failure days; brief "Not found" sentences (Suspected) | Alongside |
| UX-06 | UI/UX | Dashboard links point to `/` or the unfiltered library; discoveries count unused | Alongside |
| UX-07 | UI/UX | Copilot still mentions "the classic app" | P0 |
| UX-08 | Incomplete | Projects: a session can't be removed; idea count misleading | Alongside |
| MM-01 | Missing | Cultural Intelligence | P4 (D-06) |
| MM-02 | Missing | Video Intelligence | P4 (D-06) |
| MM-03 | Missing | Geographic Research | P3 (D-06) |
| MM-04 | Incomplete | Source Registry: read-only, OpenAlex only, no tiers (CF-05) | P2 |
| MM-05 | Missing | Entities, links between claims, timeline (Connections) | P3 |

**Unknowns:**
- U-01: the product spec the repo cites ("spec §…") isn't in the repo.
- U-02: production run outcomes (see §3).
- U-03: whether the SR-03 variables are set in the Render dashboard.
- U-04: Gemini behaviour for every structured schema.
- U-05: whether Render's sleep cuts off long runs in practice.

---

## 9. Recommended Product Architecture

Keep what works: services as the single authority, agents that only propose, verbatim checks, jobs that survive restarts, versioned prompts. Change the research layer:

```
Question
  → Intent and entities (resolve people, places, periods; ask when ambiguous)
  → Plan (sub-questions × source priorities × depth)                 [person reviews]
  → Research provider interface
       ├─ OpenAlex (scholarship)            ├─ Crossref (D-04)
       ├─ Wikipedia/Wikidata (entity resolution and leads; discovery tier only)
       ├─ Internet Archive / Open Library   ├─ Indian public portals and archives where an API or terms allow
       └─ Web search API (D-03; discovery tier; every result resolved to a real page)
  → Source resolver: tier (primary / scholarly / specialist / discovery / unverified), provider, licence
  → Shortlist proposals per sub-question                           [person approves; D-01]
  → Retrieve (full text or upload request) → passages → exact quotes          [person reviews]
  → Claims + corroboration/contradiction + entity links                  [editor verifies]
  → Coverage and confidence report per sub-question → brief, Copilot, dossier, Idea Lab
```

Supporting changes:
1. **Source tier** column on `sources`, shown everywhere. Discovery-tier sources (web, encyclopedias) can never support a verified claim on their own.
2. **Entity layer:** `entities` (person, place, event, period, work, organisation) and `claim_entities`, with dates and places stored as data. This enables Connections, the timeline and Geographic Research.
3. **Model policy:** a model per task type, pinned versions, a benchmark gate before changes, and the cost cap applied to every provider.
4. **Worker** moved off the web process (a Render background worker or a paid plan), so long runs survive.
5. **Deterministic pipelines over free-roaming agents** for reading and extraction, as Deep research already learned. Keep tool-using agents for search, where judgement matters.

---

## 10. Prioritised Improvement Roadmap

Each phase ends with the full test suite, the web build and browser tests passing. P1 onward also needs the benchmark recorded.

| Phase | Goal | Items | Depends on |
|---|---|---|---|
| **P0 — Safeguards and operations** (small, independent fixes) | Core rule and production safety hold | CR-01, CR-02, CR-03 (minimum), CR-04, RA-06 (disclosure), SR-01, SR-02, SR-03, SR-04, UX-07, `CLAUDE.md` refresh (layout and pyflakes command still name removed Streamlit files) | D-01 for the RA-06 option |
| **P1 — Measure, then improve the research agent** | Research quality is measured and improves | RA-07 (benchmark first), AI-01/RA-03 (model policy, schema checks on Gemini), RA-02 (plan-driven, depth-driven), RA-04 (deeper judgement and reading), RA-11/AI-05 (memory of approved and rejected items), AI-02/AI-04 (prompt domain and injection rules), AI-03 (hard time limit), CR-03 (full), RA-08 (brief status and refresh) | D-07 |
| **P2 — Source breadth** | Reach primary, regional and archival material | RA-01 (provider interface, adapters, source tiers), MM-04 (editable registry), RA-10 (multilingual meaning search, spelling variants), UX-01 (manual source search and quote-from-passage) | D-03, D-04 |
| **P3 — Understanding and connections** | Journey from evidence to insight | MM-05 (entities, claim links, timeline), RA-05 (corroboration and coverage), MM-03 (places on entities; map view), UX-02 (journey hand-offs: Discovery idea → session; upload → Reader; approved quotes → Analyst; verified claims → Idea Lab), CR-06 (claims grouped by status), CR-05/CR-07 | P2 for best results |
| **P4 — Extended modules** | Decide and design | MM-01 Cultural Intelligence, MM-02 Video Intelligence (transcripts with timestamp locators), Idea Lab ↔ Projects, PDF/DOCX export (CF-11), OCR (CF-12) | D-06 |
| **Alongside** | Reliability | SR-05 (read permissions, per-project access, D-05), SR-06, SR-07, SR-08, SR-09, SR-10, SR-11, SR-12 (worker move), SR-13, UX-03–06, UX-08 | — |

**Decisions needed from you before the affected work starts:**
- **D-01:** Deep research sources: keep automatic acceptance with clear disclosure, or pause for a person to approve the shortlist?
- **D-02:** Idea Lab: keep offering disputed claims (labelled, never as fact), or verified claims only, as `CLAUDE.md` says?
- **D-03:** a paid web-search provider and monthly budget? Queries would go to an outside service.
- **D-04:** approve sending a team email address to Crossref and Unpaywall (better limits and coverage)?
- **D-05:** is per-project or per-session privacy needed now?
- **D-06:** are Cultural Intelligence, Video Intelligence and Geographic Research in scope? Which document is the spec of record for them?
- **D-07:** AI spend: move planning and agent tool use off the "lite" model?
- **D-08:** a Render paid plan or separate worker for long runs?

---

## 11. Testing and Acceptance Plan

**For every change:**
- `pyflakes` on all Python folders and the offline `pytest` suite.
- Web lint, type check, build and Playwright browser tests.
- PostgreSQL suite in CI once SR-04 is done.
- New behaviour comes with new tests, using the existing fakes and the scripted model; no live calls in tests.

**Regression tests to add in P0–P1** (each fails today):
1. A contradicting link on a supported claim resets its status (CR-01).
2. A "Not found…, but [fact]" sentence is removed in the Copilot and the brief (CR-02).
3. A one-word or one-character Analyst basis is refused (CR-03).
4. A forged import-claims payload is refused (CR-04).
5. Logging is set up, and a secret in a log line is masked (SR-01).
6. Every PostgreSQL table has row-level security (SR-02, in CI against Postgres).
7. Production refuses `FILE_STORAGE=local` (SR-03).
8. The cost cap counts backup-provider calls (SR-07).
9. A run stops at its time limit even mid-call (AI-03).
10. Ideation refuses mixed or disputed-only citations for factual labels (CR-05).
11. The real Pydantic schemas serialise for the Gemini endpoint (AI-01).

**Research quality benchmark (RA-07)**, run deliberately because it costs money, never in CI:

| Metric | Definition | Target (to confirm after baseline) |
|---|---|---|
| Source relevance | Share of proposed sources a person judges relevant | ≥ 70% |
| Sub-question coverage | Sub-questions with ≥1 relevant source | ≥ 80% |
| Authority mix | Share of relevant sources that are primary or scholarly (tiers 1–2) | Rising from baseline (P2) |
| Quote yield | Verbatim quotes kept per run | ≥ 6 when full texts exist |
| Citation validity | Brief and Copilot sentences whose citations exist and support them | 100% exist; ≥ 90% judged supporting |
| Uncited factual sentences | Shown sentences with no valid citation | 0 |
| Conflict recall | Known disagreements in the benchmark that the brief reports | ≥ 70% |
| Time to brief | Start to finished brief | ≤ 10 minutes |
| Cost per run | Recorded AI cost | Within budget D-07 |

**Phase acceptance:**
- **P0:** all P0 tests pass; logs in Render show JSON with masked secrets; row-level security confirmed on every table in Supabase; uploads survive a redeploy.
- **P1:** baseline and post-change benchmark recorded in `eval_runs`; relevance and coverage at target, or the gap explained.
- **P2:** each new provider has offline tests with recorded responses and a terms-of-use note in the registry; tiers shown in the UI; benchmark authority mix improves.
- **P3:** entity and timeline features covered by service, API and browser tests; the journey from question to idea can be completed with no retyping.
