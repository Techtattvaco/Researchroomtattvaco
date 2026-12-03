# AI-native Phase 6 — search by meaning, quality and cost

Status: built on branch `phase-6-search` (2026-12-03), on top of Phase 5 (`main` at 35f002a).

**Done when** (from the plan): quality and cost are tracked on every release.

Choices made with the user:
- Supabase's built-in embedding model (no new account or key);
- Phase 5 released first;
- quality checks scripted on every PR, live against the real model on demand.

## 1. Search by meaning

Every evidence record, claim, document passage and source gets a vector that captures its
meaning. A query is turned into a vector the same way, and the closest records mean something
similar even when they share no words ("sailor wages" finds "Crews were paid in silver").

- **Model:** Supabase's built-in `gte-small` (384 dimensions; English; inputs cut at 512
  tokens), run by the Edge Function `supabase/functions/embed`.
  - The function is deployed with `--no-verify-jwt` and checks its own shared secret
    (`EMBED_SECRET`, header `x-embed-secret`), so only the API can use it.
  - The API sends batches of 8 texts, because each function request gets about 2 seconds of CPU.
  - Free plan: 500,000 calls a month.
- **Storage** (`embeddings`, migration 0015): pgvector in Supabase (`extensions` schema),
  searched by cosine distance with an HNSW index. On SQLite (tests, local development) vectors
  are JSON and similarity is computed in Python. The vectors are derived data: deleting them
  loses nothing.
- **Indexing** (`services/embedding_service.py`, `agents/indexing.py`):
  - Every 5 minutes the worker checks, without any embedding calls, whether a record lacks a
    vector or has changed. If so, it queues one indexing job.
  - Only new or changed text is embedded (tracked by a hash), and vectors of deleted records are
    removed.
  - Administration → Search by meaning shows the counts and has an **Index now** button.
- **Where it's used:**
  - **Knowledge Library:** the web app's Library page now has a search box. Results combine
    keyword matches (first) with matches by meaning that share no words with the query,
    labelled "similar meaning".
  - **Copilot:** in sessions too big to send whole, retrieval adds up to 4 evidence records and
    3 claims that match the question's meaning, within the usual limits. The grounding check is
    unchanged: every sentence still cites a record or says "not found".
- **Always falls back.** If search by meaning is off, not yet indexed, or the function fails,
  results are keyword-only. Nothing errors.
- **Similarity cut-off:** 0.80 (`MIN_SIMILARITY`). gte-small scores unrelated English text
  around 0.70–0.75. To be confirmed live once the function is deployed (see "Still to do").

## 2. Quality, tracked release by release

- **On every PR** (`.github/workflows/checks.yml`, new): pyflakes on the app code, the full
  Python suite, web type-check and lint, and the browser tests. All scripted, free, no secrets.
- **Before a release, against the real model:** `python -m ops.eval_agents --record`.
  - Each suite runs in its own process against a throwaway SQLite database seeded with
    benchmark data, so it never touches real research.
  - With `--record`, only the summary is stored (`eval_runs`, migration 0015). The summary
    holds the suite, model, prompt versions, cases passed, per-case outcomes, tokens, cost and
    git commit.
  - Administration → Quality runs lists them.
- **Suites:**
  - **copilot** (`tests/evaluation/datasets/copilot_v1.json`, 8 cases): cites the right record;
    both sides of a disagreement; "not found" for unanswerable questions; never invents ids;
    at most one uncited sentence removed.
  - **plan** (`research_plan_v1.json`, 5 cases, the existing benchmark): no citation-like
    content; a substantive plan; short keyword search themes; uncertainty or sensitivity where
    expected.
  - **search** (4 cases; needs the Edge Function): the expected record is in the top 3 by meaning
    for a query sharing few or no words with it.

**First live results** (Groq `openai/gpt-oss-120b`, 2026-12-03, not yet recorded in Supabase):

| Suite | Passed | Tokens |
|---|---|---|
| copilot | 8/8 | 8,310 |
| plan | 5/5 | 11,125 |
| search | skipped: Edge Function not yet deployed | – |

## 3. Cost

Administration → **AI usage, last 30 days**:
- tokens per day as a bar chart (amber on days with failed calls);
- a table by feature (`copilot`, `agent:scout`, `agent:discovery`, …) with calls, failures,
  tokens and cost.

It reads the existing `ai_usage_logs`, which records every model call. **Cost shows only when
prices are configured:** set `AI_INPUT_COST_PER_MILLION` and `AI_OUTPUT_COST_PER_MILLION` on the
API (from Groq's current price list for the model). Until then, tokens are tracked and cost reads
"unknown". Admin-only (`system.view`).

## API

| Endpoint | Who | What |
|---|---|---|
| `GET /library/search?q=&kinds=&session_id=` | signed in | Keyword and meaning search; each hit says `words`, `meaning` or `both`. |
| `GET /admin/usage?days=30` | admins | Daily and per-feature usage. |
| `GET /admin/evals` | admins | Recorded quality runs. |
| `GET /admin/search-index` | admins | Indexing status. |
| `POST /admin/search-index/run` | `settings.manage` | Queue indexing now. |

## Tests

- `tests/integration/test_search_meaning.py` (15 tests), using a deterministic fake embedder
  that groups related words. Covers:
  - indexing once, then only changes, and removing vectors of deleted records;
  - failures reported rather than raised;
  - matches by meaning, the session filter and the cut-off;
  - the keyword fallback, and the combined search labels;
  - the Copilot adding records by meaning;
  - background indexing only when needed;
  - the client's batching, secret, retries and errors;
  - usage sums, admin-only access, recorded quality runs, and the endpoints.
- Browser: `web/e2e/insights.spec.ts`:
  - Library search finds "Lisbon pepper prices doubled" for "spice costs", labelled "similar
    meaning";
  - the Admin page shows usage, quality runs and the search index.
- Python suite: 594 passed; browser tests: 20 passed.

## Still to do (needs the user)

1. **Deploy the Edge Function** (`docs/DEPLOY_WEB_AND_API.md`, section 5): Supabase CLI login,
   `supabase secrets set EMBED_SECRET=…`, `supabase functions deploy embed --no-verify-jwt`. Then
   set `EMBEDDINGS_PROVIDER=supabase` and `EMBEDDINGS_SECRET` on Render.
2. Then: run `python -m ops.eval_agents --suite search` to confirm the 0.80 cut-off on real
   gte-small scores, and `python -m ops.eval_agents --record` to store the first quality runs.
3. Optional: set `AI_INPUT_COST_PER_MILLION` and `AI_OUTPUT_COST_PER_MILLION` on Render, so the
   dashboard shows cost as well as tokens.

## Release (the safe order)

Migration **0015** is additive (the `vector` extension, `embeddings`, `eval_runs`): upgrade
Supabase first, then merge. Search by meaning stays off until step 1 above, so the release itself
changes nothing for users except the new search box (words only at first) and the Admin sections.
