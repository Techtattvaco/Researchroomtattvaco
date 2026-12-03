#!/bin/sh
# Container entrypoint: the Research Room API. Set RUN_MIGRATIONS=1 to apply database
# migrations at start-up (fine for a single instance; with several instances, run
# `alembic upgrade head` once as a separate step before rolling out).
set -eu

if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
    echo "Applying database migrations…"
    alembic upgrade head
fi

echo "Pre-flight check:"
python -m ops.check || {
    echo "Pre-flight check failed; refusing to start. Fix the FAIL lines above." >&2
    exit 1
}

exec uvicorn api.main:create_app --factory --host 0.0.0.0 --port "${PORT:-8000}" \
    --proxy-headers --forwarded-allow-ips '*'
