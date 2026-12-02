# AI-native Phase 3: documents, Reader and Analyst

Status: complete on branch `phase-3-documents` (2026-12-02); see "Release steps".

Phase 3 lets a team upload a source's full text. The **Reader** proposes word-for-word quotes
from it, and the **Analyst** proposes claims from the evidence that has been recorded and flags
contradictions. People review every proposal in an Evidence Centre or a review inbox. As in
earlier phases, agents only propose, and nothing becomes evidence or a claim until a person
approves it. No agent can verify a claim.

## What was built

| Part | Where | What it does |
|---|---|---|
| File storage | `integrations/file_store.py`, `services/document_service.py` | Uploaded files are kept either in the local folder (the default) or in a private Supabase Storage bucket (`FILE_STORAGE=supabase`), keyed by content hash. Download comes from the store. If storage fails, the upload stops cleanly and the API returns 503. |
| Moving files | `ops/copy_files_to_storage.py` | Copies existing local files into Supabase. It runs as a dry run unless given `--apply`, skips files already stored, and never deletes local files. |
| Pre-flight check | `ops/check.py` | When `FILE_STORAGE=supabase`, the check fails if the bucket is missing or **public**. |
| Reader agent | `agents/reader.py`, `prompts/reader_agent.py` | Its tools search passages, read a passage, and propose evidence. In code: it can only quote passages it found in that run, every quote must appear word for word in the passage, the locator comes from the passage, and searches, reads and proposals are limited. |
| Analyst agent | `agents/analyst.py`, `prompts/analyst_agent.py` | Its tools list evidence, list claims, propose a claim, and flag a contradiction. In code: it can only cite evidence it listed, each basis must appear word for word in the cited excerpt, a claim needs at least one supporting piece of evidence, and claims and flags are limited. |
| Proposals | `services/proposal_service.py`, migration `0012` | New kinds: **evidence**, **claim** and **contradiction**. Approving evidence calls `document_service.evidence_from_chunk`, which re-checks the quote. Approving a claim calls `create_claim` and `link_evidence`, and the claim starts *pending review*. Approving a contradiction records it as a known conflict and changes nothing else. |
| API | `api/documents.py` | Endpoints to upload, list and download documents; search passages; read evidence and claims; run the Reader and Analyst (in the background, followed with `/agent-runs/{id}/events`); and list the review inbox (`GET /proposals`). |
| Web app | `web/src/app/research/[id]/evidence/`, `web/src/app/review/`, `web/src/components/agent-panel.tsx`, `proposal-card.tsx` | An **Evidence Centre** with documents and upload, the Reader and Analyst on the live timeline, proposals, evidence, claims and known contradictions. A **review inbox** across all research, and a Review link in the navigation. |

### Why uploads go straight to the API

The web app's server would otherwise relay each file, and Vercel limits request bodies to
4.5 MB, far below the 25 MB upload limit. The browser therefore sends the file to the API with
the person's Supabase token. The API checks the token, the role, the file type (by content) and
the size. This needs `NEXT_PUBLIC_API_URL` in the web app, and the web app's address in the
API's `API_CORS_ORIGINS`.

## Tests

- **Python:** `pytest` covers file storage (both stores, key safety, errors that never expose the key, the copy command), the Reader, the Analyst, the API, and access guards for every new write function.
- **Browser:** `cd web && npm run test:e2e` runs 9 journeys. The new ones are:
  - **Upload to approval:** upload, then the Reader proposes a quote live, then approve it, then the Analyst proposes a claim, then approve it, and the claim is *pending review*. The review inbox still lists the other Scout proposal.
  - **Viewer:** a viewer can open the Evidence Centre but can't upload or run agents.

## Release steps

Migration 0012 is **additive**: it only widens the allowed values of `agent_proposals.kind`,
and older code only writes `source`. Release in this order:

1. **Upgrade Supabase first:** `alembic upgrade head --sql` to preview, then `alembic upgrade head`. The Streamlit app tolerates a database that is ahead of the code.
2. **Merge** `phase-3-documents` into `main`. Render and Streamlit redeploy automatically.
3. **Web app on Vercel:** set `NEXT_PUBLIC_API_URL` to the Render address. **API on Render:** set `API_CORS_ORIGINS` to the Vercel address.
4. **Optional, recommended: move files to Supabase Storage.**
   - In Supabase → Storage, create a **private** bucket named `documents`.
   - On Render **and** Streamlit Cloud, set `FILE_STORAGE=supabase` and `SUPABASE_SECRET_KEY`. That key is a secret: never commit it, and never put it in a `NEXT_PUBLIC_` variable.
   - Run `python -m ops.check`; it must PASS "document storage".
   - Run `python -m ops.copy_files_to_storage`, then add `--apply`, from the machine that still has the local files.

**Rollback:** downgrading 0012 deletes evidence, claim and contradiction proposals, because the
narrower rule can't hold them. Proposals that were already approved have done their work, so
the evidence and claims they created are kept.

## Known limits

- **Keyword search:** the Reader's search needs every word to appear in a passage. It retries with fewer words, but synonyms are missed until meaning search arrives in Phase 6.
- **Verifying claims:** marking a claim verified (supported, disputed and so on) is still done in the Streamlit app's Evidence page. Phase 5 moves it over.
- **Runs:** agent runs still live inside the API process (Phase 4 adds the worker). The Reader and Analyst read long passages, so the Groq free tier's 8,000 tokens a minute slows them down more than the Scout.
