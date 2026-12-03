#!/usr/bin/env bash
# Installs the Jisr ID/relay server on Ubuntu/Debian as a system service.
#   curl -fsSL https://raw.githubusercontent.com/2amoudi/Jisr/main/server/install.sh | sudo bash
set -euo pipefail
PORT="${PORT:-21116}"
apt-get update -qq && apt-get install -y -qq python3 curl >/dev/null
useradd --system --home /var/lib/jisr --create-home jisr 2>/dev/null || true
mkdir -p /opt/jisr-relay
curl -fsSL https://raw.githubusercontent.com/2amoudi/Jisr/main/server/jisr_relay.py -o /opt/jisr-relay/jisr_relay.py
cat > /etc/systemd/system/jisr-relay.service <<UNIT
[Unit]
Description=Jisr ID and relay server
After=network-online.target

[Service]
User=jisr
ExecStart=/usr/bin/python3 /opt/jisr-relay/jisr_relay.py --port ${PORT} --data /var/lib/jisr
Restart=always
RestartSec=2
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now jisr-relay
if command -v ufw >/dev/null && ufw status | grep -q active; then ufw allow ${PORT}/tcp; fi
echo "Jisr relay is running on port ${PORT}.  Check:  systemctl status jisr-relay"
