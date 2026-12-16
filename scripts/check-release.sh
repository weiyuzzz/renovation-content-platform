#!/usr/bin/env bash
# Temporary staging stack with a unique name, no host database or storage ports.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
export REHEARSAL_TLS="$(mktemp -d)"
export ZHUZUO_ENV_FILE="$REHEARSAL_TLS/app.env" ZHUZUO_WEB_PORT=54800
export QA_DATABASE_PASSWORD="$(openssl rand -hex 24)" QA_STORAGE_PASSWORD="$(openssl rand -hex 24)"
project="zhuzuo-check-$(openssl rand -hex 8)"
stack() {
  docker compose -p "$project" -f infra/release/compose.yaml -f infra/release/rehearsal.yaml "$@"
}
cleanup() {
  stack down --volumes --remove-orphans >/dev/null
  rm -f "$REHEARSAL_TLS"/{app.env,private.key,public.crt}
  rmdir "$REHEARSAL_TLS"
}
trap cleanup EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=store -addext subjectAltName=DNS:store \
  -keyout "$REHEARSAL_TLS/private.key" -out "$REHEARSAL_TLS/public.crt" 2>/dev/null
# Files mounted individually for the unprivileged container users. Parent remains mode 700.
chmod 644 "$REHEARSAL_TLS"/{private.key,public.crt}
cat >"$ZHUZUO_ENV_FILE" <<CONFIG
APP_ENVIRONMENT=staging
APP_DB_HOST=database
APP_DB_USER=release_app
APP_DB_PASSWORD=$QA_DATABASE_PASSWORD
APP_DB_NAME=content_staging
APP_MINIO_ACCESS_KEY=release_store
APP_MINIO_SECRET_KEY=$QA_STORAGE_PASSWORD
APP_MINIO_ENDPOINT=https://store:9000
APP_MINIO_BUCKET=content-staging
AWS_CA_BUNDLE=/tmp/ca.crt
CONFIG
stack config -q
stack build api web store monitor
stack up -d --wait database store
stack run --rm --no-deps api python -m app.release config
stack run --rm --no-deps api python -m alembic upgrade head
stack run --rm --no-deps api python -c 'from app.core.config import Settings
from app.core.object_store import ObjectStore
ObjectStore(Settings()).ensure_bucket()'
stack run --rm --no-deps api python -m app.release check
stack up -d --wait --wait-timeout 200
curl -fsS "http://127.0.0.1:$ZHUZUO_WEB_PORT/topics" | grep -q 'id="app"'
curl -fsS "http://127.0.0.1:$ZHUZUO_WEB_PORT/api/v1/runtime" | python -c 'import json, sys
r=json.load(sys.stdin)
assert r["environment"]=="staging" and r["mode"]=="account" and not any(r[k] for k in ("growth","ai_preview","connections"))'
stack exec -T monitor python -m app.release monitor
stack stop store
if report="$(stack exec -T monitor python -m app.release monitor)"; then
  echo "Expected a storage alert" >&2
  exit 1
fi
echo "$report" | python -c 'import json, sys
r=json.load(sys.stdin)
assert r["status"]=="alert" and r["checks"]["minio"]=="failed" and r["checks"]["web_api"]=="ok"'
echo "PASS: isolated release, HTTPS bucket, proxy, API and storage alert"
