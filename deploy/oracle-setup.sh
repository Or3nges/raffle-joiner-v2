#!/usr/bin/env bash
# One-shot setup for an Oracle Cloud "Always Free" VM (Ubuntu).
# Result: headful Chromium running 24/7 on a virtual display (Xvfb), supervised
# by systemd, plus a noVNC web page you can open from ANY browser to watch the
# bot click raffles live.
#
# Usage (on the VM):
#   SCRAPTF_COOKIE=*** bash deploy/oracle-setup.sh [GIT_REPO_URL]
#   e.g. SCRAPTF_COOKIE=*** bash deploy/oracle-setup.sh https://github.com/YOU/raffle-joiner-v2.git
#   (or create /opt/raffle-bot/cookie.txt with the cookie value first)
set -euo pipefail

REPO="${1:-}"
APP_DIR=/opt/raffle-bot

echo "==> Installing packages ..."
apt-get update
apt-get install -y git python3 python3-pip xvfb x11vnc websockify novnc

# Chrome: amd64 -> google-chrome .deb; aarch64 -> chromium from apt/snap
ARCH="$(dpkg --print-architecture)"
if [ "$ARCH" = "amd64" ]; then
  wget -q -O /tmp/chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
  apt-get install -y /tmp/chrome.deb
  CHROME_BIN="$(command -v google-chrome-stable || command -v google-chrome)"
else
  apt-get install -y chromium-browser || snap install chromium
  CHROME_BIN="$(command -v chromium-browser || command -v chromium || echo /snap/bin/chromium)"
fi
echo "==> Chrome binary: $CHROME_BIN"

echo "==> Fetching the bot ..."
if [ -n "$REPO" ]; then
  if [ -d "$APP_DIR/.git" ]; then
    git -C "$APP_DIR" pull
  else
    git clone "$REPO" "$APP_DIR"
  fi
else
  echo "   (no repo URL given — copy raffle_bot.py + requirements.txt into $APP_DIR yourself)"
  mkdir -p "$APP_DIR"
fi
pip3 install -r "$APP_DIR/requirements.txt" \
  || pip3 install --break-system-packages -r "$APP_DIR/requirements.txt"

# Cookie: env var wins, else cookie.txt placed in the app dir (never in git)
COOKIE_VAL="${SCRAPTF_COOKIE:-$(cat "$APP_DIR/cookie.txt" 2>/dev/null || true)}"
if [ -z "$COOKIE_VAL" ]; then
  echo "!! WARNING: no SCRAPTF_COOKIE env and no $APP_DIR/cookie.txt —"
  echo "!! the bot will run as a guest. Set one of them and re-run."
fi

echo "==> Writing systemd units ..."

cat > /etc/systemd/system/raffle-xvfb.service <<'EOF'
[Unit]
Description=Xvfb virtual display for the raffle bot

[Service]
ExecStart=/usr/bin/Xvfb :99 -screen 0 1920x1080x24
Restart=always

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/raffle-bot.service <<EOF
[Unit]
Description=Scrap.TF raffle bot (headful Chromium)
After=network-online.target raffle-xvfb.service
Wants=raffle-xvfb.service

[Service]
WorkingDirectory=$APP_DIR
Environment=DISPLAY=:99
Environment=CHROME_PATH=$CHROME_BIN
Environment=SCRAPTF_COOKIE=$COOKIE_VAL
Environment=RAFFLE_PROFILE_DIR=/opt/raffle-profile
ExecStart=/usr/bin/python3 $APP_DIR/raffle_bot.py
Restart=always
RestartSec=15

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/raffle-novnc.service <<'EOF'
[Unit]
Description=noVNC web viewer for the raffle bot desktop
After=raffle-xvfb.service

[Service]
ExecStart=/bin/sh -c "x11vnc -display :99 -forever -nopw -rfbport 5900 & exec websockify --web=/usr/share/novnc 6080 localhost:5900"
Restart=always

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now raffle-xvfb raffle-bot raffle-novnc

echo "==> Opening port 6080 for noVNC ..."
ufw allow 6080/tcp 2>/dev/null || true
iptables -I INPUT -p tcp --dport 6080 -j ACCEPT 2>/dev/null || true
# NOTE: also add an ingress rule for TCP 6080 in the OCI console
#   (VCN -> Security lists -> Default Security List -> Ingress Rules).

IP="$(curl -s ifconfig.me 2>/dev/null || echo '<VM-PUBLIC-IP>')"
echo
echo "==> Done — the bot runs headful on display :99, 24/7."
echo "    Watch it live : http://$IP:6080/vnc.html   (click Connect)"
echo "    Follow logs   : journalctl -u raffle-bot -f"
echo "    Restart bot   : systemctl restart raffle-bot"