#!/usr/bin/env bash
# Account commands on the server (runs app.manage as the app's user, with the
# server settings).
#
#   sudo /opt/clippilot/deploy/manage.sh set-password owner     first admin password
#   sudo /opt/clippilot/deploy/manage.sh invite --note "Ama" --days 7
#   sudo /opt/clippilot/deploy/manage.sh users
#   sudo /opt/clippilot/deploy/manage.sh create-user NAME [--admin]
#   sudo /opt/clippilot/deploy/manage.sh disable NAME   /   enable NAME
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
load_env
cd "$APP_DIR/backend"
exec runuser -u "$APP_USER" -- env HOME="$DATA_DIR/home" "$VENV_PY" -m app.manage "$@"
