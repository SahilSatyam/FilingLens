#!/usr/bin/env bash
# Local (no Docker) helpers used for the M1 verification run on a host without Docker.
# Postgres 16 + pgvector come from the `pgserver` wheel, Redis from a source build in .local/.
# usage: scripts/local_stack.sh worker-start | worker-kill | ingest-timed | reset-db
set -euo pipefail
cd "$(dirname "$0")/.."
PGB="$PWD/.venv/lib/python3.12/site-packages/pgserver/pginstall/bin"
PSQL=("$PGB/psql" -q -h 127.0.0.1 -U filinglens filinglens)

case "${1:-}" in
  worker-start)
    nohup .venv/bin/celery -A filinglens.tasks worker --concurrency=1 --loglevel=INFO \
      >> .local/worker.log 2>&1 &
    ;;
  worker-kill)
    pkill -9 -f "celery -A filinglens.tasks" || true
    ;;
  ingest-timed)
    start=$(date +%s)
    .venv/bin/python -m filinglens.cli ingest --all --timeout 3000 || true
    echo "ingest_seconds=$(( $(date +%s) - start ))"
    ;;
  reset-db)
    "${PSQL[@]}" -c "TRUNCATE filings CASCADE" 2>/dev/null
    for i in $("${PSQL[@]}" -At -c "select indexname from pg_indexes where indexname like 'emb_hnsw%'"); do
      "${PSQL[@]}" -c "DROP INDEX $i"
    done
    .local/redis-cli flushall
    ;;
  *) echo "unknown command" >&2; exit 2 ;;
esac
