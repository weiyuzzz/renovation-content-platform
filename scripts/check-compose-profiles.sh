#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

command -v docker >/dev/null || { echo 'Docker Engine and Compose V2 are required.' >&2; exit 2; }
docker compose version >/dev/null
stack_project="renovation-profiles-$(openssl rand -hex 6)"
export MYSQL_DATABASE=renovation_profiles_dev MYSQL_USER=profiles_app ENABLE_MOCK_DATA=true
export MYSQL_PASSWORD="$(openssl rand -hex 16)" MYSQL_ROOT_PASSWORD="$(openssl rand -hex 16)"
export MINIO_ROOT_USER=profiles_storage MINIO_ROOT_PASSWORD="$(openssl rand -hex 16)"
export MATERIAL_MINIO_BUCKET=renovation-profiles-dev MATERIAL_MINIO_ENDPOINT=
export API_PORT="${P0_PROFILES_API_PORT:-54700}" WEB_PORT="${P0_PROFILES_WEB_PORT:-54701}"
export MINIO_API_PORT="${P0_PROFILES_MINIO_PORT:-54702}" MINIO_CONSOLE_PORT="${P0_PROFILES_CONSOLE_PORT:-54703}"
export COMPOSE_PROFILES=

stack() { docker compose --project-name "$stack_project" --file compose.yaml "$@"; }
with_profiles() { stack --profile assets --profile queue "$@"; }
cleanup() {
  local result=$?
  trap - EXIT
  if (( result != 0 )); then
    with_profiles ps >&2 || true
  fi
  with_profiles down --volumes >/dev/null || {
    echo "Cleanup failed for $stack_project." >&2
    (( result != 0 )) || result=1
  }
  exit "$result"
}
trap cleanup EXIT

smoke() {
  node scripts/smoke.mjs "http://127.0.0.1:$WEB_PORT" "http://127.0.0.1:$API_PORT"
}
dataset_count() {
  stack exec -T db sh -ec '
    MYSQL_PWD="$MYSQL_PASSWORD" mysql -N -u "$MYSQL_USER" "$MYSQL_DATABASE" \
      -e "SELECT COUNT(*) FROM ip_account WHERE seed_namespace = '\''p0-demo-v1'\''"
  '
}

stack config --quiet
stack up --build --wait --wait-timeout 180
[[ -z "$(with_profiles ps --status running -q minio redis)" ]]
stack exec -T api python -m seeds init >/dev/null
stack exec -T api python -m alembic current --check-heads
stack exec -T api ffmpeg -version > /dev/null
smoke
before="$(dataset_count)"
[[ "$before" =~ ^[1-9][0-9]*$ ]]
echo 'PASS: default stack, seed, migrations and FFmpeg'

stack down
stack up --no-build --wait --wait-timeout 180
smoke
[[ "$(dataset_count)" == "$before" ]]
echo 'PASS: default down/up retained the seeded database without reseeding'

export MATERIAL_MINIO_ENDPOINT=http://minio:9000
with_profiles config --quiet
with_profiles up --build --wait --wait-timeout 240
curl --noproxy '*' --fail --silent --show-error --retry 12 --retry-delay 1 --retry-connrefused \
  --max-time 5 "http://127.0.0.1:$MINIO_API_PORT/minio/health/ready"
[[ "$(with_profiles exec -T redis redis-cli PING)" == PONG ]]
smoke
[[ "$(dataset_count)" == "$before" ]]
echo 'PASS: assets and queue profiles, MinIO readiness, Redis PONG and database persistence'
