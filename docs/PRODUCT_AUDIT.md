# Research Room — Product Alignment Review and Codebase Audit

**Version 2 · 2026-12-04 · for approval.** No application code was changed for this review.

- **Part A (this revision):** measures Research Room against the full intended product: an AI-powered **cultural intelligence, research discovery, evidence management, knowledge and cinematic story-development platform**.
- **Part B (version 1, below):** the codebase audit. It holds the verified findings (file and line) that Part A refers to by ID, for example `RA-01` or `CR-02`.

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
- Cultural Intelligence, Video Intelligence and Geographic Research move from "optional, decide later" to **in scope, phased** (§A7).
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
| 14 | **Confidence** | Rule-based grade per claim and per sub-question from tier, independence, agreement and recency of review. Shown as text, never by colour only | Code | Confidence labels | **Missing** |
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

"Phase" is the proposed roadmap phase (§A7).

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
| | Source tiers on every source | Missing | — | P1 |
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

All additive, on the current stack, each needing approval:

1. **Schema** (migrations, each table with RLS):
   - Source tier, class and access method on `sources`.
   - `entities` (person, place, community, practice, work, organisation, event, period) with `entity_aliases` (script, language, spelling), coordinates and historical-name periods for places.
   - `claim_entities`; `entity_relations`; `conflict_groups`.
   - `access_tasks`; `media_assets` and `transcript_segments` (P4); `cultural_context_notes`; consent and rights fields.
2. **Research pipeline:** `agents/research_pipeline.py`, the staged pipeline from §A2. It reuses the Scout's search loop per sub-question, plus the Deep research reading stages, writing a stored `ResearchResult`.
3. **Provider framework:**
   - Adapters behind `SourceProvider` with recorded-response tests.
   - A routing table from source class to providers.
   - A polite fetcher shared with the full-text service: robots, rate limits, and the DNS-rebinding fix (SR-10).
4. **Worker:** the same code run as a separate Render background worker; the web process only enqueues.
5. **Model policy:** a task-type map in configuration (planning and agent tool use, extraction, translation, judging); pinned versions; benchmark before any change.
6. **Frontend:** entity pages, a timeline view, and a map view (open map library; tile provider per D-13). All within the Next.js app.
7. **Not proposed:** a new database, a graph database, a new backend language, or replacing Supabase, Vercel or Render.

---

## A6. Research Quality Benchmark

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

| Phase | Goal | Contents | Depends on | Exit criteria |
|---|---|---|---|---|
| **P0 — Trust and operations** | Core rule and production safety hold | CR-01, CR-02, CR-03 (minimum), CR-04, RA-06 per D-01, SR-01 to SR-04, UX-07, `CLAUDE.md` refresh | D-01 | §B11 regression tests pass; RLS confirmed; uploads survive a redeploy |
| **P1 — Foundations for real research** | Measure; set up the model, tiers, entities and worker | Benchmark v1 and baseline (§A6); model policy and Gemini schema checks (RA-03, AI-01); source tier and class schema; **core entity model** plus Wikidata resolver (stage 2); plan-driven, depth-scaled research per sub-question (RA-02, RA-04); memory of approved and rejected items (RA-11); separate worker (D-08); hard time limit (AI-03); prompt domain and injection rules (AI-02, AI-04) | D-07, D-08, D-09, D-16; researcher time for the gold set | Baseline recorded; entities resolved on gold questions; tiers on every source |
| **P2 — India-first sources, wave 1, and research method** | Reach primary, regional and multilingual material; honest coverage | Feasibility spikes (§A3); provider framework, polite fetcher, editable registry (MM-04, CF-05); adapters for confirmed sources (digitised books and gazetteers, national portals as feasible, Crossref, Wikipedia and Wikidata as Tier 3, UNESCO); OCR (CF-12); multilingual search and original-script evidence (RA-10); corroboration, conflict groups, coverage, confidence, escalation (stages 11–14, 17); manual source search (UX-01) | P1; D-03, D-04, D-10, D-11 | Benchmark: primary-source coverage and regional discovery at P2 targets |
| **P3 — Knowledge, Geographic Research, Cultural Intelligence v1** | Understanding and connections | Places with coordinates and historical names, and a map view (MM-03); timeline from dated claims; connections view (MM-05); Cultural Intelligence v1: communities, practices and languages as entities, context notes, perspectives, consent and restriction flags (MM-01); access tasks and field research capture; journey hand-offs (UX-02); claims grouped by status (CR-06); Idea Lab from entities, places, conflicts and gaps (CR-05, CR-07); state archives via the IGOD resolver for chosen states; oral history capture | P2; D-13, D-15 | Question-to-idea journey without retyping; benchmark cultural-context target met |
| **P4 — Video Intelligence, media and creative development** | Media evidence and production readiness | Video Intelligence v1: upload or link, transcripts with timestamp locators, quotes as evidence, scene notes (MM-02); image and audio evidence; film and music source classes; newspapers per licensing; rights and clearance tracking; ideas → projects development; PDF/DOCX export (CF-11); Cultural Intelligence v2 (cross-project, community partners) | P3; D-12, D-14, D-18 | Video quotes verified by timestamp; rights status on media |
| **Alongside, any phase** | Reliability | SR-05 (per D-05), SR-06 to SR-13; UX-03 to UX-06, UX-08 | — | — |

---

## A8. Decision Register

Status of every decision: **Open: awaiting your choice.** Each has a recommendation.

| ID | Decision | Options | Recommendation and reason | Blocks |
|---|---|---|---|---|
| D-01 | Deep research source acceptance | (a) keep automatic acceptance, clearly disclosed; (b) pause for approval | **(b) with one-click "approve all"**: matches "agents propose, people decide" and the governance spec's human authority | P0 |
| D-02 | Idea Lab inputs | (a) verified only; (b) verified plus disputed, labelled | **(b)**: contested history is often the story; disputed material is always labelled and can never be called fact. Update `CLAUDE.md` to match | P3 |
| D-03 | Web search provider | None / paid API with budget | **Defer to P2 after tiers and the resolver exist**; then a capped budget, results Tier 3 only | P2 |
| D-04 | Team email for Crossref and Unpaywall | Yes / no | **Yes, a shared team address** (not personal): better limits and coverage | P2 |
| D-05 | Per-project privacy (CF-15) | Now / later | **Before onboarding external collaborators**; otherwise alongside | Alongside |
| D-06 | Scope of Cultural, Video and Geographic | — | **Decided by your brief: in scope**, phased per §A7 | — |
| D-07 | AI model spend | Stay on flash-lite / per-task models | **Per-task models**: stronger for planning and agent tool use, cheap for extraction; pinned; benchmark-gated | P1 |
| D-08 | Worker hosting | In-process (today) / separate worker service | **Separate Render background worker** (paid) before P2 | P1 |
| D-09 | Entity and knowledge storage | Postgres tables / graph database | **Postgres tables** (with pgvector): no new infrastructure; enough for connections and timelines | P1 |
| D-10 | Fetching government and archive sites | API and bulk only / plus polite page fetching / plus manual capture | **All three, in that order of preference**, respecting robots and terms; no circumvention | P2 |
| D-11 | Translation and transliteration | AI model via `llm_service` / government language service (Bhashini) / open Indic models | **Spike two options on the benchmark**; translations are always labelled aids | P2 |
| D-12 | Video transcription | Hosted speech-to-text / self-hosted open model | **Spike in P3 on Indian-language samples** (accuracy per language, cost, privacy) | P4 |
| D-13 | Map tiles and geocoding | OpenStreetMap-based / commercial | **OpenStreetMap-based with policy-compliant usage**; commercial only if limits bite | P3 |
| D-14 | Rights and clearance scope | Metadata only / workflow | **Metadata first** (rights holder, licence, status), workflow later | P4 |
| D-15 | Community knowledge and consent policy | — | **Write the policy before oral history capture**: consent record, attribution, restricted or sacred flags, takedown | P3 |
| D-16 | Research standard of record | — | **Adopt §A2 (based on AG-004) and §A3** as Research Room's research spec once approved; record it in `CLAUDE.md` | P1 |
| D-17 | "Canon" concept | New layer / map to verified claims | **Map to verified claims and accepted dossier sections**; no new layer | — |
| D-18 | Licensed newspaper archives | None / subscribe | **Decide in P4** with cost and the benchmark need | P4 |

**Unknowns that affect the plan:**
- U-01: the cited Research Room spec is missing.
- U-02: production run outcomes. A read-only query of `agent_runs` and `agent_proposals` would size the problems.
- U-03: Render environment variables.
- U-04: Gemini schema behaviour.
- U-05: whether long runs survive Render's sleep.
- New, **U-06:** access methods and terms for each India-first source class (to be settled by the P2 feasibility spikes).

---

# Part B — Codebase Audit (version 1, 2026-12-04)

The verified findings below are unchanged. **Priorities and phases given in Part B are replaced by §A7**, and sections B9–B11 are replaced by Part A (§A5, §A7, §A6).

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

**Recommendation:** see the revised roadmap in §A7.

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
- **no source tier** (primary, scholarly, discovery);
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
- *Fix:* see §A5. A provider interface with several adapters, a source tier on every source, and routing by the plan's source priorities.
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

Replaced by §A5 (Revised Technical Architecture).

---

## B10. Prioritised Improvement Roadmap

Replaced by §A7 (roadmap) and §A8 (decision register).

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

**Research quality benchmark and phase exit criteria:** see §A6 and §A7.2.
