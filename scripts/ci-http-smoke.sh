#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

smoke_logs="$(mktemp -d)"
(cd backend && exec python -m uvicorn app.main:app --host 127.0.0.1 --port 8000) > "$smoke_logs/api" 2>&1 &
api_pid=$!
(cd frontend && exec ./node_modules/.bin/vite preview --host 127.0.0.1 --port 5173 --strictPort) > "$smoke_logs/web" 2>&1 &
web_pid=$!
cleanup() {
  local result=$?
  trap - EXIT
  kill "$api_pid" "$web_pid" 2>/dev/null || true
  if (( result != 0 )); then
    cat "$smoke_logs/api" "$smoke_logs/web" >&2
  fi
  rm -rf "$smoke_logs"
  exit "$result"
}
trap cleanup EXIT
curl --fail --silent --show-error --retry 15 --retry-delay 1 --retry-connrefused --max-time 5 \
  http://127.0.0.1:5173/api/v1/ready
node scripts/smoke.mjs
