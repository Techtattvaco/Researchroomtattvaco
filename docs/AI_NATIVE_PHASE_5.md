# AI-native Phase 5: Writer, Ideation, finish moving

Status: **in progress** on branch `phase-5-writer-and-pages` (2026-12-03). Steps 1–4 are done
and tested. Step 5 (the rest of the Evidence Centre) and step 6 (retiring Streamlit) remain.
The branch must be rebased onto `main` after Phase 4 merges, and migration `0014` must then
use `down_revision = "0013"`.

## Done

| Step | Where | What it does |
|---|---|---|
| 1. Writer agent | `agents/writer.py`, `prompts/writer_agent.py`, `services/proposal_service.py`, migration `0014` | Drafts dossier narrative from **verified claims only**. Each sentence lists the claims it rests on. Code refuses sentences with no citation, or citing a claim that isn't supported or wasn't listed in that run. The proposal kind is `dossier_section`. Accepting one needs **`editorial.decide`**, and the claims are re-checked on acceptance. |
| Dossier | `services/dossier_service.py` | Accepted sections appear under a labelled **Narrative** heading ("AI-drafted narrative, accepted by an editor"). The dossier's opening note says those labelled sections are the only AI-written text. If a cited claim later loses its supported status, the sentence is flagged `[check: claim N is no longer verified]`. |
| 2. Ideation agent | `agents/ideation.py`, `prompts/ideation_agent.py`, `services/idea_service.create_agent_concept` | Develops concepts one at a time, using the Idea Lab's existing concept format and score clamping. It is **stricter** than the one-shot generator: an element labelled `verified_fact` must cite a supported claim, and `supported_interpretation` must cite a claim. Overreaching labels are refused, not quietly downgraded. Concepts arrive as "exploring" ideas. |
| 3. API | `api/workspace.py` | Writer and Ideation runs; dossier preview, saving and download, with a comparison to the previous version; the Idea Lab and idea status; projects; people (list, add, role, access); the audit trail; administration (health, checks, usage, providers, AI test); the dashboard; and the library. `user_service.list_users` is now permission-checked in the service (`users.manage`). |
| 4. Web pages | `web/src/app/research/[id]/dossier`, `.../ideas`, `projects/`, `team/`, `admin/`, `account/`, `library/`, home page | Dossier, with the Writer, sections to review, saved versions, downloads and a live preview. Idea Lab, with Ideation (format choice), concepts grouped by label, and editors' status actions. Projects (list, create, detail, add research, status). Team & access. Administration. My account. Knowledge library. Dashboard figures on the home page. The navigation shows Team and Admin only to roles that can use them. |

Tests:
- **Python:** 548 passing. New tests cover the Writer (verified-only, editor-only acceptance, re-check, lapsed-claim flag), Ideation (strict labels, clamped scores, background run), the API for every new area including refusals, and access guards for every new write function.
- **Browser:** 14 journeys passing, 5 of them new. They cover: the Writer, with a researcher refused and an editor accepting and saving a version; the Idea Lab; Projects; Team and Admin for an owner, and hidden from a researcher; and Account, Library and dashboard for a viewer.

## Remaining

**Step 5: the rest of the Evidence Centre.** It needs API endpoints over services that already
exist, plus web pages:
- verifying claims (`evidence_service.set_verification`, editors), editing claim text, and unlinking evidence;
- adding claims and evidence by hand (`create_claim`, `add_evidence`, `link_evidence`, `evidence_from_chunk`);
- AI assistance (`ai_assist_service.extract_claims`, `import_candidates`, `check_support`);
- source classification and quality (`classify_source`, `source_quality_service`);
- the citation audit (`citation_audit_service.audit_session`) and research gaps.

**Step 6: retire Streamlit.** Do this once step 5 is merged and the team has used the new app:
- remove the "Classic app" link;
- switch off the Streamlit Community Cloud app (your action);
- archive or delete `app.py`, `app_pages/` and `ui/`, along with their tests.

Discovery's page comes with Phase 4.

## Release notes (for when this merges)

- Migration `0014` is **additive**: it widens `agent_proposals.kind` with `dossier_section`. Upgrade Supabase first, then merge.
- No new settings.
