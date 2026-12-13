#!/usr/bin/env bash
# First-time setup of ClipPilot AI on a fresh Ubuntu 24.04 server (ARM or x86).
# Safe to run again: steps already done are kept (your settings file and data
# are never overwritten).
#
#   sudo bash install.sh --site 203-0-113-7.sslip.io
#
# Options:
#   --site ADDRESS     the web address (required): YOUR-IP-WITH-DASHES.sslip.io,
#                      or your own domain pointed at this server
#   --repo URL         Git repository (default: the ClipPilot repository on GitHub)
#   --branch NAME      default: main
#   --with-deno        also install Deno (only needed for YouTube link import)
#   --no-firewall      don't open ports 80/443 in the server's firewall
#
# What it does: Ubuntu packages (Python, FFmpeg, Caddy, fonts...), Node.js 22
# (official build, checksum verified), a "clippilot" system user, the code in
# /opt/clippilot, data in /srv/clippilot, settings in /etc/clippilot, the
# systemd service, nightly backups, HTTPS with Caddy, firewall ports 80/443,
# automatic security updates.
set -euo pipefail

SITE=""
REPO="https://github.com/smiler36000/smiler36000.git"
BRANCH="main"
WITH_DENO=0
FIREWALL=1
while [ $# -gt 0 ]; do
    case "$1" in
        --site) SITE="$2"; shift 2 ;;
        --repo) REPO="$2"; shift 2 ;;
        --branch) BRANCH="$2"; shift 2 ;;
        --with-deno) WITH_DENO=1; shift ;;
        --no-firewall) FIREWALL=0; shift ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m OK\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m !!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mERR\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "Run with sudo: sudo bash install.sh --site ..."
[ -n "$SITE" ] || die "Give the web address: --site YOUR-IP-WITH-DASHES.sslip.io (see the guide)"
case "$SITE" in http://*|https://*|*/*) die "--site is just the address, e.g. 203-0-113-7.sslip.io (no https://, no /)";; esac
. /etc/os-release
[ "${ID:-}" = "ubuntu" ] || warn "Written for Ubuntu 24.04; this is ${PRETTY_NAME:-unknown}."
case "$(uname -m)" in
    aarch64) NODE_ARCH=arm64; DENO_ARCH=aarch64 ;;
    x86_64)  NODE_ARCH=x64;   DENO_ARCH=x86_64 ;;
    *) die "Unsupported processor: $(uname -m)" ;;
esac

APP_DIR=/opt/clippilot
DATA_DIR=/srv/clippilot/data
BACKUP_DIR=/srv/clippilot/backups
ENV_DIR=/etc/clippilot
export DEBIAN_FRONTEND=noninteractive

# ---------------------------------------------------------------- packages
say "Installing Ubuntu packages"
apt-get update -q
apt-get install -y -q --no-install-recommends \
    python3 python3-venv python3-dev build-essential \
    ffmpeg git curl ca-certificates xz-utils unzip sqlite3 \
    fontconfig fonts-liberation fonts-dejavu-core \
    caddy rclone unattended-upgrades
ok "Packages installed (FFmpeg $(ffmpeg -version | head -1 | cut -d' ' -f3))"

# ---------------------------------------------------------------- Node.js (to build the web pages)
NODE_MAJOR=22
if ! /opt/node/bin/node --version 2>/dev/null | grep -q "^v$NODE_MAJOR\."; then
    say "Installing Node.js $NODE_MAJOR (official build from nodejs.org)"
    TMP="$(mktemp -d)"
    BASE="https://nodejs.org/dist/latest-v$NODE_MAJOR.x"
    curl -fsSL "$BASE/SHASUMS256.txt" -o "$TMP/SHASUMS256.txt"
    FILE="$(grep -o "node-v[0-9.]*-linux-$NODE_ARCH.tar.xz" "$TMP/SHASUMS256.txt" | head -1)"
    [ -n "$FILE" ] || die "Couldn't find the Node.js download for $NODE_ARCH"
    curl -fsSL "$BASE/$FILE" -o "$TMP/$FILE"
    (cd "$TMP" && grep " $FILE\$" SHASUMS256.txt | sha256sum -c --quiet) || die "Node.js download failed its checksum"
    rm -rf /opt/node && mkdir -p /opt/node
    tar -xJf "$TMP/$FILE" -C /opt/node --strip-components=1
    rm -rf "$TMP"
fi
export PATH="/opt/node/bin:$PATH"
ok "Node.js $(node --version)"

# ---------------------------------------------------------------- Deno (optional: YouTube link import)
if [ "$WITH_DENO" -eq 1 ] && ! command -v deno >/dev/null 2>&1; then
    say "Installing Deno (official release from GitHub)"
    TMP="$(mktemp -d)"
    ZIP="deno-$DENO_ARCH-unknown-linux-gnu.zip"
    curl -fsSL "https://github.com/denoland/deno/releases/latest/download/$ZIP" -o "$TMP/$ZIP"
    curl -fsSL "https://github.com/denoland/deno/releases/latest/download/$ZIP.sha256sum" -o "$TMP/$ZIP.sha256sum"
    (cd "$TMP" && sha256sum -c --quiet "$ZIP.sha256sum") || die "Deno download failed its checksum"
    unzip -q -o "$TMP/$ZIP" -d /usr/local/bin
    chmod 755 /usr/local/bin/deno
    rm -rf "$TMP"
    ok "Deno $(deno --version | head -1)"
fi

# ---------------------------------------------------------------- user and folders
say "Creating the clippilot user and folders"
id clippilot >/dev/null 2>&1 || useradd --system --home-dir "$DATA_DIR/home" --no-create-home --shell /usr/sbin/nologin clippilot
install -d -o root -g root -m 755 /srv/clippilot
install -d -o clippilot -g clippilot -m 750 "$DATA_DIR" "$DATA_DIR/home" "$DATA_DIR/cache"
install -d -o root -g root -m 700 "$BACKUP_DIR" "$ENV_DIR"

# ---------------------------------------------------------------- code
if [ ! -d "$APP_DIR/.git" ]; then
    say "Downloading the code"
    git clone --quiet --branch "$BRANCH" "$REPO" "$APP_DIR"
else
    ok "Code already in $APP_DIR (update it with deploy/update.sh)"
fi
# The scripts must be executable; git shouldn't count that as a local change
# (it would block later updates of these files).
git -C "$APP_DIR" config core.fileMode false
chmod 755 "$APP_DIR"/deploy/*.sh

say "Installing Python packages (a few minutes)"
[ -x "$APP_DIR/backend/venv/bin/python" ] || python3 -m venv "$APP_DIR/backend/venv"
"$APP_DIR/backend/venv/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade pip
"$APP_DIR/backend/venv/bin/python" -m pip install --quiet --disable-pip-version-check -r "$APP_DIR/backend/requirements-lock.txt"
"$APP_DIR/backend/venv/bin/python" -m compileall -q "$APP_DIR/backend/app" >/dev/null || true

say "Building the web pages"
(cd "$APP_DIR/frontend" && npm ci --ignore-scripts --no-audit --no-fund --loglevel=error && npm run build --silent)

# ---------------------------------------------------------------- settings
if [ ! -f "$ENV_DIR/clippilot.env" ]; then
    install -o root -g root -m 600 "$APP_DIR/deploy/clippilot.env.example" "$ENV_DIR/clippilot.env"
    ok "Settings file created: $ENV_DIR/clippilot.env"
else
    ok "Keeping your settings file $ENV_DIR/clippilot.env"
fi

# ---------------------------------------------------------------- services
say "Setting up the service, nightly backups and log limits"
install -m 644 "$APP_DIR/deploy/clippilot.service" /etc/systemd/system/clippilot.service
install -m 644 "$APP_DIR/deploy/clippilot-backup.service" /etc/systemd/system/clippilot-backup.service
install -m 644 "$APP_DIR/deploy/clippilot-backup.timer" /etc/systemd/system/clippilot-backup.timer
install -d -m 755 /etc/systemd/journald.conf.d
install -m 644 "$APP_DIR/deploy/journald-clippilot.conf" /etc/systemd/journald.conf.d/clippilot.conf
systemctl restart systemd-journald
systemctl daemon-reload
systemctl enable --quiet clippilot clippilot-backup.timer
systemctl restart clippilot
systemctl start clippilot-backup.timer

# ---------------------------------------------------------------- HTTPS (Caddy)
say "Setting up HTTPS for $SITE"
if [ -f /etc/caddy/Caddyfile ] && ! grep -q "ClipPilot" /etc/caddy/Caddyfile; then
    cp /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.before-clippilot"
fi
sed "s/__SITE__/$SITE/" "$APP_DIR/deploy/Caddyfile" > /etc/caddy/Caddyfile
install -d -o caddy -g caddy -m 750 /var/log/caddy
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || die "Caddy settings are invalid: sudo caddy validate --config /etc/caddy/Caddyfile"
systemctl enable --quiet caddy
systemctl reload caddy 2>/dev/null || systemctl restart caddy

# ---------------------------------------------------------------- firewall
if [ "$FIREWALL" -eq 1 ]; then
    say "Opening ports 80 and 443 (web) in the server's firewall"
    if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
        ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null
    else
        # Oracle's Ubuntu images block everything except SSH with iptables rules
        # ending in a REJECT; the web ports go in just before it.
        for port in 80 443; do
            if ! iptables -C INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT 2>/dev/null; then
                pos="$(iptables -L INPUT --line-numbers -n | awk '$2=="REJECT"{print $1; exit}')"
                if [ -n "$pos" ]; then
                    iptables -I INPUT "$pos" -p tcp -m state --state NEW --dport "$port" -j ACCEPT
                else
                    iptables -A INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT
                fi
            fi
        done
        if command -v netfilter-persistent >/dev/null 2>&1; then netfilter-persistent save >/dev/null 2>&1 || true
        else warn "netfilter-persistent not installed: the port rules last until the next reboot (sudo apt install iptables-persistent)"; fi
    fi
    ok "Ports 80/443 open here. Also open them in Oracle's Security List (see the guide)."
fi
if sshd -T 2>/dev/null | grep -qi "^passwordauthentication yes"; then
    warn "SSH accepts passwords. Use SSH keys only: see the guide, 'Locking down SSH'."
fi

# ---------------------------------------------------------------- security updates
say "Turning on automatic security updates"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF

# ---------------------------------------------------------------- check
say "Checking ClipPilot answers"
for i in $(seq 1 45); do
    if curl -fsS -m 3 http://127.0.0.1:8000/api/health >/dev/null 2>&1; then break; fi
    sleep 2
done
curl -fsS -m 3 http://127.0.0.1:8000/api/health >/dev/null 2>&1 || die "ClipPilot didn't start. See: sudo journalctl -u clippilot -n 100"
ok "ClipPilot is running."

cat <<EOF

All done. Next:
  1. Set the admin password:      sudo $APP_DIR/deploy/manage.sh set-password owner
  2. Open https://$SITE and sign in as "owner".
     (The first visit can take a minute while the HTTPS certificate is issued.)
  3. Invite people:               sudo $APP_DIR/deploy/manage.sh invite --note "name"
  4. Optional off-server backups: see the guide, "Backups".
EOF
