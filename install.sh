#!/usr/bin/env bash
# xnostr installer for Debian/Ubuntu servers.
# Installs to /opt/xnostr, creates a dedicated system user, sets up
# python venv + systemd services. Run as root:  sudo bash install.sh
set -euo pipefail

APP_DIR="/opt/xnostr"
APP_USER="xnostr"
REPO_DIR="$(cd "$(dirname "$0")" && pwd)"

say()  { printf '\033[1;35m[xnostr]\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31m[xnostr]\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || fail "Run as root: sudo bash install.sh"
command -v python3 >/dev/null || fail "python3 is required"

say "Installing system packages…"
apt-get update -q >/dev/null
apt-get install -y -q python3-venv >/dev/null

say "Creating user and directories…"
id "$APP_USER" >/dev/null 2>&1 || useradd -r -d "$APP_DIR" -s /usr/sbin/nologin "$APP_USER"
mkdir -p "$APP_DIR"/{cookies,media}

say "Copying application files…"
cp "$REPO_DIR"/{common.py,publisher.py,poller.py,dashboard.py,dashboard.html,notifier.py,manual.py,repost.py,import_cookies.py,requirements.txt} "$APP_DIR/"

say "Setting up Python environment (this can take a minute)…"
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --upgrade pip
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

if [ ! -f "$APP_DIR/config.json" ]; then
  cp "$REPO_DIR/config.example.json" "$APP_DIR/config.json"
  say "Created $APP_DIR/config.json — EDIT IT with your accounts/domain/relays."
fi
if [ ! -f "$APP_DIR/.env" ]; then
  cp "$REPO_DIR/.env.example" "$APP_DIR/.env"
  say "Created $APP_DIR/.env — PUT YOUR nsec KEYS IN IT."
fi
if [ ! -f "$APP_DIR/.env.dash" ]; then
  PASS="$(tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 20)"
  printf 'DASH_USER=admin\nDASH_PASS=%s\n' "$PASS" > "$APP_DIR/.env.dash"
  say "Dashboard login: admin / $PASS   (stored in $APP_DIR/.env.dash)"
fi

say "Locking down permissions…"
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
chmod 700 "$APP_DIR/cookies"
chmod 600 "$APP_DIR/.env" "$APP_DIR/.env.dash"
chmod 755 "$APP_DIR" "$APP_DIR/media"

say "Installing systemd services…"
cp "$REPO_DIR"/systemd/xnostr-poller.service "$REPO_DIR"/systemd/xnostr-dashboard.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable xnostr-poller xnostr-dashboard >/dev/null

cat <<NEXT

$(printf '\033[1;32mInstalled!\033[0m') Next steps:

 1. Edit $APP_DIR/config.json   (your X usernames, domain, relays, ntfy topic)
 2. Edit $APP_DIR/.env          (your Nostr nsec keys)
 3. Export X cookies for each account into $APP_DIR/cookies/<username>.txt
    (see docs/cookies.md), then run:
        sudo -u $APP_USER $APP_DIR/venv/bin/python $APP_DIR/import_cookies.py
 4. Put the dashboard behind your web server with HTTPS
    (see nginx/xnostr.conf.example) — it listens on 127.0.0.1:8080
 5. Start everything:
        systemctl start xnostr-poller xnostr-dashboard

The first run marks existing tweets as seen; only NEW posts are mirrored.
NEXT
