#!/bin/sh
set -e

echo "[entrypoint] Applying Alembic migrations (alembic upgrade head)..."
alembic upgrade head

# The knowledge ingest is idempotent (content-hash based) and only needs an
# embedding provider. It is best-effort here so the API still starts when the
# embedding provider is temporarily unavailable; set RUN_KNOWLEDGE_INGEST=0 to
# skip the check entirely.
if [ "${RUN_KNOWLEDGE_INGEST:-1}" = "1" ]; then
  if [ -n "${AVALAI_API_KEY:-}" ] || [ -n "${OPENAI_API_KEY:-}" ] || [ -n "${OPENAI_BASE_URL:-}" ]; then
    echo "[entrypoint] Checking knowledge base index (python -m app.rag.ingest)..."
    if ! python -m app.rag.ingest; then
      echo "[entrypoint] WARNING: knowledge ingest failed; continuing startup with the existing index." >&2
    fi
  else
    echo "[entrypoint] No embedding API key configured (AVALAI_API_KEY / OPENAI_API_KEY); skipping knowledge check."
  fi
fi

echo "[entrypoint] Starting: $*"
exec "$@"
