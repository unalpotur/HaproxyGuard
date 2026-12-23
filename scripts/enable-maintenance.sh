#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
account=$(id -un)
[[ $PWD =~ ^/[[:alnum:]_./-]+$ && $account =~ ^[a-z_][a-z0-9_-]*$ ]] || exit 2
python3 scripts/maintenance.py refresh
sudo -n install -m 0644 /dev/stdin /etc/systemd/system/hg-maintenance.service <<EOF
[Unit]
Description=Apply approved HAProxy Guard maintenance jobs
After=docker.service network-online.target
[Service]
Type=oneshot
User=$account
WorkingDirectory=$PWD
UMask=0077
TimeoutStartSec=1200
ExecStart=/usr/bin/python3 $PWD/scripts/maintenance.py poll
EOF
sudo -n install -m 0644 /dev/stdin /etc/systemd/system/hg-maintenance.timer <<'EOF'
[Unit]
Description=Poll HAProxy Guard maintenance queue
[Timer]
OnBootSec=30
OnUnitInactiveSec=10
AccuracySec=1
[Install]
WantedBy=timers.target
EOF
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now hg-maintenance.timer
systemctl is-active hg-maintenance.timer
