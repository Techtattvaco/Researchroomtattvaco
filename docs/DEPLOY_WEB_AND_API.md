# Deploying the web app (Vercel) and API (Render)

The Next.js web app (`web/`) calls the FastAPI service (`api/`) from its server, with the
signed-in person's Supabase token. The browser only ever talks to the web app.

```
Browser ──► Vercel: web app (Seoul, icn1) ──► Render: API (Singapore) ──► Supabase Postgres (Seoul)
   │                                                                 ▲
   └──── Google sign-in ──► Supabase Auth ───────────────────────────┘ (API checks tokens via JWKS)
```

The Streamlit app keeps running on Streamlit Community Cloud from the same `main` branch and
the same database; nothing here changes it.

## 1. API on Render

1. Sign in at render.com with GitHub and allow access to the repository.
2. **New → Blueprint**, pick the repository, branch `main`. Render reads `render.yaml`.
3. It asks for three values (copy them from your local `.env`; never commit them):
   - `SUPABASE_URL`: `https://<project-ref>.supabase.co`
   - `DATABASE_URL`: the Supabase pooler URL (the same one the Streamlit app uses)
   - `GROQ_API_KEY`
4. **Apply**. When the deploy finishes, open `https://<service>.onrender.com/api/v1/health`.
   Expect `{"status":"ok","database":"ok",...}`. `needs_migration` means the database is
   behind the code. Upgrade it once, deliberately (it is not automatic), from your own computer
   in the project folder. These commands use `DATABASE_URL` from your local `.env`, which is the
   same Supabase database:

   ```bash
   .venv/bin/alembic current             # version the database is at
   .venv/bin/alembic heads               # version the code expects
   .venv/bin/alembic upgrade head --sql  # optional: preview the SQL, changes nothing
   .venv/bin/alembic upgrade head        # apply
   ```

   **Releasing a change that adds a migration: upgrade the database first, then merge.** The
   running apps (Streamlit, API) accept a database that is *ahead* of their code: health
   reports `"database": "ahead_of_code"` and Administration shows "Newer than this app".
   They refuse one that is *behind* it. So upgrading first means no outage, while merging
   first blocks the Streamlit app until the upgrade runs. This relies on migrations only
   adding things. A migration that drops or renames something must ship in a later release,
   after the code that stopped using it is live.

Free plan: the service sleeps after 15 minutes without requests, and the next request
waits ~30-60 s while it wakes. An agent run in progress keeps it awake. A restart or a
redeploy cuts off a run in progress; the web app then says the run was cut off.

## 2. Web app on Vercel

1. Sign in at vercel.com with GitHub. **Add New → Project**, import the repository.
2. **Root Directory: `web`** (important). The framework is detected as Next.js.
3. Environment variables (Production):
   - `NEXT_PUBLIC_SUPABASE_URL`: `https://<project-ref>.supabase.co`
   - `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`: Supabase → Project Settings → API Keys
   - `API_URL`: the Render address, e.g. `https://research-room-api.onrender.com`
   - `NEXT_PUBLIC_API_URL`: the same Render address. The browser sends document uploads straight to the
     API, because Vercel limits request bodies to 4.5 MB.
   - Optional: `NEXT_PUBLIC_CLASSIC_APP_URL`, the Streamlit app's address, for the navigation link.
4. **Deploy**. The functions run in Seoul (`web/vercel.json`), next to the database.
5. On **Render**, set `API_CORS_ORIGINS` to the Vercel address (e.g. `https://<project>.vercel.app`), so
   browser uploads are allowed. Without it, uploads fail with a network error.

## 3. Tell Supabase about the web app's address

Supabase → Authentication → URL Configuration:

- **Site URL**: the Vercel address, e.g. `https://<project>.vercel.app`
- **Redirect URLs**: add `https://<project>.vercel.app/**` and keep `http://localhost:3000/**`
  for local development.

Without this, Google sign-in on the deployed app returns to localhost or is refused.
Nothing changes in Google Cloud: Google only ever redirects to Supabase's callback.

## 4. Nightly Discovery (Phase 4)

The Discovery agent runs once a night inside the API. A GitHub Actions schedule
(`.github/workflows/nightly-discovery.yml`, 02:00 IST) wakes the free Render service and asks it to
start the run. One secret ties the two together:

1. Make a long random value, e.g. `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. **Render** → the API service → Environment: add `CRON_SECRET` with that value. Optionally set
   `DISCOVERY_RUN_AS` to the email of the editor or owner whose account Discovery should act as
   (default: the earliest active owner).
3. **GitHub** → the repository → Settings → Secrets and variables → Actions → New repository secret:
   - `CRON_SECRET`: the same value.
   - `RESEARCH_ROOM_API_URL`: `https://<service>.onrender.com`.
4. Test it: GitHub → Actions → Nightly Discovery → Run workflow. The log should end with
   `HTTP 202` (queued) or `HTTP 200` (already queued today). Candidates appear on the web app's
   Discovery page a few minutes later.

Scheduled workflows run only from the default branch (`main`), and GitHub may delay them by
several minutes at busy times.

## 5. Search by meaning (Phase 6)

The library and the Copilot can also match by meaning, using Supabase's built-in `gte-small`
model in a small Edge Function (`supabase/functions/embed`). Free within Supabase's Edge Function
limits (500,000 calls a month on the free plan). Until it is set up, search matches words only.

1. Install the Supabase CLI (`brew install supabase/tap/supabase`) and sign in: `supabase login`.
2. From the project folder, link the project and deploy the function:
   ```bash
   supabase link --project-ref <project-ref>           # the id in https://<project-ref>.supabase.co
   supabase secrets set EMBED_SECRET=<long random value>
   supabase functions deploy embed --no-verify-jwt     # the function checks EMBED_SECRET itself
   ```
3. **Render** → the API service → Environment: `EMBEDDINGS_PROVIDER=supabase` and
   `EMBEDDINGS_SECRET=<the same value>`.
4. Within a few minutes the worker indexes everything recorded so far. Administration → Search by
   meaning shows the counts (and has an "Index now" button).

## 6. Check

1. Open the Vercel address, sign in with Google, open a research session.
2. Run the Scout: steps should appear live. Approve a proposal; it appears under Sources.

## Who can get in

The same rule as the Streamlit app: only people an admin has added in Research Room, with
the role stored there. Only Google sign-in is accepted (`SUPABASE_AUTH_PROVIDERS`).
