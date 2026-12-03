# Research Room API — production container image (the web app is deployed separately, on Vercel).
#   docker build -t research-room-api .
#   docker run --env-file .env -v rr-storage:/app/storage -p 8000:8000 research-room-api
# Render does not use this image (see render.yaml); it is for self-hosting. See docs/DEPLOY_WEB_AND_API.md.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

WORKDIR /app

# PostgreSQL client tools for `python -m ops.backup create` (pg_dump).
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.lock ./
RUN pip install -r requirements.lock

COPY . .
RUN useradd --create-home --uid 10001 researchroom \
    && mkdir -p /app/storage /app/backups \
    && chown -R researchroom:researchroom /app/storage /app/backups
USER researchroom

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/api/v1/health', timeout=4).status == 200 else 1)"

ENTRYPOINT ["/app/ops/entrypoint.sh"]
