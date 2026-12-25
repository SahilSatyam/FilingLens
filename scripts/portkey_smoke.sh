#!/usr/bin/env bash
# T1.10: one OpenAI-style request to DeepSeek through the Portkey OSS gateway.
# Reads DEEPSEEK_API_KEY from .env without printing it. usage: scripts/portkey_smoke.sh [config-json]
set -euo pipefail
cd "$(dirname "$0")/.."
KEY=$(grep -E '^DEEPSEEK_API_KEY=' .env | head -1 | cut -d= -f2- | tr -d '"')
URL="${PORTKEY_URL:-http://localhost:8787}"
EXTRA=()
if [ -n "${1:-}" ]; then EXTRA=(-H "x-portkey-config: $1"); fi
curl -sS -m 90 -w '\nHTTP %{http_code}\n' "$URL/v1/chat/completions" \
  -H "content-type: application/json" \
  -H "x-portkey-provider: deepseek" \
  -H "Authorization: Bearer $KEY" \
  -H "x-portkey-trace-id: m1-smoke-1" \
  ${EXTRA[@]+"${EXTRA[@]}"} \
  -d '{"model":"deepseek-chat","temperature":0,"max_tokens":16,"messages":[{"role":"user","content":"Reply with the single word: pong"}]}' \
  | sed "s/$KEY/[REDACTED]/g"
