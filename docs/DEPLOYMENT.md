# Deploying Research Room

This guide covers running the Research Room **API** yourself: PostgreSQL, sign-in, the container image, backups and upgrades. The hosted set-up the team uses (web app on Vercel, API on Render, database on Supabase) is in [DEPLOY_WEB_AND_API.md](DEPLOY_WEB_AND_API.md); the database, backup and upgrade sections here apply to it too.

The Streamlit app this guide originally described was retired in 0.18.0 (git tag `streamlit-final`).

## 1. What you need

| Component | Notes |
|---|---|
| PostgreSQL 14+ | Tested on 16. The `pg_trgm` extension is used for fast search. Managed services (RDS, Cloud SQL, Azure) allow it for the database owner. |
| A Supabase project (Auth) | Issues the sign-in tokens the API checks (Google sign-in). Used for sign-in only; roles are assigned inside Research Room. |
| Persistent storage | A volume for `/app/storage` (uploaded documents), and somewhere to keep backups. |
| HTTPS reverse proxy | For example Caddy, nginx, or a cloud load balancer. The API serves plain HTTP on port 8000 (`PORT`) and streams agent progress as server-sent events. |
| An AI provider key | Groq or OpenAI. Optional: AI features are disabled without it. |

## 2. Configuration (environment variables)

Copy `.env.example` and set at least these:

```bash
APP_ENV=production
DATABASE_URL=postgresql+psycopg://research_room:<password>@<host>:5432/research_room
AUTH_MODE=oidc
SUPABASE_URL=https://<project-ref>.supabase.co   # where the API finds the sign-in signing keys
BOOTSTRAP_ADMIN_EMAIL=<your email>        # becomes the first owner on first sign-in
API_CORS_ORIGINS=https://<web app address> # lets the browser upload documents straight to the API
AI_PROVIDER=groq                          # or openai
GROQ_API_KEY=<key>
GROQ_MODEL=openai/gpt-oss-120b
AI_DAILY_TOKEN_LIMIT=2000000              # strongly recommended: daily spend cap (UTC day)
LOG_FORMAT=json                           # one JSON object per log line
```

- **Production refuses to start** with SQLite, or with `AUTH_MODE=local`.
- **Keep `.env` private:** `chmod 600 .env`. The pre-flight check warns when it isn't.
- **Logs are filtered:** API keys, bearer tokens and passwords in URLs are masked.

## 3. Sign-in

People sign in to the web app with Google through Supabase Auth. The API accepts a request only with a valid Supabase token (signature, expiry, audience and issuer are checked against `SUPABASE_URL`'s signing keys), and then only for an email an admin has added. Supabase set-up is in [DEPLOY_WEB_AND_API.md](DEPLOY_WEB_AND_API.md) §3.

**Sign in with `BOOTSTRAP_ADMIN_EMAIL`** first. You become the owner. Then add everyone else on the **Team** page. Signing in never grants access by itself.

## 4. Database

```bash
# One-off, before the first start or any upgrade:
alembic upgrade head
python -m ops.check          # must end with RESULT: OK
```

### Moving existing SQLite data to PostgreSQL

Changing the connection string alone does not move the data. The steps:

1. **Back up the SQLite database:** `python -m ops.backup create`.
2. **Create an empty PostgreSQL database** and run `alembic upgrade head` against it.
3. **Do a dry run.** It checks revisions and that the target is empty, and writes nothing.

   ```bash
   python -m ops.data_migration --source sqlite:///storage/research_room.db \
       --target "$DATABASE_URL" --dry-run
   ```

4. **Run the migration.** Everything is copied in one transaction; on any error nothing is kept.

   ```bash
   python -m ops.data_migration --source sqlite:///storage/research_room.db \
       --target "$DATABASE_URL" --report migration-report.json
   ```

   The report must end with `RESULT: OK`, meaning row counts and content checksums match for every table. PostgreSQL enforces foreign keys and CHECK constraints during the copy, and the ID sequences are reset.
5. **Copy `storage/documents/`** to the new storage volume. Files are content-addressed; paths are resolved under `STORAGE_DIR`.
6. **Start the API** and open the Evidence Centre and the Library in the web app. Run `python -m ops.check`.

## 5. Running the container

```bash
docker build -t research-room-api .
docker run -d --name research-room-api \
  --env-file .env \
  -v rr-storage:/app/storage \
  -v rr-backups:/app/backups \
  -p 127.0.0.1:8000:8000 \
  research-room-api
```

The image:
- runs as a **non-root** user (uid 10001);
- contains **no** `.env`, secrets, database or uploads;
- runs the API with uvicorn; in production the interactive API docs are off, and **unexpected errors return a generic message** while full tracebacks go to the logs;
- includes a Docker `HEALTHCHECK` against `/api/v1/health`.

**The entrypoint runs `python -m ops.check` and refuses to start if anything fails.** Set `RUN_MIGRATIONS=1` to apply migrations at start-up when running a single instance. With several instances, run `alembic upgrade head` once as a separate step.

**Reverse proxy:** terminate TLS, turn off response buffering for `/api/v1/agent-runs/*/events` (server-sent events), and allow request bodies up to `MAX_UPLOAD_MB`. Bind the container to localhost or a private network only.

## 6. Backups

```bash
python -m ops.backup create --dest /app/backups --keep 14     # daily, e.g. cron
python -m ops.backup verify /app/backups/research-room-<stamp>
```

Each backup holds:
- the database: a SQLite online backup with an integrity check, or a PostgreSQL `pg_dump` in custom format, with the password passed through the environment and never in arguments;
- `documents.tar.gz`;
- `manifest.json`, with checksums, schema revision and row counts.

Backup folders are mode 700 and their files 600. **Copy backups off the server**, and keep at least one copy elsewhere.

**Restoring PostgreSQL:**
1. Stop the app.
2. Create an empty database.
3. Run `pg_restore --no-owner --dbname=<db> database.pgdump`.
4. Extract `documents.tar.gz` into `STORAGE_DIR`.
5. Run `python -m ops.check`.

**Restoring SQLite:** stop the app, then copy `database.sqlite3` to the configured database path.

The dump-and-restore round trip was verified: checksums matched on all 26 tables.

**Retention (spec §10.5):**
- Uploaded documents can be deleted by editors in the Evidence Centre, with a reason that is audited. Evidence already recorded from a document is kept.
- Backups follow `--keep`.
- The audit trail is kept indefinitely; define an organisational retention period if required.

## 7. Monitoring and logs

- **Health:** `GET /api/v1/health` returns `{"status":"ok","database":"ok"}`. `ahead_of_code` is fine during a release; `needs_migration` means run `alembic upgrade head`. This is also the Docker health check.
- **Logs:** use `LOG_FORMAT=json` for log aggregators. Secrets are masked by a redaction filter.
- **AI usage:** see the Admin page (tokens per day, usage by feature, today's usage against the cap). Every call is recorded in `ai_usage_logs`.
- **Activity:** see the audit trail on the Team page.

## 8. Upgrading

1. Back up and verify the backup.
2. Pull and rebuild the image.
3. Run `alembic upgrade head` once.
4. Restart, and run `python -m ops.check`.

Every migration is tested to upgrade and downgrade on SQLite and PostgreSQL. **Downgrading discards data** stored in newer columns, so prefer restoring a backup.

## 9. Performance notes

Library search on 50,000 document passages (about 45 MB of text), measured on PostgreSQL 16:

| | Median |
|---|---|
| Without trigram indexes (sequential scan) | 630 ms |
| With migration `0009` (`ix_trgm_*` GIN indexes) | **8.5 ms** |
| SQLite, same data (development only) | 58 ms |

Document extraction runs during the upload request, capped at 2,000 pages and `MAX_UPLOAD_MB`. For heavy multi-user upload volumes, move extraction to the background worker (tracker CF-13).
