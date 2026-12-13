# Shared by the ClipPilot server scripts. Not run on its own.

APP_DIR=/opt/clippilot
VENV_PY="$APP_DIR/backend/venv/bin/python"
ENV_FILE=/etc/clippilot/clippilot.env
SERVICE=clippilot
APP_USER=clippilot
HEALTH_URL=http://127.0.0.1:8000/api/health

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m OK\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m !!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mERR\033[0m %s\n' "$*" >&2; exit 1; }

need_root() { [ "$(id -u)" -eq 0 ] || die "Run this with sudo."; }

load_env() {
    [ -r "$ENV_FILE" ] || die "$ENV_FILE not found. Run install.sh first."
    set -a
    # shellcheck disable=SC1090
    . "$ENV_FILE"
    set +a
    DATA_DIR="${CLIPPILOT_STORAGE:-/srv/clippilot/data}"
    DB_PATH="${CLIPPILOT_DB:-$DATA_DIR/database.db}"
    BACKUP_DIR="${CLIPPILOT_BACKUP_DIR:-/srv/clippilot/backups}"
    BACKUP_KEEP="${CLIPPILOT_BACKUP_KEEP:-14}"
}

# wait_healthy SECONDS - true once the app answers its health check
wait_healthy() {
    local limit="${1:-90}" i=0
    while [ "$i" -lt "$limit" ]; do
        if curl -fsS -m 3 "$HEALTH_URL" >/dev/null 2>&1; then return 0; fi
        sleep 2; i=$((i + 2))
    done
    return 1
}

# The live database is only ever opened as the app's user: SQLite may create
# its -wal/-shm side files, and root-owned ones would lock the app out.
as_app() { runuser -u "$APP_USER" -- "$@"; }

# copy_db SOURCE DEST_DIR NAME - consistent copy (safe while the app runs),
# made as the app's user into a folder it can write; prints the copy's path
copy_db() {
    local tmp
    tmp="$(mktemp -d)"
    chown "$APP_USER" "$tmp"
    as_app "$VENV_PY" -I - "$1" "$tmp/$3" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close(); src.close()
PY
    chown root:root "$tmp/$3"
    mv "$tmp/$3" "$2/$3"
    rm -rf "$tmp"
}

# db_check FILE - integrity check plus row counts, printed as one line.
# Use on copies (backups, restore tests), never on the live database.
db_check() {
    "$VENV_PY" -I - "$1" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
res = con.execute("PRAGMA integrity_check").fetchone()[0]
if res != "ok":
    sys.exit("integrity check failed: " + res[:300])
counts = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
          for t in ("users", "projects") if con.execute(
              "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()}
print("integrity ok, " + ", ".join(f"{n} {t}" for t, n in counts.items()))
PY
}
