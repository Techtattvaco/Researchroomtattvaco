# Research Room: rules for coding agents

Research Room is a research workspace for film and documentary teams. Its core rule is
**never confuse a compelling story with a verified historical fact.** Any change that weakens
that rule is wrong, even if the tests pass.

## Layout

- The Streamlit app was retired in 0.18.0 (git tag `streamlit-final`); there is no `app.py`.
- `api/`: the FastAPI HTTP API (`/api/v1`) used by the Next.js web app.
- `web/`: the Next.js web app. Read `web/AGENTS.md` before changing it, because this Next.js version differs from what you may know.
- `services/`: business logic and **permission checks**. `repositories/`: database queries. `core/`: models, enums and the database.
- `agents/`: agent runtime (`runtime.py`) and agents (`scout.py`). `prompts/`: versioned prompt templates.
- `integrations/`: AI providers, OpenAlex and document parsing. `migrations/`: Alembic.

## Checks (run these before you finish)

```bash
python -m pyflakes agents api config.py core integrations ops prompts repositories schemas services
python -m pytest -q                      # offline; every test gets its own temporary SQLite database
cd web && npm ci && npx next typegen && npx tsc --noEmit && npx eslint src   # if you touched web/
```

These match `.github/workflows/checks.yml`. CI also runs the whole suite on PostgreSQL with pgvector, and
the browser tests (`npm run test:e2e`). Never run `pytest -m live`, because it calls real AI providers and costs money.

## Rules you must not break

1. **Agents only propose.** Agent tools may create proposals. They must never register, accept or verify anything. Only a person's approval through `services/proposal_service.py` does that.
2. **Permissions live in the service layer.** Every service function that reads or changes data checks the caller's role. Never move a check into the UI, the API route or a prompt.
3. **Evidence rules are enforced in code.** Claims are verified only through the evidence service, with exact locators. Keep verified, disputed and unverified material separate everywhere, including dossiers and the Idea Lab, which uses verified claims only.
4. **No invented sources or numbers.** Agents may only propose works their own searches returned in that run. Interfaces show recorded data (for example, the recorded proposal count), never the model's own account of it.
5. **Agent limits are code, not prompt text.** Keep step, token, time, search and proposal limits in `agents/runtime.py` and the agent definitions.
6. **Every AI call goes through `services/llm_service.py`.** That is where the daily budget is applied and usage is logged to `ai_usage_logs`. Never call a provider client directly.
7. **Prompts are versioned.** If you change a template in `prompts/`, bump its version and run `python -m prompts.lock`. `tests/unit/test_prompts.py` fails otherwise.
8. **Schema changes need an Alembic migration** in `migrations/versions/`, numbered after the latest one. Migrations are never run automatically on deploy. Any new table on PostgreSQL needs row-level security.
9. **Production refuses SQLite**, and `AUTH_MODE=local` is refused in production. Don't weaken either rule.
10. **Secrets** come from environment variables only. Never commit `.env*` (except `.env.example`), keys or tokens, and never print them in logs or the UI.

## Working style

- Work on a branch and open a pull request. Never push to `main`, and never merge your own pull request.
- In the software factory (`docs/SOFTWARE_FACTORY.md`), your branches are named `claude/...`. Build only issues
  a person labelled `agent-ready`. If an issue needs a decision it does not settle, ask on the issue instead of guessing.
- Add or update tests with every behaviour change. Tests must stay offline: use the fakes in `tests/fixtures/` and the scripted fake model in `tests/integration/test_agents.py`.
- Update `CHANGELOG.md` and, when a task changes status, `docs/TASK_TRACKER.md`.
- Write user-facing text in plain English. Status must never be shown by colour alone.
