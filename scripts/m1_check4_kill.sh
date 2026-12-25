#!/usr/bin/env bash
# M1 check 4 without Docker: kill -9 the Celery worker mid-embed, restart, rerun, compare to a clean run.
# Prerequisite: a clean full run was fingerprinted into .local/fp_clean.txt (scripts/m1_checks.sh fingerprint).
set -euo pipefail
cd "$(dirname "$0")/.."
PGB="$PWD/.venv/lib/python3.12/site-packages/pgserver/pginstall/bin"
count() { "$PGB/psql" -At -h 127.0.0.1 -U filinglens filinglens -c "select count(*) from embeddings"; }

scripts/local_stack.sh worker-kill
scripts/local_stack.sh reset-db
scripts/local_stack.sh worker-start
sleep 15
.venv/bin/python -m filinglens.cli ingest --all --no-wait
while true; do
  n=$(count)
  if [ "$n" -ge 400 ]; then break; fi
  sleep 1
done
scripts/local_stack.sh worker-kill
echo "KILLED worker with embeddings=$(count) (partial, total is 2693)"
sleep 3
echo "after kill, still embeddings=$(count)"
scripts/local_stack.sh worker-start
sleep 15
scripts/local_stack.sh ingest-timed 2>&1 | grep -E 'ingest_seconds'
echo "--- fingerprint after kill + rerun"
scripts/m1_checks.sh fingerprint | tee .local/fp_killed.txt
