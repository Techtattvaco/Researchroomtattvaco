# Research Room — Product Alignment Review and Codebase Audit

**Version 3.3 · 2026-12-04 · for sign-off.** No application code, migrations, production settings or data were changed for this review.

- **Part C (version 3.3, the current proposal; change log in §C0):** final architecture, stage contracts, data and entity model, governance rules, integration map, evaluation spec, migration plan, roadmap and approval register.
- **Part A (version 2):** measures Research Room against the full intended product: an AI-powered **cultural intelligence, research discovery, evidence management, knowledge and cinematic story-development platform**.
- **Part B (version 1):** the codebase audit. It holds the verified findings (file and line) that Parts A and C refer to by ID, for example `RA-01` or `CR-02`.

**Labels used throughout:**

| Label | Meaning |
|---|---|
| **Current** | Exists in the code on `main` (`c3e2f68`) and works end to end. A screen existing isn't enough. |
| **Partial** | Exists but incomplete, shallow or with verified defects. |
| **Planned** | Recorded in the repo's own tracker or phase docs (for example CF-12 OCR), but not built. |
| **Missing** | Required by the intended product; neither built nor planned in the repo. |
| **Proposed** | A change this review recommends: new architecture, schema or process. Needs approval. |
| Verified / Suspected / Unknown | How certain a *finding* is (see Part B, §B1 onward). |

**Reference documents:**

| Document | Status here |
|---|---|
| Research Room's own record: README, `CLAUDE.md`, `docs/AI_NATIVE_PHASE_0–6.md`, `docs/TASK_TRACKER.md` | The **approved architecture** (§A5) |
| TattvaCo *AI Agent Intelligence, Research & Source Governance Specification* (AG-004 Research Agent; source hierarchy; Tier 1–3) | **Reference standard** for research method and sources. Written for the sibling Tattava Copilot product; proposed for adoption as Research Room's research standard (decision D-16) |
| TattvaCo V2 PRD and V2 AI Product Spec (Nov 2026) | Reviewed. They describe the **V2 Visual & Creative Development Copilot**, a different product, and don't specify Research Room |
| The spec the code cites ("spec §04", "§09.5" …) | **Not found** in the repo or Downloads (U-01) |

---

# Part C — Final Architecture and Implementation Readiness (version 3.3, for sign-off)

**Scope:** an architecture and planning review only. No application code, migrations, production settings or data were changed. Every acceptance criterion below is a *proposed* test; none has been written or run.

**Relationship to the other parts:**
- Part C is the current proposal. It replaces §A5.4, §A7 and §A8, and refines §A6 (process in §C6; the targets stay in §A6).
- §A1–§A4 (vision, method, sources, capabilities) and Part B (verified code findings) still apply.

**Stack:** Next.js, FastAPI and Supabase (Postgres, Auth, Storage, pgvector) stay. The only infrastructure addition is a separate worker process running the same code (§C1.3, decision D-08). Its technical reason: retrieval, OCR, transcription and long runs can't run reliably inside a free-plan web process that sleeps (SR-12).

## C0. Change log

### Version 3.3

Micro-corrections and sign-off. Architecture, scope and roadmap unchanged.

| # | Change | Sections |
|---|---|---|
| 1 | **Consent scope:** `consent_scope` is now a controlled field whose values are the six permissions, including `creative_use`. Each value is granted separately: consent to AI processing never implies creative use | §C4.6 |
| 2 | **Publication fails closed:**<br>- `usage_scope` is now an ordered scale;<br>- explicit lists of rights values that allow publication and commercial use;<br>- **unknown rights deny both**.<br>Version 3.2 allowed publication with unknown rights, which failed open. | §C4.6 |
| 3 | **Worker fencing inside the transaction:** each domain transaction first locks and re-checks the job's lease, so a lease can't be taken over while a side effect commits. Expiry and loss before, during and after a transaction are each defined | §C2.1, §C2.3 |
| 4 | **Budget atomicity:** budget reservations under a database lock in P0 (recommended), with an explicit deferral condition (D-32). Overshoot without reservations is bounded and stated | §C8.2 |
| 5 | **Acceptance tests** added for creative-use consent, unknown rights, lease loss during side effects and concurrent budget checks | §C4.6, §C2.3, §C8.2 |
| 6 | **Approval register** split four ways: architecture approval, P0 authorisation, owner decisions (each with an owner role) and operational blockers (each with a required action) | §C9 |

### Version 3.2

Consistency and approval pass. Scope and roadmap unchanged.

| # | Change | Sections |
|---|---|---|
| 1 | **Citation classes:**<br>- R-draft may cite pending proposals (`P` ids), labelled "unreviewed — not evidence".<br>- R-final cites approved evidence (`E`) and claims (`C`) only.<br>- Typed references stop any downstream module from treating a proposal as evidence. | §C2.4, R, S16, §C5 |
| 2 | **Six permissions replace `effective_access`:**<br>- view, ai_processing, external_search, creative_use, publication and commercial_use, each evaluated separately.<br>- Deny-first evaluation, checked again at read time.<br>- Search filters stored conservatively; consent withdrawal takes effect immediately. | §C4.6, §C1.4, S4, S16, §C7.2 |
| 3 | **Evidence grade completed:**<br>- tier ranks (including project sources);<br>- eligibility decided per evidence item inside source groups;<br>- contradiction comparison rules;<br>- grade computed per viewer;<br>- 8 edge-case examples and tests. | §C4.4 |
| 4 | **Release boundaries as hard gates:**<br>- B-1: P0 row-level security is not application privacy.<br>- B-2: P1 visibility before private projects or external collaborators.<br>- B-3: P3 governance and the canary test before restricted community capture. | §C8.1 |
| 5 | **Daily AI budget share** is configurable, with an owner override and borrowing of unused capacity above a reserve. | §C8.2, D-28 |
| 6 | **P0 estimate** marked provisional. The Render settings, database role, backup and restore rehearsal are explicit P0 blockers. | §C8, §C9.3, §C9.5 |

### Version 3.1

| # | Change | Why | Sections |
|---|---|---|---|
| 1 | Four separate source fields with controlled values: `source_type` (existing, unchanged), `source_class`, `authority_role`, `source_tier` | Version 3 used "tier" for the existing `source_type`, mixing proximity, form and weight | §C4.1, §C7 |
| 2 | Run lifecycle split into three phases with review checkpoints. Readiness is defined three ways: *research complete*, *editorially ready*, *ready for creative development*. Story leads (S16) become a separate run, allowed only when creative-ready. Coverage and grade are recomputed after editorial decisions | Version 3 let S10–S16 run on unreviewed material, but evidence records exist only after approval, so S10 can't run before review | §C1.2, §C1.4, §C2.2, §C5 |
| 3 | Recovery: leases with expiry, fencing tokens on every job write, attempt history, step outputs stored before side effects, atomic gate transitions, per-session and per-person concurrency in the database | Version 3 relied on heartbeat and orphan recovery only. The current worker doesn't fence its final write (new finding **SR-14**) | §C2.1, §C2.3, §C7 |
| 4 | Fingerprints redesigned: conservative normalisation; exact-duplicate keys only; near-duplicates linked, never merged; **no uniqueness on claim text**; a capture-provenance table for repeated evidence; proposals keep full history (reopen = new linked proposal) | Version 3's claim-text uniqueness and all-status proposal uniqueness could merge different claims and block legitimate re-proposals | §C2.3, §C7 |
| 5 | Restricted-knowledge enforcement specified end to end: services, row-level security (accurate description), search, embeddings, AI prompts, agent timelines, stored snapshots, caches, jobs, outbound queries, modules, exports, withdrawal, plus a canary test | Version 3 stated rules without enforcement points. Row-level security has **no policies** and almost certainly doesn't apply to the API's own connection (new finding **SR-15**) | §C4.6 |
| 6 | Workspace-wide entities with scoped visibility: the identity is shared, names, locations, relations and links follow the visibility of their basis records, and private-project entities stay project-scoped until promoted | Version 3 made entities workspace-wide without saying how private evidence stays hidden | §C3.6 |
| 7 | Evidence grade as a deterministic algorithm with reason codes, worked examples and stated limits | Version 3 gave the thresholds only | §C4.4 |
| 8 | P0 extended: per-person rate limits, cost cap counting every provider (SR-07), upload limit before parsing (SR-11), production configuration refusals, job write fencing (SR-14), backup and rollback procedure | P0 review | §C8 |
| 9 | New decisions D-26 to D-29; blockers and remaining contradictions listed | — | §C9 |

**Corrections to versions 1–2, found while validating against the schema:**

| Earlier statement | Correction | Effect |
|---|---|---|
| "No source tier" | `sources.source_type` already holds primary, secondary, tertiary, community_oral or unclassified. It is editable with a reason (M5-01), but no rule uses it and there is no source *class* | Version 3.1 keeps `source_type` unchanged and adds class, role and tier beside it (§C4.1) |
| "Confidence: Missing" | `claims.confidence_level` (high, medium, low, unassessed) with a required rationale is set by editors. What's missing is a *computed* evidence grade | Confidence stays editorial; code adds a suggestion |
| "Access tasks: Missing" | A `research_tasks` table exists, unused by any service | Reuse it for access and field tasks |
| Duplicate protection | Unique keys exist for sources (provider, external_id), session links, documents (source, content hash), claim–evidence links, jobs (dedupe key) and embeddings. **None exist for evidence, claims or proposals.** Proposal dedupe checks only unreviewed proposals and is check-then-insert (`proposal_service.py:124-132`) | §C2.3 |

**New verified findings** (added to Part B §B5; no earlier finding changed):
- **SR-14:** a job's final status write isn't fenced. `_finish` doesn't check that this worker still holds the job (`agents/jobs.py:242-247`), so a slow worker can overwrite the "failed" status orphan recovery set (`jobs.py:283-309`). There is no attempt history: only an `attempts` counter.
- **SR-15:** row-level security is switched on with **zero policies** (no `CREATE POLICY` in any migration). Supabase's public roles are therefore denied everything, which is a useful backstop. But the API connects through `DATABASE_URL`, which is almost certainly the table owner (Suspected, U-07), and row-level security doesn't apply to the owner. Every access rule is therefore enforced in services today, as `CLAUDE.md` rule 2 intends, not by row-level security.

---

## C1. Final Research Agent Architecture

### C1.1 Principle

The **orchestrator is deterministic code, not an agent**. It runs the 17 stages of §A2 as a resumable state machine. Models are used *inside* stages, in two forms:
- **structured calls**, where the output shape is fixed;
- **bounded agent loops**, only where search judgement is needed (S5).

This follows the repo's own lesson: the free-roaming Reader failed live, and the fixed Deep research pipeline worked.

### C1.2 Flow, checkpoints and human gates

The research run has three phases. Each ends at a checkpoint where the run waits (`waiting_for_review`) with a recorded reason.

```
PHASE 1 — DISCOVER   S1 Understand ─► S2 Resolve entities ─► S3 Decompose ─► S4 Route ─► S5 Search ─► S6 Assess
                     ─► G2 SHORTLIST CHECKPOINT (blocking, per D-01)                [G1 inside S2/S3 if needed]
PHASE 2 — READ       S8 Retrieve ─► S9 Extract evidence ─► R-draft (draft brief citing pending proposals, labelled unverified)
                     ─► G3 EVIDENCE CHECKPOINT (blocking for Phase 3: claims need approved evidence)
PHASE 3 — ANALYSE    S10 Claims (approved evidence only) ─► S11 Corroborate ─► S12 Conflicts ─► S15 Cultural context
                     ─► S13 Coverage ─► S14 Grade ─► R-final ─► run COMPLETED (research complete)
AFTER THE RUN        Editorial work (G4: verify claims, decide conflicts and notes). Each decision queues a deduplicated
                     RECOMPUTE of S11, S13, S14 and R (code only, no AI). New approved evidence can start an
                     "analyse new evidence" run (S10–S15 on the new items only).
STORY LEADS          S16 runs as a SEPARATE run, started by a person (or automatically per D-21), only when the
                     session is creative-ready (§C1.4). It can run again whenever claims change.
ESCALATION           S17 rules run at every stage boundary; a blocking rule pauses the run (G-ESC).
```

**Why the checkpoints are where they are:** an evidence record exists only after a person approves the quote (existing design). So claims (S10) can't be built on unapproved quotes without bypassing review. The draft brief keeps today's Deep research behaviour (a cited brief from unreviewed quotes, labelled draft) without letting unreviewed material become claims.

**Leaving a checkpoint:**
- G2 resumes on "approve all", "approve selected and continue" or "skip".
- G3 resumes when every evidence proposal from the run is decided, *or* a person chooses "continue with what's approved".
- G-ESC resumes when a person clears the escalation.
- A run waiting more than 14 days is flagged *stale* but stays resumable. A person can "close the run", which completes it with what exists (D-29).

### C1.3 Components

| Component | Kind | Today | Proposed |
|---|---|---|---|
| `agents/research_pipeline.py` | Orchestrator: state machine, one job per stage step | Missing (Deep research is a fixed sequence in one job) | New; Deep research becomes its "Standard, auto-continue" profile once it passes the benchmark |
| `services/research_result_service.py` | Reads and writes runs, stage records, `ResearchResult` | Missing | New |
| `services/entity_service.py` | Entities, names, resolution candidates, merges (proposal-based) | Missing | New |
| `integrations/sources/*` + `services/source_routing.py` | Provider adapters and routing table | OpenAlex only | Extend |
| `integrations/fetch.py` | Polite fetcher: robots, rate limits, IP pinning (SR-10) | Partial (in `fulltext.py`) | Extract and harden |
| Existing services | `proposal_service`, `evidence_service`, `document_service`, `fulltext_service`, `brief_service`, `idea_service`, `llm_service` | Current | Reused; extended where noted |
| Worker | `agents/jobs.py` | In the API process | The same code also started as `python -m agents.worker` on a Render background worker; the API only enqueues |

### C1.4 Run lifecycle and readiness

**Run status** (`agent_runs.status`; additive values in **bold**):

```
queued ─► running ─► **waiting_for_review** (checkpoint: shortlist | evidence | escalation) ─► **resuming** ─► running … ─► completed
                └──► stop_requested ─► stopped            └──► failed (retry budget spent; "retry failed steps" re-queues)
```

- Allowed transitions are listed in one function, `transition(run, from, to)`, applied as a conditional update (`WHERE status = :from`). A transition that affects 0 rows means someone else moved the run first, and the caller stops.
- **One active research run per session:** a partial unique index on `agent_runs(research_session_id) WHERE kind = 'research' AND status IN (queued, running, waiting_for_review, resuming)`.
- **Per-person limit:** active runs per person are counted inside the start transaction, under a per-person advisory lock on Postgres (SQLite: one writer). This replaces the route-level 10-minute check (SR-09).

**Three kinds of readiness.** These are computed, not stored as statuses; a snapshot goes on each `ResearchResult`.

| Readiness | Meaning | Rule (all must hold) |
|---|---|---|
| **Research complete** | The pipeline has done its work | The run reached `completed`, with S1–S15 and R-final finished or recorded as skipped with a reason |
| **Editorially ready** (per sub-question and session) | People have decided what the run proposed | No unreviewed evidence, claim, conflict or context-note proposals from the session's runs; no open escalation; ≥ 1 sub-question with ≥ 1 *supported* claim |
| **Ready for creative development** | Story work may start | Editorially ready for ≥ 1 sub-question; ≥ 1 supported claim for which `creative_use` is allowed (§C4.6) and which isn't `tradition` cited as fact (R7); rights status shown (unknown is allowed, never hidden) |

The session page shows all three with the reasons when they're not met. S16 refuses to start unless creative-ready, and says which rule failed.

---

## C2. Stage-by-Stage Execution Contracts

### C2.1 Conventions for every stage

- **Step record:** each stage step writes a `pipeline_steps` row:
  - run, stage, `item_key`, status (pending, running, completed, failed_retryable, failed, skipped, waiting);
  - `attempt_no`, `lease_token`, `lease_expires_at`;
  - input hash, **output (JSON)**, error;
  - usage-log ids, timestamps.
  - Unique on (run_id, stage, item_key).
- **Store output before side effects:**
  1. A step first stores the model's validated output in `pipeline_steps.output` (fenced write).
  2. It then *applies* that output (creates proposals and records), each tagged with (`origin_step_id`, `origin_seq`), which is unique.
  3. A retry after step 1 re-applies the stored output and never calls the model again.

  So a second delivery can't produce different, duplicate proposals.
- **Fenced transactions:** every database transaction a job opens (step status, stored outputs, applied records, run transitions, job completion) **first** locks and re-checks its lease (protocol in §C2.3). Its domain writes commit only if the lease was valid and held for the whole transaction. A failed check rolls back and stops the job.
- **Schemas:** inputs and outputs are Pydantic models in `schemas/pipeline.py`, versioned with the prompt that produces them.
- **Validation failure:** one corrective retry with the error sent back to the model. A second failure marks the item `failed`, and the stage applies its *degrade rule*.
- **Transient failure** (rate limit, timeout, 5xx): provider fallback (existing), then `failed_retryable` with backoff (30 s, 2 min, 10 min) via `jobs.run_after`, at most 3 attempts. Then `failed`, and the run continues if the degrade rule allows.
- **Audit:**
  - every model call is logged in `ai_usage_logs` (existing), linked to the step;
  - every applied record gets an `audit_logs` entry (existing);
  - every gate decision and run transition is recorded with the person, their reason and the gate version.
- **Permissions and visibility:** the run acts as the person who started it. Their role *and access grants* are re-read at each step (§C4.6), and a deactivated person's run stops.

### C2.2 Contracts

Legend: **In** = inputs, **Out** = outputs, **By** = responsible component, **Dep** = depends on, **Val** = validation, **Gate** = human approval, **Fail** = failure behaviour, **AC** = testable acceptance criteria.

**S1 Understand question**
- *In:* session (title, question, purpose, scope, period, categories, depth).
- *Out:* `QuestionProfile` {question_type[], languages[], regions[], period {earliest, latest, precision}, sensitivity_flags[], ambiguities[] (each with options)}.
- *By:* structured call (`prompts/question_profile`), saved by `research_result_service`.
- *Dep:* none.
- *Val:* enums only; languages as BCP-47 codes; at most 5 ambiguities.
- *Gate:* none (ambiguities pass to S2).
- *Fail:* degrade to the profile from session fields, noted on the run.
- *AC:* gold questions yield the expected `question_type` in ≥ 90% of cases; ambiguous gold questions produce ≥ 1 ambiguity.

**S2 Resolve entities**
- *In:* `QuestionProfile`, question text.
- *Out:* `EntityResolution` {mentions[]: {surface_form, type, candidates[]: {entity_id or authority_id, label, description, score, evidence}, state: resolved, ambiguous, new or unresolved}}.
- *By:* `entity_service` (Wikidata lookup and local entities) plus a structured call to pick candidates.
- *Dep:* entity model (§C3).
- *Val:*
  - candidates must come from the lookup results (no invented ids);
  - `resolved` needs score ≥ threshold *and* a margin over the runner-up;
  - otherwise the mention is `ambiguous`.
- *Gate:* **G1** only if an ambiguous mention is central to the question. The person picks a candidate, picks "new entity", or picks "keep both".
- *Fail:* lookup down → mentions stay `unresolved` and the run continues with text-only routing.
- *AC:* "Kalinga" yields ≥ 2 candidates and never auto-resolves; no entity is created or merged without a person's choice or an exact authority-id match.

**S3 Decompose (plan)**
- *In:* profile, entities, depth profile.
- *Out:* existing `ResearchPlanOutput`, extended with sub-questions[]: {id, text, evidence_needed[], source_classes[], languages[], entity_ids[]}.
- *By:* `research_service.generate_plan` (existing), with prompt version bump.
- *Dep:* S1, S2.
- *Val:* the existing citation-like-content integrity check; sub-question count within depth limits; source classes from the controlled list (§C4.1).
- *Gate:* the plan is stored unreviewed (existing). The run proceeds on an unreviewed plan, labelled so. A *rejected* plan triggers **G1**.
- *Fail:* degrade to a single sub-question equal to the question.
- *AC:* every sub-question has ≥ 1 source class; depth limits are respected.

**S4 Route**
- *In:* sub-questions; the provider registry (enabled providers, classes, languages, terms, rate limits).
- *Out:* `SearchPlan` {items[]: {sub_question_id, provider, queries[] (with language and script), budget}}.
- *By:* `source_routing` (a code table maps source classes to providers) plus a structured call for queries and variants.
- *Dep:* S3, registry.
- *Val:* only enabled providers; per-provider rate and budget limits; queries ≤ 200 characters; no term drawn from a record unless `external_search` is allowed for that record (§C4.6).
- *Gate:* none.
- *Fail:* no provider for a class → the item is recorded as "no provider" and feeds S13 (gap: "needs archive visit / provider X").
- *AC:* every sub-question has search items or an explicit "no provider" gap; tier_1 classes are listed first.

**S5 Search** (item = sub-question × provider)
- *In:* `SearchPlan` item.
- *Out:* `Candidate[]` {provider, external_id, title, creators, date, language, abstract or description, url, access, tier_hint, class_hint, query}.
- *By:* bounded agent loop (the Scout's loop, generalised) over the provider adapter; the search limit is enforced in code.
- *Dep:* S4.
- *Val:* candidates come only from adapter responses (existing "seen" rule); retracted works flagged.
- *Gate:* none.
- *Fail:* provider error → item retried (transient), then `failed`; other items continue.
- *AC:* zero candidates not returned by an adapter; every query is recorded.

**S6 Assess**
- *In:* candidates (deduplicated by provider id, DOI or canonical URL), sub-questions.
- *Out:* `Shortlist` {per sub-question: [{candidate, tier, class, relevance 0–3, reason, access, dependency_hints[]}]}.
- *By:* code (dedupe, tier and class defaults from the registry, retraction) plus a structured call (relevance and reason, from the *full* abstract or description).
- *Dep:* S5.
- *Val:* relevance needs a reason; tier_3 sources can't make up more than half of a sub-question's shortlist; within depth limits.
- *Gate:* none.
- *Fail:* model failure → rank by code score only, labelled "not assessed".
- *AC:* duplicates removed; each item shows tier, class and reason.

**S7 Shortlist approval — Gate G2 (checkpoint)**
- *In:* shortlist.
- *Out:* source proposals (existing `AgentProposal` kind `source`, with `fingerprint`, `origin_step_id` and `origin_seq`); the person's decisions; access tasks for closed or physical items.
- *By:* `proposal_service` (existing), plus `research_tasks` for access tasks.
- *Dep:* S6.
- *Val:* §C2.3 proposal rules. A work already approved in the session is skipped; a work rejected in the session isn't re-proposed by an agent.
- *Gate:* **blocking (D-01 recommendation)**, with "approve all", "approve selected and continue" and "skip". Leaving the checkpoint is an atomic gate transition (§C2.3). *Auto-continue* exists only if D-01 chooses it, and is disclosed on the run.
- *Fail:* n/a; stale after 14 days, still resumable.
- *AC:* no source registered without a recorded decision (or disclosed auto-continue); two simultaneous "continue" clicks resume the run once.

**S8 Retrieve** (item = approved source)
- *In:* approved source.
- *Out:* document, pages, OCR text, or transcript (existing `documents` and `document_chunks`, plus new timestamp fields), or an access task.
- *By:* `fulltext_service` (existing), the polite fetcher, OCR (CF-12), transcription (P4).
- *Dep:* S7.
- *Val:* existing type, size and SSRF checks; content-hash dedupe (existing unique key); OCR confidence recorded per page.
- *Gate:* none.
- *Fail:* transient → retry; permanent → `fulltext_status` set with the reason, plus an access task ("upload a copy", "visit archive").
- *AC:* the same file is never stored twice; every unretrievable source has an access task or a recorded reason.

**S9 Extract evidence** (item = passage batch)
- *In:* passages chosen per sub-question (keyword and meaning search, ranked; only passages visible to the run's person, §C4.6).
- *Out:* evidence proposals {chunk_id, excerpt (original script), language, locator, reason, sub_question_id, translation_aid?}.
- *By:* structured call (`quote_extraction`, extended); output stored on the step, then applied through `proposal_service.propose_evidence`.
- *Dep:* S8.
- *Val:*
  - word-for-word check against the original passage (existing);
  - minimum length of 8 words, or a full sentence;
  - a translation is stored separately and never checked as evidence;
  - §C2.3 evidence and proposal keys.
- *Gate:* ends Phase 2. R-draft is produced, then the **G3 evidence checkpoint** (blocking for Phase 3).
- *Fail:* batch failure → retry, then skip the batch with a note.
- *AC:* 100% of stored excerpts pass the original-text check; delivering a batch twice creates no duplicate proposals; the draft brief is labelled draft.

**S10 Normalise claims** (Phase 3; item = sub-question)
- *In:* **approved evidence only** (evidence records), per sub-question.
- *Out:* claim proposals {text, type (factual, interpretation, contextual, plus new official_account, oral_account, tradition), attribution, basis spans[], evidence_ids[], entity_ids[]}.
- *By:* the Analyst (existing), switched to a structured call per sub-question.
- *Dep:* G3 checkpoint passed.
- *Val:*
  - every basis span is verbatim from its evidence and ≥ 8 words (CR-03);
  - an automatic support check runs on the text against its basis (advisory, shown to reviewers);
  - oral and tradition types require attribution wording;
  - §C2.3 claim-proposal key.
- *Gate:* **G4**, after the run: an editor verifies (existing rules plus §C4.3).
- *Fail:* skip the sub-question with a note.
- *AC:* no claim proposal cites unapproved evidence; no claim proposal without a valid basis; the support-check result is visible in review.

**S11 Corroborate**
- *In:* claims (proposed and existing) with their evidence links; source dependencies.
- *Out:* per claim, `Corroboration` {independent_supporting_sources, by_tier, dependent_groups[], suspected_copies[]}.
- *By:* code (`evidence_service`, extended with the existing transitive dependency grouping, M7-07) plus near-duplicate excerpt detection, which proposes dependencies.
- *Dep:* S10.
- *Val:* deterministic; copy suspicion only proposes a `source_dependency`, a person confirms.
- *Gate:* confirming a dependency is an editor decision.
- *Fail:* none (pure computation).
- *AC:* two sources linked by `repeats` or `derived_from` count as one; a near-identical excerpt pair yields a dependency proposal.

**S12 Contradictions**
- *In:* claims (existing and proposed) and approved evidence per sub-question.
- *Out:* `ConflictGroup` proposals {topic, point_of_disagreement, positions[]: {claim_ids, evidence_ids, source_ids}}.
- *By:* structured call (Analyst contradiction, extended); code stores conflict groups when approved.
- *Dep:* S10, S11.
- *Val:* each position cites existing evidence; ≥ 2 positions; proposal key = sorted claim ids plus a topic hash.
- *Gate:* an editor accepts or rejects each group, after the run. Accepting one moves supported member claims to `pending_review` (R1) and queues a recompute.
- *Fail:* skip with a note.
- *AC:* gold contradictions surface as groups; a supported claim in an accepted group is no longer "supported" until re-decided.

**S13 Coverage and gaps** (at run end, and on every recompute)
- *In:* records for the session, per sub-question.
- *Out:* `Coverage` {per sub-question: sources, evidence (approved and pending), claims by status, conflicts, unknowns[], gap_actions[] (source class, provider missing, access task, language expertise, interview), readiness flags (§C1.4)}.
- *By:* code computes; a structured call words unknowns *only as gaps*, in the strict "Not found" form (CR-02). On recompute, the wording isn't regenerated; code updates the counts and flags.
- *Dep:* S4–S12.
- *Val:* gap sentences match the strict form; numbers come from records, never from the model.
- *Fail:* wording failure → code-generated gap list.
- *AC:* every sub-question appears; recorded counts match the database after each recompute.

**S14 Evidence grade (suggested)** (at run end, and on every recompute)
- *In:* the inputs listed in §C4.4.
- *Out:* `EvidenceGrade` per claim and per sub-question {grade, reason_codes[]}.
- *By:* code (§C4.4).
- *Dep:* S11, S12.
- *Val:* deterministic.
- *Gate:* the editor's `confidence_level` remains the decision; a mismatch is shown, never auto-changed.
- *AC:* the table-driven tests in §C4.4 pass; the same inputs always give the same grade and reasons.

**S15 Cultural context**
- *In:* entities (communities, practices, places), evidence, sensitivity flags.
- *Out:* cultural context note proposals {entity or claim, perspective, terminology, representation risks, consent or restriction flags}.
- *By:* structured call; stored via `proposal_service` (new kind `context_note`).
- *Dep:* S2, S9.
- *Val:* each note cites evidence or is marked "consideration" (no factual assertion); restriction flags trigger S17.
- *Gate:* a person reviews (asynchronous); restriction flags are blocking for downstream use (§C4.6).
- *AC:* gold sensitivity points are raised; restricted material never reaches S16 or exports.

**S16 Story leads** (a separate `story_leads` run; not part of the research run)
- *Starts:* by a person, or automatically per D-21, only when the session is **ready for creative development** (§C1.4). It refuses otherwise, naming the failed rule.
- *In:* the latest **final** `ResearchResult` through `final_view()` (§C2.4): supported claims, labelled disputed claims (D-02), accepted conflicts, gaps, entities, places. Only items where `creative_use` is allowed (§C4.6) and R7 permits. Never proposals.
- *Out:* Idea Lab concept proposals (existing Ideation contract) linked to claims, entities and places, each recording the `ResearchResult` version it used.
- *By:* the Ideation agent (existing), with extended inputs.
- *Val:* existing label rules, corrected (CR-05); no restricted material; rights status shown.
- *Gate:* an editor shortlists (existing).
- *Re-run:* allowed at any time; concepts from an older result version are flagged if a cited claim has since changed status (as the Writer does today).
- *AC:* can't start when not creative-ready; every factual element cites a claim supported at the time; no restricted item used.

**S17 Escalation** (rule engine)
- *In:* outputs of S2, S6, S8, S12 and S15.
- *Out:* escalation records {rule, reason, blocking?}.
- *By:* code rules: conflicting tier_1 sources; restricted or sacred flag; no credible source for a central sub-question; key source inaccessible; consent missing for community material.
- *Gate:* **G-ESC**: blocking rules pause the run (`waiting_for_review`); others are notes.
- *AC:* each rule has a test that triggers it.

**R Assemble** (R-draft at the end of Phase 2; R-final at run end; refreshed on recompute)
- *Out:* `ResearchResult` (§A2 output contract), versioned, stored in `research_results` (existing briefs readable through it), plus a brief built from it. Each version records whether it is `draft` or `final`.
- *Val:* citation rules in §C2.4. R-draft may cite `P` and `E` ids; R-final only `E` and `C` ids. Strict gap form. Snapshots are filtered by the reader's permissions at read time (§C4.6).
- *AC:*
  - an R-draft sentence citing a pending proposal shows the "unreviewed — not evidence" label;
  - R-final contains no `P` citation (test);
  - after review changes, the brief shows current statuses (RA-08);
  - a reader without `view` on a cited item sees it redacted.

### C2.3 Recovery, concurrency and duplicate safety

**Jobs and leases** (extends `agents/jobs.py`)

| Mechanism | Today (verified) | Version 3.1 |
|---|---|---|
| Claim | Conditional update `WHERE status='queued' AND run_after <= now` (atomic) | Same, plus `lease_token` (new random value per claim) and `lease_expires_at = now + 75 s`. On Postgres, batch selection uses `FOR UPDATE SKIP LOCKED` to avoid contention between workers |
| Heartbeat | Poller refreshes `heartbeat_at` every 15 s, filtered by `locked_by` | Refreshes `lease_expires_at` with `WHERE lease_token = :mine`. If 0 rows are updated, the lease is lost: the job's cancel flag is set and it stops at its next checkpoint without writing |
| Expiry | Orphan recovery after 75 s: re-queue if never started, else fail | Expired leases are re-queued while attempts remain. Because steps are idempotent and outputs stored, a part-way job *resumes* rather than failing. It fails only when attempts are spent |
| Final write | `_finish` unfenced (SR-14) | Every transaction fenced by the lease-lock protocol below |
| Attempt history | `attempts` counter only | `job_attempts` (append-only): job, attempt_no, worker, lease_token, started, ended, outcome, error |
| Duplicate delivery | `dedupe_key` stops duplicate enqueues | Plus: steps unique on (run, stage, item_key); applied records unique on (`origin_step_id`, `origin_seq`); fenced writes stop a stale worker |

**Lease-fenced transaction protocol** (applies to every job transaction):

```
BEGIN;
  -- Postgres: lock the job row and re-check ownership and expiry, with a safety margin
  SELECT id FROM jobs
   WHERE id = :job AND lease_token = :mine AND lease_expires_at > now() + interval '15 seconds'
   FOR UPDATE;                                  -- 0 rows → ROLLBACK; stop the job (lease lost or nearly expired)
  ... domain writes (step output, proposals, records, run transition), each idempotent by its key ...
COMMIT;                                         -- statement_timeout and a transaction time limit of 10 s
```

- **Why this is safe:**
  - Taking over a job (re-claim after expiry) and renewing a lease (heartbeat) both update the job row, so both wait for this lock.
  - While a domain transaction is open, nobody else can take the lease.
  - The 15-second margin is longer than the 10-second transaction limit, so a lease can't expire *during* a transaction that passed the check.
- **SQLite (development):** `BEGIN IMMEDIATE` (single writer), then the same check as a conditional update (`UPDATE jobs SET lease_token = lease_token WHERE … AND lease_expires_at > now + 15 s`); 0 rows → rollback.
- **Lease state by moment:**

| Moment | What happens |
|---|---|
| Lost or nearly expired **before** a transaction | The check returns 0 rows → rollback → the job stops, and nothing from it commits. The next owner resumes from stored steps |
| **During** a transaction | Can't happen: the row lock blocks take-over, and the margin covers expiry. If the transaction exceeds its time limit, the database aborts it, so nothing commits and the job stops |
| Commit fails (connection lost, deadlock) | The outcome is unknown to the worker, so it stops. The next owner finds either the committed records (and skips them, thanks to the idempotency keys) or nothing (and re-applies them from the stored step output) |
| **After** commit, before the next transaction | Committed work stands, because it was done under a valid lease. The next transaction's check fails and the job stops |
| Heartbeat can't renew (database slow) | Leases are 75 s and renewals every 15 s, so 4 missed renewals are tolerated. The job checks its own lease before each model or HTTP call and stops early when the remaining lease is under 30 s |

- **Side effects outside the database** (model calls, downloads) aren't transactional. They may repeat after a take-over, which costs money but never duplicates records. Their results are stored only through fenced transactions; downloads are keyed by content hash.
- **Idempotency and duplicate protection are unchanged:** step keys, (`origin_step_id`, `origin_seq`), evidence and proposal keys, and job `dedupe_key`.

**Concurrency:**
- Per worker: concurrency setting (existing).
- Per session: one active research run (partial unique index, §C1.4).
- Per person: active-run limit under an advisory lock.
- Per provider: a rate limiter in each worker, with 429 backoff (moves to a shared database window if several workers run, D-08).

**Atomic gate transitions.** Leaving a checkpoint is one database transaction:

```
UPDATE agent_runs SET status='resuming', gate_version = gate_version + 1
 WHERE id = :run AND status = 'waiting_for_review' AND gate = :gate AND gate_version = :seen;
-- if 1 row: INSERT the resume job with dedupe_key 'research:resume:{run}:{gate}:{new gate_version}' in the same transaction
-- if 0 rows: someone else resumed or closed it; show the current state
```

The jobs table lives in the same database, so the run change and the resume job commit together or not at all. Approving single proposals never resumes a run. Only the gate condition does ("all decided", evaluated inside the same transaction) or an explicit "continue".

**Fingerprints and provenance**

*Conservative normalisation* (used by every key):
- Unicode NFC; collapse whitespace;
- unify typographic quotes and dashes;
- lower-case Latin letters only.

It never removes diacritics, Indic combining marks (matras, nukta, virama), digits, or words such as "not". Two texts get the same key only if they're the same text up to formatting.

| Record | Exact-duplicate key (database-enforced) | On conflict | Near-duplicates | History |
|---|---|---|---|---|
| Source | Existing (provider, external_id); web pages: provider `web` plus a canonical-URL hash; DOIs normalised | Return the existing source; link it to the session (existing unique key) | Same title and year from different providers → "possible same work" note for a person; never merged | Existing audit trail |
| Evidence | (`document_chunk_id`, or `source_id` plus locator type and value) + sha256(normalised excerpt) + `language`; unique where `duplicate_of_id IS NULL` | Return the existing evidence and add an `evidence_captures` row (session, run, proposal, person, time, notes) | Overlapping or near-identical excerpts → "possible duplicate" link; never merged | Captures keep who found it where; evidence is never deleted by dedupe |
| Claim | **No uniqueness on text.** People can always create claims | — | Similar text in the same session → warning when creating or approving, with a link | Unchanged |
| Proposal | `fingerprint` = sha256(kind, session, canonical payload*). Unique (session, kind, fingerprint) **only while unreviewed**, so concurrent duplicates are impossible | Return the pending proposal | — | Proposals are never merged or deleted. Agents skip a fingerprint already approved or rejected in the session. A person can *reopen* a rejected proposal, which creates a new proposal with `supersedes_id` |
| Applied record from a step | Unique (`origin_step_id`, `origin_seq`) | Return the existing record | — | Ties every AI-created record to its step |
| Entity | Unique (authority, authority_id) for external identities | Return the existing entity | Same-name candidates → `same_as_candidate`; never merged automatically (§C3.3) | Merges are reversible |

\*Canonical payload by kind:
- **source:** provider:external_id, DOI or canonical URL;
- **evidence:** the evidence key above;
- **claim:** normalised text + claim type + sorted basis evidence ids;
- **conflict:** sorted claim ids + topic hash;
- **context note:** target + normalised text;
- **dossier section:** heading + session.

A claim proposal with new basis evidence therefore has a new fingerprint and *can* be proposed again.

**Acceptance criteria** (proposed tests):
1. Fault injection kills the worker after each stage, item and side effect, then resumes. The final records equal an uninterrupted run, with zero duplicate sources, evidence, captures, claims or proposals.
2. A stale worker whose lease expired can't change any row.
7. **Lease loss during side effects** (proposed; Postgres, with injected delays):
   - (a) worker A opens a fenced transaction and pauses mid-write; the lease clock passes expiry; worker B's re-claim waits on the row lock; A commits; B then claims, resumes, and creates no duplicates;
   - (b) A's lease is taken before it begins a transaction → A's check returns 0 rows and nothing from A commits;
   - (c) A's transaction exceeds the 10-second limit → it is aborted with nothing committed, and B resumes cleanly;
   - (d) the connection drops at commit → the resumed run has exactly one copy of each record;
   - (e) the heartbeat is blocked by a long transaction → no take-over happens while the lock is held.
3. Two concurrent "continue" requests produce one resume job.
4. The same quote proposed in two sessions creates one evidence record and two capture rows.
5. "Not" or a changed digit or matra in a quote produces a different key.
6. Two different claims with identical text in one session can both exist.

### C2.4 Citation classes: drafts versus verified output

| Class | Id form | What it is | May be cited by |
|---|---|---|---|
| **Proposal** | `P<id>` | A pending (unreviewed) agent proposal: a quote, claim, conflict or note. **Not evidence** | R-draft only, and the review inbox |
| **Evidence** | `E<id>` | An approved evidence record (exact span, locator) | R-draft, R-final, Copilot, Writer, dossier, Idea Lab, grade, coverage |
| **Claim** | `C<id>` | A claim, always shown with its current status | R-final, Copilot, Writer (supported only), dossier (by status), Idea Lab (per its rules) |

**Rules:**
1. **R-draft:**
   - may cite `P` and `E`;
   - every `P` citation renders with the label "Unreviewed proposal — not evidence";
   - the brief carries the banner "Draft: cites unreviewed proposals".
   - Today's Deep research briefs cite quote proposals (`[Q<proposal id>]`), which are `P` citations. Existing briefs are shown under this rule.
2. **R-final:**
   - cites only `E` and `C`;
   - a sentence whose only citations are `P` ids is removed, or turned into a strict-form gap ("Not found in the reviewed sources…");
   - a sentence citing a rejected proposal is removed.
3. **Refresh:**
   - when a cited proposal is approved, the refresh replaces `P<id>` with the resulting `E`/`C` id (from `agent_proposals.result_ref`);
   - when rejected, the sentence is marked "withdrawn: quote rejected" in drafts and removed from finals.
4. **Typed references in code:** `ProposalRef` and `RecordRef` are distinct types. The Writer, story leads, dossier, Copilot grounding, evidence grade, coverage counts and exports accept only `RecordRef`. Passing a `ProposalRef` raises `RuleViolation`. `ResearchResult` exposes `final_view()`, which contains no proposal content, and downstream modules read only that.
5. **Counts:** coverage reports approved evidence and pending proposals as separate numbers, never added together.

**AC:**
- type-level tests: each downstream service refuses a `ProposalRef`;
- an R-final rendered from a draft that cited three proposals (one approved, one rejected, one pending) contains one `E` citation and no `P` citations.

---

## C3. Shared Data and Entity Model

### C3.1 The record spine

Current tables are in plain text; proposed ones are marked **(P)**.

```
Project ─< ResearchSession >─ SessionSource >─ Source ─< Document ─< DocumentChunk (page | section | timestamp segment)
                │                                 │                        │
                │                                 ├─ SourceDependency      └─< Evidence ─< ClaimEvidence >─ Claim
                │                                 ├─ SourceRights (P)            │  └─ EvidenceTranslation (P)  │
                │                                 └─ ConsentRecord (P)           └─ EvidenceEntity (P)        ├─ ClaimEntity (P)
                ├─ ResearchPlan  ├─ AgentRun ─< PipelineStep (P) ─< AgentProposal   ├─ ConflictGroup (P)
                ├─ ResearchResult (P, extends ResearchBrief)                        └─< IdeaClaim >─ Idea
                ├─ ResearchTask (access and field tasks; table exists)
                └─ EvidenceCapture (P): who captured existing evidence, in which session and run
Job ─< JobAttempt (P)     AccessGrant (P) → any record with access_level = restricted
Entity (P) ─< EntityName (P) ─< EntityLocation (P) ─< EntityRelation (P) >─ Entity      ContextNote (P) → Entity | Claim
```

### C3.2 Entity tables (proposed)

**`entities`**
- id, `type`: person, place, community, practice, language, work (film, music, literature, artwork), organisation, event, period, polity, object.
- `preferred_label`, `description`.
- `status`: candidate, confirmed, merged or rejected.
- `merged_into_id` (nullable).
- `authority_ids` (JSON: Wikidata, VIAF, GeoNames…; unique pairs mirrored in `entity_authorities`).
- `scope` (workspace, or a project id until promoted, §C3.6), `access_level` (§C4.6), created_by, timestamps.

**`entity_names`**
- entity_id, `name`, `language` (BCP-47), `script` (ISO 15924).
- `name_type`: preferred, alias, historical, transliteration, variant spelling, endonym or exonym.
- `valid_from` / `valid_to` (§C3.4), `source_id` / `evidence_id` (why this name is known).

**`entity_locations`**
- entity_id, `lat`, `lon`, `uncertainty_m`, `geometry` (optional GeoJSON for regions).
- `valid_from` / `valid_to`, `basis` (evidence id or authority), `precision`: exact, settlement, district, region, approximate.

**`entity_relations`**
- subject_id, `predicate` (controlled list: part_of, located_in, member_of, ruled, founded, created, performed, participated_in, successor_of, same_as_candidate…), object_id.
- `valid_from` / `valid_to`, `claim_id` (a relation asserted as fact must be backed by a claim), `status`: proposed, confirmed, rejected.

**`claim_entities`** (claim, entity, role) and **`evidence_entities`** (evidence, entity, surface_form, char span).

**`entity_resolutions`**: mention, run, candidates (JSON), state (resolved, ambiguous, new, unresolved), decided_by.

### C3.3 Identity rules: no automatic merging

1. A new entity is created only by (a) a person, or (b) an exact authority-id match to an entity that doesn't exist yet. Otherwise mentions stay `candidate` or `unresolved`.
2. **No automatic merges.** A suspected duplicate creates a `same_as_candidate` relation and a merge proposal. An editor approves. The merge sets `merged_into_id`, moves links and is reversible (the record is kept and the audit trail notes it).
3. Same name, different entities is normal: two "Rani Lakshmibai" records can coexist, told apart by dates and relations.
4. An ambiguous mention in evidence stays linked to *all* candidates with state `ambiguous`, never to a guess.
5. **Scope:** entities are workspace-wide, shared across sessions and projects (D-20). Visibility follows the session-access rules (SR-05, D-05).

### C3.4 Time

Dates are stored as {`earliest`, `latest` (ISO dates), `precision`: day, month, year, decade, century, era, `qualifier`: circa, before, after, disputed, `display` (original wording, for example "c. 1857", "late 17th century", or a regional calendar label)}.

Applies to `entity_names` and `entity_locations` validity, `entity_relations`, and a new optional `claims.event_date`. The timeline view sorts on `earliest` and shows uncertainty as a range. Regional calendars (Saka, Vikram Samvat, Hijri) are kept in `display`, with the converted range stored; conversion is recorded as a labelled aid.

### C3.5 Validation of the model

| Requirement | Met by | Gap or risk |
|---|---|---|
| Aliases and multilingual names | `entity_names` with language and script | Transliteration standards differ; store several spellings, no canonical one |
| Historical names | `name_type=historical` plus validity | Overlapping names are allowed |
| Relationships | `entity_relations` backed by claims | Predicate list must stay small; extend by decision |
| Coordinates | `entity_locations` with uncertainty | Historical regions need polygons: GeoJSON in v1; PostGIS only if spatial queries need it (D-19) |
| Temporal validity | Ranges with precision | Calendar conversion errors: keep the original wording |
| Unresolved identity | `entity_resolutions`, `candidate` status, no auto-merge | UI must make ambiguity visible |
| Backward compatibility | All new tables; existing free-text `geographic_scope` and `historical_period` stay | Optional backfill: propose entities from existing sessions (proposals only) |

### C3.6 Entity visibility (workspace-wide identity, scoped knowledge)

An entity's *identity* is shared across the workspace. What is *known* about it is only shown to people who can see the records it rests on.

| Part | Default visibility | Rule |
|---|---|---|
| Entity core (type, preferred label, public authority ids, authority-sourced description) | All members | Unless the entity itself is flagged sensitive or project-scoped (below) |
| Names, locations, relations | Follow their `basis` record | A historical name or location known only from restricted or private-project evidence is visible only to people who can see that evidence |
| Links (claims, evidence, sessions, projects, ideas) | Follow the linked record | The entity page lists only visible links |
| Counts and "related" lists | Computed over visible records only | No indication that hidden records exist (D-27), to avoid inference |
| Entity created from a private project's evidence | **Project-scoped** until a person with access "promotes" it | Stops the existence of an entity from revealing what a private project researches |
| Entity created from restricted or sacred evidence | Inherits that level | Promotion needs the consent scope to allow it |
| Search, autocomplete, embeddings of entities | Only visible fields | Entity embeddings are built from all-member fields only |
| Merge proposals across visibility boundaries | Need a person who can see both sides | Otherwise the merge is refused |

**AC:**
- A member without access to project P sees no names, links, counts or search hits that come only from P.
- A project-scoped entity doesn't appear in workspace search until promoted.

---

## C4. Evidence and Source Governance Rules

### C4.1 Four separate concepts (never collapsed into one score)

| Concept | Attached to | Question it answers | Who decides | Stored as |
|---|---|---|---|---|
| **Source authority** | Source (in context) | How much weight can this source carry, and for what kind of claim? | Code default; editor may change it with a reason | Four fields (§C4.1a) |
| **Evidence quality** | Evidence item | How good is this particular span as evidence? | Code computes the factors; reviewer can annotate | New fields: `directness` (first_hand_or_contemporary, later_account, compilation, unknown), `locator_precision` (exact, page, section, document), `language` and `script`, `ocr_confidence`, `context_complete` (yes, partial) |
| **Claim verification** | Claim | Has an editor accepted that the evidence meets the rules for this status? | **Editor only**, enforced by rules | Existing `verification_status` and evidence rules, plus §C4.3 |
| **Confidence** | Claim | How sure are we, given everything? | **Editor** (existing `confidence_level` with rationale); code offers a *suggested* grade (§C4.4) | Existing column, plus the stored suggestion with reasons |

### C4.1a Source fields and controlled values

| Field | Meaning | Values | Today |
|---|---|---|---|
| `source_type` (existing) | **Proximity** to what it describes | primary, secondary, tertiary, community_oral, unclassified (**unchanged**; `community_oral` stays valid. New UI offers it as "community or oral (primary)") | Current; editable with a reason |
| `source_class` (new) | **Form** of the source | archival_record, government_publication, legal_or_legislative, gazetteer, census_or_survey, inscription, manuscript, newspaper_or_periodical, scholarly_article, scholarly_book, thesis, reference_work, museum_or_collection_record, photograph_or_image, map, audio_recording, film_or_video, music_recording, literary_text, oral_history_interview, community_knowledge, field_note, web_page, social_media, dataset, unknown | Proposed |
| `authority_role` (new) | **Who produced it**, in relation to the subject | official_state, institution_non_state, independent_scholarship, journalism, participant_or_eyewitness, community_custodian, creative_work, aggregator_or_encyclopedia, unknown | Proposed |
| `source_tier` (new) | **Weight** for evidence rules | tier_1, tier_2, tier_3, project, unverified, **unassigned** | Proposed |

**How the tier is set:**
1. A `tier_rules` table in the registry maps (`source_class`, `authority_role`) to a default tier. For example: (archival_record, official_state) → tier_1; (scholarly_book, independent_scholarship) → tier_2; (reference_work, aggregator_or_encyclopedia) → tier_3; (oral_history_interview, participant_or_eyewitness) → project when recorded by the team.
2. An editor may override it, with a reason (audited), like `source_type` today.
3. `unassigned` is never treated as tier 1 or 2. A claim can't be marked supported with an unassigned source as its *only* support until the source is classified (the person is asked to classify it).

**The fields are independent**, worked examples:
- A 1920 newspaper report is primary, newspaper_or_periodical, journalism, tier_1 (a contemporary record).
- A state tourism web page is tertiary, web_page, official_state, and tier_3 by rule override (an official body, but a tertiary compilation).
- An oral history recorded by the team is community_oral, oral_history_interview, participant_or_eyewitness, project.

**Migration compatibility:**
- `source_type` and its values are untouched.
- `source_class`: OpenAlex sources → scholarly_article or scholarly_book from the OpenAlex work type, where recorded; `community_oral` sources → community_knowledge, flagged for review; everything else → unknown.
- `authority_role` → unknown, except OpenAlex → independent_scholarship.
- `source_tier` → derived from the rules, else unassigned.
- No existing decision changes.

### C4.2 Independent corroboration and copied sources

1. Two supporting evidence items are **independent** only if their sources are not linked, directly or transitively, by `derived_from`, `repeats` or `same_original` (existing M7-07 grouping). Two quotes from the same source are not independent.
2. **Copy detection:** when two excerpts from different sources are near-identical (word-shingle similarity ≥ 0.8 over ≥ 25 words), code proposes a `repeats` dependency. Press releases, syndicated text and copied encyclopedia text are the usual cases. A person confirms.
3. **Corroboration count** = the number of independent source groups supporting a claim, broken down by tier. It is shown on every claim and used by §C4.4. It doesn't change status by itself.

### C4.3 Verification rules (additions to the existing rules)

The existing rule: *supported* needs located supporting evidence and no contradiction; *disputed* needs both sides.

| ID | Rule |
|---|---|
| R1 | A contradicting link added to a supported claim returns it to `pending_review` (CR-01) |
| R2 | **A source with `source_tier` tier_3, unverified or unassigned, or with `source_type` tertiary, can never be the sole support** for a supported claim (unassigned: the person is asked to classify it) |
| R3 | **Official records versus interpretation:** an official record fully supports claims of type `official_account` ("The 1872 census recorded…", "The government stated…"). Used for a `factual` claim about events, it counts as support, but the claim shows "official account", and any independent contradicting evidence makes the claim disputed (it never silently loses to the official record). Independent interpretation (scholarship) supports `interpretation` claims and corroborates factual ones |
| R4 | **Oral histories and community knowledge:** claims resting only on oral or community evidence must be typed `oral_account` or `tradition`, with attribution in the wording ("According to accounts recorded in…", "Local tradition holds…"). They can be `supported` *as attributed claims*. They are never presented as documentary fact without attribution. Written records are not ranked above oral history by default (planner rule kept) |
| R5 | **Original language:** a claim whose only evidence is in a language other than the reviewer's must not be marked supported unless (a) a human translation is recorded, or (b) the verifier confirms they read the original. Machine translations are labelled aids and never satisfy this |
| R6 | **Restricted material:** evidence flagged restricted can't support a claim used outside its consent scope (§C4.6) |
| R7 | **Legend versus fact:** `tradition` claims can't be cited as `verified_fact` in the Idea Lab or Writer; they may appear as labelled tradition |

Each rule is enforced in `evidence_service` and covered by a test. R2–R7 apply to new decisions only; existing statuses are not changed retroactively (they are flagged for review instead; §C7).

### C4.4 Suggested evidence grade (deterministic, explainable)

**Inputs** (for one claim):
- Its `claim_evidence` links: relationship supports, partially_supports, contradicts or contextualizes. Contextualizes is ignored.
- For each linked evidence item:
  - its source's `source_tier` and `source_type`;
  - the evidence's `directness`;
  - whether a non-English item has a human translation or a verifier's "read the original" confirmation (R5).
- Confirmed source dependencies (`derived_from`, `repeats`, `same_original`).
- Unconfirmed "possible copy" links; the normalised author or publisher of each source.
- Accepted conflict groups the claim belongs to.
- The claim type.

**Tier ranks** (lower is stronger):

| Rank | Tiers | Eligible to support? |
|---|---|---|
| 1 | tier_1 | Yes |
| 2 | tier_2, **project** | Yes. Project sources (team-recorded interviews, field notes) rank with tier_2: real evidence, but not independently published. They can never satisfy "tier_1 present" |
| 3 | tier_3 | No (discovery) |
| 4 | unverified, unassigned | No |

**Algorithm:**
1. **Evidence eligibility** (per evidence item, not per source). An item linked by *supports* is eligible if all of these hold:
   - its source's rank ≤ 2;
   - it isn't held back by R5 (non-English with no human translation or verifier confirmation);
   - it isn't quarantined;
   - the viewer has `view` on it.

   The grade is **computed per viewer** (D-31), so hidden evidence never shows through a grade.
2. **Groups.** Union-find over the sources of *all* supporting items, joining sources with a confirmed dependency (`derived_from`, `repeats`, `same_original`). Each group is one independent line of support. Unconfirmed possible copies and shared normalised authors **don't** join groups; they set `POSSIBLE_COPY` and `SHARED_AUTHOR` on the groups involved.
3. **Group attributes** come from **eligible items only**:
   - a group is eligible if it has ≥ 1 eligible item;
   - its `best_rank` is the lowest rank among its eligible items;
   - its `best_directness` is the best directness among them (first_hand_or_contemporary, then later_account, compilation, unknown).
   - A group whose only tier_1 item is held back by R5 takes the rank of its next eligible item.
4. **Support level:** `S` = the lowest `best_rank` over eligible supporting groups.
5. **Contradiction groups:** built the same way from *contradicts* items, with eligibility computed per item. For each contradicting group:
   - *eligible* and `best_rank ≤ S` (as strong or stronger) → `CONTRADICTION_UNRESOLVED`;
   - *eligible* and `best_rank > S` (weaker) → `CONTRADICTION_WEAKER_TIER`;
   - not eligible → `CONTRADICTION_WEAK`.
   - If the same dependency group both supports and contradicts the claim → `SELF_INCONSISTENT_SOURCE`, treated as `CONTRADICTION_UNRESOLVED`.
6. **Editorial resolution.** If an editor has decided an accepted conflict group with the claim's position *upheld* (with a rationale), then `CONTRADICTION_UNRESOLVED` from that group becomes `CONTRADICTION_ADDRESSED`. An accepted conflict group with no decision is `CONTRADICTION_UNRESOLVED`.
7. **Grade.** The first row that matches:

| Grade | Condition |
|---|---|
| **Insufficient** | No eligible supporting group, or any `CONTRADICTION_UNRESOLVED` |
| **Strong** | ≥ 2 eligible groups; S = 1; ≥ 1 eligible group with best_directness first_hand_or_contemporary; none of `POSSIBLE_COPY`, `SHARED_AUTHOR`, `CONTRADICTION_WEAKER_TIER`, `CONTRADICTION_ADDRESSED` |
| **Moderate** | ≥ 2 eligible groups (Strong not met), **or** exactly 1 eligible group with best_rank 1 and best_directness first_hand_or_contemporary |
| **Limited** | Anything else with ≥ 1 eligible group |

8. **Claim types `oral_account` and `tradition`:** the grade is labelled "grade of attribution": it measures how well the account is documented. A `factual` claim whose eligible support is only oral or community evidence gets `ORAL_ONLY_FACTUAL` (R4 blocks verifying it as factual).
9. **Partial support:** `partially_supports` items never form groups; `PARTIAL_SUPPORT_ONLY` is set when they are the only support.
10. **Other reason codes:** `UNASSIGNED_SOURCE` (a supporting source needs classification), `TRANSLATION_UNREVIEWED`, `DISCOVERY_ONLY`, plus the positive codes `GROUPS_n`, `TIER1_PRESENT`, `CONTEMPORARY_PRESENT`, `TIER1_CONTEMPORARY_SINGLE` and `ATTRIBUTION_GRADE`.
11. **Output:** {grade, reason_codes[] sorted}, each code shown as a plain sentence.

**Worked examples:**

| # | Situation | Groups | Grade | Reasons |
|---|---|---|---|---|
| 1 | NAI file (tier_1, contemporary) and a scholarly book (tier_2, later) support; no dependencies | 2 eligible | **Strong** | GROUPS_2, TIER1_PRESENT, CONTEMPORARY_PRESENT |
| 2 | Two newspaper reports support; one is confirmed `repeats` of the other | 1 eligible (tier_1, contemporary) | **Moderate** | GROUPS_1, TIER1_CONTEMPORARY_SINGLE |
| 3 | Same as 2, but the copy is unconfirmed (only suspected) | 2 eligible, flag POSSIBLE_COPY | **Moderate** (Strong blocked) | GROUPS_2, POSSIBLE_COPY |
| 4 | Wikipedia and a blog support | 0 eligible | **Insufficient** | DISCOVERY_ONLY |
| 5 | A gazetteer (tier_1, contemporary) supports; a scholarly article (tier_2) contradicts | 1 eligible; S = 1; contradiction rank 2 > 1 | **Moderate** (a contradiction is shown) | TIER1_CONTEMPORARY_SINGLE, CONTRADICTION_WEAKER_TIER |
| 6 | Same as 5, but the editor accepted a conflict group on it without deciding it | — | **Insufficient** | CONTRADICTION_UNRESOLVED |
| 7 | Two oral history interviews (project tier) recorded independently support an `oral_account` claim | 2 eligible | **Moderate**, labelled "grade of attribution" | GROUPS_2, ATTRIBUTION_GRADE |
| 8 | One Marathi letter (tier_1), with no human translation and no confirmation | 0 eligible | **Insufficient** | TRANSLATION_UNREVIEWED |

**Edge cases:**

| # | Situation | Evaluation | Grade | Reasons |
|---|---|---|---|---|
| 9 | Two independent team interviews (project) support a `factual` claim | 2 eligible groups, S = 2 | **Moderate** | GROUPS_2, ORAL_ONLY_FACTUAL |
| 10 | One group: a Marathi original (tier_1, R5-held) plus its English translation published by a scholar (tier_2, confirmed `derived_from`) | Group eligible through the tier_2 item; best_rank 2 | **Limited** | GROUPS_1, TRANSLATION_UNREVIEWED |
| 11 | Support from a tier_2 book; contradiction from a team interview (project, rank 2) | S = 2; contradiction rank 2 ≤ 2 | **Insufficient** | CONTRADICTION_UNRESOLVED |
| 12 | Support from an unassigned source and one tier_2 article | 1 eligible group | **Limited** | GROUPS_1, UNASSIGNED_SOURCE |
| 13 | The same report both supports and contradicts the claim (different passages) | Self-inconsistent | **Insufficient** | SELF_INCONSISTENT_SOURCE, CONTRADICTION_UNRESOLVED |
| 14 | Two eligible groups (tier_1 contemporary, tier_2); tier_1 contradiction in a conflict group the editor decided as upheld | Resolution applies | **Moderate** | GROUPS_2, TIER1_PRESENT, CONTEMPORARY_PRESENT, CONTRADICTION_ADDRESSED |
| 15 | Example 1, but the viewer can't see the NAI file (restricted) | Computed on visible evidence only: 1 eligible group (tier_2, later) | **Limited** for this viewer; **Strong** for a granted viewer | GROUPS_1 |
| 16 | Wikipedia contradicts a claim supported by two tier_1 contemporary groups | Contradiction not eligible | **Strong** | GROUPS_2, TIER1_PRESENT, CONTEMPORARY_PRESENT, CONTRADICTION_WEAK |

**Limitations** (shown in the UI's help text):
- It is only as good as the tier, class and dependency records. Wrong labels give wrong grades.
- Independence is only what has been recorded. Unknown shared origins aren't detected.
- It doesn't judge the reasoning, the context or the reliability of an individual author.
- It isn't a probability, and it doesn't increase beyond two groups.
- Oral and tradition grades measure attribution only.
- It never changes a status or the editor's confidence.

**AC** (proposed tests):
- Table-driven tests for examples 1–16 and every branch of steps 1–10.
- Property tests: shuffling inputs never changes the output; adding a source joined by a confirmed dependency never raises the grade; making a supporting item ineligible never raises the grade.
- Shuffling the input order doesn't change the output.
- Every grade has ≥ 1 reason code.

### C4.5 Original-language evidence and translations

- `evidence.excerpt` is always the original text, in the original script; `language` and `script` are recorded.
- New `evidence_translations`: evidence_id, text, target language, `method` (human, model, service), translator or usage-log id, reviewed_by.
- Every interface labels it: "Translation (machine) — not evidence". The Copilot, brief, Writer and dossier cite the original evidence id and may show the translation beside it, labelled.
- Search indexes both the original and the translation; matches through translation are labelled.

### C4.6 Restricted knowledge, consent and rights: permissions and enforcement

**Inputs** (fields on sources, documents, evidence, entities, context notes and media):

| Field | Values |
|---|---|
| `access_level` | open, team (default), restricted (named people or roles via `access_grants`), sacred_or_secret (named people only) |
| `consent_status` (community and oral material) | not_required, obtained, pending, refused, withdrawn; with `consent_records` (who gave it, for whom, date, document, expiry) |
| `consent_scope` (on each consent record; controlled; multi-valued) | `view`, `ai_processing`, `external_search`, `creative_use`, `publication`, `commercial_use`, exactly the six permissions. **Each value is granted on its own; none implies another.** An empty scope grants nothing. Adding a value is a new consent event (audited); removing one is a partial withdrawal |
| `usage_scope` (ordered) | `research_only` < `internal_team` < `publication` < `commercial`. Compared by rank: "≥ publication" means `publication` or `commercial`. Default `internal_team`. An unrecognised or missing value is treated as `research_only` (lowest) |
| `rights_status` | unknown (default), public_domain, licensed, permission_required, cleared, restricted; with holder, licence terms (`covers_publication`, `covers_commercial`), territory, term, and **basis** (required for `public_domain`, `licensed` and `cleared`: the evidence or reference for the rights decision). Set by an editor or above, with a reason; audited |
| Project privacy | From D-05, when delivered |

**Six permissions**, each evaluated separately. Allowing one never implies another.

| Permission | Allows | Default (no deny rule applies) |
|---|---|---|
| `view` | Seeing the record's content | Allowed for members with access to its project (all members until D-05); restricted needs a grant; sacred_or_secret needs a named grant |
| `ai_processing` | Sending it to any model (prompts, embeddings) | Allowed unless community or oral material, which needs `ai_processing` in `consent_scope` |
| `external_search` | Using its terms (names, quotes) in queries to outside providers | Allowed unless access_level is restricted or sacred, or it's community material without that consent |
| `creative_use` | Use in the Idea Lab, story leads and the Writer | Allowed for team or open material that isn't consent-dependent. Community or oral material needs **`creative_use` in `consent_scope`**. `ai_processing` consent doesn't count. Because those three tools are AI tools, they need **both** `creative_use` and `ai_processing`, each decided separately |
| `publication` | Inclusion in exports marked for publication | **Allowed only if all hold:** `usage_scope` ≥ `publication`; `rights_status` is `public_domain`, `cleared`, or `licensed` with `covers_publication`; for community or oral material, `publication` in `consent_scope`. **`unknown`, `permission_required` and `restricted` always deny** |
| `commercial_use` | Use in commercial deliverables | **Allowed only if all hold:** `usage_scope` = `commercial`; `rights_status` is `public_domain`, or `cleared` with a commercial basis recorded, or `licensed` with `covers_commercial`; for community or oral material, `commercial_use` in `consent_scope`. `unknown`, `permission_required` and `restricted` always deny |

**Evaluation**, `decide(actor, record, permission) → Allow | Deny(reason)`:
1. **Deny rules first; any deny wins.**
   - The person lacks `view` (for every permission).
   - sacred_or_secret: denies every permission except `view` for named grantees, unless a consent record explicitly allows that permission.
   - consent `pending`, `refused` or `withdrawn`: denies everything except `view` for grantees.
   - **rights fail closed:** any `rights_status` not on the permission's allow list (including `unknown`) denies `publication` and `commercial_use`.
   - **consent-dependent material** (community or oral, or any record with a consent record): denies each permission whose value is missing from `consent_scope`, checked separately for each permission. There is no inference between permissions.
   - quarantine.
   - Deny on any record up the chain.
2. **Chain:**
   - A record's permission is the **AND** over itself and its ancestors (source → document → passage → evidence).
   - A claim's is the AND over all its *supporting and contradicting* evidence, because the claim's text may reveal any of them.
   - A snapshot's (brief, result, Copilot answer, dossier version) is the AND over everything it cites, judged item by item, so one denied item is redacted, not the whole snapshot.
3. **Allow rules** (the defaults above) apply only if no deny rule matched. With no rule at all, the answer is Deny.

**Read-time enforcement.** Every read, prompt build, outbound query, export and creative use calls `decide` live, at the moment of use. Stored values are never trusted as an *allow*.

**Stored search filters** (for speed only):
- Each record carries `perm_flags` (one bit per permission, for the default team audience) and `perm_scope` (project id and grant ids).
- Search and `nearest()` pre-filter on them in SQL, *before* ranking and counting, then call `decide` on every returned item, fetching more if items drop out.
- The flags are **conservative**: a stale or uncertain flag is stored as *deny* (`perm_stale = true` means deny for everything except `view`, which is decided live).

**Recomputation:**
- A change to any input (grant, access level, consent, rights, evidence link, project membership) recomputes the flags of the directly affected records in the same transaction.
- It marks their descendants `perm_stale` in the same transaction, and queues a propagation job that recomputes them.

**Immediate consent withdrawal.** In one transaction:
1. The consent record is set to withdrawn.
2. The flags on the records it covers are cleared to deny.
3. Their descendants are marked stale.
4. `permission_epoch` is incremented.

Then:
- Running jobs call `decide` again before each model call, outbound query and applied write (fenced, §C2.3), so in-flight work drops the item at its next step.
- Queued work re-checks on start.
- Exports in progress abort.
- Vectors are excluded at once by the cleared flags and deleted by a follow-up job.
- Snapshots are redacted at read.
- Claims supported by the withdrawn material return to `pending_review`; ideas and dossier sections citing it are flagged.
- Text already shown to someone (for example a Copilot answer already streamed) can't be recalled; the event is logged with who saw it.
- Nothing is deleted except vectors.

**Enforcement points:**

| Layer | Rule | Today |
|---|---|---|
| Services (primary) | All reads use `visibility.visible()` and `decide()`; a registry test fails if a public read function doesn't (like today's `@requires` registry test). Reads gain the actor checks they lack today (SR-05) | Missing |
| Row-level security | Switched on with no policies: Supabase's public roles get nothing (a backstop). **Not application privacy** (SR-15, boundary B-1). Row policies would need a non-owner API role (D-26) | Partial (deny-all only) |
| Keyword search and embeddings | SQL pre-filter on `perm_flags`/`perm_scope`, then `decide` per item. No embedding without `ai_processing`; sacred material is never embedded | Missing |
| AI prompts | `llm_service` accepts records only from a context builder calling `decide(…, ai_processing)`. The Copilot retrieves as the asking person | Missing |
| Outbound queries | S4 and S5 build queries only from terms whose source record allows `external_search` | Missing |
| Agent timelines and snapshots | Redacted at read with `decide(…, view)` | Missing |
| Caches | User-specific web requests must not use shared caching (to verify, U-09). No shared server-side cache for permission-controlled content | Unknown |
| Jobs | Parameters hold ids only. Permissions are re-checked before each step and before each model call. System jobs (indexing) apply `ai_processing` | Partial |
| Creative modules | Idea Lab, story leads and Writer require `creative_use` | Missing |
| Exports | Each export declares its purpose (internal, publication, commercial). Items failing `publication` or `commercial_use` are redacted with a notice; the export is audited | Missing |
| Audit | Reads of restricted and sacred records are logged | Missing |

**Rights and consent acceptance tests** (proposed; none written or run):
1. Community record with `consent_scope = {view, ai_processing}`: `creative_use` denied, and the Idea Lab, Writer and story leads exclude it; Copilot (AI) use allowed for granted viewers.
2. Same record with `{view, creative_use}` only: `creative_use` allowed but `ai_processing` denied, so the AI-based creative tools still exclude it (both needed). It may appear in a manual dossier section.
3. Adding `creative_use` to the scope creates an audited consent event. Removing it takes effect at the next `decide` call (partial-withdrawal path).
4. Record with `rights_status = unknown` and `usage_scope = publication`: a publication export redacts it with "rights unknown"; an internal export includes it.
5. `licensed` without `covers_publication` → publication denied; with it → allowed. `cleared` without a basis can't be saved.
6. `usage_scope = internal_team` with `rights_status = public_domain` → publication denied (scope too low). A missing or invalid `usage_scope` → treated as `research_only`.
7. `commercial_use` with `licensed` plus `covers_publication` only → denied.
8. Changing an existing record's rights from `unknown` to `cleared` requires an editor, a reason and a basis, and is audited.

**Canary acceptance test** (proposed):
1. Create restricted and sacred records, community records with partial consent (`{view, ai_processing}` and `{view, creative_use}`), and a record with unknown rights, each with unique marker strings.
2. For every permission and every path (all API endpoints, search, embeddings input, Copilot prompt via the fake model, outbound query log, timeline, briefs, exports by purpose, Idea Lab, Writer), assert that markers appear **only** where `decide` allows.
3. Withdraw consent mid-run and assert the next model call and the next query exclude the marker.

**Prerequisites:** D-15 policy approved, and boundary B-3 met (§C8.1), before any restricted community capture.

---

## C5. Cross-Module Integration Map

One database and one record spine (§C3.1). **Modules are workflows and views over shared records, never separate stores.**

| Module | Reads | Writes (only through these services) | Produces proposals | Hands off to |
|---|---|---|---|---|
| **Research Studio** | Sessions, plans, runs, results, coverage, readiness (§C1.4) | Sessions, plans (`research_service`); runs (`research_pipeline`) | Sources, evidence, claims, conflicts, context notes, ideas | Evidence Centre (review), Idea Lab, Dossier |
| **Discovery Feed** | Sessions, entities, registry | `discovery_items` (`discovery_service`) | New works, subject ideas | Approving a subject idea creates a session prefilled with its question and entities; approving a work registers a source |
| **Evidence Centre** | Sources, documents, evidence, claims, conflicts | Evidence, claims, verification (`evidence_service`), documents (`document_service`) | — (decides proposals) | Claims → Knowledge, Idea Lab, Dossier |
| **Cultural Intelligence** | Entities (community, practice, language), context notes, sensitivity and consent | Entities (`entity_service`), notes and consent (`governance_service`, P) | Context notes | Constrains every other module through §C4.6; feeds S15 and the Idea Lab |
| **Geographic Research** | `entity_locations`, `claim_entities`, evidence | Locations (`entity_service`) | Location proposals from evidence | Map filter for the Library, Studio and Dossier; region-aware routing (S4) |
| **Video Intelligence** | Documents of video and audio type, timestamp chunks | Same `documents` and `document_chunks` (timestamp locator, existing `LocatorType.TIMESTAMP`), plus transcript fields | Evidence (timestamped quotes) through the same S9 path | Evidence Centre; Dossier citations with timecodes; rights fields |
| **Knowledge Library** | Everything (search), entity pages, timeline | — (read-only) | — | Links back to the owning session and entity |
| **Idea Lab** | Verified claims (plus labelled disputed, D-02) where `creative_use` is allowed (§C4.6), read through `final_view()` (§C2.4), entities, places, conflicts, gaps, rights; story leads run (S16) only when creative-ready | Ideas (`idea_service`) | Concepts (Ideation) | Projects (development), Dossier (creative section) |
| **Projects** | Sessions, ideas, entities used | Projects (`project_service`) | — | Groups sessions and ideas; per-project access (D-05) |
| **Dossier** | Claims by status, evidence, conflicts, entities, timeline, rights | Dossiers (`dossier_service`), sections via the Writer | Sections | Export (CF-11) |

**Integration rules:**
0. Modules other than the review inbox read research output only through `ResearchResult.final_view()` and typed `RecordRef`s. Proposals are never treated as evidence (§C2.4).
1. One identity per real-world record. Entities, sources and claims are referenced by id, never copied between modules.
2. All writes go through services with permission checks (existing rule 2).
3. **Hand-offs:** a "next step" record (on the session) is created when an event happens:
   - document extracted → suggest Reader;
   - evidence approved → suggest Analyst;
   - claim verified → suggest Idea Lab.

   Automatic running is off by default (cost); D-21 decides.
4. Search by meaning indexes every record type through the existing `embeddings` table (add kinds: entity, context note, transcript segment), filtered by visibility before ranking (§C4.6).
5. Editorial decisions queue a deduplicated recompute of coverage, grades and the result (§C1.2), so every module sees current statuses.

---

## C6. Research Evaluation Specification

### C6.1 Validation of the version 2 benchmark

| Issue found | Fix |
|---|---|
| 30 questions in 10 categories (3 each) can't show category-level changes with confidence | Use it as a **regression and direction** benchmark. Report each dimension with a 95% bootstrap interval. Grow to 60 questions after the first two rounds |
| Questions models already know can hide weak retrieval | ≥ 50% of questions on lesser-known topics, judged so by the experts; plus a **10-question hold-out** set never used while tuning |
| The web and catalogues change between runs | Record every retrieved source per run. Judgements are cached by (question, source id), so later runs only need new sources judged |
| Model randomness | 3 repeats per configuration; pinned model versions; report mean and range |
| Human judging cost | Full human judging on one repeat; the other two get automated metrics plus spot checks of 10% |
| Judge drift and disagreement | Written rubric with anchored examples; two independent judges; Cohen's κ ≥ 0.6 per dimension, else rubric revision; a third expert settles disagreements |
| Cost collides with production limits | Run in the isolated evaluation environment (`ops.eval_agents` already uses an isolated database), with its own token cap and provider quota, never against the production daily budget |

### C6.2 Automated metrics versus human judgements

| Dimension | Automated (code, every repeat) | Human editorial judgement (one repeat) |
|---|---|---|
| Research relevance | — | Relevance 0–3 per shortlisted source, per sub-question |
| Source diversity | Distinct `source_class` count; share non-scholarly; tier mix | — |
| Regional discovery | Share of regional questions with ≥ 1 regional or state-class source; share of sources in an Indian language | Is the regional source actually the right one? (yes/no) |
| Primary-source coverage | Share of gold must-find facts with a tier_1 source retrieved (matched by gold source ids or URL) | Confirms matches the code couldn't make |
| Historical accuracy | **Fabrication checks: 0 invented ids, quotes or numbers** (verbatim and seen-id checks) | Correctness of each proposed claim (correct, partly, wrong) |
| Citation support | Citations exist and point to evidence in the run; 0 uncited factual sentences | Does the cited evidence support the sentence? (supports, partly, no) |
| Contradiction detection | Recall against gold conflicts (by matched claims); count of conflict groups | False-conflict judgement |
| Cultural context | Share of gold context points matched (keyword-assisted, low weight) | Rubric 0–3: perspective, terminology, sensitivity, colonial-record bias |
| Research completeness | Sub-questions with evidence; must-find facts found; unfound facts reported as gaps | Were reported gaps real? (yes/no) |
| Efficiency | Time, tokens and cost per run (`agent_runs`, usage log) | — |

**Model-assisted pre-scoring** may draft human judgements only after its agreement with the experts reaches κ ≥ 0.6 on a calibration set. It is never the final score.

### C6.3 Scoring and gates

- Each dimension is scored 0–100 and reported separately. There is **no single blended score** to hide regressions.
- **Hard gates** (any change failing one is rejected): fabrications = 0; uncited factual sentences = 0; citation support ≥ 90%; accuracy not lower than baseline beyond its interval.
- **Soft targets** per phase are as in §A6, confirmed after the baseline.

### C6.4 Process and cost

- **Building the gold set:** two domain experts and one reviewer. About 2–3 hours per question (entities, must-find facts with sources, conflicts, context points, expected gaps), so about **60–90 expert hours** for 30 questions, plus 20 hours for the hold-out set and the rubric.
- **One judged round:** about 30–40 minutes per question per judge, so about **30–40 hours for two judges**. Later rounds drop sharply thanks to the judgement cache.
- **AI cost per round:** 30 questions × 3 repeats × the run's tokens. At today's Deep research ceiling of 200,000 tokens, that is up to about **18 million tokens per configuration**, nine times the production daily cap of 2 million. Money cost = tokens × the configured model prices (the app already computes this). Actual tokens per run are **Unknown** until the baseline.
- **Cadence:** a baseline before P1 changes; a full round at each phase exit and before any model or provider change; a 10-question core subset for day-to-day iteration.
- **Storage:** datasets in `tests/evaluation/datasets/` (versioned); results in `eval_runs` (existing); judgements in a new `eval_judgements` table (question, run, item, judge, dimension, score, note).

---

## C7. Migration and Backward Compatibility Plan

### C7.1 Principles (from the repo)

- Migrations only add things and are numbered after the latest (0017 today).
- Every new table gets row-level security.
- **Supabase is upgraded before merging** (the release order already in use).
- Nothing runs automatically on deploy.
- API changes add fields; nothing is removed from `/api/v1`.

### C7.2 Planned migrations

Numbers are assigned at build time; all are additive.

| # | Phase | Change | Backfill / compatibility |
|---|---|---|---|
| M1 | P0 | Row-level security switched on for the 26 original tables (SR-02), no policies (consistent with today, SR-15) | No data change; `ops.check` asserts it everywhere |
| M2 | P0 | Job fencing: `jobs.lease_token`, `lease_expires_at`; `job_attempts` (SR-14) | Existing jobs: nulls; the next claim sets them |
| M3 | P1 | `agent_runs`: `kind`, `gate`, `gate_version`, statuses `waiting_for_review` and `resuming`; `pipeline_steps`; partial unique index for one active research run per session | Existing runs: `kind` from `agent`; no status changes |
| M4 | P1 | Evidence key columns and `duplicate_of_id`; `evidence_captures`; proposal `fingerprint`, `supersedes_id`, `origin_step_id`, `origin_seq`; the unique indexes in §C2.3 | Backfill keys. **Existing duplicate evidence:** the oldest keeps the key; later ones get `duplicate_of_id` (excluded from the unique index) and are listed in a report. Existing duplicate pending proposals: the newest is kept pending, older ones are listed. **No row is deleted or changed in content** |
| M5 | P1 | `sources.source_class`, `authority_role`, `source_tier`; `tier_rules`; registry fields (access method, terms, rate limits, licence: CF-05) | §C4.1a mapping; `source_type` untouched |
| M6 | P1 | Entity tables (§C3.2) with visibility fields (§C3.6) | Empty; optional "propose entities from existing sessions" job (proposals only) |
| M7 | P1 | `research_results` (versioned; existing briefs readable through it); `eval_judgements` | Existing briefs unchanged |
| M8 | P2 | Evidence quality fields, `language`, `script`; `evidence_translations`; claim types `official_account`, `oral_account`, `tradition`; `conflict_groups` | `language` = `und`, then detected by a job; existing claim types unchanged |
| M9 | P2 | `document_chunks.ocr_confidence`; OCR job fields | Null = not OCR |
| M10 | P3 | Governance: `access_level`, `access_grants`, `consent_status`, `consent_records` (with allowed permissions), `usage_scope`, `rights_status`, `perm_flags`, `perm_scope`, `perm_stale`, `permission_epoch` on the records in §C4.6; the same filter columns on `embeddings`; `context_notes`; `claims.event_date`; `research_tasks` access-task columns | Defaults: access `team`, consent `not_required`, rights `unknown`. Flags are computed from those defaults, so visibility is unchanged for every existing record; publication and commercial use are denied until rights are recorded, which is the safe default |
| M11 | P4 | `document_chunks.start_ms`, `end_ms`, speaker; media fields on `documents` | Null |

**The order matters:**
- M10 (governance) must ship **before** any restricted material is captured, i.e. before oral history capture in P3.
- The `visibility` module (code) ships in P1, when reads go through it with everything at `team`, so later levels add filters without touching every read again.

### C7.3 Compatibility and rollout

- **Old paths stay working:** "Run research" (Scout) and "Run Deep research" remain until the new pipeline beats them on the benchmark. Then they become pipeline profiles with the same buttons.
- **Feature flags** (config): `PIPELINE_ENABLED`, per-provider enable switches, `TRANSLATION_ENABLED`, `OCR_ENABLED`. All default off in production until each phase exit.
- **Rules R2–R7** apply to decisions made after release. Existing supported claims are re-checked by a read-only report ("would now need review"), and editors decide.
- **Downgrades** exist for every migration, but drop new columns, so a backup comes first (existing guidance).
- **Production data:** each migration is run with `--sql` preview, then applied by the owner, then `ops.check`.

---

## C8. Final Implementation Roadmap

| Phase | Contents (in order) | Entry conditions | Exit criteria (proposed tests and checks) |
|---|---|---|---|
| **P0 — Trust, safety and operations** | **Safeguards:** CR-01 to CR-04; RA-06 per D-01. **Operations:** SR-01 logging and redaction; SR-02 row-level security (M1); SR-14 job fencing (M2); SR-04 Postgres CI. **Abuse and cost:** per-person rate limits on AI-starting endpoints and uploads (D-28); per-person share of the daily AI budget (configurable, §C8.2) with budget reservations so concurrent calls can't overshoot (D-32); cost cap counting every provider (SR-07); budget warning at 80%. **Uploads:** size limit checked from `Content-Length` and while streaming, before parsing (SR-11). **Configuration:** production refuses to start without `SUPABASE_URL`, `FILE_STORAGE=supabase` and its secret key, `API_CORS_ORIGINS` and `CRON_SECRET` (SR-03); `ops.check` reports each. **Backup and rollback:** before each migration, back up and verify (`ops.backup`, or Supabase's own backups if the plan includes them: U-08); preview with `alembic upgrade head --sql`; apply; `ops.check`. Code rollback = redeploy the previous version (the database stays ahead, which is supported). Database rollback = restore from the backup, not downgrade, unless the migration is metadata-only (M1). UX-07; `CLAUDE.md` refresh; review report for CR-01-affected claims. **Estimate: provisional**, about 2–3 weeks of build, excluding the blocker checks; to be re-estimated once U-03, U-07, U-08 and U-10 are cleared | D-01, D-28, D-32; blockers U-03, U-07, U-08, U-10 cleared before deployment (§C9.3) | §B11 regression tests plus the new P0 tests pass on SQLite and Postgres; row-level security check passes on Supabase; a stale-lease test can't overwrite a job; lease-loss tests (§C2.3 AC 7) and budget tests (§C8.2) pass; an oversized upload is refused before parsing; production start fails on missing configuration; a backup is restored once as a rehearsal |
| **P1 — Foundations** | Separate worker (D-08); M3, M4 (pipeline steps, keys, captures); `visibility` module with all reads routed through it (levels all `team`); model policy and Gemini schema checks; gold set and **baseline**; M5 source fields; M6 entities and resolver (S2), with §C3.6 visibility; M7 results; pipeline Phases 1–2 (S1–S9, R-draft) plus recompute; depth profiles | P0 done; D-07, D-08, D-09, D-16, D-19, D-20, D-24; expert panel engaged | Baseline recorded; the §C2.3 fault-injection tests pass; S1–S9 contracts' AC pass; no regression on the hard gates |
| **P2 — Sources and analysis** | Feasibility spikes per source class; polite fetcher; adapters in order of confirmed feasibility; OCR; M8, M9; Phase 3 (S10–S14, S17, R-final); "analyse new evidence" runs; rules R2, R3, R5; evidence grade (§C4.4) | P1 exit; D-03, D-04, D-10, D-11, D-22, D-23; spikes passed | Benchmark P2 targets met; grade tests pass; rules tested |
| **P3 — Governance, knowledge, geography, culture** | M10 and the community knowledge policy (**before** any capture); §C4.6 enforcement with the canary test; S15; rules R4, R6, R7; Geographic Research; timeline; connections; entity pages; Cultural Intelligence v1; access and field tasks; hand-offs; Discovery → session; story leads (S16) as a separate run | P2 exit; D-13, D-15, D-21, D-25, D-26 decided | Canary test passes; question-to-idea journey without retyping; cultural-context target met |
| **P4 — Media and production** | Video Intelligence (M11; transcription per D-12); image and audio evidence; film, music and newspaper sources (D-18); rights workflow (D-14); ideas → projects; export (CF-11); Cultural Intelligence v2 | P3 exit; D-12, D-14, D-18 | Timestamped quotes verified; rights shown on all media in dossiers and ideas; canary test extended to media |
| **Alongside** | SR-06 beyond P0 limits, SR-08 to SR-13, UX items. (SR-05 and D-05 are tied to boundary B-2, §C8.1) | — | — |

### C8.1 Release boundaries (hard gates)

| Boundary | Statement | What is not allowed until it is met | Evidence that it is met |
|---|---|---|---|
| **B-1** (after P0) | Row-level security from P0 is a **backstop for Supabase's public roles only**. It is **not** application privacy: every member can still see every session and document (SR-05) | Describing the product as having private projects, or onboarding anyone who shouldn't see all workspace content | Row-level security check passes; documentation says so |
| **B-2** (P1 `visibility` module, plus per-project privacy per D-05) | All reads go through `visibility` and `decide`. Project isolation works | **Private projects and external collaborators.** No external collaborator accounts, and no project marked private, before B-2 | Registry test (every public read function uses `visibility`); project-isolation tests across API, search, Copilot, exports and timelines |
| **B-3** (P3 governance) | M10, the six permissions, the D-15 policy and the canary test (§C4.6) are all in place | **Capturing restricted, sacred or consent-dependent community knowledge** (oral histories, community materials). Before B-3 there is no technical way to restrict such material, so the team doesn't upload it (a process control, stated on the upload form) | Canary test passes; D-15 approved; consent records working |

### C8.2 Daily AI budget share (configurable)

| Setting | Meaning | Default |
|---|---|---|
| `AI_USER_DAILY_SHARE` | Fraction of the workspace's daily AI budget one person may use | 0.40 (allowed 0.05–1.0) |
| `AI_SHARED_RESERVE` | Fraction of the daily budget kept free for others before anyone may borrow beyond their share | 0.25 |
| Per-person override | An **owner** may set any person's share (0.05–1.0), with a reason and an optional expiry; audited | None |

**Rule**, checked before each AI call alongside the existing workspace cap:
- A call is allowed if the workspace cap isn't exceeded, **and** either:
  - (a) the person's usage today is below their share; or
  - (b) the workspace's unused budget today is at least `AI_SHARED_RESERVE` × the cap. This is borrowing unused capacity, recorded in the usage log.
- Borrowing stops as soon as the remaining budget falls to the reserve, so a single person can't drain the day.
- Budget counts every provider, including fallback (SR-07).
- **Atomicity: reservations (required in P0, recommended).** Without them, the check reads totals and then calls, so parallel calls can overshoot: today up to (concurrent calls) × (largest call). The per-person share and borrowing rule above are race-sensitive, so P0 adds reservations:
  1. Before a call, in one transaction holding `pg_advisory_xact_lock(<workspace budget key>)` (SQLite: `BEGIN IMMEDIATE`), compute **used today + active reservations + this call's estimate**, for both the workspace and the person. Apply the cap, share and reserve rules. If allowed, insert an `ai_budget_reservations` row (person, estimate, expiry in 10 minutes).
  2. The estimate = input tokens (known before the call, counted conservatively) + the call's `max_output_tokens`, so actual usage can't exceed it.
  3. After the call, one transaction writes the usage log (actual tokens, existing) and deletes the reservation. On failure the reservation is deleted. If the process dies, it expires.
  4. Fallback attempts reserve again for the fallback provider's estimate.
  5. Result: **no overshoot of the workspace cap or a person's share**, other than from provider token counts that exceed the configured maximum (provider error, logged).
- **Deferral is allowed only under D-32**, and only while all of these hold:
  - a single API process with worker concurrency ≤ 2 (no separate worker yet);
  - the per-person share set to 1.0 (that is, share enforcement off);
  - accepting a documented maximum overshoot of 2 × (largest call's input + output) per day.

  Reservations become mandatory when any condition stops holding, and in any case before the separate worker ships (P1, D-08).
- **Budget acceptance tests** (proposed):
  - (a) 10 concurrent calls whose estimates together exceed the remaining budget: the sum of admitted estimates ≤ the remaining budget, and the rest are refused with a clear message;
  - (b) a person at 39% with two concurrent calls each worth 5%: at most one is admitted when the reserve rule doesn't apply;
  - (c) borrowing stops exactly at the reserve;
  - (d) a crashed call's reservation expires and frees budget;
  - (e) fallback attempts reserve and settle separately;
  - (f) actual usage below the estimate releases the difference on settle.

**AC** (proposed tests):
- a person at their share is refused while the reserve is reached, and allowed while unused capacity is above it;
- an owner override changes the limit and is audited;
- fallback-provider usage counts.

**Critical path:** P0 → worker, fencing, keys and steps → `visibility` module → entities → Phases 1–2 → baseline-confirmed improvements → providers → Phase 3 → governance before any restricted capture.

The gold set (expert time) runs in parallel from the start of P1 and gates the end of P1.

---

### C8.3 P0 execution plan

**Gate status (checked 2026-12-04, from the repository only):**

| Gate | Status | Evidence |
|---|---|---|
| AP-1 architecture | **Approved 2026-12-04** | Product owner, in the engineering session; recorded in §C9.1 |
| AP-2 P0 build | **Authorised 2026-12-04** | As above |
| D-01, D-28, D-32 | **Decided 2026-12-04: recommendations accepted** | Recorded in §C9.2 |
| U-03, U-07, U-08, U-10 | **Not cleared** | Each needs dashboard or database access the engineering session doesn't have (§C9.3) |

P0 build is authorised. **Deployment** still waits for U-03, U-07, U-08 and U-10. (On the first check earlier the same day, none of the gates was recorded and no code was written.)

**How every task is delivered:**
- **Branch and review:** one branch and pull request per task (or per small group), never merged by its author.
- **Checks:** pyflakes, `pytest` on SQLite and Postgres, and the web build if `web/` changes.
- **Records:** `CHANGELOG.md` and this tracker updated.
- **Owner:** engineering builds; the product owner reviews and merges.
- **Completion evidence:** the merged pull request, the CI run showing the named tests passing, and, for migrations, the `alembic upgrade head --sql` preview attached to the pull request.
- **Migrations:** additive only, numbered from 0018, never run on deploy. Each new Postgres table has row-level security enabled in the same migration.
- **Rollback:**
  - code: redeploy the previous version (the database stays ahead, which is supported);
  - additive migrations: leave in place or restore from the pre-migration backup (§C8 P0 row).
- **No weakening:** evidence-rule fixes have no feature flag that would let a rule be switched off. Flags are used only for limits and new refusals, so they can be relaxed without touching evidence rules.

**Order and tasks:**

| # | Task (finding) | Files and services | Depends on; migration | Acceptance tests (to write) | Rollback and verification |
|---|---|---|---|---|---|
| T1 | **Postgres in CI** (SR-04) | `.github/workflows/checks.yml` (reconcile with the uncommitted `ci.yml` in the main checkout, with its author) | AP-2; none | The CI job runs the full suite on Postgres 17 and fails the check on failure | Revert the workflow. Verify: one green Postgres run on the pull request |
| T2 | **Logging and redaction** (SR-01) | `core/logging_config.py`, `api/main.py` startup | T1; none | A line containing a Google key, `sb_secret_…`, a bare JWT or a bearer token is masked; `LOG_FORMAT=json` emits JSON | Revert. Verify: tests, plus local startup logs |
| T3 | **Contradiction un-verifies** (CR-01) | `services/evidence_service.py` (`link_evidence`), audit log | T1; none | Supported claim + new contradicting link → `pending_review` (or `disputed` when the rules allow), audited. The dossier and Idea Lab drop it from verified material. A supporting link changes nothing | Revert. Verify: tests; read-only report of claims affected in the past (T14) |
| T4 | **Strict gap sentences** (CR-02) | `services/copilot_grounding.py`, `services/brief_service.py`; prompt version bump and `python -m prompts.lock` only if prompt text changes | T1; none | "Not found in the sources, but in 1857 X happened" is removed in Copilot and the brief; a plain gap sentence is kept; dates, numbers and extra clauses after the prefix are removed | Revert. Verify: tests |
| T5 | **Minimum Analyst basis** (CR-03, P0 part) | `services/ai_assist_service.py`, `agents/analyst.py`; review UI shows the basis (`web/`) | T1; none | A basis under the minimum (proposed: 8 words, or the whole source sentence if shorter) is refused with a reason; the reviewer sees the basis | Revert. Verify: tests, web build |
| T6 | **Server-side AI suggestions** (CR-04) | `services/ai_assist_service.py`, `api/evidence.py` (check moves into the service), new `ai_claim_suggestions` table | T5; **migration 0018** (new table, row-level security) | A forged payload is refused; evidence from another session is refused; import is by suggestion id, in one transaction; an existing API client still gets a clear error, not a crash | Revert code; the table can stay. Verify: tests on both databases |
| T7 | **Job fencing** (SR-14; §C2.3 protocol) | `agents/jobs.py` (`_claim`, `_finish`, heartbeat, orphan recovery), `core/models.py`, new `job_attempts` | T1; **migration 0019** (`lease_token`, `lease_expires_at` on `jobs`; `job_attempts`) | §C2.3 AC 2 (a stale worker can't change a row) and AC 7 (a)–(e) lease loss, run on Postgres with injected delays; existing job tests unchanged | Revert code; the columns stay, nullable. Verify: Postgres CI run |
| T8 | **Row-level security by migration** (SR-02) | **migration 0021** (renumbered: T11 took 0020): enable row-level security on the 26 tables from 0001–0009 (no-op where already on); `ops/check.py` reports any table without it | T1. **Deployment blocked by U-07, U-08, U-10** | A fresh Postgres built from migrations has row-level security on every table; `ops.check` fails on a table without it; the API still works under the expected role | Metadata-only migration: downgrade is allowed. Verify: CI on a fresh database; `ops.check` |
| T9 | **Upload limit before parsing** (SR-11) | `api/documents.py`, `services/document_service.py`, `services/fulltext_service.py` | T1; none | An oversized `Content-Length` is refused before reading the body; a lying or missing header is stopped while streaming; a normal upload still works | Revert. Verify: tests |
| T10 | **Cost cap counts every provider** (SR-07) | `services/llm_service.py` (prices for the fallback provider; an unknown price counts at the highest configured price, so it never counts as $0) | T1; none | A fallback call adds a non-zero cost; the cap trips on fallback-only usage | Revert. Verify: tests |
| T11 | **Budget share and reservations** (§C8.2) | `services/llm_service.py`, `services/usage_service.py`, new `ai_budget_reservations`; settings `AI_USER_DAILY_SHARE`, `AI_SHARED_RESERVE` | T10; **needs D-28 and D-32**; **migration 0020** (built first, so numbered before T8) | §C8.2 budget tests (a)–(f); a person's share and the reserve are applied with `actor_id` from `ai_usage_logs` | Setting the share to 1.0 disables share enforcement without code changes. Verify: Postgres concurrency tests |
| T12 | **Per-person rate limits** (D-28) | New `services/rate_limit_service.py`, applied in the services that start AI work or uploads. *As built:* counted in a small `rate_limit_events` table (in migration 0020), because counting existing rows can't be made safe against parallel requests or tell a person's request from a job's work | T1; **needs D-28** | Request 31 within 10 minutes is refused with a plain message and a retry time; upload 21 within an hour is refused; one active run per person, plus one per session | Flag `RATE_LIMITS_ENABLED` (default on). Verify: tests |
| T13 | **Deep research source gate** (RA-06) | `agents/deep_research.py`, `services/research_service.py` or `proposal_service.py`, the Deep research page (`web/`) | T1; **needs D-01** | With the recommended option, the run pauses at the shortlist; nothing is accepted until a person approves (one click for all); the page states this | Revert. Verify: tests, web build, a browser check locally |
| T14 | **Configuration refusals** (SR-03), in two releases | `config.py`, `ops/check.py` | T1. **Deployment of the refusal blocked by U-03** | Release 1: `ops.check` warns on missing `SUPABASE_URL`, `FILE_STORAGE=supabase` with its secret key, `API_CORS_ORIGINS`, `CRON_SECRET`. Release 2: production refuses to start without them | Release 1 is harmless. Release 2 is reverted by redeploying. Verify: tests for each missing value |
| T15 | **Clean-up** (UX-07; CR-01 report; `CLAUDE.md`) | `web/src/app/research/[id]/copilot/copilot-chat.tsx:105` ("classic app"); read-only `ops` report listing claims that were supported while contradicted; `CLAUDE.md` refresh (its pyflakes command still names `app.py`, `app_pages` and `ui`, removed with Streamlit) | T3; none | Text removed; the report changes no data | Revert. Verify: web build; the report runs read-only |
| T16 | **Backup and restore rehearsal** (U-08, U-10) | `ops/backup.py`, runbook in `docs/` | Owner access to Supabase; none | Restore one backup to a scratch database; `ops.check` passes on it | Operational task, no rollback. Evidence: dated record of the rehearsal |

**Progress:**
- **Batch 1 (`p0-batch-1`):** T1–T5 built.
- **Batch 2 (`p0-batch-2`):** T6, T7 and T9 built. T7 covers in P0: the job's own row and run, the agent runtime's timeline and run status, and a lease check before every model call. Services called by an agent's tools still open their own transactions, so a tool call in progress when the lease is lost can still commit its proposal. Those writes, and resuming from stored steps (AC 7 (a) and (d)), come with P1's pipeline steps.
- **Batch 3 (`p0-batch-3`):** T10, T11 and T12 built. Migration 0020 adds `ai_budget_reservations`, `ai_budget_overrides`, `rate_limit_events` and `ai_usage_logs.budget_borrowed`, with row-level security on the new tables. T8's migration is renumbered to 0021. Usage rows now record the person (`ai_usage_logs.actor_id` was never filled in before), so shares count from batch 3 onwards only.
- **Migrations 0018, 0019 and 0020 are not applied anywhere.** The API refuses a database that is behind the code, so batches 2 and 3 must not be merged until Supabase has been upgraded. That upgrade waits for U-08 and U-10 (a verified backup and a restore rehearsal).

**What can start on AP-2 alone:** T1–T10, T14 (release 1) and T15. T11 and T12 also need D-28 (and T11 needs D-32); T13 needs D-01.

**Baseline before any P0 change** (run 2026-12-04 on `b8d31f7` plus this plan; SQLite only): `pytest`: 525 passed, 1 skipped (needs `RR_TEST_POSTGRES_URL`), 16 deselected (live tests, not run). pyflakes on the existing paths: no findings. Postgres hasn't been run locally; that is T1.

**Exit for P0 (from §C8):** all tests above pass on SQLite and Postgres; the §B11 regression tests pass; T16 is done once. Then the product owner decides on deployment. Migrations 0018–0021 are applied by hand, after a verified backup, never on deploy.

## C9. Open Decisions, Approvals, Blockers and Readiness

### C9.1 Sign-off register

**(A) Architecture approval**: approves the design as the blueprint. It authorises no build work.

| # | Item | Approver | Status |
|---|---|---|---|
| AP-1 | Part C version 3.3 as the implementation blueprint | Product owner; founders' review | **Approved by the product owner, 2026-12-04** |
| AP-3 | Source fields (§C4.1a), rules R1–R7, evidence grade (§C4.4) | Product owner, with domain expert review | Awaiting approval |
| AP-4 | Entity identity and visibility rules (§C3.3, §C3.6) | Product owner | Awaiting approval |
| AP-5 | Evaluation process, expert hours, evaluation token budget (§C6) | Product owner; founders (budget) | Awaiting approval |
| AP-6 | Run lifecycle, readiness, recovery and fencing (§C1.2, §C1.4, §C2.3) | Product owner (engineering review) | Awaiting approval |
| AP-7 | Six permissions, consent scope, fail-closed rights, read-time enforcement, withdrawal, canary test (§C4.6) | Product owner; founders (rights policy) | Awaiting approval |
| AP-8 | Release boundaries B-1 to B-3 (§C8.1) | Product owner | Awaiting approval |
| AP-9 | Citation classes (§C2.4) | Product owner | Awaiting approval |

**(B) P0 build authorisation**: a separate go-ahead to start building P0.

| # | Item | Approver | Status |
|---|---|---|---|
| AP-2 | Start P0 (scope in §C8, estimate provisional) | Product owner | **Authorised by the product owner, 2026-12-04**, with D-01, D-28 and D-32 decided the same day. The operational blockers in (D) must be cleared before the related P0 items are **deployed** (code can be built and tested meanwhile) |

**(C) Owner decisions:** listed in §C9.2, each with an owner role and the phase that needs it. Decisions needed for P0: **D-01, D-28, D-32**.

**(D) Operational blockers:** listed in §C9.3, each with a required action and who does it.

### C9.2 Owner decisions

Owner roles:
- **PO:** product owner.
- **F:** founders.
- **PO+X:** product owner with the domain expert panel.
- **PO+E:** product owner with engineering.

Every decision below is open except D-06 (settled) and D-01, D-28 and D-32 (decided 2026-12-04).

| ID | Decision | Recommendation | Needed by |
|---|---|---|---|
| D-01 (PO) | Deep research source acceptance | Pause at the shortlist checkpoint, with "approve all". **Decided 2026-12-04: accepted** | P0 |
| D-02 (PO) | Idea Lab inputs | Verified plus labelled disputed; update `CLAUDE.md` | P3 |
| D-03 (F) | Paid web search | Only after tiers and resolver exist (P2), capped, tier_3 only | P2 |
| D-04 (PO) | Team email for Crossref and Unpaywall | Yes, a shared team address | P2 |
| D-05 (PO) | Per-project privacy | Before external collaborators join; enforced through the `visibility` module | Alongside |
| D-06 (PO, settled) | Cultural, Video and Geographic scope | **Settled: in scope** | — |
| D-07 (F) | AI models | Per-task models, pinned, benchmark-gated | P1 |
| D-08 (F) | Worker hosting | Separate Render background worker (paid) | P1 |
| D-09 (PO+E) | Entity storage | Postgres tables | P1 |
| D-10 (PO) | Fetching archives and government sites | API or bulk, then polite page fetching, then manual capture | P2 |
| D-11 (PO+X) | Translation | Spike two options on the benchmark | P2 |
| D-12 (PO+E) | Transcription | Spike on Indian-language samples | P4 |
| D-13 (PO+E) | Maps | OpenStreetMap-based, within its usage policy | P3 |
| D-14 (F) | Rights scope | Metadata first, workflow later | P4 |
| D-15 (PO+X) | Community knowledge and consent policy | Write and approve before any capture | P3 |
| D-16 (PO) | Research standard of record | Adopt §A2, §A3 and Part C; record in `CLAUDE.md` | P1 |
| D-17 (PO) | "Canon" | Verified claims and accepted dossier sections | — |
| D-18 (F) | Licensed newspaper archives | Decide in P4 with cost | P4 |
| D-19 (PO+E) | PostGIS | Not yet: lat/lon plus GeoJSON | P1 |
| D-20 (PO) | Entity scope | Workspace-wide identity with scoped knowledge (§C3.6) | P1 |
| D-21 (PO) | Hand-offs and story-lead start | Suggest by default; automatic per session setting later | P3 |
| D-22 (PO+X) | Rule R2 | Adopt: tier_3, unverified or unassigned never sole support | P2 |
| D-23 (PO+X) | Rule R5 | Adopt, with the verifier's confirmation recorded | P2 |
| D-24 (F) | Expert panel | Name 2–3 domain researchers and a reviewer; approve hours | P1 |
| D-25 (PO+X) | First states for regional sources | Three states from current projects | P3 |
| D-26 (PO+E) | Database role for the API | **Keep the owner connection now**, with all enforcement in services. Revisit a non-owner role with row policies together with D-05 (needs per-request identity in the connection, which is a larger change) | P3 |
| D-27 (PO) | Show that hidden records exist? | **No**: no counts or hints, to avoid inference | P1 |
| D-28 (PO) | P0 rate limits and budget share | **Start with:** AI-starting requests 30 per person per 10 minutes; uploads 20 per person per hour; one active run per person (existing) plus one per session; `AI_USER_DAILY_SHARE` 0.40 and `AI_SHARED_RESERVE` 0.25, with owner overrides (§C8.2). Adjust from usage data. **Decided 2026-12-04: accepted** | P0 |
| D-30 (PO+X) | Rank of project sources | **Rank 2, with tier_2**: eligible support, never "tier_1 present" | P2 |
| D-31 (PO) | Evidence grade per viewer | **Yes**: computed on the evidence the viewer can see, so grades never leak hidden evidence | P2 |
| D-29 (PO) | Waiting runs | Flag stale after 14 days; never auto-close; a person can close | P1 |
| D-32 (PO+E) | Budget reservations in P0 | **Build them in P0** (§C8.2). Defer only under the stated conditions, with a documented overshoot bound. **Decided 2026-12-04: build in P0** | P0 |

### C9.3 Operational blockers

| Blocker | Blocks | Required action | Who |
|---|---|---|---|
| **U-03:** Render environment variables unknown | Deploying the P0 configuration refusals | Check the Render dashboard; set `FILE_STORAGE`, `SUPABASE_SECRET_KEY`, `API_CORS_ORIGINS`, `CRON_SECRET`, `SUPABASE_URL` before deploying | Owner with Render access |
| **U-07:** database role behind `DATABASE_URL` | Deploying the P0 row-level security migration; boundary B-1 | Run (read-only): `select current_user, (select rolbypassrls from pg_roles where rolname = current_user)`. Expected: owner or bypass (consistent with production working while row-level security is already on). If not, add policies before the migration | Owner with Supabase access |
| **U-08:** production backup capability unknown | Any P0 migration | Confirm the Supabase plan's backups, or schedule `ops.backup` with off-site copies | Owner with Supabase access |
| **U-10:** restore never rehearsed | Any P0 migration | Restore one backup to a scratch database; run `ops.check` | Engineering, with the owner |
| **U-09:** caching of user-specific web requests unverified | Boundary B-2 | Review every server-side fetch for caching (code review, no production access needed) | Engineering (P1) |
| D-24 expert panel not named | P1 exit (baseline) | Name 2–3 researchers and a reviewer; approve hours | Founders |
| D-08 worker budget | P1 | Approve a paid worker service | Founders |
| D-05 per-project privacy | Boundary B-2 | Decide timing | Product owner |
| Feasibility spikes (U-06) | P2 adapters | Run in early P2 | Engineering |
| D-15 policy and boundary B-3 | Restricted community capture (P3) | Draft with the experts; approve; canary test | Product owner and expert panel |

### C9.4 Remaining contradictions to resolve

| # | Contradiction | Resolution proposed |
|---|---|---|
| 1 | `CLAUDE.md`: "Idea Lab uses verified claims only" vs today's code and D-02 (disputed, labelled) | Decide D-02, then update `CLAUDE.md` (or the code) to match |
| 2 | `CLAUDE.md`: "CI also runs the whole suite on PostgreSQL" vs CI (SQLite only, SR-04) | Fixed by P0 SR-04 |
| 3 | `CLAUDE.md`: "Any new table on PostgreSQL needs row-level security" reads as protection, but it means deny-all to public roles only (SR-15) | Reword in the `CLAUDE.md` refresh: services enforce access; row-level security is a backstop (boundary B-1) |
| 4 | `CLAUDE.md` rule 1 (agents only propose) vs Deep research auto-approval (RA-06) | D-01 |
| 5 | `CLAUDE.md` layout and pyflakes command still list removed Streamlit files | P0 `CLAUDE.md` refresh |
| 6 | `docs/DEPLOYMENT.md` presents `ops.backup` as the backup method, but nothing runs it in production | U-08 |
| 7 | The Research Studio brief component labels every brief "Draft from unreviewed quotes" (hard-coded, RA-08), while §C2.4 distinguishes drafts and finals | Fixed when R-final ships (P2); until then the label stays, and it is accurate, because today's briefs are all drafts |

Version 3.3 also resolves:
- creative use being implied by other consent (now separate, §C4.6);
- publication with unknown rights (now fails closed);
- fencing checked per statement rather than per transaction (§C2.3);
- budget overshoot left open (reservations, D-32).

Version 3.2 also resolves:
- R-draft citations vs approved-only output (§C2.4);
- the single access level vs separate permissions (§C4.6);
- group-level vs item-level eligibility in the grade (§C4.4);
- row-level security described as if it gave privacy (§C8.1).

Version 3.1 also resolves these version 3 contradictions:
- claims built from unreviewed evidence (now S10 uses approved evidence only, §C1.2);
- claim-text uniqueness vs people's freedom to write claims (removed, §C2.3);
- "tier" vs `source_type` (§C4.1a);
- workspace-wide entities vs private projects (§C3.6);
- `confidence_level` vs computed grade (kept separate, §C4.1).

### C9.5 Final readiness verdict

| Phase | Verdict |
|---|---|
| **P0** | **Specified; buildable on authorisation.**<br>- Build may start when AP-1 is approved and AP-2 authorised, with D-01, D-28 and D-32 decided.<br>- **Deployment** of the configuration refusals and the migrations waits for U-03, U-07, U-08 and U-10.<br>- The estimate is provisional.<br>- No test has been written or run; nothing is production-ready until its tests exist and pass. |
| **P1** | **Specified and implementable** after AP-3 to AP-9 and decisions D-07, D-08, D-09, D-16, D-19, D-20, D-24, D-27, D-29. It delivers boundary B-2 only if D-05 is built with it. The expert panel is the long-lead item: start it now |
| **P2** | **Not ready:** depends on feasibility spikes for India-first sources. The analysis design (Phase 3, grade, rules) is complete; D-30 and D-31 are needed |
| **P3–P4** | **Design-complete, not build-ready:** depends on earlier phases and on D-12 to D-15, D-18, D-21, D-25, D-26 |

The architecture is internally consistent as far as this review can establish. The remaining contradictions (§C9.4) are documentation or decision items, not design gaps.

### C9.6 Main risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Indian archives offer no usable access | High | High | Feasibility spikes first; manual capture and access tasks as first-class paths |
| Expert time unavailable | Medium | High | Start the gold set in P1 week 1; core-10 subset |
| Model quality on Indian-language text | Medium | High | Benchmark per language; translation stays an aid; R5 |
| Pipeline complexity slows delivery | Medium | Medium | Reuse services; ship Phases 1–2 first; flags |
| Cost growth | Medium | Medium | Per-task models, per-person shares, cost cap on every provider, separate evaluation budget |
| Restricted knowledge leaks | Low (after P3) | High | `visibility` module from P1; canary test; D-15 before capture |
| Turning on the configuration refusals breaks production | Medium | High | Set values first (U-03); refusals come with `ops.check` warnings one release earlier |
| Migration collisions with existing duplicates | Medium | Low | M4 keeps duplicates, linked and reported |

---

# Part A — Product Alignment Review (version 2)

## A1. Product Vision Alignment Report

**Vision (from the product itself):** *"Discover the world. Understand its stories. Find the cinema within them."* The governing rule: *never confuse a compelling story with a verified historical fact.*

**Intended journey:** Question → Discovery → Research → Evidence → Understanding → Connections → Insights → Story Opportunities → Creative Development.

| Product pillar | What the vision requires | Today | Alignment |
|---|---|---|---|
| **1. Cultural intelligence** | Understands communities, practices, traditions, languages, regions, sensitivities and multiple perspectives; India-first | Plan has cultural *sensitivity notes*; nothing else (MM-01) | **Missing** |
| **2. Research discovery** | Finds material across archives, government records, gazetteers, museums, newspapers, oral history, film, music and literature, in many languages | One English-centred scholarly catalogue (OpenAlex); nightly Discovery on the same catalogue (RA-01) | **Partial (narrow)** |
| **3. Evidence management** | Exact, located evidence from text, image, audio and video; provenance; source authority; corroboration; conflicts kept explicit | Strong for PDF/DOCX text: verbatim quotes, locators, verification rules, citation audit. No source tiers, no media evidence, defects CR-01 to CR-04 | **Partial (strong core)** |
| **4. Knowledge** | Entities, places, timelines and connections build up into reusable knowledge across projects | Keyword and meaning search over records; no entities, places, timeline or connections (MM-05) | **Partial (search only)** |
| **5. Cinematic story development** | Story opportunities grounded in evidence; labelled fact vs speculation; development into projects; rights awareness | Idea Lab with labelled concepts and scores; Writer for dossiers; ideas not linked to projects; no rights tracking | **Partial** |
| **Cross-cutting: trust** | People decide; agents propose; everything cited | Mostly enforced in code; gaps CR-01 to CR-04 and RA-06 | **Partial (fix first)** |
| **Cross-cutting: video and geography** | Video Intelligence; Geographic Research | Not built (MM-02, MM-03) | **Missing** |

**Overall:** the product today is a **well-guarded scholarly-evidence workspace**. That is roughly 40% of the intended platform. It covers the evidence and dossier core well, but not the cultural, discovery, knowledge-graph, geographic, video and India-first source parts that make it *Research Room* rather than a citation manager. The existing core is the right foundation: the trust rules, the proposal model and the services layer should be kept and extended, not replaced.

**What changes from version 1 of this audit:**
- Cultural Intelligence, Video Intelligence and Geographic Research move from "optional, decide later" to **in scope, phased** (§C8).
- The entity model moves earlier, because almost every missing pillar depends on it.
- The research agent gets a full operating specification (§A2) and an India-first source strategy (§A3).

---

## A2. Research Agent Operating Specification

**Mission.** Turn a research question into traceable, India-aware research that:
- finds the right material across source classes and languages;
- captures exact evidence;
- keeps corroboration, conflict and uncertainty visible;
- hands verified understanding to story development.

The agent never decides what is true; people do.

**Design rules** (carried over from the current code, which already enforces most of them):
1. **Agents propose; people decide.** Every registration, verification and acceptance goes through a person's approval.
2. **Only what was retrieved.** The agent may cite only sources and spans it retrieved in the run. It never invents sources, URLs, quotes, dates or numbers.
3. **Snippets are leads, not evidence.** Evidence is an exact span from the retrieved item, with a locator.
4. **Conflicts are kept, never silently resolved.**
5. **Confidence is computed from evidence** (tier, independence, agreement), never taken from the model's own estimate.
6. **Original language first.** Evidence is stored in its original script. Any translation or transliteration is a labelled aid, never evidence.
7. **Limits and budgets are code**, scaled by the chosen depth.
8. **Deterministic stages where judgement isn't needed** (retrieval, extraction checks, scoring). Agent loops only where judgement matters (search strategy, relevance).

**Operating stages.** For each stage: what it does, who acts, what it outputs, and today's state.

| # | Stage | What it does | Actor | Output | Today |
|---|---|---|---|---|---|
| 1 | **Question understanding** | Classify the question: event, person, place, practice or tradition, artwork or film or music, institution, period, reception or representation. Detect depth, languages and sensitivity. Ask when ambiguous | Model; person answers questions | Typed question, constraints, ambiguities | **Partial**: plan sharpens the question; no typing, no clarifying questions |
| 2 | **Entity resolution** | Identify people, places (with historical names), polities, communities, works, periods, events. Resolve to candidate identities (for example Wikidata), with aliases in Indian languages and spellings. Never assume one meaning ("Kalinga": ancient polity vs later region) | Code (resolver) + model; person confirms ambiguous ones | Entities with aliases, dates and places; open ambiguities | **Missing** |
| 3 | **Research decomposition** | Split into sub-questions (who, what, when, where, why, how, reception, representation, legacy), each with the evidence it needs and the source classes likely to hold it | Model; person reviews the plan | Plan: sub-questions × evidence needed × source classes × depth | **Partial**: plan has sub-questions and source *categories*, but execution ignores them (RA-02) |
| 4 | **Source routing** | Map each sub-question to source classes, then providers (§A3), with tier policy: Tier 1 first, Tier 2 for interpretation, Tier 3 for leads only. Generate queries in English, the relevant Indian languages and spelling variants | Code (routing table) + model (queries) | Search plan per sub-question | **Missing**: one provider |
| 5 | **Search and discovery** | Run searches within budgets per sub-question. Record every query, provider and result count | Agent loop | Candidate list with provenance | **Partial**: OpenAlex only, 4–6 keyword searches |
| 6 | **Candidate assessment** | Score each candidate: tier and authority, relevance to the sub-question, access (open, closed, physical), duplicates, retractions, dependence on other sources | Code scores + model reasoning on the full abstract or description | Ranked shortlist per sub-question, with reasons | **Partial**: model sees a title and 160 characters of abstract (RA-04) |
| 7 | **Human shortlist gate** | A person approves sources, one click for all, or adjusts. Closed or physical items become *access tasks* | Person | Registered sources; access tasks | **Partial**: Scout path yes; Deep research auto-accepts (RA-06) |
| 8 | **Retrieval** | Fetch full texts; OCR scanned pages; transcribe audio and video; follow official pages. For closed or offline material, create an access or visit task (archive visit, interview, purchase) | Code | Documents, pages, transcripts, with locators | **Partial**: open-access PDFs only; OCR planned (CF-12); no media; no access tasks |
| 9 | **Evidence extraction** | Copy exact spans (text, transcript segment with timestamp, image region with caption), with locator, in the original script; translation shown as an aid | Model proposes; code checks spans word for word | Evidence proposals | **Current** for text (quotes checked word for word); **Missing** for media and multilingual handling |
| 10 | **Claim normalisation** | Turn evidence into atomic, attributed claims typed as fact, interpretation, tradition or legend, oral account, or official position. Hedge wording to the evidence | Model proposes; code checks basis; editor verifies | Claim proposals | **Partial**: claim text unchecked against evidence (CR-03); no "tradition or legend" or "oral account" types |
| 11 | **Corroboration** | For each claim, count *independent* supporting sources (using the shared-origin records) by tier | Code | Corroboration level per claim | **Partial**: shared-origin records exist (CF-01); not used to grade claims |
| 12 | **Contradiction handling** | Detect disagreements (dates, names, causes, numbers, interpretations). Group them; record the point of disagreement and each side's sources; never reconcile silently | Model proposes; code stores conflict groups; editor decides status | Conflict groups; claims marked disputed | **Partial**: Analyst proposes contradictions; a later contradiction doesn't reset a verified claim (CR-01); no conflict groups |
| 13 | **Gaps and coverage** | Per sub-question: sources found, evidence found, agreement, what is still unknown, and *what would close the gap* (a named source class, archive visit, interview, language expertise) | Code computes; model words it | Coverage report | **Partial**: brief "Gaps" section only (CR-02 risk) |
| 14 | **Confidence** | Rule-based grade per claim and per sub-question from tier, independence, agreement and recency of review. Shown as text, never by colour only | Code | Confidence labels | **Partial**: editors set `confidence_level` with a rationale; no computed grade |
| 15 | **Cultural context** | Note the communities concerned, their own accounts and terms, contested representations, sacred or restricted knowledge, consent needs, and colonial-record bias | Model proposes; person reviews | Cultural context notes linked to entities and claims | **Partial**: plan sensitivity notes only |
| 16 | **Story opportunities** | From verified and (labelled) disputed claims: tensions, turning points, characters, places, visual and sound potential, unanswered questions as narrative hooks. Every element labelled verified, disputed, interpretation or speculation | Model proposes; editor shortlists | Idea Lab concepts linked to claims and entities | **Partial**: Idea Lab exists; label defects (CR-05); no link to entities or places |
| 17 | **Escalation** | Stop and ask a person on conflicting authoritative sources, high-consequence uncertainty, sensitive cultural material, no credible evidence, or inaccessible key source | Code rules | Escalation notes | **Missing** |

**Output contract** (Proposed). Each run produces a stored `ResearchResult`:
- question, entities, sub-questions;
- per sub-question: queries and providers tried, sources found, evidence, claims proposed, corroboration, conflicts, coverage, confidence, unknowns, next actions;
- cultural context; story leads;
- run trace (model, prompt versions, tokens, cost, time).

The brief, Copilot, dossier and Idea Lab read from it.

**Depth profiles** (Proposed; limits in code):

| Depth | Sub-questions | Searches | Sources shortlisted | Passages read | Languages |
|---|---|---|---|---|---|
| Quick scan | ≤3 | ≤6 | ≤5 | ≤10 | English + 1 |
| Standard | ≤5 | ≤15 | ≤10 | ≤30 | English + relevant languages |
| Deep investigation | ≤8 | ≤40 | ≤20 | ≤80 | All relevant languages and scripts |

**Prohibited:**
- fabricating sources, URLs or quotes;
- citing unretrieved content;
- treating snippets, translations or encyclopedia text as evidence;
- silently resolving conflicts;
- turning inference or legend into fact;
- overwriting verified evidence;
- scraping behind logins or paywalls, or against a site's terms.

---

## A3. India-First Source Ecosystem Strategy

**Principle:** route each sub-question to the source classes most likely to hold *primary* evidence, in the relevant languages, and label every source with a tier.

**Tiers** (from the governance spec):

| Tier | Meaning | Use |
|---|---|---|
| **Tier 1** | Primary or official: government, archives, official records, original documents, official museums and academies | Evidence |
| **Tier 2** | Scholarly and specialist: academic publishers, peer review, established heritage institutions | Interpretation and corroboration |
| **Tier 3** | Discovery: Wikipedia, blogs, forums, social media, aggregators | Leads only; never the sole support for a verified claim |
| Project | Uploaded or field-recorded material: interviews, archive visit captures | Evidence per permissions, with provenance and consent |
| Unverified | Provenance can't be established | Never evidence |

**Access methods** (each source needs one, confirmed before an adapter is built):
- **API:** public, documented, with stated terms.
- **Bulk:** downloadable datasets or dumps.
- **Pages:** official web pages; polite fetching, respecting robots and terms.
- **Scans:** images or PDFs needing OCR.
- **Licensed:** paid or institutional access; needs a decision.
- **Physical:** visit, request or interview, handled as an *access task*.

**"To verify"** means the institution is relevant but its access method and terms haven't been checked. A feasibility spike comes before any build.

| Source class | Examples (India-first) | Tier | Likely access | Status | Phase |
|---|---|---|---|---|---|
| **National institutions and government records** | Ministry of Culture and its organisations; National Archives of India and Abhilekh Patal; ASI; IGNCA; Indian Culture Portal; National Digital Library of India; IGOD (resolver for state and UT bodies) | 1 | Pages, scans; API to verify | **Missing** (to verify) | P2 |
| **State and regional archives and departments** | State archives, culture, archaeology and tourism departments, resolved through IGOD; Asiatic Society; regional research institutes | 1 | Pages, scans, physical | **Missing** (to verify per state) | P2 (resolver), P3 (named states) |
| **Gazetteers and census** | Imperial Gazetteer of India; district and state gazetteers (many digitised by state gazetteer departments); historical census reports | 1 | Scans (public domain copies on Internet Archive and university libraries); pages | **Missing** | P2 |
| **Epigraphy and manuscripts** | Epigraphia Indica (IGNCA); manuscript missions and repositories | 1–2 | Scans, pages | **Missing** (to verify) | P3 |
| **Museums and collections** | National Museum, NGMA, state museums, CSMVS; Indian collections in museums with open APIs (for example the Met, V&A, Smithsonian: to verify scope) | 1–2 | API (some international), pages | **Missing** | P3 |
| **Scholarship** | OpenAlex (current); Crossref (CF-08); Semantic Scholar, CORE; Shodhganga (Indian theses, INFLIBNET); JSTOR, Oxford, Cambridge (metadata, closed text) | 2 | API (OpenAlex, Crossref, CORE, Semantic Scholar); to verify (Shodhganga) | **Current** (OpenAlex); **Planned** (Crossref) | P1–P2 |
| **Digitised books and periodicals** | Internet Archive (incl. Digital Library of India scans), HathiTrust (public domain), Open Library, Wikisource in Indian languages | 1–2 by item | API | **Missing** | P2 |
| **Newspapers and magazines** | Historical Indian newspapers (mostly licensed archives); digitised colonial-era and regional papers; film magazines on Internet Archive (coverage to verify) | 1 (as contemporary record) | Licensed, scans | **Missing** | P4 (licensing decision D-18) |
| **Oral histories and community knowledge** | Researcher-recorded interviews (project source); oral history archives (for example the 1947 Partition Archive: terms to verify); community and family collections | Project, 1–2 | Upload, physical, partner | **Missing** | P3 (capture), P4 (partners) |
| **Literature and language** | Sahitya Akademi; Wikisource and Project Madurai-type Indic e-text collections; translations | 1–2 | Pages, API (Wikisource) | **Missing** | P3 |
| **Film** | National Film Archive of India / NFDC (catalogues; physical access); film periodicals; censorship certificates; Wikidata film records (discovery) | 1–3 | Physical, pages, API (Wikidata) | **Missing** | P4 |
| **Music and performing arts** | Sangeet Natak Akademi (ICH); Archive of Indian Music; ethnomusicology archives (for example ARCE: to verify); early recordings on Internet Archive | 1–2 | Pages, audio, physical | **Missing** | P4 |
| **Intangible heritage and international listings** | UNESCO ICH (India), World Heritage listings | 1 (international) | Pages | **Missing** | P2 |
| **Encyclopedic and discovery** | Wikipedia (all Indian-language editions), Wikidata, Wikimedia Commons | 3 (Commons media: per item) | API | **Missing** | P1 (entity resolution), P2 (leads) |
| **Video** | Uploaded footage; documentaries, interviews and archival clips on YouTube and institutional channels | Per item | API (YouTube Data API: quotas and terms), upload | **Missing** | P4 |
| **Maps and places** | Wikidata coordinates; OpenStreetMap and GeoNames (usage policies); historical maps (Survey of India, digitised atlases) | 1–3 | API, scans | **Missing** | P3 |
| **Field research** | Archive visit notes and photographs, site visits, interviews: logged as project sources with consent and provenance | Project | Upload | **Missing** | P3 |

**Multilingual strategy:**
- Detect the relevant languages from the entities and region.
- Search with native-script and transliterated terms, plus known spelling variants (Calcutta/Kolkata; Sivaji/Shivaji).
- Store evidence in the original script.
- Offer translation as a labelled aid, through `llm_service` or a government language service such as Bhashini (to verify, D-11).
- Use multilingual embeddings for search by meaning (today's `gte-small` is English-only, RA-10).

**Governance:**
- Each provider has a registry entry: access method, terms, rate limits, licence, check date, tier rule, and contact or attribution requirements. This closes CF-05.
- Fetching respects robots and terms. There is no circumvention of logins or paywalls.
- Community knowledge needs recorded consent, attribution, and restriction flags (sacred or restricted material).
- Rights status is recorded for media that productions may want to use (§A4, rights and clearance).

---

## A4. Complete Product Capability Matrix

"Phase" is the proposed roadmap phase (§C8; the phase names are unchanged).

| Pillar / module | Capability | State | Evidence or note | Phase |
|---|---|---|---|---|
| **Foundation** | Sign-in, roles, service-layer write checks, audit trail | Current | §B5 | — |
| | Read permissions, per-project privacy | Planned (CF-15) | SR-05 | Alongside |
| | Logging redaction, RLS by migration, deploy config, Postgres CI | Partial | SR-01–04 | P0 |
| | Background worker for long jobs, separate from the web process | Planned (CF-13) | SR-12 | P1 |
| | Model policy (model per task type, pinned versions, benchmark gate) | Missing | RA-03, AI-01 | P1 |
| **Dashboard** | Overview, counts, sessions | Partial | UX-06 | Alongside |
| | Proactive next steps across the journey | Missing | UX-02 | P3 |
| **Research Studio** | Session, plan, editor review | Current | — | — |
| | Question typing, clarifying questions, entity resolution | Missing | §A2 stages 1–2 | P1 |
| | Plan-driven, depth-scaled research per sub-question | Missing | RA-02 | P1 |
| | Multi-source routing (India-first) | Missing | RA-01, §A3 | P2–P4 |
| | Scout and Deep research (scholarly, open access) | Partial | RA-04–06 | P0–P1 |
| | Coverage, corroboration, confidence, escalation | Missing | RA-05 | P2 |
| | Research brief | Partial | RA-08, CR-02 | P0–P1 |
| | Manual source search and add | Partial (API only) | UX-01 | P2 |
| | Access tasks (closed archives, visits, interviews) | Missing | §A2 stage 8 | P3 |
| **Discovery Feed** | Nightly new works and subject ideas | Partial | OpenAlex only | P2 |
| | Subject idea → new session | Missing | UX-02 | P3 |
| | Regional and cultural discovery (events, anniversaries, new archival releases) | Missing | — | P4 |
| **Source Registry** | Provider list | Partial | MM-04 | P2 |
| | Source tiers on every source | Partial (`source_type` exists; no rule uses it; no source class) | §C4.1 | P1 |
| | Editable registry with access method, terms and licence | Missing (CF-05 open) | — | P2 |
| **Evidence Centre** | PDF/DOCX upload, passages, verbatim quotes, locators | Current | — | — |
| | Verification rules, citation audit, support check | Partial | CR-01, CR-03, CR-04 | P0 |
| | OCR for scanned documents | Planned (CF-12) | — | P2 |
| | Image, audio and video evidence with region or timestamp locators | Missing | MM-02 | P4 |
| | Multilingual evidence (original script plus labelled translation) | Missing | RA-10 | P2 |
| | Claim types for tradition or legend and oral account; conflict groups | Missing | §A2 stages 10, 12 | P2 |
| **Cultural Intelligence** | Communities, practices, traditions, languages as entities; cultural context notes; perspectives; sensitivity and consent flags | Missing | MM-01 | P3 (v1), P4 (v2) |
| **Geographic Research** | Places with coordinates and historical names; map of evidence and claims; region-aware routing | Missing | MM-03 | P3 |
| **Video Intelligence** | Ingest video (upload or link); transcripts with timestamps; quotes as evidence; scene and visual notes; archival footage metadata and rights | Missing | MM-02 | P4 |
| **Knowledge Library** | Keyword and meaning search | Partial | RA-10 | P2 |
| | Entities, connections, timeline across sessions | Missing | MM-05 | P2 (model), P3 (views) |
| | Cross-project knowledge reuse | Missing | — | P3 |
| **Copilot** | Cited answers about a session | Partial | CR-02 | P0 |
| **Idea Lab** | Labelled concepts from claims; scores; editorial status | Partial | CR-05, CR-07 | P3 |
| | Story opportunities from entities, places, conflicts, gaps | Missing | §A2 stage 16 | P3 |
| **Dossier** | Writer, versions, Markdown export | Current | — | — |
| | Version compare UI; PDF/DOCX export | Partial / Planned (CF-11) | UX-01 | P3 |
| **Projects** | Projects, sessions | Partial | UX-08 | Alongside |
| | Ideas → development; rights and clearance tracking for sources and media | Missing | — | P4 |
| **Admin** | Usage, cost, quality runs, index | Current | UX-05 | — |
| | Research quality benchmark dashboard | Missing | §A6 | P1 |

---

## A5. Revised Technical Architecture

### A5.1 Actual architecture (verified)

```
Browser ─► Next.js 16 web app (Vercel, Seoul) ─server actions─► FastAPI /api/v1 (Render free plan, Singapore)
   │            (uploads go browser → API directly)                     │ acting_as(person) → services (@requires)
   └─ Google sign-in via Supabase Auth ─────────────────────────────────┤ → repositories → Supabase Postgres 17 (Seoul)
                                                                        │   + pgvector embeddings (gte-small, Supabase Edge Function)
                                                                        ├─ agents/runtime.py (limits in code) + agents/*
                                                                        ├─ agents/jobs.py worker threads INSIDE the API process
                                                                        ├─ services/llm_service.py → Gemini (flash-lite) → Groq fallback
                                                                        ├─ integrations/sources/openalex.py (only provider)
                                                                        └─ file storage: local disk or Supabase Storage
GitHub Actions: CI on SQLite; nightly Discovery trigger (cron)
```

### A5.2 Existing decisions (recorded in the repo; keep)

| Decision | Where recorded |
|---|---|
| Next.js + FastAPI + Supabase (Postgres, Auth, Storage, pgvector); Vercel + Render | Phases 0, 1, 6; `DEPLOY_WEB_AND_API.md` |
| Services hold all permission checks; agents only propose; people approve | `CLAUDE.md` rules 1–3; Phase 0 |
| Limits in code; prompts versioned; all AI through `llm_service` with budget and usage log | `CLAUDE.md` rules 5–7 |
| Durable database-backed jobs; nightly Discovery by cron | Phase 4 |
| Deterministic pipeline for reading (after the free-roaming Reader failed live) | Deep research (PR #10) |
| Streamlit retired | 0.18.0 |

### A5.3 Reference architecture (governance spec) vs actual: conflicts and fit

| Reference concept | Actual | Fit | Recommendation |
|---|---|---|---|
| Model Gateway, provider-agnostic | `llm_service` with fallback, budget and logging | **Consistent** | Add per-task model policy and pinned versions (no new component) |
| Research Provider Interface with adapters | `SourceProvider` protocol, one adapter | **Consistent, under-used** | Extend with adapters (§A3); add a source resolver step |
| Source tiers and authority | None | **Gap** | Add tier and source class columns (additive migration) |
| Evidence Validator | Verbatim checks in `proposal_service` | **Consistent** | Extend to transcripts and multilingual text |
| "Canon" (approved world, character and story facts) | Verified claims plus accepted dossier sections | **Vocabulary conflict** | Treat *verified claims* as Research Room's canon; no new layer (D-17) |
| 22 logical agents | 8 agents plus deterministic pipelines | **Different granularity** | Don't add agents for their own sake; add stages to existing pipelines (§A2) |
| Knowledge graph (entities, relations) | None | **Gap** | Postgres tables for entities, aliases, relations and claim links; no graph database (D-09) |
| Long-running retrieval, OCR, transcription | Worker threads inside the free-plan web process | **Conflict** | Separate worker service from the same codebase before P2 (D-08) |

### A5.4 Proposed changes

Replaced by Part C: §C1 (components), §C3 (data model), §C7 (migrations).

---

## A6. Research Quality Benchmark

> The process, scoring split, repeatability and cost are revised in §C6. The targets below still apply.

**Purpose:** measure whether the research agent finds the *right* material, India-first, before and after every change. Runs deliberately (it costs money), never in CI. Results are recorded in `eval_runs` and shown on Admin.

**Gold set** (versioned in `tests/evaluation/datasets/`; built with domain researchers):
- **30 questions**, 3 per category:
  1. pan-Indian political history;
  2. regional history (north, south, east, west, north-east);
  3. intangible heritage and practices;
  4. monuments and places;
  5. biography (lesser-known figures);
  6. film history;
  7. music and performing arts;
  8. literature;
  9. contested or sensitive topics;
  10. thin-evidence topics where honest gaps are the right answer.
- **Per question:**
  - key entities, with aliases and scripts;
  - expected source classes;
  - a list of *must-find facts*, each with accepted supporting sources and tiers;
  - known contradictions;
  - expected cultural context points;
  - the expected gaps.
- **Judges:** two domain researchers per question, scoring independently, with agreement reported. A model judge may pre-score, but only after its agreement with the human judges is measured.

| Dimension | Metric | How measured | Target (confirm after baseline) |
|---|---|---|---|
| Research relevance | Share of shortlisted sources judged relevant to their sub-question | Human | ≥ 75% |
| Source diversity | Distinct source classes among relevant sources; share from non-scholarly classes | Code (class labels) | ≥ 3 classes for Standard depth |
| Regional discovery | Share of regional-history questions where ≥1 relevant regional or state source is found; share of relevant sources in an Indian language | Code + human | ≥ 60% (P2), ≥ 80% (P3) |
| Primary-source coverage | Share of must-find facts supported by at least one Tier 1 source found by the agent | Code against gold | Baseline, then +30 points by P2 |
| Historical accuracy | Share of claims proposed that are correct per gold or judges; **zero** fabricated sources, quotes or numbers | Human + code (verbatim and id checks) | ≥ 90% correct; 0 fabrications |
| Citation support | Share of brief and Copilot sentences whose citations exist (code) and actually support the sentence (judged) | Code + human | 100% exist; ≥ 90% support; 0 uncited factual sentences |
| Contradiction detection | Share of gold contradictions surfaced as conflicts; false-conflict rate | Code against gold + human | ≥ 70% recall; ≤ 20% false |
| Cultural context | Share of expected context points raised (community perspective, sensitivity, colonial-record bias, terminology) | Human rubric 0–3 | Mean ≥ 2 |
| Research completeness | Sub-questions with evidence; must-find facts found; gaps correctly reported as gaps (not filled with guesses) | Code against gold | ≥ 70% facts found at Standard depth; 100% of unfound facts reported as gaps |
| Efficiency | Time and cost per run, by depth | Code (`agent_runs`, usage log) | Within D-07 budget |

**Protocol:**
1. Run each question three times per configuration and report the mean and spread.
2. Record the baseline on today's system before any P1 change.
3. Any model, prompt or provider change must not reduce accuracy, citation support or fabrication results. Other dimensions may trade off only with a recorded reason.

---

## A7. Updated Prioritised Implementation Roadmap

### A7.1 Review of the version 1 roadmap

| Issue in version 1 | Type | Correction |
|---|---|---|
| Cultural, Video and Geographic treated as "P4, decide if in scope" | Unaddressed requirement | In scope, phased: Cultural v1 and Geographic in P3, Video in P4, foundations earlier |
| Entity model scheduled in P3, after source breadth | Wrong priority / missing dependency | Entity resolution, Geographic, Cultural, Connections, the benchmark's regional scoring, and multilingual search all depend on it. **Core entity model moves to P1** |
| Source tiers scheduled with providers (P2) | Missing dependency | The benchmark's primary-source metric and the agent's routing need tiers. **Tiers move to P1** |
| Worker move listed as "alongside" | Missing dependency | OCR, crawling, transcription and long Deep investigation runs need it. **Moves to P1, before P2** |
| Benchmark as a small question set | Under-specified | Expanded (§A6); needs **domain researchers' time**, which is a resource dependency |
| Web search as an early provider | Premature | Only after tiers, the source resolver and Tier 3 rules exist; it stays discovery-only |
| Naming specific vendors (maps, transcription, translation, web search) | Premature | Moved to decisions with feasibility spikes |
| Multilingual handled only as embeddings | Incomplete | Original-script evidence, transliterated search, labelled translation (P2) |
| No consent, rights or field research | Unaddressed requirements | Added: consent and restriction flags (P3), access tasks and field capture (P3), rights and clearance (P4) |
| India-first sources not feasibility-checked | Missing step | A feasibility spike per source class (access, terms) before each adapter |

### A7.2 Revised roadmap

Replaced by §C8.

---

## A8. Decision Register

Replaced by §C9.

---

# Part B — Codebase Audit (version 1, 2026-12-04)

The verified findings below are unchanged. **Priorities and phases given in Part B are replaced by §C8**, and sections B9–B11 are replaced by Parts A and C.

**Labels in Part B:** Verified = confirmed in code (file and line given); Suspected = likely, not yet confirmed by running it; Unknown = needs data or access the audit didn't have.

## B1. Executive Product Audit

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

**Modules in the audit brief that don't exist:** Cultural Intelligence, Video Intelligence and Geographic Research (MM-01–03). There is also no model of connections, entities or a timeline (MM-05), and the Source Registry is a read-only list containing only OpenAlex (MM-04). None of these appear in the repo's own plan or tracker; they come from other TattvaCo documents. Version 2 of this review treats them as in scope (§C8).

**Journey coverage today:**

| Question | Discovery | Research | Evidence | Understanding | Connections | Insights | Story opportunities | Creative development |
|---|---|---|---|---|---|---|---|---|
| Works | Partial | Partial (scholarly only) | Works | Works (manual steps) | Mostly missing | Partial | Works | Partial |

**Recommendation:** see the final roadmap in §C8.

---

## B2. Existing Feature Inventory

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

## B3. Research Agent Behaviour Audit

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

## B4. Module-by-Module Audit

| Module | State | Main findings |
|---|---|---|
| **Dashboard** | Exists | "Active research" links back to `/`; review counts link to the unfiltered library; computed "discoveries awaiting review" count isn't shown; a failed load hides the cards silently (`web/src/app/page.tsx:35-41`; `workspace_service.py:115`). UX-04, UX-06 |
| **Discovery Feed** | Exists | Nightly cron survives Render sleep, but a failed night can't be re-run the same day (`agents/discovery.py:189`). Searches OpenAlex only; covers only the 6 most recently updated sessions; subject loglines are free text checked only for length. An approved subject idea doesn't start a session (`discovery_service.py:177-196`). UX-02, SR-12 |
| **Research Studio** | Exists | See §B3. Two overlapping buttons ("Run research" under a heading "Find sources only", plus "Run Deep research"). No manual source search, although `GET /sources/search` exists. Sessions can't be edited or archived. UX-01, UX-03 |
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

## B5. Architecture and Database Audit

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
| SR-14 | Medium | Verified (added in v3.1) | A job's final status write isn't fenced: `_finish` doesn't check the worker still holds the job, so a slow worker can overwrite a status set by orphan recovery; no attempt history | `agents/jobs.py:242-247,283-309` |
| SR-15 | Medium | Verified / Suspected (added in v3.1) | Row-level security is on with zero policies: public Supabase roles get nothing, but the API's owner connection (Suspected, U-07) isn't affected, so all access rules live in services | `migrations/versions/` (no `CREATE POLICY`) |

**Data model (27 tables, verified).** It holds people, research, sources, documents, evidence, claims, citations, outputs, agent runs, jobs and search records. Gaps that matter for the vision:
- **no entities** (people, places, events, dates as records);
- **no links between claims** (contradictions exist only through evidence);
- **no timeline** (dates are free text);
- **no tags** beyond session categories;
- source *classification* exists (`source_type`), but no rule uses it and there's no source class (correction in Part C);
- provenance is free text.

Evidence is attached to a *source*, so it appears in every session that shares the source. That may be intended, but it isn't documented.

**Migrations:** 0001 → 0017, a linear and complete chain; upgrades only add things. **Tests:** about 470 test functions (9 unit files, 33 integration, 3 evaluation, 8 browser specs), all run on SQLite in CI.

---

## B6. AI Agent and Prompt Audit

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

## B7. User Journey Gap Analysis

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

## B8. Critical Issues and Root Causes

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
- *Fix:* see §C1 and §A3. A provider interface with several adapters, a source tier on every source, and routing by the plan's source priorities.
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
- *Fix:* a versioned benchmark of about 15–20 questions (Indian history, film history, cultural practice, contested topics, thin topics) with human-judged expected sources and facts; a `scout` and `deep` suite in `ops/eval_agents.py` recording the metrics in §A6.
- *AC:* a baseline run is recorded before other P1 changes.

**SR-01, SR-02, SR-03, SR-04** (see §B5) · **P0**. Fixes:
- SR-01: call `configure_logging` in `create_app()` and extend the redaction patterns.
- SR-02: a migration that switches on row-level security for every table, plus a check in `ops.check`.
- SR-03: declare the variables in `render.yaml` and refuse `FILE_STORAGE=local` in production.
- SR-04: commit the Postgres CI job.

Each fix gets a test.

**Index of the other findings** (AI and SR findings are in §B5 and §B6):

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
| MM-01 | Missing | Cultural Intelligence | P3 v1, P4 v2 |
| MM-02 | Missing | Video Intelligence | P4 (foundations P1–P2) |
| MM-03 | Missing | Geographic Research | P3 |
| MM-04 | Incomplete | Source Registry: read-only, OpenAlex only, no tiers (CF-05) | P2 |
| MM-05 | Missing | Entities, links between claims, timeline (Connections) | P3 |

**Unknowns:**
- U-01: the product spec the repo cites ("spec §…") isn't in the repo.
- U-02: production run outcomes (see §B3).
- U-03: whether the SR-03 variables are set in the Render dashboard.
- U-04: Gemini behaviour for every structured schema.
- U-05: whether Render's sleep cuts off long runs in practice.

---

## B9. Recommended Product Architecture

Replaced by §A5 (actual architecture and reference fit) and Part C (§C1, §C3, §C7).

---

## B10. Prioritised Improvement Roadmap

Replaced by §C8 (roadmap) and §C9 (decisions and approvals).

---

## B11. Testing and Acceptance Plan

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

**Research quality benchmark and phase exit criteria:** see §C6, §A6 (targets) and §C8.
