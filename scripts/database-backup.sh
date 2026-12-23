#!/usr/bin/env bash
# Recovery never replaces the live database. Restore to a fresh named database first.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
store=${HG_BACKUP_STORE:-"$HOME/.local/share/haproxy-guard/backups"}
key=${HG_BACKUP_KEY:-"$HOME/.config/haproxy-guard/database.key"}
mkdir -p "$store"
exec 9>"$store/.lock"
flock -n 9
db() { docker compose exec -T db "$@"; }
crypt() { gpg --batch --no-symkey-cache --pinentry-mode loopback --passphrase-file "$key" "$@"; }
case "${1:-}" in
  backup)
    if [[ ! -e "$key" ]]; then
      mkdir -p "$(dirname "$key")"
      (set -C; openssl rand -hex 32 > "$key")
    fi
    test -s "$key"
    archive="$store/guard-$(date -u +%Y%m%dT%H%M%SZ).dump.gpg"
    work=$(mktemp "$store/.backup.XXXXXXXX")
    trap 'rm -f -- "$work"' EXIT
    db pg_dump -Fc -U guard -d haproxyguard | crypt --symmetric --cipher-algo AES256 > "$work"
    crypt --decrypt "$work" | db pg_restore --list >/dev/null
    mv -n "$work" "$archive"
    echo "$archive"
    find "$store" -maxdepth 1 -name 'guard-????????T??????Z.dump.gpg' -type f -mtime +29 -delete
    ;;
  verify|restore)
    archive=${2:?Supply a backup path}
    test -s "$archive"
    test -s "$key"
    if [[ $1 == verify ]]; then
      target="hg_verify_$(openssl rand -hex 8)"
    else
      target=${3:?Use a new database named hg_restore_NAME}
      [[ "$target" =~ ^hg_restore_[a-z0-9_]{1,40}$ ]] || exit 2
    fi
    # Authenticate the full encrypted stream before feeding any SQL to PostgreSQL.
    crypt --decrypt "$archive" | db pg_restore --list >/dev/null
    db createdb -U guard "$target"
    if [[ $1 == verify ]]; then trap 'db dropdb -U guard "$target"' EXIT; fi
    crypt --decrypt "$archive" | db pg_restore -U guard --exit-on-error --single-transaction --no-owner -d "$target"
    db psql -X -U guard -v ON_ERROR_STOP=1 -d "$target" -c 'select current_database(), (select count(*) from cluster_nodes) nodes, (select count(*) from principals) principals, (select version_num from alembic_version) schema;'
    ;;
  *) echo "Usage: $0 backup | verify ARCHIVE | restore ARCHIVE hg_restore_NAME" >&2; exit 2;;
esac
