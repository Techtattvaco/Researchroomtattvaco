# Task Tracker

A task is complete only when its acceptance criteria are met and the relevant tests pass.

Status values: **Complete**, **Partial**, **In progress**, **Not started**, **Blocked**

> Milestones 1–10 were built as a Streamlit app, which was retired in 0.18.0 (git tag `streamlit-final`). Where a row below cites a Streamlit page test (`test_app_smoke.py`, `test_*_ui.py`, `test_components.py`, `test_status.py`, `test_demo.py`), that test was removed with the app; the same rules are now covered by the service and API tests and the browser tests in `web/e2e/`. The AI-native rebuild is tracked in its own section below.

## Milestone 1 — Foundation

| ID | Task | Priority | Status | Acceptance criteria | Verified by |
|---|---|---|---|---|---|
| M1-01 | Python project setup (3.11 venv, requirements, .gitignore) | Critical | Complete | Clean install from `requirements.txt` | Fresh venv install |
| M1-02 | Environment configuration | Critical | Complete | All settings come from env or `.env`; invalid values rejected; secrets never shown | `tests/unit/test_config.py` |
| M1-03 | Streamlit app and navigation | Critical | Complete | App starts; all eight pages reachable from grouped sidebar | `test_app_smoke.py`; headless browser run |
| M1-04 | Dark theme and reusable UI components | High | Complete | Palette from spec §06; no styling duplicated in pages; status never shown by colour alone | Visual check of screenshots |
| M1-05 | SQLAlchemy setup and SQLite connection | Critical | Complete | Connects; foreign keys enforced; failures raise `DatabaseError` | `test_database.py` |
| M1-06 | Core data model (spec §04) | Critical | Complete | All 21 tables; constraints enforce controlled vocabularies | `test_database.py` |
| M1-07 | Initial Alembic migration | Critical | Complete | Upgrade and downgrade work; no drift from models; PostgreSQL DDL renders | `test_migrations.py` |
| M1-08 | Basic dashboard | High | Complete | Real counts only; empty and setup-error states | `test_workspace_service.py`, `test_app_smoke.py` |
| M1-09 | Basic tests | High | Complete | Suite passes | 40 passed |
| M1-10 | Documentation and changelog | Medium | Complete | README, CHANGELOG, tracker and review | — |

## Milestone 2 — Complete UI Foundation

| ID | Task | Priority | Status | Acceptance criteria | Verified by |
|---|---|---|---|---|---|
| M2-01 | Layouts for all eight pages | Critical | Complete | Each page reflects its spec workflow; renders with and without data | `test_app_smoke.py`; 16 browser screenshots |
| M2-02 | Reusable components (spec §06.5) | Critical | Complete | Cards, source/citation, claim/evidence, stepper, score, legend; all text escaped | `test_components.py` |
| M2-03 | Status labels for every vocabulary | High | Complete | Every enum value has a text label; never colour alone | `test_status.py` |
| M2-04 | Empty states | High | Complete | Every list has an empty state; filters have a separate "no matches" state | Smoke tests; screenshots |
| M2-05 | Loading states | High | Complete | Every data call goes through `load()` with a spinner | Code review of pages |
| M2-06 | Error states | High | Complete | Unreachable or unmigrated DB, missing driver and load failures show actionable errors | `test_database.py`, smoke tests |
| M2-07 | Read-only data access for pages | High | Complete | Pages use services and view models only; no ORM objects in pages | `test_library_service.py` |
| M2-08 | Labelled demo content | Medium | Complete | Off by default; stamped; bannered; not stored or counted; off in production; no factual claims | `test_demo.py`, smoke tests |
| M2-09 | Honest unavailable controls | High | Complete | Unbuilt actions disabled with a milestone note | `test_unbuilt_actions_are_disabled` |
| M2-10 | Documentation | Medium | Complete | CHANGELOG, tracker, review | — |

## Milestone 3 — OpenAI Integration

| ID | Task | Priority | Status | Acceptance criteria | Verified by |
|---|---|---|---|---|---|
| M3-01 | Reusable OpenAI client behind a provider-neutral interface | Critical | Complete | Services depend on `LLMClient`; the vendor SDK is isolated in `integrations/` | `test_openai_client.py`, `test_llm_service.py` |
| M3-02 | Configuration management | Critical | Complete | Key, model, timeout, retries and prices come from env; invalid values rejected; key never displayed | `test_config.py`, smoke test |
| M3-03 | Prompt templates with version tracking | High | Complete | Name, version and content hash; a change without a version bump fails tests; version logged per call | `test_prompts.py` |
| M3-04 | Structured outputs | Critical | Complete | Strict JSON schema; validated pydantic output or an error, never unvalidated text | `test_openai_client.py` |
| M3-05 | Error handling | Critical | Complete | Auth, rate limit, server, connection, bad request, refusal, truncation and schema mismatch each map to a typed error with a safe user message | `test_openai_client.py` |
| M3-06 | Retry policy | High | Complete | Retries 5xx and 429 up to the configured limit; does not retry 401 | `test_openai_client.py` (counts requests) |
| M3-07 | Usage logging (tokens, cost, latency, prompt version) | High | Complete | One row per call, including failures; cost only from configured prices | `test_llm_service.py`, migration `0002` |
| M3-08 | Settings: AI status, connection test, usage | Medium | Complete | Test button disabled until configured; end-to-end path from click to log to UI | `test_app_smoke.py` (fake provider) |
| M3-09 | Live API verification | High | Complete | One successful Settings → Test connection against a live provider | Groq `openai/gpt-oss-120b`, 2026-11-27: valid output, logged |
| M3-11 | Groq as a configurable provider (user request) | High | Complete | `AI_PROVIDER=groq` uses Groq's endpoint, key and model; no key crosses providers | `test_config.py`, `test_openai_client.py`, `test_llm_service.py`, live check |
| M3-12 | Google AI Studio as a configurable provider (user request: Groq's per-minute limit during testing) | High | Complete | `AI_PROVIDER=google` uses Google's key and model through Chat Completions; agents, structured output and streaming work; budget and logging unchanged | `test_chat_client.py`, `test_config.py`, `test_llm_service.py`, live check 2026-12-03 (`gemini-flash-lite-latest`: plan 5/5, Copilot 8/8, Scout completed) |
| M3-13 | Automatic fallback between AI providers (user request: Google first, then Groq) | High | Complete | Rate-limit and outage failures repeat the call on the backup; other failures never switch; every attempt logged; agent runs can change provider mid-run | `test_llm_fallback.py`, `test_chat_client.py`, `test_openai_client.py`, `test_config.py`, live check 2026-12-03 (Google → Groq → Google Scout run completed) |
| M3-10 | Documentation | Medium | Complete | CHANGELOG, tracker, review, README | — |

## Milestone 4 — Research Engine

| ID | Task | Priority | Status | Acceptance criteria | Verified by |
|---|---|---|---|---|---|
| M4-01 | Research session persistence | Critical | Complete | Form validates and saves; sessions reopen from selector or URL | `test_research_service.py`, smoke tests, browser E2E |
| M4-02 | Project creation | High | Complete | Projects page creates projects; research can be linked to one | `test_research_service.py`, smoke test |
| M4-03 | Research planner | Critical | Complete | Structured plan stored as an AI-generated, unreviewed, versioned record linked to its usage log; accept and reject work | `test_research_service.py`, live E2E |
| M4-04 | Planner integrity guard | High | Complete | Citation-like content is flagged to the reviewer, not hidden | `test_research_inputs.py`, `test_research_service.py` |
| M4-05 | Source provider interface | Critical | Complete | Common interface; only tested capabilities declared; retries and backoff | `test_openalex.py` |
| M4-06 | OpenAlex search (terms verified first) | Critical | Complete | Access, licence and limits verified 2026-11-27; results normalised; no personal data sent | `test_openalex.py`, live E2E |
| M4-07 | Source normalisation and registration | Critical | Complete | Provenance recorded; `metadata_available` and `unclassified`; duplicates by ID and DOI; audit entries | `test_source_service.py` |
| M4-08 | Source registry seed | Medium | Complete | OpenAlex entry with terms, tested capabilities and check date; shown in Settings | `test_source_service.py` |
| M4-09 | Planner evaluation harness (CF-07) | High | Complete | Versioned dataset; live checks; excluded from the default run | `pytest -m live`: 5/5 passed |
| M4-10 | Documentation | Medium | Complete | CHANGELOG, tracker, review, README | — |

## Milestone 5 — Evidence Centre

| ID | Task | Priority | Status | Acceptance criteria | Verified by |
|---|---|---|---|---|---|
| M5-01 | Source classification and access status | High | Complete | Type and access editable with a required reason; audited | `test_evidence_service.py`, `test_evidence_ui.py`, browser E2E |
| M5-02 | Evidence capture with exact locators | Critical | Complete | Locator required; short excerpts only; registered sources only | `test_evidence_service.py`, UI test, E2E |
| M5-03 | Claim creation (manual) | Critical | Complete | Validated; audited | Tests, UI |
| M5-04 | AI claim extraction | High | Complete | Verbatim-basis check; unfounded candidates not pre-selected; imported as AI-extracted and pending review | `test_ai_assist_and_audit.py`, live eval 3/3, E2E |
| M5-05 | Claim–evidence relationships and citations | Critical | Complete | Four relationship types; contradiction note required; citations from recorded metadata only | Tests, E2E |
| M5-06 | Verification statuses with rules | Critical | Complete | Supported needs located support and no contradiction; disputed needs both sides; rationale for confidence | `test_evidence_service.py` (8 rule tests), UI test |
| M5-07 | Citation audit (existence and correctness) | Critical | Complete | Spec §11.2 critical failures; warnings; AI disagreement noted | `test_ai_assist_and_audit.py`, E2E |
| M5-08 | AI second opinion on support | Medium | Complete | Advisory; never changes data; stored with model and prompt | Tests, live eval 4/4, E2E |
| M5-09 | Contradiction tracking | High | Complete | Both accounts preserved; point of disagreement recorded | Tests, UI |
| M5-10 | Markdown dossier v1 (MVP acceptance 8–10) | High | Complete | Deterministic; verified, disputed and unverified separated; versioned; downloadable | `test_ai_assist_and_audit.py`, UI test, E2E |
| M5-11 | Documentation | Medium | Complete | CHANGELOG, tracker, review, README | — |

## Milestone 6 — Document Intelligence

| ID | Task | Priority | Status | Acceptance criteria | Verified by |
|---|---|---|---|---|---|
| M6-01 | PDF extraction | Critical | Complete | Text per page; printed page labels; chunks ≤ 1,200 characters within one page | `test_extract.py`, browser E2E |
| M6-02 | DOCX extraction | High | Complete | Headings as sections; paragraph-numbered locators | `test_extract.py`, `test_document_service.py` |
| M6-03 | Document metadata and secure storage | Critical | Complete | Type by content; size limit; stored by hash (mode 600); duplicates detected; display name sanitised | `test_document_service.py`, E2E |
| M6-04 | Honest failure handling | High | Complete | Scanned, encrypted, damaged and oversized files are recorded as failed with a reason; the source is not upgraded | `test_extract.py`, `test_document_service.py`, UI test |
| M6-05 | Chunking | Critical | Complete | Sentence-aware splitting; correct paragraph ranges | `test_extract.py` |
| M6-06 | Source locators | Critical | Complete | Evidence locator comes from the passage (page label + PDF page, or section + ¶) | `test_document_service.py`, E2E |
| M6-07 | Document-to-evidence relationship | Critical | Complete | Evidence links to its passage; excerpt must be verbatim from it | `test_document_service.py`, UI tests |
| M6-08 | Passage browsing and search | High | Complete | Multi-term, wildcard-safe search; safe highlighting | Tests, E2E |
| M6-09 | Documentation | Medium | Complete | CHANGELOG, tracker, review, README | — |

## Milestone 7 — Knowledge Library

| ID | Task | Priority | Status | Acceptance criteria | Verified by |
|---|---|---|---|---|---|
| M7-01 | Saved dossiers library | High | Complete | Open any version, download it, see changes since the previous version | `test_library_m7.py`, `test_library_ui.py`, browser |
| M7-02 | Search | Critical | Complete | Seven content types; every word must match; injection- and wildcard-safe; snippets and context | `test_library_m7.py` (4 search tests), UI test, browser |
| M7-03 | Filters | High | Complete | Project, research, type, claim status, access status | `test_library_m7.py`, UI test |
| M7-04 | Source and claim browsing | High | Complete | Browse with empty query plus filters; badges per result | Tests, browser |
| M7-05 | Project organisation | High | Complete | Detail view; status; add or remove research; audited | `test_library_m7.py`, UI test |
| M7-06 | Claim corrections (CF-10) | High | Complete | Edit resets reviewed claims; unlink refused if it breaks status; evidence kept; audited | `test_library_m7.py`, UI test |
| M7-07 | Source dependencies (CF-01) | High | Complete | Shared origins recorded; transitive groups; audit warns on non-independent support | `test_library_m7.py`, UI test |
| M7-08 | Source-quality assessment (CF-02) | Medium | Complete | Spec weights, ranges enforced, rationale, history | `test_library_m7.py`, UI test |
| M7-09 | Documentation | Medium | Complete | CHANGELOG, tracker, review, README | — |

## Milestone 8 — Creative Intelligence

| ID | Task | Priority | Status | Acceptance criteria | Verified by |
|---|---|---|---|---|---|
| M8-01 | Idea generation from verified research | Critical | Complete | Only supported and disputed claims offered; refused without a supported claim; several distinct directions | `test_idea_service.py`, live eval, browser E2E |
| M8-02 | Fact and speculation labels | Critical | Complete | Every element labelled; displayed labels re-checked against current claim statuses; downgrades explained | `test_idea_service.py` (guards, re-check), UI test, live eval |
| M8-03 | Evidence-linked concepts | High | Complete | `idea_claims` for referenced claims; unknown ids removed and flagged | `test_idea_service.py` |
| M8-04 | Cinematic opportunity scoring | High | Complete | Spec weights; clamped; total computed in code; bands; "editorial aid" label | `test_idea_service.py`, live eval |
| M8-05 | Format suitability | High | Complete | All seven formats, enforced by schema | Live eval (7/7 formats), tests |
| M8-06 | Editorial decisions | Medium | Complete | Status and note; audited | `test_idea_service.py`, UI test, E2E |
| M8-07 | Dossier creative directions | High | Complete | Shortlisted only; "not historical record" banner; grouped by checked label | `test_idea_service.py`, E2E |
| M8-08 | Live evaluation (hard checks and quality tolerances) | High | Complete | v5 passed 3/3 runs, 0 mislabels | `pytest -m live` |
| M8-09 | Documentation | Medium | Complete | CHANGELOG, tracker, review, README | — |

## Milestone 9 — Projects and Collaboration (Access Control)

| ID | Task | Priority | Status | Acceptance criteria | Verified by |
|---|---|---|---|---|---|
| M9-01 | User roles (owner, admin, editor, researcher, viewer) | Critical | Complete | Ranked roles; permission matrix | `test_access.py` (matrix) |
| M9-02 | Admin-assigned access (user decision) | Critical | Complete | Admins add people and assign roles; only owners manage admins and owners; owner safety | `test_access.py`, browser |
| M9-03 | Authorization in the service layer | Critical | Complete | 27 guarded writes; deny by default; registry test | `test_access.py` |
| M9-04 | Editorial separation of duties | High | Complete | Verification, plan review, shortlisting and dossier saving need the editor role | `test_access.py` |
| M9-05 | Sign-in boundary (local and OIDC) | Critical | Complete | Local for development; OIDC via `st.login`; access only if granted; bootstrap owner; production requires OIDC | `test_access.py`; live Google sign-in 2026-12-01 |
| M9-06 | Audit trail with actor | High | Complete | Actor recorded automatically; viewer for admins with filters | `test_access.py`, browser |
| M9-07 | Role-aware interface | Medium | Complete | Identity in sidebar; disabled actions explained; refusals shown, not crashed | UI tests, browser |
| M9-08 | Research sharing | Medium | Partial | All members see shared research; per-research privacy deferred (CF-15) | — |
| M9-09 | Documentation | Medium | Complete | CHANGELOG, tracker, review, README (OIDC setup) | — |

## Milestone 10 — Production Readiness

| ID | Task | Priority | Status | Acceptance criteria | Verified by |
|---|---|---|---|---|---|
| M10-01 | PostgreSQL deployment | Critical | Complete | Migrations up, down and up on a live server; no drift; full suite on PostgreSQL | PostgreSQL 16 in Docker: 370 pass, 2 skipped (no `pg_dump` on host) |
| M10-02 | Data migration from SQLite | Critical | Complete | Spec §03.6 steps 1–10; counts and checksums; integrity; sequences; refusals | `test_data_migration.py`; real run (26/26 tables) |
| M10-03 | Security review | Critical | Complete | `pip-audit`, `bandit`, `pyflakes`, HTML and secrets review; findings fixed | `docs/SECURITY_REVIEW.md` |
| M10-04 | Backups | Critical | Complete | Create, verify, retention; SQLite and PostgreSQL; restore round trip | `test_ops.py`; PostgreSQL restore checksums; in-container backup |
| M10-05 | Logging | High | Complete | Secret redaction; JSON option | `test_ops.py` |
| M10-06 | Performance review | High | Complete | Measured; trigram indexes; plan confirms index use | 630 ms → 8.5 ms at 50k passages |
| M10-07 | Deployment documentation and image | High | Complete | `DEPLOYMENT.md`; Dockerfile verified; pre-flight check | Container run against PostgreSQL |
| M10-08 | AI spend cap (CF-09) | High | Complete | Daily token and cost caps checked before calls | `test_llm_service.py` |
| M10-09 | Document deletion and retention (CF-14) | Medium | Complete | Editor-only; evidence kept; shared file safe; audited | `test_document_service.py` |
| M10-10 | Dependency lock (CF-06) | Medium | Complete | `requirements.lock` with the tested versions | — |
| M10-11 | Documentation | Medium | Complete | CHANGELOG, tracker, review, README | — |

## AI-native rebuild (phases 0–6)

Plan: the same rules, a new web app, and AI agents that propose while people decide. Each phase has its own report in `docs/AI_NATIVE_PHASE_<n>.md`.

| Phase | Scope | Status | Verified by |
|---|---|---|---|
| 0 | HTTP API (`/api/v1`), agent runtime with limits in code, Scout agent, proposals that only a person can approve | Complete | `test_api.py`, `test_agents.py` |
| 1 | Next.js web app, Supabase (Google) sign-in, live agent progress, one-click Run research; Vercel and Render deployment | Complete, live | `web/e2e/studio.spec.ts`; live API health |
| 2 | Copilot: cited answers about a session, checked against recorded material before they are shown | Complete, live | `web/e2e/copilot.spec.ts`, `test_copilot.py` |
| 3 | Documents in the web app; Reader (quotes passages) and Analyst (proposes claims and contradictions) agents; Supabase Storage option | Complete, live | `web/e2e/evidence.spec.ts`, `test_reader.py`, `test_analyst.py`, `test_api_documents.py`, `test_file_store.py` |
| 4 | Durable background worker and nightly Discovery agent | Complete, live | `web/e2e/discovery.spec.ts`, `test_discovery.py`, `test_jobs.py` |
| 5 | Writer and Ideation agents; every Streamlit page moved to the web app | Complete, live | `web/e2e/workspace.spec.ts`, `web/e2e/evidence-manage.spec.ts`, `test_writer.py`, `test_ideation.py`, `test_api_workspace.py`, `test_api_evidence.py` |
| 5 (step 6) | Retire Streamlit: remove the "Classic app" link and the Streamlit code; switch off Streamlit Community Cloud | Complete in code (0.18.0); switching off the Streamlit Cloud app is an owner action | Full suite passes without Streamlit installed |
| 6 | Search by meaning (pgvector), agent quality tracking, cost dashboard, CI checks on every pull request | Complete, live (search by meaning needs `EMBEDDINGS_PROVIDER=supabase` to switch on) | `web/e2e/insights.spec.ts`, `test_search_meaning.py` |
| After 6 | Automatic open-access full texts: a registered source's free copy is found, downloaded safely and attached as a document | Complete, live | `test_fulltext.py`, `web/e2e/studio.spec.ts` |
| After 6 | Deep research: one click from question to a cited research brief (plan, open-access sources, full texts, exact quotes, brief where every sentence cites a quote) | Complete, merged (PR #10) | `test_deep_research.py`, `web/e2e/deep-research.spec.ts`; one live run (6 quotes, 15 cited sentences) |

## Product audit and alignment review (2026-12-04)

Full review: `docs/PRODUCT_AUDIT.md`. Sign-off (`PRODUCT_AUDIT.md` §C9.1): AP-1 approved and AP-2 (P0 build) authorised on 2026-12-04. AP-3 to AP-9 are still awaiting approval.
- **Part C (version 3.3, current proposal):** architecture, stage contracts, data model, governance rules, evaluation, migrations, roadmap, blockers and readiness verdict.
- **Part A:** vision alignment, research method and India-first sources.
- **Part B:** verified code findings.

| ID | Task | Phase | Status | Acceptance criteria |
|---|---|---|---|---|
| CR-01 | A contradicting link added to a supported claim returns it to review | P0 | Built on branch `p0-batch-1`; awaiting review (T3) | Test: claim no longer supported; dossier lists it outside "verified" |
| CR-02 | "Not found…" sentences can't carry uncited facts (Copilot and brief) | P0 | Built on branch `p0-batch-1`; awaiting review (T4) | Bypass sentence removed in both; legitimate gap kept |
| CR-03 | Minimum Analyst basis length; basis shown in review | P0 | Built on branch `p0-batch-1`; awaiting review (T5; the basis was already shown) | One-word basis refused |
| CR-04 | AI claim import checked in the service, by stored suggestion | P0 | Built on branch `p0-batch-2`; awaiting review. Migration not applied to Supabase (T6, migration 0018) | Forged payload refused |
| RA-06 | Deep research source acceptance per D-01 (disclose, or pause for approval) | P0 | Not started | No undisclosed automatic acceptance |
| SR-01 | Logging set up (redaction, JSON) | P0 | Built on branch `p0-batch-1`; awaiting review (T2) | Secret in a log line is masked |
| SR-02 | Row-level security on every table, by migration, checked by `ops.check` | P0 | Not started | Check passes on Supabase and a fresh database |
| SR-03 | `FILE_STORAGE`, `SUPABASE_SECRET_KEY`, `API_CORS_ORIGINS` declared; production refuses local storage | P0 | Not started | Uploads survive a redeploy |
| SR-04 | PostgreSQL test job in CI | P0 | Built on branch `p0-batch-1`; awaiting review (T1); first CI run pending | CI runs the suite on Postgres |
| SR-14 | Every job transaction fenced by a locked lease check; attempt history | P0 | Built on branch `p0-batch-2`; awaiting review. Migration not applied to Supabase (T7, migration 0019). Tool-call writes by agents are fenced from P1 | A stale worker can't overwrite a job; lease-loss tests (§C2.3) pass |
| SR-07, SR-11, D-28, D-32 | Cost cap counts every provider; upload limit before parsing; per-person rate limits and budget share; budget reservations | P0 | SR-11 built on branch `p0-batch-2` (T9); SR-07 (T10), D-32 budget share and reservations (T11) and D-28 rate limits (T12) built on branch `p0-batch-3`; all awaiting review | Tests for each; concurrent budget tests (§C8.2) pass |
| P1 | Foundations: separate worker, fingerprints and resumable pipeline steps, model policy, gold set and baseline, source class and registry, entity model and resolver, pipeline stages S1–S9 | P1 | Not started | `PRODUCT_AUDIT.md` §C8: baseline recorded; fault-injection resume test passes |
| P2 | Feasibility spikes, India-first sources wave 1, OCR, original-language evidence and translations, stages S10–S14 and S17, rules R2, R3, R5 | P2 | Not started | Benchmark P2 targets (§A6, §C6) |
| P3 | Geographic Research, timeline and connections, Cultural Intelligence v1, access tasks and field research, journey hand-offs | P3 | Not started | Question-to-idea journey without retyping |
| P4 | Video Intelligence, media evidence, film, music and newspaper sources, rights and clearance, Cultural Intelligence v2 | P4 | Not started | Video quotes verified by timestamp |

**P0 execution plan:** tasks T1–T16 in `PRODUCT_AUDIT.md` §C8.3. On 2026-12-04 the product owner approved AP-1, authorised AP-2 and accepted the recommendations for D-01, D-28 and D-32. U-03, U-07, U-08 and U-10 are not cleared, so nothing may be **deployed** yet.

Open decisions: D-01 to D-32 (except D-06, settled: Cultural, Video and Geographic are in scope). Each has an owner role and a recommendation in `PRODUCT_AUDIT.md` §C9.2. P0 build needs D-01, D-28 and D-32 decided; P0 **deployment** also needs blockers U-03 (Render settings), U-07 (database role), U-08 (backups) and U-10 (restore rehearsal) cleared, each with a required action in §C9.3. The P0 estimate is provisional.

Release boundaries (hard gates, `PRODUCT_AUDIT.md` §C8.1):
- **B-1:** P0 row-level security is not application privacy.
- **B-2:** no private projects or external collaborators before P1 visibility (and D-05).
- **B-3:** no restricted community capture before P3 governance and the canary test.

## Original milestones

| Milestone | Scope | Status |
|---|---|---|
| 2 | Complete UI foundation | Complete |
| 3 | AI integration: OpenAI and Groq | Complete, verified live on Groq |
| 4 | Research engine | Complete, verified live (Groq and OpenAlex) |
| 5 | Evidence Centre and Markdown dossier v1 | Complete, verified live |
| 6 | Document intelligence | Complete, verified in browser |
| 7 | Knowledge Library | Complete |
| 8 | Creative intelligence: scoring, ideation, fact and speculation labels | Complete (M8-01 to M8-09); the Ideation agent was added in AI-native Phase 5 |
| 9 | Projects and collaboration | Complete, except per-research privacy (CF-15) and real-provider sign-in check |
| 10 | Production readiness | Complete (release candidate 0.10.0) |

## Open items carried forward

| ID | Item | Target |
|---|---|---|
| ~~CF-01~~ | ~~Source dependency tracking~~. Done in Milestone 7 | — |
| ~~CF-02~~ | ~~Source quality score~~. Done in Milestone 7 | — |
| ~~CF-03~~ | ~~AI usage and prompt-version log table~~. Done in Milestone 3 (`ai_usage_logs`) | Milestone 3 |
| ~~CF-07~~ | ~~Evaluation harness~~. Done in Milestone 4 for the planner; extend it to every new prompt | Ongoing |
| CF-08 | Crossref provider: deferred because its higher-limit (polite) access requires sending an email address, which needs the user's approval | When approved |
| ~~CF-09~~ | ~~Daily AI spend cap~~. Done in Milestone 10 | — |
| ~~CF-10~~ | ~~Editing claim text and unlinking evidence~~. Done in Milestone 7 | — |
| CF-11 | PDF and DOCX dossier export (spec §09.5) | Later |
| CF-12 | OCR for scanned PDFs (no text layer); currently recorded as a failed extraction | Later |
| CF-13 | Run extraction in an isolated background worker (synchronous today, capped; recommended for untrusted or heavy uploads) | Post-1.0 |
| ~~CF-14~~ | ~~Document deletion and retention~~. Done in Milestone 10 | — |
| CF-15 | Per-research privacy (private research visible only to its creator and admins) | When needed |
| ~~CF-16~~ | ~~Verify OIDC sign-in with a real provider~~. Verified 2026-12-01 with Google: bootstrap owner signed in; team member added | — |
| CF-04 | Dossier version metadata: source and evidence change sets (spec §09.6) | Milestone 7 |
| CF-05 | Registry fields from §08.5 missing from the §04 table (API availability, rate limits, licensing). Currently recorded in `terms_notes` text; structured columns still open | Milestone 7 |
| ~~CF-06~~ | ~~Dependency lock file~~. Done in Milestone 10 (`requirements.lock`) | — |

## Release 1.0 checklist

| Item | Status |
|---|---|
| All ten milestones complete | Done |
| AI-native phases 0–6 merged and deployed | Done, 2026-12-03 |
| Switch off the Streamlit Community Cloud app | **Open:** owner action |
| Vercel: set `NEXT_PUBLIC_API_URL`; Render: set `API_CORS_ORIGINS` to the Vercel address; Supabase: add the Vercel address to the Auth URL configuration | **Open:** owner action |
| Production database (Supabase PostgreSQL 17) set up and data migrated | Done, 2026-12-01 |
| Full suite on SQLite and PostgreSQL | Done |
| Security review | Done (`docs/SECURITY_REVIEW.md`) |
| Verify OIDC sign-in with the team's identity provider (CF-16) | Done: Google, 2026-12-01 |
| Rotate the Groq API key shared during development | **Open:** owner action |
| Set `AI_DAILY_TOKEN_LIMIT` in production | Done: 2,000,000 tokens a day in `render.yaml` |
| First commit to version control | Done |
