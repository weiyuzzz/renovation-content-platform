#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

drill_id="$(openssl rand -hex 5)"
drill_source="renovation-src-$drill_id"
drill_restore="renovation-restore-$drill_id"
drill_base="${P0_RECOVERY_PORT_BASE:-55000}"
[[ "$drill_base" =~ ^[1-9][0-9]{3,4}$ ]] && (( drill_base < 65522 )) || {
  echo 'P0_RECOVERY_PORT_BASE must be 1000–65521.' >&2
  exit 2
}
drill_tmp="$(mktemp -d)"
drill_api="http://127.0.0.1:$drill_base"
drill_web="http://127.0.0.1:$((drill_base + 1))"
drill_restored_api="http://127.0.0.1:$((drill_base + 10))"
drill_restored_web="http://127.0.0.1:$((drill_base + 11))"
export MYSQL_DATABASE=renovation_drill_dev MYSQL_USER=drill_app ENABLE_MOCK_DATA=true
export MYSQL_PASSWORD="$(openssl rand -hex 16)" MYSQL_ROOT_PASSWORD="$(openssl rand -hex 16)"
export MINIO_ROOT_USER=drill_storage MINIO_ROOT_PASSWORD="$(openssl rand -hex 16)"
export MATERIAL_MINIO_ENDPOINT=http://minio:9000 MATERIAL_MINIO_BUCKET=renovation-drill-dev

cat > "$drill_tmp/images.yaml" <<'YAML'
services:
  api:
    image: renovation-p0-drill-api:local
  web:
    image: renovation-p0-drill-web:local
  minio:
    image: renovation-p0-drill-minio:local
YAML

stack() {
  local project="$1" port="$2"
  shift 2
  API_PORT="$port" WEB_PORT="$((port + 1))" MINIO_API_PORT="$((port + 2))" MINIO_CONSOLE_PORT="$((port + 3))" \
    docker compose --project-name "$project" --profile assets --file compose.yaml --file "$drill_tmp/images.yaml" "$@"
}

source_stack() { stack "$drill_source" "$drill_base" "$@"; }
restore_stack() { stack "$drill_restore" "$((drill_base + 10))" "$@"; }

cleanup() {
  local result=$?
  trap - EXIT
  if (( result != 0 )); then
    source_stack ps >&2 || true
    restore_stack ps >&2 || true
  fi
  source_stack down --volumes >/dev/null || echo "Cleanup failed for $drill_source" >&2
  restore_stack down --volumes >/dev/null || echo "Cleanup failed for $drill_restore" >&2
  rm -rf "$drill_tmp"
  exit "$result"
}
trap cleanup EXIT

if [[ "${P0_RECOVERY_NO_BUILD:-}" != "1" ]]; then
  source_stack build
fi
source_stack up --no-build --wait --wait-timeout 180
source_stack exec -T api python -m seeds init >/dev/null
node scripts/smoke.mjs "$drill_web" "$drill_api"
source_stack exec -T api ffmpeg -version | sed -n '1p'

source_stack stop db
failed_status="$(curl --max-time 12 --silent --show-error -o /dev/null --write-out '%{http_code}' "$drill_api/api/v1/ready")"
[[ "$failed_status" == "503" ]]
source_stack up --no-build --wait --wait-timeout 180 db api web minio
node scripts/smoke.mjs "$drill_web" "$drill_api"
echo 'PASS: MySQL 停止时就绪探针返回 503，重启后前后端恢复'

curl --fail --silent --show-error --retry 15 --retry-connrefused "http://127.0.0.1:$((drill_base + 2))/minio/health/ready"
node scripts/check-compose-recovery.mjs prepare "$drill_api" "$drill_tmp/manifest.json"
source_stack exec -T api python -m alembic downgrade 20261212_material_multipart
source_stack exec -T api python -m alembic upgrade head
node scripts/check-compose-recovery.mjs verify "$drill_api" "$drill_tmp/manifest.json"
echo 'PASS: 已有 MySQL 业务行保留并完成增量迁移'
source_stack stop web api minio
source_stack exec -T db sh -ec 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -u root --single-transaction --no-tablespaces --set-gtid-purged=OFF "$MYSQL_DATABASE"' > "$drill_tmp/mysql.sql"
source_stack run --rm --no-deps -T --entrypoint tar minio -C /data -cf - . > "$drill_tmp/minio.tar"
test -s "$drill_tmp/mysql.sql"
test -s "$drill_tmp/minio.tar"

restore_stack up --no-build --wait --wait-timeout 180 db
restore_stack exec -T db sh -ec 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -u root "$MYSQL_DATABASE"' < "$drill_tmp/mysql.sql"
# Use the same MinIO release and archive into the new, stopped test volume.
restore_stack run --rm --no-deps -T --entrypoint tar minio -C /data -xf - < "$drill_tmp/minio.tar"
# Restored workspace sessions must never become usable again during a recovery.
restore_stack exec -T db sh -ec 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -u root "$MYSQL_DATABASE" -e "DELETE FROM mock_workspace_session"'
restore_stack up --no-build --wait --wait-timeout 180
restore_stack exec -T api python -m alembic upgrade head
curl --fail --silent --show-error --retry 15 --retry-connrefused "http://127.0.0.1:$((drill_base + 12))/minio/health/ready"
node scripts/smoke.mjs "$drill_restored_web" "$drill_restored_api"
node scripts/check-compose-recovery.mjs verify "$drill_restored_api" "$drill_tmp/manifest.json"
