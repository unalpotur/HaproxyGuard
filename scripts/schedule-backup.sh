#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
account=$(id -un)
[[ $PWD =~ ^/[[:alnum:]_./-]+$ && $account =~ ^[a-z_][a-z0-9_-]*$ ]] || exit 2
sudo -n install -m 0644 /dev/stdin /etc/systemd/system/hg-db-backup.service <<EOF
[Unit]
Description=HAProxy Guard encrypted PostgreSQL backup
After=docker.service
[Service]
Type=oneshot
User=$account
WorkingDirectory=$PWD
UMask=0077
ExecStart=/bin/bash $PWD/scripts/database-backup.sh backup
EOF
sudo -n install -m 0644 /dev/stdin /etc/systemd/system/hg-db-backup.timer <<'EOF'
[Unit]
Description=HAProxy Guard daily database backup
[Timer]
OnCalendar=*-*-* 03:15:00
Persistent=true
[Install]
WantedBy=timers.target
EOF
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now hg-db-backup.timer
sudo -n systemctl start hg-db-backup.service
systemctl list-timers hg-db-backup.timer --no-pager
