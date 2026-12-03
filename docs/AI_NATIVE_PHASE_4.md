# AI-native Phase 4 — background worker and nightly Discovery

Status: built on branch `phase-4-worker` (2026-12-03), on top of Phase 3 (`main` at 9eca2db).

**Done when** (from the plan): the Discovery Feed fills nightly with unreviewed candidates.

Two parts:
1. **Durable background work.** Agent runs no longer live on an in-memory thread that a restart
   kills. They are jobs in the database, run by a worker inside the API, and survive restarts and
   redeploys.
2. **Nightly Discovery.** A Discovery agent runs each night and proposes, for editors to review:
   - newly published sources for active research;
   - new subject ideas, each backed by works it actually found.

Choices made with the user: everything stays on free hosting (worker inside the API, GitHub
Actions as the scheduler); Phase 3 released first; Discovery proposes both kinds of candidate.

## Background work (`agents/jobs.py`, table `jobs`)

- **A job is a database row:** a registered handler name, JSON parameters, and who it acts as.
  Nothing it needs lives only in memory, so a job queued before a restart still runs after it.
- **Starts at once when there's room.** `enqueue` claims the job and starts it on its own thread
  (named `agent-run-<id>`) if this process has a free slot. `WORKER_CONCURRENCY` sets the number of
  slots (default 2); Groq's per-minute token limit is the real ceiling.
- **The poller.** One thread per API process, started with the API. It runs queued and scheduled
  work and refreshes the heartbeat of running jobs. It also recovers jobs whose heartbeat stopped
  (a crash or restart):
  - a run that never got going is queued again;
  - a run cut off part-way is marked failed: "Cut off by a server restart before it finished.
    Start it again." Re-running a half-finished agent could repeat what it already did, so it
    isn't retried.
- **Safe claiming.** A claim is a conditional update (`… WHERE status = 'queued'`), so two
  processes never take the same job, on PostgreSQL or SQLite. During a Render deploy the old and
  new processes overlap; the old one keeps heartbeating its jobs, so the new one leaves them alone.
- **The person's current role.** A job acts as the person who started it, with their role read
  again from `users` when it runs. If they've been deactivated, their queued work doesn't run.
- **Same entry points as before.** `execute_in_background(agent, run_id, variables=…, scratch=…)` keeps
  its signature, so the Reader, Analyst and Phase 5's agents need no change. Two rules are new:
  - `variables` and `scratch` must be plain JSON (it raises `TypeError` otherwise);
  - the `prepare=` closure is gone; set-up that must run when the job starts goes in a handler
    (`@jobs.handler`), as the Scout's planning step now does.
- **Agents register by name.** The first definition of a name wins, so a test's variant can't
  replace a real agent. The worker imports every module in `agents/`, so handlers are always
  found after a restart.

## Discovery

**What it does each night** (`agents/discovery.py`, prompt `discovery_agent` v1):
1. Reads the six most recently updated active sessions (draft, planning, in progress or under
   review), with their plans' search themes.
2. Searches OpenAlex for work published in the past year that isn't already in the feed.
3. Proposes candidates, stored as `candidate` (unreviewed) in `discovery_items`.

**Rules enforced in code:**
- Only works returned by this run's own searches can be proposed or cited.
- No retracted works.
- Nothing already in the feed this year, or already registered to the session.
- A new source must belong to one of the listed sessions.
- A subject idea needs 2–5 supporting works and must not repeat a recent idea.
- Limits per night: 6 searches, 6 new sources, 3 subject ideas; 12 model turns, 60,000 tokens,
  300 seconds.

**Who it runs as.** `DISCOVERY_RUN_AS` (an active editor, admin or owner); unset, the earliest
active owner. Its runs and candidates are attributed to that account.

**The nightly trigger.**
- `.github/workflows/nightly-discovery.yml` runs at 20:30 UTC (02:00 IST). It calls
  `POST /api/v1/schedules/discovery` with the `X-Cron-Secret` header, retrying while the free
  service wakes.
- The endpoint is refused unless `CRON_SECRET` is set and matches.
- It queues at most one run per date, so a retry or a second trigger the same day changes nothing.

**The feed** (`services/discovery_service.py`, web page `/discovery`, nav item "Discovery"):
- Anyone signed in can read it. Tabs: To review, Approved, Rejected.
- Editors approve or reject. Approving a new source can also add it to a session; it is registered
  exactly as the catalogue returned it, with provenance naming the Discovery search.
- Every decision is audited.
- Editors can also click **Run Discovery** to run it now, with the live timeline. That run acts as
  them, and only one Discovery run can be active at a time.

## Live check (Groq `openai/gpt-oss-120b`, real OpenAlex, throwaway SQLite database)

Two active sessions: Malabar pepper trade and the monsoon; Konkan boat-builders and steam shipping.

- **First attempt, 30-day window:** almost nothing on these niche historical topics had been
  published in the last month. The agent also spent five of its six searches on one session.
  The feed would stay empty most nights. Two fixes:
  - widen the window to a year, skipping works already in the feed, so each night still proposes
    only what's new to the team;
  - tell the agent to use at most two searches per session, starting broad.
- **After the fixes:** completed in 106 s (mostly waiting on Groq's free per-minute limit),
  25,000 tokens. Results:
  - two new sources, one per session, published 2025-12 and 2026-08;
  - one subject idea ("Riding the Winds: How Monsoon Rhythms Shaped the Pepper Trade"), backed by
    two works found that night.
- **Quality note:** the subject's pitch mentioned "16th–18th centuries", slightly beyond what its
  cited works say. The code guarantees which works are cited, not every word of the pitch, which
  is why editors review every candidate.

## Tests

- `tests/integration/test_jobs.py` (14 tests): immediate start, failure messages, the concurrency
  limit, scheduling, once-per-key jobs, two workers racing for one job, the role re-read and
  deactivated people, recovery (re-queue vs. fail), heartbeats, a Scout run queued before a
  "restart" completing after it, the JSON-only rule, and the agent registry.
- `tests/integration/test_discovery.py` (13 tests): the nightly flow end to end, once per date,
  every grounding rule, already-known works, limits, no active sessions (no model call), the
  account check, approve (registers the source), reject, permissions, run-now, and the trigger's
  secret over HTTP.
- Browser: `web/e2e/discovery.spec.ts` (2 journeys). All 11 browser tests pass.
- Python suite: 559 passed, 1 skipped (needs PostgreSQL).

## Known limits

- **Free hosting.** Work queued while the API sleeps waits until something wakes it; the nightly
  trigger itself wakes it. GitHub may start scheduled workflows several minutes late.
- **Runs cut off part-way aren't resumed.** They're marked failed with a clear message, and the
  person starts them again.
- **One API process.** Several processes would each run a worker. That's safe, because claims
  can't collide, but `WORKER_CONCURRENCY` then applies per process.
- **Discovery depends on OpenAlex coverage.** On a quiet night it may propose nothing; it records
  why in its report.

## Release (the safe order)

Migration **0013** is additive (a new `jobs` table and new nullable columns on `discovery_items`):
1. Upgrade Supabase to 0013 **before** merging. The live code accepts a database ahead of it.
2. Merge. Render and Streamlit redeploy.
3. Set `CRON_SECRET` on Render, add the two GitHub secrets, and run the workflow once by hand
   (`docs/DEPLOY_WEB_AND_API.md`, section 4).

## Next: Phase 5

Writer and Ideation agents, and moving the remaining Streamlit pages over. Those agents use
`execute_in_background` (now durable) unchanged. Their migration is 0014 on top of 0013.
