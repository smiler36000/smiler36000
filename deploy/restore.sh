#!/usr/bin/env bash
# Put a backup back.
#
#   sudo /opt/clippilot/deploy/restore.sh                          list backups
#   sudo /opt/clippilot/deploy/restore.sh clippilot-20270101-033012.tar.gz
#
# Steps: check the archive's checksum and database -> stop ClipPilot ->
# keep a copy of the current database (before-restore-*.db, so this can be
# undone) -> put the database, settings, brand kits and music back ->
# start ClipPilot -> check it answers.
# Uploads and exports on disk are not touched. Projects whose files were
# deleted after the backup will show as missing files.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
load_env

if [ $# -lt 1 ]; then
    echo "Backups in $BACKUP_DIR (newest first):"
    ls -1t "$BACKUP_DIR"/clippilot-*.tar.gz 2>/dev/null | xargs -r -n1 basename || true
    echo
    echo "Restore one with: sudo $0 <file name>"
    exit 0
fi

ARCHIVE="$1"
[ -f "$ARCHIVE" ] || ARCHIVE="$BACKUP_DIR/$1"
[ -f "$ARCHIVE" ] || die "Backup not found: $1"
NAME="$(basename "$ARCHIVE" .tar.gz)"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

say "Checking $NAME"
if [ -f "$ARCHIVE.sha256" ]; then
    (cd "$(dirname "$ARCHIVE")" && sha256sum -c --quiet "$(basename "$ARCHIVE").sha256") || die "Checksum doesn't match: the file is damaged."
else
    warn "No .sha256 file next to the backup; skipping the checksum."
fi
tar -C "$WORK" -xzf "$ARCHIVE"
SRC="$WORK/$NAME"
[ -f "$SRC/database.db" ] || die "No database in this backup."
ok "Backup: $(db_check "$SRC/database.db"), taken $(cat "$SRC/BACKUP_TIME" 2>/dev/null || echo '?')"

if [ "${2:-}" != "--yes" ]; then
    read -r -p "Replace the current database with this backup? Type yes: " answer
    [ "$answer" = "yes" ] || die "Cancelled. Nothing changed."
fi

say "Stopping ClipPilot"
systemctl stop "$SERVICE"

STAMP="$(date -u +%Y%m%d-%H%M%S)"
if [ -f "$DB_PATH" ]; then
    KEEP="$BACKUP_DIR/before-restore-$STAMP.db"
    copy_db "$DB_PATH" "$BACKUP_DIR" "before-restore-$STAMP.db"
    chmod 600 "$KEEP"
    ok "Current database kept as $KEEP"
fi

say "Restoring"
rm -f "$DB_PATH-wal" "$DB_PATH-shm"
install -o "$APP_USER" -g "$APP_USER" -m 640 "$SRC/database.db" "$DB_PATH"
if [ -f "$SRC/settings.json" ]; then install -o "$APP_USER" -g "$APP_USER" -m 640 "$SRC/settings.json" "$DATA_DIR/settings.json"; fi
for dir in brand music; do
    if [ -d "$SRC/$dir" ]; then
        rm -rf "$DATA_DIR/$dir.restoring"
        cp -a "$SRC/$dir" "$DATA_DIR/$dir.restoring"
        rm -rf "$DATA_DIR/$dir"
        mv "$DATA_DIR/$dir.restoring" "$DATA_DIR/$dir"
        chown -R "$APP_USER:$APP_USER" "$DATA_DIR/$dir"
    fi
done

say "Starting ClipPilot"
systemctl start "$SERVICE"
if wait_healthy 120; then
    ok "Restored $NAME and ClipPilot is running."
else
    die "ClipPilot didn't start. See: sudo journalctl -u $SERVICE -n 100"
fi
