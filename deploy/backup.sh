#!/usr/bin/env bash
# ClipPilot AI backup, with a restore test.
#
#   sudo /opt/clippilot/deploy/backup.sh               back up now (also run nightly by clippilot-backup.timer)
#   sudo /opt/clippilot/deploy/backup.sh --no-remote   skip the off-server copy
#
# What is saved (small, can't be rebuilt):
#   database (accounts, projects, clips, settings per user...), settings.json,
#   brand kits (logos), music library.
# Not saved (big, or rebuildable): uploads, exports, working files, AI models.
# Users keep their own copies of exports; see the guide for a full copy.
#
# Each backup: /srv/clippilot/backups/clippilot-YYYYmmdd-HHMMSS.tar.gz (+ .sha256)
# Then a restore test: the archive is unpacked in a temporary folder and its
# database is checked. Old backups beyond CLIPPILOT_BACKUP_KEEP are removed.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
load_env

REMOTE=1
[ "${1:-}" = "--no-remote" ] && REMOTE=0

STAMP="$(date -u +%Y%m%d-%H%M%S)"
NAME="clippilot-$STAMP"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

say "Backing up the database"
[ -f "$DB_PATH" ] || die "Database not found: $DB_PATH"
mkdir -p "$WORK/$NAME"
copy_db "$DB_PATH" "$WORK/$NAME" database.db      # consistent copy while the app keeps running
db_check "$WORK/$NAME/database.db"

say "Adding settings, brand kits and music"
for item in settings.json brand music; do
    if [ -e "$DATA_DIR/$item" ]; then cp -a "$DATA_DIR/$item" "$WORK/$NAME/"; fi
done
date -u +"%Y-%m-%dT%H:%M:%SZ" > "$WORK/$NAME/BACKUP_TIME"
git -C "$APP_DIR" rev-parse HEAD > "$WORK/$NAME/CODE_VERSION" 2>/dev/null || true

ARCHIVE="$BACKUP_DIR/$NAME.tar.gz"
tar -C "$WORK" -czf "$ARCHIVE.part" "$NAME"
mv "$ARCHIVE.part" "$ARCHIVE"
(cd "$BACKUP_DIR" && sha256sum "$NAME.tar.gz" > "$NAME.tar.gz.sha256")
chmod 600 "$ARCHIVE" "$ARCHIVE.sha256"
ok "Saved $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"

say "Restore test"
TEST="$WORK/restore-test"
mkdir -p "$TEST"
(cd "$BACKUP_DIR" && sha256sum -c --quiet "$NAME.tar.gz.sha256")
tar -C "$TEST" -xzf "$ARCHIVE"
ok "Restore test: $(db_check "$TEST/$NAME/database.db")"

say "Removing old backups (keeping the newest $BACKUP_KEEP)"
ls -1t "$BACKUP_DIR"/clippilot-*.tar.gz 2>/dev/null | tail -n +"$((BACKUP_KEEP + 1))" | while read -r old; do
    rm -f "$old" "$old.sha256"
    echo "   removed $(basename "$old")"
done

if [ "$REMOTE" -eq 1 ] && [ -n "${CLIPPILOT_BACKUP_REMOTE:-}" ]; then
    if command -v rclone >/dev/null 2>&1; then
        say "Copying to $CLIPPILOT_BACKUP_REMOTE"
        rclone copy "$ARCHIVE" "$CLIPPILOT_BACKUP_REMOTE"
        rclone copy "$ARCHIVE.sha256" "$CLIPPILOT_BACKUP_REMOTE"
        rclone delete --min-age "${CLIPPILOT_BACKUP_REMOTE_DAYS:-30}d" "$CLIPPILOT_BACKUP_REMOTE" || warn "Couldn't remove old remote backups"
        ok "Off-server copy done"
    else
        warn "CLIPPILOT_BACKUP_REMOTE is set but rclone isn't installed (sudo apt install rclone)"
        exit 1
    fi
elif [ "$REMOTE" -eq 1 ]; then
    warn "No off-server copy configured (CLIPPILOT_BACKUP_REMOTE). Backups are only on this server."
fi
ok "Backup finished"
