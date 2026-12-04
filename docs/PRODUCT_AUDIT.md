# Research Room — Product Alignment Review and Codebase Audit

**Version 3 · 2026-12-04 · for approval.** No application code, migrations, production settings or data were changed for this review.

- **Part C (version 3, the current proposal):** final architecture, stage contracts, data and entity model, governance rules, integration map, evaluation spec, migration plan, roadmap and approval register.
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

# Part C — Final Architecture and Implementation Readiness (version 3, for approval)

**Scope:** an architecture and planning review only. No application code, migrations, production settings or data were changed.

**Relationship to the other parts:**
- Part C is the current proposal. It replaces §A5.4, §A7 and §A8, and refines §A6 (process in §C6; the targets stay in §A6).
- §A1–§A4 (vision, method, sources, capabilities) and Part B (verified code findings) still apply.

**Stack:** Next.js, FastAPI and Supabase (Postgres, Auth, Storage, pgvector) stay. The only infrastructure addition is a separate worker process running the same code (§C1.4, decision D-08). Its technical reason: retrieval, OCR, transcription and long runs can't run reliably inside a free-plan web process that sleeps (SR-12).

**Corrections to versions 1–2, found while validating against the schema:**

| Earlier statement | Correction | Effect |
|---|---|---|
| "No source tier" | `sources.source_type` already holds primary, secondary, tertiary, community_oral or unclassified. It is editable with a reason (M5-01), but no rule uses it and there is no source *class* (archive, newspaper…) | Tiers are an extension, not a new concept |
| "Confidence: Missing" | `claims.confidence_level` (high, medium, low, unassessed) with a required rationale is set by editors. What's missing is a *computed* evidence grade | Confidence stays editorial; code adds a suggestion |
| "Access tasks: Missing" | A `research_tasks` table exists, unused by any service | Reuse it for access and field tasks |
| Duplicate protection | Unique keys exist for sources (provider, external_id), session links, documents (source, content hash), claim–evidence links, jobs (dedupe key) and embeddings. **None exist for evidence, claims or proposals.** Proposal dedupe checks only unreviewed proposals and is check-then-insert (race) (`proposal_service.py:124-132`) | Resume-safety needs new fingerprint keys (§C2.3, §C7) |

---

## C1. Final Research Agent Architecture

### C1.1 Principle

The **orchestrator is deterministic code, not an agent**. It runs the 17 stages of §A2 as a resumable state machine. Models are used *inside* stages, in two forms:
- **structured calls**, where the output shape is fixed;
- **bounded agent loops**, only where search judgement is needed (S5).

This follows the repo's own lesson: the free-roaming Reader failed live, and the fixed Deep research pipeline worked.

### C1.2 Flow and human gates

```
Run (depth profile, person, session)
 S1 Understand ─► S2 Resolve entities ─► S3 Decompose (plan) ─► [G1 if blocking ambiguity or plan needs review]
 └─► S4 Route ─► S5 Search (per sub-question × provider) ─► S6 Assess ─► [G2 shortlist approval]
 └─► S8 Retrieve (per source) ─► S9 Extract evidence (per passage batch) ─► [G3 evidence review — asynchronous]
 └─► S10 Normalise claims ─► S11 Corroborate ─► S12 Contradictions ─► [G4 editor verification — asynchronous]
 └─► S13 Coverage and gaps ─► S14 Confidence (suggested) ─► S15 Cultural context ─► S16 Story leads
 └─► R  Assemble ResearchResult (brief, coverage, next actions)
 S17 Escalation rules run after S2, S6, S8, S12, S15 and can pause the run (G-ESC)
```

- **Blocking gates** (the run waits): G1 (only when an identity is blocking-ambiguous, or the plan is rejected), G2 (per D-01), G-ESC.
- **Asynchronous gates** (the run continues; outputs are labelled draft until reviewed): G3, G4.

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

### C1.4 Run lifecycle

`agent_runs.status` gains one value, `waiting_for_review`. This is additive; existing values are unchanged.

A pipeline run moves through: queued → running → (waiting_for_review ↔ running)* → completed, or failed or stopped.

**One active pipeline run per session**, enforced by a partial unique index (§C7). This moves the per-person run limit from the routes into the database (SR-09).

---

## C2. Stage-by-Stage Execution Contracts

### C2.1 Conventions for every stage

- **Record:** each stage step writes a `pipeline_steps` row:
  - run, stage, `item_key`, attempt, status (pending, running, completed, failed, skipped, waiting);
  - input hash, output (JSON), error;
  - usage-log ids, started and finished times.
  - Unique on (run_id, stage, item_key).
- **Schemas:** inputs and outputs are Pydantic models in `schemas/pipeline.py`, versioned with the prompt that produces them.
- **Validation failure:** one corrective retry, with the validation error sent back to the model. A second failure marks the item `failed`, and the stage applies its *degrade rule*.
- **Transient failure** (rate limit, timeout, 5xx): provider fallback (existing), then the item is retried up to 3 times with backoff (30 s, 2 min, 10 min) through `jobs.run_after`. After that it is `failed`, and the run continues if the degrade rule allows.
- **Audit:**
  - every model call is logged in `ai_usage_logs` (existing), linked to the step;
  - every created proposal or record gets an `audit_logs` entry (existing);
  - every gate decision is recorded with the person and their reason.
- **Permissions:** the run acts as the person who started it. Their role is re-read at each step (existing job behaviour), and a deactivated person's run stops.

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
- *Val:* only enabled providers; per-provider rate and budget limits; queries ≤ 200 characters.
- *Gate:* none.
- *Fail:* no provider for a class → the item is recorded as "no provider" and feeds S13 (gap: "needs archive visit / provider X").
- *AC:* every sub-question has search items or an explicit "no provider" gap; Tier 1 classes are listed first.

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
- *Val:* relevance needs a reason; Tier 3 can't make up more than half of a sub-question's shortlist; within depth limits.
- *Gate:* none.
- *Fail:* model failure → rank by code score only, labelled "not assessed".
- *AC:* duplicates removed; each item shows tier, class and reason.

**S7 Shortlist approval — Gate G2**
- *In:* shortlist.
- *Out:* source proposals (existing `AgentProposal` kind `source`, with a new `fingerprint`); person's decisions; access tasks for closed or physical items.
- *By:* `proposal_service` (existing), plus `research_tasks` for access tasks.
- *Dep:* S6.
- *Val:* the fingerprint stops a re-proposal within the session, including of rejected items (§C2.3).
- *Gate:* **blocking (D-01 recommendation)**, with "approve all", "approve selected" and "skip". *Auto-continue* is a depth profile option only if D-01 chooses it, and it is disclosed on the run.
- *Fail:* n/a. Runs waiting more than 14 days are marked stale but stay resumable.
- *AC:* no source registered without a recorded decision (or disclosed auto-continue); approving resumes the run exactly once.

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
- *In:* passages chosen per sub-question (keyword and meaning search, ranked).
- *Out:* evidence proposals {chunk_id, excerpt (original script), language, locator, reason, sub_question_id, translation_aid?}.
- *By:* structured call (`quote_extraction`, extended), then `proposal_service.propose_evidence`.
- *Dep:* S8.
- *Val:*
  - word-for-word check against the original passage (existing);
  - minimum length of 8 words, or a full sentence (new);
  - translation stored separately and never checked as evidence;
  - fingerprint uniqueness (§C2.3).
- *Gate:* **G3** asynchronous review (existing review inbox).
- *Fail:* batch failure → retry, then skip the batch with a note.
- *AC:* 100% of stored excerpts pass the original-text check; re-running a batch creates no duplicates.

**S10 Normalise claims**
- *In:* approved evidence (and, labelled, unreviewed evidence for draft output).
- *Out:* claim proposals {text, type (factual, interpretation, contextual, plus new official_account, oral_account, tradition), attribution, basis spans[], entity_ids[]}.
- *By:* the Analyst (existing), switched to a structured call per sub-question.
- *Dep:* S9.
- *Val:*
  - every basis span is verbatim from its evidence and ≥ 8 words (CR-03);
  - an automatic support check runs on the text against its basis (advisory, shown to reviewers);
  - oral and tradition types require attribution wording.
- *Gate:* **G4**: an editor verifies (existing rules plus §C4).
- *Fail:* skip the sub-question with a note.
- *AC:* no claim proposal without a valid basis; the support-check result is visible in review.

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
- *In:* claims and evidence per sub-question.
- *Out:* `ConflictGroup` proposals {topic, point_of_disagreement, positions[]: {claims, evidence, sources}}.
- *By:* structured call (Analyst contradiction, extended); code stores conflict groups.
- *Dep:* S10, S11.
- *Val:* each position cites existing evidence; ≥ 2 positions.
- *Gate:* an editor accepts or rejects each group. Accepting one moves supported member claims to review (CR-01 rule).
- *Fail:* skip with a note.
- *AC:* gold contradictions surface as groups; a supported claim joined by a contradicting position is no longer "supported" until re-decided.

**S13 Coverage and gaps**
- *In:* everything above, per sub-question.
- *Out:* `Coverage` {per sub-question: sources, evidence (approved and pending), claims by status, conflicts, unknowns[], gap_actions[] (source class, provider missing, access task, language expertise, interview)}.
- *By:* code computes; a structured call words unknowns *only as gaps* (strict "Not found" form, CR-02).
- *Dep:* S4–S12.
- *Val:* gap sentences must match the strict form; numbers come from records, never from the model.
- *Gate:* none.
- *Fail:* wording failure → code-generated gap list.
- *AC:* every sub-question appears; recorded counts match the database.

**S14 Confidence (suggested)**
- *In:* corroboration, evidence quality (§C4.2), conflicts.
- *Out:* `EvidenceGrade` per claim and per sub-question {grade: strong, moderate, limited or insufficient, reasons[]}.
- *By:* code (rules in §C4.4).
- *Dep:* S11, S12.
- *Val:* deterministic and explained.
- *Gate:* the editor's `confidence_level` remains the decision. A mismatch between grade and editor level is shown, never auto-changed.
- *AC:* the same inputs always give the same grade; each grade lists its reasons.

**S15 Cultural context**
- *In:* entities (communities, practices, places), evidence, sensitivity flags.
- *Out:* cultural context note proposals {entity or claim, perspective, terminology, representation risks, consent or restriction flags}.
- *By:* structured call; stored via `proposal_service` (new kind `context_note`).
- *Dep:* S2, S9.
- *Val:* each note cites evidence or is marked "consideration" (no factual assertion); restriction flags trigger S17.
- *Gate:* a person reviews (asynchronous); restriction flags are blocking for downstream use (§C4.6).
- *AC:* gold sensitivity points are raised; restricted material never reaches S16 or exports.

**S16 Story leads**
- *In:* verified claims, and labelled disputed claims (D-02), conflicts, gaps, entities, places.
- *Out:* Idea Lab concept proposals (existing Ideation contract) linked to claims, entities and places.
- *By:* the Ideation agent (existing), extended inputs.
- *Dep:* S12–S15.
- *Val:* existing label rules, corrected (CR-05); no restricted material; rights status shown.
- *Gate:* an editor shortlists (existing).
- *AC:* every factual element cites a supported claim; no restricted item is used.

**S17 Escalation** (rule engine)
- *In:* outputs of S2, S6, S8, S12 and S15.
- *Out:* escalation records {rule, reason, blocking?}.
- *By:* code rules: conflicting Tier 1 sources; restricted or sacred flag; no credible source for a central sub-question; key source inaccessible; consent missing for community material.
- *Gate:* **G-ESC**: blocking rules pause the run (`waiting_for_review`); others are notes.
- *AC:* each rule has a test that triggers it.

**R Assemble**
- *Out:* `ResearchResult` (§A2 output contract), stored in `research_results` (extends `research_briefs`), plus a brief built from it.
- *Val:* the brief cites only evidence or claim ids in the result; strict gap form.
- *AC:* the brief re-renders when review statuses change, showing current statuses (RA-08).

### C2.3 Resume and duplicate-safety

1. **Stage steps are idempotent** on (run_id, stage, item_key). On restart, `completed` steps are skipped and their stored output reused. Steps left `running` with a stale heartbeat (existing 75 s orphan rule) are retried as attempt + 1. `failed` steps are not retried automatically after their retry budget, but a person can "retry failed steps".
2. **Every created record has a natural key enforced by the database:**

| Record | Key |
|---|---|
| Source | Existing (provider, external_id); web pages use provider `web` and a canonical-URL hash; DOI normalised |
| Session source | Existing (research_session_id, source_id) |
| Document | Existing (source_id, content_hash) |
| Proposal | **New** `fingerprint`; unique (research_session_id, kind, fingerprint) across *all* statuses. A rejected item can't be re-proposed by an agent; a person can reopen it |
| Evidence | **New** `fingerprint` = hash(source_id, locator, normalised excerpt); unique (source_id, fingerprint) |
| Claim | **New** `fingerprint` = hash(normalised text); unique (research_session_id, fingerprint) |
| Entity | Unique (authority, authority_id) for external identities; local entities are never auto-deduplicated |
| Jobs | Existing `dedupe_key`: `research:{run}:{stage}:{item_key}` |

   Inserts use "insert, or return existing on conflict", so the dedupe is atomic, not check-then-insert.
3. **Approvals are never repeated.** Gates read decisions from proposal statuses. Approving enqueues `research:resume:{run}:{gate}` with a dedupe key, so double clicks or retries resume once. Approval itself is already guarded ("This proposal was already approved").
4. **External side effects:** full-text downloads are keyed by content hash; model calls may repeat on retry (cost only, logged).
5. **AC:** a fault-injection test kills the worker after each stage and item, then resumes. The final records equal those of an uninterrupted run, with zero duplicate sources, evidence, claims or proposals.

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
                └─ ResearchTask (access and field tasks; table exists)
Entity (P) ─< EntityName (P) ─< EntityLocation (P) ─< EntityRelation (P) >─ Entity      ContextNote (P) → Entity | Claim
```

### C3.2 Entity tables (proposed)

**`entities`**
- id, `type`: person, place, community, practice, language, work (film, music, literature, artwork), organisation, event, period, polity, object.
- `preferred_label`, `description`.
- `status`: candidate, confirmed, merged or rejected.
- `merged_into_id` (nullable).
- `authority_ids` (JSON: Wikidata, VIAF, GeoNames…; unique pairs mirrored in `entity_authorities`).
- `sensitivity`, created_by, timestamps.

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

---

## C4. Evidence and Source Governance Rules

### C4.1 Four separate concepts (never collapsed into one score)

| Concept | Attached to | Question it answers | Who decides | Stored as |
|---|---|---|---|---|
| **Source authority** | Source (in context) | How much weight can this source carry, and for what kind of claim? | Code default from registry and class; editor may change it with a reason | Existing `source_type` (primary, secondary, tertiary, community_oral) as the **tier**, plus new `source_class` (archive record, government publication, gazetteer, newspaper, scholarly work, museum record, oral history, community knowledge, literary text, film, music, video, encyclopedia, web page…), plus new `authority_role` (official record, independent scholarship, eyewitness or contemporary, community voice, discovery) |
| **Evidence quality** | Evidence item | How good is this particular span as evidence? | Code computes the factors; reviewer can annotate | New fields: `directness` (first-hand/contemporary, later account, compilation), `locator_precision`, `language` and `script`, `is_translation_only` (always false for evidence; translations live separately), `ocr_confidence`, `context_complete` |
| **Claim verification** | Claim | Has an editor accepted that the evidence meets the rules for this status? | **Editor only**, enforced by rules | Existing `verification_status` and evidence rules, plus the rules in §C4.3 |
| **Confidence** | Claim | How sure are we, given everything? | **Editor** (existing `confidence_level` with rationale); code offers a *suggested* `EvidenceGrade` (§C4.4) | Existing column, plus a stored suggestion with reasons |

### C4.2 Independent corroboration and copied sources

1. Two supporting evidence items are **independent** only if their sources are not linked, directly or transitively, by `derived_from`, `repeats` or `same_original` (existing M7-07 grouping). Two quotes from the same source are not independent.
2. **Copy detection:** when two excerpts from different sources are near-identical (word-shingle similarity ≥ 0.8 over ≥ 25 words), code proposes a `repeats` dependency. Press releases, syndicated text and copied encyclopedia text are the usual cases. A person confirms.
3. **Corroboration count** = the number of independent source groups supporting a claim, broken down by tier. It is shown on every claim and used by §C4.4. It doesn't change status by itself.

### C4.3 Verification rules (additions to the existing rules)

The existing rule: *supported* needs located supporting evidence and no contradiction; *disputed* needs both sides.

| ID | Rule |
|---|---|
| R1 | A contradicting link added to a supported claim returns it to `pending_review` (CR-01) |
| R2 | **Tier 3 (tertiary or encyclopedic) or discovery-only sources can never be the sole support** for a supported claim |
| R3 | **Official records versus interpretation:** an official record fully supports claims of type `official_account` ("The 1872 census recorded…", "The government stated…"). Used for a `factual` claim about events, it counts as support, but the claim shows "official account", and any independent contradicting evidence makes the claim disputed (it never silently loses to the official record). Independent interpretation (scholarship) supports `interpretation` claims and corroborates factual ones |
| R4 | **Oral histories and community knowledge:** claims resting only on oral or community evidence must be typed `oral_account` or `tradition`, with attribution in the wording ("According to accounts recorded in…", "Local tradition holds…"). They can be `supported` *as attributed claims*. They are never presented as documentary fact without attribution. Written records are not ranked above oral history by default (planner rule kept) |
| R5 | **Original language:** a claim whose only evidence is in a language other than the reviewer's must not be marked supported unless (a) a human translation is recorded, or (b) the verifier confirms they read the original. Machine translations are labelled aids and never satisfy this |
| R6 | **Restricted material:** evidence flagged restricted can't support a claim used outside its consent scope (§C4.6) |
| R7 | **Legend versus fact:** `tradition` claims can't be cited as `verified_fact` in the Idea Lab or Writer; they may appear as labelled tradition |

Each rule is enforced in `evidence_service` and covered by a test. R2–R7 apply to new decisions only; existing statuses are not changed retroactively (they are flagged for review instead; §C7).

### C4.4 Suggested evidence grade (code, deterministic)

| Grade | Rule |
|---|---|
| **Strong** | ≥ 2 independent groups, including ≥ 1 Tier 1 or primary; no accepted conflict; evidence directness first-hand or contemporary for at least one |
| **Moderate** | ≥ 2 independent groups at Tier 2 or better, *or* 1 Tier 1 with good evidence quality; no accepted conflict |
| **Limited** | One group only, or only later accounts, or only attributed oral or tradition evidence |
| **Insufficient** | No located support, or an accepted conflict group with unresolved positions |

Each grade lists its reasons. The editor's `confidence_level` is the decision; a mismatch is flagged.

### C4.5 Original-language evidence and translations

- `evidence.excerpt` is always the original text, in the original script; `language` and `script` are recorded.
- New `evidence_translations`: evidence_id, text, target language, `method` (human, model, service), translator or usage-log id, reviewed_by.
- Every interface labels it: "Translation (machine) — not evidence". The Copilot, brief, Writer and dossier cite the original evidence id and may show the translation beside it, labelled.
- Search indexes both the original and the translation; matches through translation are labelled.

### C4.6 Restricted knowledge, consent and commercial rights

Fields on sources, documents, evidence, entities and context notes:

| Field | Values |
|---|---|
| `sensitivity` | none, sensitive, restricted, sacred_or_secret |
| `consent_status` (community and oral material) | not_required, obtained, pending, refused, withdrawn; with `consent_records` (who gave it, for whom, scope, date, document, expiry) |
| `usage_scope` | research_only, internal_team, publication, commercial |
| `rights_status` (any media or text a production may use) | unknown, public_domain, licensed, permission_required, cleared, restricted; with holder, licence, territory, term, notes |

Enforcement, in code:
1. Restricted or sacred items are visible only to roles named in the consent record (or admins). They are excluded from AI prompts unless the consent scope allows AI processing, and excluded from exports, the Idea Lab and the Writer.
2. When consent is `pending` or `refused`, evidence can be stored but not used to support claims.
3. When consent is `withdrawn`, the item is quarantined, not deleted. Dependent claims return to review, and ideas and dossier sections citing it are flagged.
4. Availability online never implies rights. `rights_status` defaults to `unknown`, and the dossier and Idea Lab show rights status for any media used.
5. A community knowledge policy (D-15) must be approved before oral history capture starts.

---

## C5. Cross-Module Integration Map

One database and one record spine (§C3.1). **Modules are workflows and views over shared records, never separate stores.**

| Module | Reads | Writes (only through these services) | Produces proposals | Hands off to |
|---|---|---|---|---|
| **Research Studio** | Sessions, plans, runs, results, coverage | Sessions, plans (`research_service`); runs (`research_pipeline`) | Sources, evidence, claims, conflicts, context notes, ideas | Evidence Centre (review), Idea Lab, Dossier |
| **Discovery Feed** | Sessions, entities, registry | `discovery_items` (`discovery_service`) | New works, subject ideas | Approving a subject idea creates a session prefilled with its question and entities; approving a work registers a source |
| **Evidence Centre** | Sources, documents, evidence, claims, conflicts | Evidence, claims, verification (`evidence_service`), documents (`document_service`) | — (decides proposals) | Claims → Knowledge, Idea Lab, Dossier |
| **Cultural Intelligence** | Entities (community, practice, language), context notes, sensitivity and consent | Entities (`entity_service`), notes and consent (`governance_service`, P) | Context notes | Constrains every other module through §C4.6; feeds S15 and the Idea Lab |
| **Geographic Research** | `entity_locations`, `claim_entities`, evidence | Locations (`entity_service`) | Location proposals from evidence | Map filter for the Library, Studio and Dossier; region-aware routing (S4) |
| **Video Intelligence** | Documents of video and audio type, timestamp chunks | Same `documents` and `document_chunks` (timestamp locator, existing `LocatorType.TIMESTAMP`), plus transcript fields | Evidence (timestamped quotes) through the same S9 path | Evidence Centre; Dossier citations with timecodes; rights fields |
| **Knowledge Library** | Everything (search), entity pages, timeline | — (read-only) | — | Links back to the owning session and entity |
| **Idea Lab** | Verified claims (plus labelled disputed, D-02), entities, places, conflicts, gaps, rights | Ideas (`idea_service`) | Concepts (Ideation) | Projects (development), Dossier (creative section) |
| **Projects** | Sessions, ideas, entities used | Projects (`project_service`) | — | Groups sessions and ideas; per-project access (D-05) |
| **Dossier** | Claims by status, evidence, conflicts, entities, timeline, rights | Dossiers (`dossier_service`), sections via the Writer | Sections | Export (CF-11) |

**Integration rules:**
1. One identity per real-world record. Entities, sources and claims are referenced by id, never copied between modules.
2. All writes go through services with permission checks (existing rule 2).
3. **Hand-offs:** a "next step" record (on the session) is created when an event happens:
   - document extracted → suggest Reader;
   - evidence approved → suggest Analyst;
   - claim verified → suggest Idea Lab.

   Automatic running is off by default (cost); D-21 decides.
4. Search by meaning indexes every record type through the existing `embeddings` table (add kinds: entity, context note, transcript segment).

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
| Primary-source coverage | Share of gold must-find facts with a Tier 1 source retrieved (matched by gold source ids or URL) | Confirms matches the code couldn't make |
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

Numbers are assigned at build time.

| # | Phase | Change | Backfill / compatibility |
|---|---|---|---|
| M1 | P0 | Row-level security on all 26 original tables (SR-02) | No data change; `ops.check` asserts RLS everywhere |
| M2 | P0 | — (CR-01 to CR-04 are code-only) | Claims made inconsistent by CR-01 are **listed for review**, not changed |
| M3 | P1 | `agent_runs.status` gains `waiting_for_review`; `pipeline_steps`; partial unique index for one active pipeline per session | Existing runs unaffected |
| M4 | P1 | `fingerprint` on `agent_proposals`, `evidence`, `claims` + unique indexes | Backfill fingerprints. **Existing duplicates are kept**: colliding rows get `fingerprint || ':legacy:' || id` and are listed in a report. No row is deleted |
| M5 | P1 | `sources.source_class`, `authority_role`; registry fields (access method, terms, rate limits, licence, tier rule: CF-05) | `source_class` defaults to `scholarly_work` for OpenAlex sources and `unknown` otherwise; existing `source_type` unchanged |
| M6 | P1 | Entity tables (§C3.2) | Empty; optional "propose entities from existing sessions" job (proposals only) |
| M7 | P2 | `evidence.language`, `script`, quality fields; `evidence_translations`; new claim types (`official_account`, `oral_account`, `tradition`); `conflict_groups` | `language` backfilled as `und`, then detected by a job (proposal-free metadata); existing claim types unchanged |
| M8 | P2 | `document_chunks.ocr_confidence`; OCR job fields | Existing chunks: null = "not OCR" |
| M9 | P3 | Governance: `sensitivity`, `consent_status`, `consent_records`, `usage_scope`, `rights_status`; `context_notes`; `claims.event_date`; `research_tasks` columns for access tasks | Defaults: sensitivity `none`, consent `not_required`, rights `unknown` |
| M10 | P4 | `document_chunks.start_ms`, `end_ms`, speaker; media fields on `documents` | Existing chunks: null |
| M11 | P1 | `research_results` (extends or replaces `research_briefs` through a view) | Existing briefs readable unchanged |
| M12 | P1 | `eval_judgements` | — |

### C7.3 Compatibility and rollout

- **Old paths stay working:** "Run research" (Scout) and "Run Deep research" remain until the new pipeline beats them on the benchmark. Then they become pipeline profiles with the same buttons.
- **Feature flags** (config): `PIPELINE_ENABLED`, per-provider enable switches, `TRANSLATION_ENABLED`, `OCR_ENABLED`. All default off in production until each phase exit.
- **Rules R2–R7** apply to decisions made after release. Existing supported claims are re-checked by a read-only report ("would now need review"), and editors decide.
- **Downgrades** exist for every migration, but drop new columns, so a backup comes first (existing guidance).
- **Production data:** each migration is run with `--sql` preview, then applied by the owner, then `ops.check`.

---

## C8. Final Implementation Roadmap

| Phase | Contents (in order) | Entry conditions | Exit criteria |
|---|---|---|---|
| **P0 — Trust and operations** (about 1–2 weeks of build time; each item small) | CR-01 to CR-04; RA-06 per D-01; SR-01 logging; SR-02 RLS (M1); SR-03 config; SR-04 Postgres CI; UX-07; `CLAUDE.md` refresh; review report for CR-01-affected claims | D-01 | §B11 regression tests pass on SQLite and Postgres; RLS check passes on Supabase; uploads survive a redeploy |
| **P1 — Foundations** | Separate worker (D-08); fingerprints (M4) and pipeline steps (M3); model policy and Gemini schema checks; gold set and **baseline**; source class and registry (M5); entity model (M6) and resolver (S2); pipeline S1–S7 plus S8–S9 (reuse Deep research stages) plus R; depth profiles; one-active-run index | P0 done; D-07, D-08, D-09, D-16, D-19, D-20, D-24; expert panel engaged | Baseline recorded; fault-injection resume test passes; S1–S9 contracts' acceptance criteria pass; no regression on the hard gates |
| **P2 — Sources and method** | Feasibility spikes per source class; polite fetcher; adapters in order of confirmed feasibility (digitised books and gazetteers, national portals, Crossref, Wikidata and Wikipedia at Tier 3, UNESCO); OCR; language fields, translations and multilingual search (M7, M8); S10–S14 and S17; rules R2, R3, R5 | P1 exit; D-03, D-04, D-10, D-11; spikes passed | Benchmark P2 targets met (primary coverage, regional discovery); rules tested |
| **P3 — Knowledge, geography, culture** | Governance (M9) and community knowledge policy; S15; rules R4, R6, R7; Geographic Research (locations, map, region routing); timeline; connections; entity pages; Cultural Intelligence v1; access and field tasks; journey hand-offs; Discovery → session; Idea Lab extensions (S16) | P2 exit; D-13, D-15, D-21, D-25 | Question-to-idea journey without retyping; cultural-context target met; restricted material never leaks (tests) |
| **P4 — Media and production** | Video Intelligence (M10; transcription per D-12); image and audio evidence; film, music and newspaper sources (D-18); rights workflow (D-14); ideas → projects; export (CF-11); Cultural Intelligence v2 | P3 exit; D-12, D-14, D-18 | Timestamped quotes verified; rights shown on all media in dossiers and ideas |
| **Alongside** | SR-05 (per D-05), SR-06 to SR-13, UX items | — | — |

**Critical path:** P0 → worker and fingerprints → entity model → pipeline S1–S9 → baseline-confirmed improvements → providers.

The gold set (expert time) runs in parallel from the start of P1 and gates the end of P1.

---

## C9. Open Decisions and Approval Register

### C9.1 Approvals requested now

| # | Item | Status |
|---|---|---|
| AP-1 | This architecture (Part C) as the implementation blueprint | Awaiting approval |
| AP-2 | Phase P0 scope (§C8) | Awaiting approval |
| AP-3 | Governance rules R1–R7 and the four-concept model (§C4) | Awaiting approval |
| AP-4 | Entity identity rules: no auto-merge (§C3.3) | Awaiting approval |
| AP-5 | Evaluation process, including expert time (60–90 hours to build, about 30–40 hours per judged round) and an evaluation token budget (§C6.4) | Awaiting approval |

### C9.2 Decisions

| ID | Decision | Recommendation | Needed by |
|---|---|---|---|
| D-01 | Deep research source acceptance | Pause for approval, with "approve all" | P0 |
| D-02 | Idea Lab inputs | Verified plus labelled disputed; update `CLAUDE.md` | P3 |
| D-03 | Paid web search | Only after tiers and resolver exist (P2), capped, Tier 3 only | P2 |
| D-04 | Team email for Crossref and Unpaywall | Yes, a shared team address | P2 |
| D-05 | Per-project privacy | Before external collaborators join | Alongside |
| D-06 | Cultural, Video and Geographic scope | **Settled: in scope** | — |
| D-07 | AI models | Per-task models, pinned, benchmark-gated; stronger for S1–S6 and S10–S12 | P1 |
| D-08 | Worker hosting | Separate Render background worker (paid) | P1 |
| D-09 | Entity storage | Postgres tables | P1 |
| D-10 | Fetching archives and government sites | API or bulk, then polite page fetching, then manual capture; respect terms | P2 |
| D-11 | Translation | Spike model translation vs a government language service on the benchmark | P2 |
| D-12 | Transcription | Spike on Indian-language samples | P4 |
| D-13 | Maps | OpenStreetMap-based, within its usage policy | P3 |
| D-14 | Rights scope | Metadata first, workflow later | P4 |
| D-15 | Community knowledge and consent policy | Write and approve before oral history capture | P3 |
| D-16 | Research standard of record | Adopt §A2, §A3 and Part C; record in `CLAUDE.md` | P1 |
| D-17 | "Canon" | Verified claims and accepted dossier sections | — |
| D-18 | Licensed newspaper archives | Decide in P4 with cost | P4 |
| **D-19** | PostGIS | **Not yet**: lat/lon plus GeoJSON in v1; add PostGIS only if spatial queries need it | P1 |
| **D-20** | Entity scope | **Workspace-wide**, with visibility following session access | P1 |
| **D-21** | Hand-offs between steps | **Suggest by default**; automatic running per session setting later | P3 |
| **D-22** | Rule R2 strictness | **Adopt**: Tier 3 never sole support | P2 |
| **D-23** | Rule R5 (language competence) | **Adopt**, with the verifier's confirmation recorded | P2 |
| **D-24** | Expert panel | Name 2–3 domain researchers and a reviewer; approve their hours | P1 |
| **D-25** | First states for regional sources | Choose 3 states, from your current projects | P3 |

### C9.3 Implementation readiness

| Phase | Ready? | Blocking items |
|---|---|---|
| P0 | **Ready** | D-01 |
| P1 | **Ready once decided** | D-07, D-08, D-09, D-16, D-19, D-20, D-24 (expert panel) |
| P2 | Not ready | Feasibility spikes (U-06); D-03, D-04, D-10, D-11, D-22, D-23 |
| P3 | Design-level | P2 exit; D-13, D-15, D-21, D-25 |
| P4 | Design-level | D-12, D-14, D-18 |

### C9.4 Main risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Indian archives offer no usable access (no API, restrictive terms) | High | High | Feasibility spikes first; manual capture and access tasks as first-class paths; partnerships later |
| Expert time unavailable for the benchmark | Medium | High | Start the gold set in P1 week 1; core-10 subset |
| Model quality on Indian-language text | Medium | High | Benchmark per language; translation stays an aid; R5 |
| Pipeline complexity slows delivery | Medium | Medium | Reuse existing services; ship S1–S9 first; flags |
| Cost growth (models, worker, providers) | Medium | Medium | Per-task models, eval budget separate from production, daily caps on every provider (SR-07) |
| Restricted cultural knowledge leaks into outputs | Low (after P3) | High | §C4.6 enforcement plus tests; policy D-15 before capture |
| Migration collisions with existing duplicates | Medium | Low | M4 keeps duplicates with legacy fingerprints and reports them |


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

**Modules in the audit brief that don't exist:** Cultural Intelligence, Video Intelligence and Geographic Research (MM-01–03). There is also no model of connections, entities or a timeline (MM-05), and the Source Registry is a read-only list containing only OpenAlex (MM-04). None of these appear in the repo's own plan or tracker; they come from other TattvaCo documents. Version 2 of this review treats them as in scope (§A7).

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
