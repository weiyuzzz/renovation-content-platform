#!/usr/bin/env bash
# Use a dedicated directory per environment. Encrypt with an offline recovery public key.
set -euo pipefail
umask 077
: "${BACKUP_DIR:?}" "${DB_OPTIONS:?}" "${BACKUP_RECIPIENT:?}" "${APP_DB_NAME:?}"
[[ $BACKUP_DIR == /* && $DB_OPTIONS == /* && $APP_DB_NAME =~ ^[a-zA-Z0-9_]+$ ]]
[[ $BACKUP_RECIPIENT =~ ^[a-fA-F0-9]{40}$ && -f $DB_OPTIONS && ! -L $DB_OPTIONS ]]
[[ $(stat -c %a "$DB_OPTIONS") =~ ^[46]00$ ]]
mkdir -p "$BACKUP_DIR"
cd "$BACKUP_DIR"
[[ $(stat -c %a .) == 700 ]]
exec 9>".backup.lock"
flock -n 9
prefix="rcp-$APP_DB_NAME"
name="$prefix-$(date -u +%Y%m%dT%H%M%SZ).sql.gz.gpg"
tmp=$(mktemp -d .stage.XXXXXXXX)
trap 'rm -f "$tmp/data" "$tmp/digest"; rmdir "$tmp"' EXIT
mysqldump --defaults-extra-file="$DB_OPTIONS" --single-transaction --quick --no-tablespaces \
  --set-gtid-purged=OFF --hex-blob "$APP_DB_NAME" | gzip -c | \
  gpg --batch --trust-model always --encrypt --recipient "$BACKUP_RECIPIENT" > "$tmp/data"
test -s "$tmp/data"
digest=$(sha256sum "$tmp/data")
printf '%s  %s\n' "${digest%% *}" "$name" > "$tmp/digest"
ln "$tmp/data" "$name"
ln "$tmp/digest" "$name.sha256"
sha256sum --check "$name.sha256"
# Only prune matching completed backups after the new one succeeded.
for old in "$prefix"-????????T??????Z.sql.gz.gpg; do
  if [[ -f $old && -f $old.sha256 && $old != "$name" ]] && (( $(stat -c %Y "$old") < $(date -u -d '30 days ago' +%s) )); then
    rm -f -- "$old" "$old.sha256"
  fi
done
