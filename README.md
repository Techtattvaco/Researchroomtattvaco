# Research Room

> Discover the world. Understand its stories. Find the cinema within them.

An AI-assisted cultural research and story-discovery workspace for film, television, OTT and documentary teams. It is built around one principle: **never confuse a compelling story with a verified historical fact.**

**Status:** AI-native rebuild complete (0.18.0-dev). The app is a Next.js web app (`web/`) on Vercel, backed by a FastAPI service (`api/`) on Render and a Supabase PostgreSQL database. AI agents propose sources, evidence, claims, dossier text and ideas; a person approves each one. The original Streamlit app was retired in 0.18.0; its last version is the git tag `streamlit-final`. See [docs/TASK_TRACKER.md](docs/TASK_TRACKER.md).

What it does:

1. **Research Studio.** Create research, get an AI research plan (reviewed by a person), and search OpenAlex for sources.
2. **Evidence Centre.** Upload PDF and DOCX full texts, record evidence with exact locators, create or AI-extract claims, and verify them under enforced evidence rules. A citation audit separates whether a citation exists from whether it is correct.
3. **Dossiers.** Compile cited, versioned dossiers that keep verified, disputed and unverified material apart.
4. **Idea Lab.** Develop labelled creative directions from verified claims only.
5. **Knowledge Library.** Search everything recorded and compare dossier versions.
6. **Team & access.** Admins assign roles, which are enforced in the service layer, and an audit trail records who did what.

It runs on SQLite for development and PostgreSQL in production. Hosting: [docs/DEPLOY_WEB_AND_API.md](docs/DEPLOY_WEB_AND_API.md); self-hosting and operations: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Quick start

Requires **Python 3.11+**. On macOS the system `python3` may be 3.9; use Homebrew's `python3.11`.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # optional; defaults work for local development
alembic upgrade head          # create / update the database schema
uvicorn api.main:create_app --factory --port 8000    # the API

# In a second terminal: the web app (needs Node.js 20+). See web/.env.example.
cd web && npm ci && cp .env.example .env.local && npm run dev
```

Open http://localhost:3000. Sign-in uses Supabase Auth, so the web app needs a Supabase project's URL and publishable key in `web/.env.local`.

## Running tests

```bash
python -m pyflakes agents api config.py core integrations ops prompts repositories schemas services
pytest                          # default suite: offline, no external calls (SQLite)
RR_TEST_POSTGRES_URL=postgresql+psycopg://user:pw@localhost:5432/research_room_test pytest   # same suite on PostgreSQL (name must end in _test; it is wiped)
pytest -m live tests/evaluation # live AI evaluation (uses your configured provider; costs money)
cd web && npm run lint && npx tsc --noEmit && npx playwright test   # web checks and browser tests (scripted model, offline)
```

Each test runs against its own temporary SQLite database. Your `.env` file and local data are never touched.

## Configuration

All configuration comes from environment variables, or from a local `.env` file. See [.env.example](.env.example).

| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `development` | `development`, `test` or `production`. Production refuses SQLite. |
| `DATABASE_URL` | `sqlite:///storage/research_room.db` | Relative SQLite paths resolve against the project root. |
| `STORAGE_DIR` | `storage` | Local files: the SQLite database, and later documents and snapshots. |
| `LOG_LEVEL` | `INFO` | |
| `AI_PROVIDER` | `openai` | `openai`, `groq` or `google`. OpenAI and Groq use the Responses API; Google AI Studio uses Chat Completions. |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | — | Used when `AI_PROVIDER=openai`. |
| `GROQ_API_KEY` / `GROQ_MODEL` | — | Used when `AI_PROVIDER=groq`. Verified: `openai/gpt-oss-120b`, `openai/gpt-oss-20b`. |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | — | Used when `AI_PROVIDER=google` (a Google AI Studio key). Verified: `gemini-flash-lite-latest`. |
| `AI_FALLBACK_PROVIDER` | — | Optional backup provider, different from `AI_PROVIDER`; its key and model must be set. When the main provider is rate-limited or unavailable, the same call is repeated on the backup. Refusals, invalid output, a wrong key or model, and the daily budget never switch provider. Every attempt is logged. A backup call's cost is logged as unknown (prices are the main provider's). |
| `AI_FALLBACK_COOLDOWN_SECONDS` | `60` | After the main provider fails that way, the backup is tried first for this long. |
| `AI_TIMEOUT_SECONDS` | `60` | Per-request timeout. |
| `AI_MAX_RETRIES` | `2` | Automatic retries with backoff for connection errors, timeouts, 429 and 5xx. |
| `AI_INPUT_COST_PER_MILLION` / `AI_OUTPUT_COST_PER_MILLION` | — | USD per million tokens for the chosen model. When unset, cost is logged as unknown. |
| `MAX_UPLOAD_MB` | `25` | Maximum PDF/DOCX upload. Files are stored privately under `STORAGE_DIR/documents/`, or in a private Supabase Storage bucket with `FILE_STORAGE=supabase`. |
| `OPENALEX_API_KEY` | — | Optional. Without it, OpenAlex allows a shared $0.10/day budget per network (about 100 searches); a free key raises this to $1/day. |

API keys are never displayed or logged. There is no default model in code.

## Access control

Admins add people by email and assign a role on the **Team** page. Signing in only proves who someone is; access is never granted automatically.

| Role | Can |
|---|---|
| Viewer | Read everything (read-only) |
| Researcher | + Create and edit research, sources, documents, evidence and claims; use AI assistance; create projects |
| Editor | + Editorial decisions: verify claims (supported, disputed, contradicted), accept plans, shortlist ideas, save dossiers |
| Admin | + Add people and assign researcher, editor and viewer roles; change project status; AI connection test; audit trail |
| Owner | + Manage owners and admins |

Roles are enforced in the service layer, not only in the interface. Further safeguards:
- The last owner can't be removed.
- Nobody can lower their own role or deactivate their own account.

**Development** (`AUTH_MODE=local`) uses a single local owner identity. Production refuses it.

**Real sign-in** (`AUTH_MODE=oidc`, required in production): people sign in to the web app with Google through Supabase Auth. The API checks each request's Supabase token against the project's signing keys (`SUPABASE_URL`), then looks the email up in Research Room's own users table. Only sign-in methods in `SUPABASE_AUTH_PROVIDERS` are trusted (default: Google). Set `BOOTSTRAP_ADMIN_EMAIL` to your own email: the first sign-in with it becomes the owner, and you add everyone else from the Team page. Set-up steps: [docs/DEPLOY_WEB_AND_API.md](docs/DEPLOY_WEB_AND_API.md).

## AI integration

All AI calls go through `services/llm_service.py`. It renders a versioned prompt from `prompts/`, calls the provider through `integrations/`, validates structured output, and logs the call to `ai_usage_logs`.

To check your setup, use the connection test on the **Admin** page. Agents (`agents/`) run through the same service, with their step, token, time, search and proposal limits set in code.

**Changing a prompt:** edit the template, bump its `version`, then run `python -m prompts.lock`. The test suite fails if a prompt changes without a version bump.

## Operations

```bash
python -m ops.check                         # pre-flight check (PASS/WARN/FAIL)
python -m ops.backup create --keep 14       # database + documents + manifest
python -m ops.backup verify backups/research-room-<stamp>
python -m ops.data_migration --source sqlite:///storage/research_room.db --target "$DATABASE_URL" --dry-run
```

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for production.

## Database migrations

Alembic manages the schema. The application never calls `create_all()`.

```bash
alembic upgrade head                               # apply migrations
alembic revision --autogenerate -m "describe it"   # after changing core/models.py
```

Always review an autogenerated migration before committing it. The test `test_models_and_migrations_have_no_drift` fails if `core/models.py` changes without a matching migration.

## Project structure

```text
web/                   Next.js web app (read web/AGENTS.md before changing it)
api/                   FastAPI HTTP API (/api/v1) used by the web app
agents/                Agent runtime, background worker and the agents (Scout, Reader, Analyst, Writer, …)
config.py              Settings loaded from the environment
services/              Application logic and permission checks (incl. llm_service, proposal_service)
integrations/          External providers (OpenAI) behind provider-neutral interfaces
prompts/               Versioned prompt templates and their lock file
schemas/               Inputs and view models passed to and from services
repositories/          Database queries
core/                  Database engine, ORM models, enums, exceptions, security
migrations/            Alembic environment and versioned migrations
tests/unit/            Fast tests with no database
tests/integration/     Database, migration, service, agent and API tests
tests/e2e/             The scripted backend the browser tests run against (web/e2e/ holds the tests)
docs/                  Task tracker and milestone reviews
storage/               Local data (git-ignored)
```

Dependencies flow one way: `web → api → services → repositories → core`.

## Documentation

- [CHANGELOG.md](CHANGELOG.md)
- [docs/TASK_TRACKER.md](docs/TASK_TRACKER.md)
- [docs/AI_NATIVE_PHASE_0.md](docs/AI_NATIVE_PHASE_0.md) to [docs/AI_NATIVE_PHASE_6.md](docs/AI_NATIVE_PHASE_6.md): the AI-native rebuild, phase by phase
- [docs/DEPLOY_WEB_AND_API.md](docs/DEPLOY_WEB_AND_API.md): hosting the web app (Vercel) and API (Render)
- [docs/reviews/milestone-01.md](docs/reviews/milestone-01.md): implementation review, spec deviations and decisions
- [docs/reviews/milestone-02.md](docs/reviews/milestone-02.md): UI foundation review
- [docs/reviews/milestone-03.md](docs/reviews/milestone-03.md): AI integration review, including the Groq addendum
- [docs/reviews/milestone-04.md](docs/reviews/milestone-04.md): research engine review
- [docs/reviews/milestone-05.md](docs/reviews/milestone-05.md): Evidence Centre review
- [docs/reviews/milestone-06.md](docs/reviews/milestone-06.md): document intelligence review
- [docs/reviews/milestone-07.md](docs/reviews/milestone-07.md): Knowledge Library review
- [docs/reviews/milestone-08.md](docs/reviews/milestone-08.md): creative intelligence review
- [docs/reviews/milestone-09.md](docs/reviews/milestone-09.md): access control review
- [docs/reviews/milestone-10.md](docs/reviews/milestone-10.md): production readiness review
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): production deployment, PostgreSQL migration, backups, upgrades
- [docs/SECURITY_REVIEW.md](docs/SECURITY_REVIEW.md): security review and residual risks
