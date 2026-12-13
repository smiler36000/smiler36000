#!/usr/bin/env bash
# Update ClipPilot AI to the latest code on GitHub.
#
#   sudo /opt/clippilot/deploy/update.sh            update from the main branch
#   sudo /opt/clippilot/deploy/update.sh BRANCH     update from another branch
#
# Steps: back up -> fetch the code (fast-forward only: never throws away
# changes) -> install Python packages -> build the web pages -> restart ->
# check it answers. If anything fails after the code changed, it goes back
# to the previous version and restarts that.
set -Eeuo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
load_env
BRANCH="${1:-main}"
export PATH="/opt/node/bin:$PATH"

cd "$APP_DIR"
# install.sh makes the scripts executable; don't let git count that as a local change
git config core.fileMode false
OLD="$(git rev-parse HEAD)"

say "Backing up first"
"$APP_DIR/deploy/backup.sh" --no-remote

say "Fetching $BRANCH"
git fetch --quiet origin "$BRANCH"
NEW="$(git rev-parse "origin/$BRANCH")"
if [ "$OLD" = "$NEW" ]; then
    ok "Already up to date ($(git log -1 --format='%h %s'))."
    exit 0
fi
git log --oneline "$OLD..$NEW" | head -20

build() {
    say "Installing Python packages"
    "$VENV_PY" -m pip install --quiet --disable-pip-version-check -r backend/requirements-lock.txt
    "$VENV_PY" -m compileall -q backend/app >/dev/null || true
    say "Building the web pages"
    (cd frontend && npm ci --ignore-scripts --no-audit --no-fund --loglevel=error && npm run build --silent)
}

rollback() {
    trap - ERR
    warn "Update failed; going back to $(git -C "$APP_DIR" log -1 --format='%h' "$OLD")"
    git -C "$APP_DIR" checkout --quiet -B "$BRANCH" "$OLD"
    chmod 755 "$APP_DIR"/deploy/*.sh
    (build) || warn "Rebuilding the previous version failed too."
    systemctl restart "$SERVICE"
    if wait_healthy 120; then warn "Back on the previous version; ClipPilot is running."
    else warn "ClipPilot isn't answering. See: sudo journalctl -u $SERVICE -n 100"; fi
    exit 1
}

git checkout --quiet "$BRANCH" 2>/dev/null || git checkout --quiet -b "$BRANCH" "origin/$BRANCH"
git merge --ff-only --quiet "origin/$BRANCH" || die "Local changes on the server block the update (git status shows them). Nothing changed."
chmod 755 "$APP_DIR"/deploy/*.sh
trap rollback ERR
build

say "Restarting (running jobs are resumed afterwards)"
systemctl restart "$SERVICE"
wait_healthy 120 || { echo "Not answering after 2 minutes."; false; }
trap - ERR
ok "Updated to $(git log -1 --format='%h %s')"
