# AI-native Phase 2 — Research Copilot

Status: built on branch `phase-2-copilot` (2026-12-02), on top of Phase 1 (`main` at 48168c8). Not yet
merged and not yet applied to Supabase; see "Before merging".

The Copilot is a chat for each research session. It answers questions using only what the team has recorded
in that session: its evidence and claims.

**Done when** (from the plan): every sentence of an answer links to stored evidence, or says "not found".
This is enforced in code, as described below.

## How an answer is made

1. **Retrieve (no model call).** A keyword search runs over the session's evidence (excerpt, notes, source
   title) and claims. Each record is ranked by how many of the question's terms it contains. Stopwords are
   dropped and words are crudely stemmed, so "traders" finds "trade".
   - A small session (up to 12 evidence records and 8 claims) is sent to the model in full.
   - When a claim is selected, the evidence linked to it comes too, so a claim citation always rests on
     recorded evidence.
   - A follow-up such as "And prices?" also reuses the previous question's terms.
   - If nothing matches, no model call is made: the answer is a "not found" sentence that names the terms
     searched.
2. **Answer (one streamed model call).** The model gets the versioned prompt `copilot_answer` v1, the
   records labelled `[E<id>]` (evidence) and `[C<id>]` (claims), and the last three exchanges. It must end
   every sentence with citation markers, or begin it with "Not found in this session's evidence".
3. **Check every sentence in code** (`services/copilot_grounding.py`) as it streams in:
   - A sentence is sent to the browser only if it cites a record given this turn, or begins "Not found".
   - Markers for any other id count as invented and are dropped. A sentence left with no valid
     citation is removed.
   - Removed sentences never leave the server. Their count is shown under the answer ("1 sentence was
     removed…").
   - If nothing survives, the answer becomes a "not found" sentence.
   - A sentence is released only once the next one has begun, so a citation placed after the full stop
     ("… 1852. [E3]") is never missed.
   - Sentence splitting doesn't break on initials or abbreviations such as "c.", "p." or "Dr.".
4. **Store.** The question and the checked answer go into `copilot_messages`, with a snapshot of the cited
   records (excerpt, source, locator; claim status and its evidence). The model call is logged in
   `ai_usage_logs` under the operation `copilot`, like every other AI call.

## What was built

| Part | Where | What it does |
|---|---|---|
| Streaming model calls | `integrations/openai_client.py` `stream_text`, `services/llm_service.py` `stream_text` | Responses API streaming. Reasoning tokens aren't forwarded, only answer text. Same daily budget check and usage logging as other calls. |
| Grounding check | `services/copilot_grounding.py` | Sentence splitting, citation parsing, keep/remove rule, streaming splitter. |
| Copilot service | `services/copilot_service.py` | Retrieval, prompt variables, history, the answer loop, storage. One answer at a time per person. |
| Prompt | `prompts/copilot.py` | `copilot_answer` v1 (in the lock file). Also tells the model to ignore instructions found inside records. |
| Database | `migrations/versions/0011_copilot.py` | New table `copilot_messages`; row-level security on PostgreSQL. |
| API | `api/main.py` | `GET /research/sessions/{id}/copilot` returns your conversation and how many records the Copilot can draw on. `POST /research/sessions/{id}/copilot/messages` streams the answer as server-sent events (`question`, `retrieval`, `sentence`…, `done` or `error`). |
| Web app | `web/src/app/research/[id]/copilot/`, `web/src/app/api/copilot/[id]/route.ts` | Copilot page, reached from "Ask the Copilot" on the Research Studio. Sentences appear as they pass the check, with citation chips that jump to the cited excerpt and its locator. Claims show their verification status. "Not found" answers point to Run research. The relay route keeps the sign-in token on the server. |

## Rules (enforced in code)

- **Every sentence is grounded or says "not found"** (above). The check runs on the server, before anything
  is shown or stored.
- **Asking needs `research.write`**, the same permission as other AI assistance. Viewers can open the page,
  but the form is replaced by an explanation.
- **Conversations are private.** Each person sees only their own, per session.
- **One answer at a time per person.** Problems found before answering (no permission, unknown session, AI
  not configured or over today's limit, an answer already running, an empty or over-long question) are
  ordinary HTTP errors, not a half-started stream.
- **Answers finish even if the browser disconnects**, and are stored. A model failure part-way through is
  stored as a failed answer, keeping the sentences already shown.

## Live check (Groq `openai/gpt-oss-120b`, throwaway SQLite database)

Three evidence records (two of them disagree about the sailing month) and one linked claim:

| Question | Result |
|---|---|
| When did pepper ships leave Calicut? | Two cited sentences, one for each side of the disagreement (E1 August, E3 September). 2.0 s. |
| Who was the king of Calicut in 1850? | "Not found in this session's evidence: the name of the king of Calicut in 1850." 1.1 s. |
| What happened to pepper prices, and why? | One sentence citing E2. 1.4 s. |

No sentence needed removing in that run. The browser test checks the removal path with a scripted model that
adds an uncited sentence.

## Tests

- `tests/unit/test_copilot_grounding.py` (16 tests): splitting, citations, abbreviations, list markers, and
  the streamed split giving the same sentences as the whole text however it is chunked (200 random
  chunkings).
- `tests/integration/test_copilot.py` (22 tests): cited answers, removed and invented citations, the
  "not found" fallback, no model call when nothing matches, retrieval ranking, follow-ups, permissions,
  privacy, the one-answer lock, a model failure mid-answer, and the HTTP stream end to end.
- Browser tests: `web/e2e/copilot.spec.ts` (2 journeys). `tests/e2e/server.py` now seeds a session with
  evidence and its `ScriptedModel` streams answers. All 7 browser tests pass.
- Python suite: 496 passed, 1 skipped (needs PostgreSQL).

## Decisions and known limits

- **No Vercel AI SDK.** The plan suggested it. The server already sends checked sentences with their
  citations, so the SDK's token-stream protocol would need a translation layer and a dependency for no gain.
  The page reads the event stream with `fetch`.
- **The check is about citation, not meaning.** It guarantees that every shown sentence points at a real
  record from this session. It doesn't prove that the record supports the sentence. That is the Analyst's
  support check in Phase 3, which can be run over Copilot answers too.
- **Keyword retrieval.** Synonyms and paraphrases are missed (search by meaning is Phase 6). Small
  sessions, which are most sessions today, are sent whole, so this mostly matters for large ones.
- **Evidence is still recorded in the classic app.** Until Phase 3's Evidence Centre, a session created in
  the new web app has nothing for the Copilot to draw on. The page says so.
- **The Copilot can't start agents itself yet.** "Not found" answers link to Run research instead.
- **No "start over" button.** Only the last three exchanges reach the model, so old topics fade on their own.

## Before merging to `main`

The live Streamlit app deploys from `main` and requires the latest database revision.

1. Upgrade Supabase to revision 0011 (`alembic upgrade head`). This only adds `copilot_messages`.
2. Then merge. Phase 3 is building its migration as 0012 on top of 0011.

## Next: Phase 3

Documents in Supabase Storage, and the Reader and Analyst agents. Their proposed quotes and claims will
reach the Copilot as soon as a person approves them. The Analyst's support check can also flag Copilot
sentences whose cited record doesn't support them.
