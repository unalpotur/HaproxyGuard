# Operations and monitoring

Open Overview and select a server. Agent 2.7 reports CPU busy time across host
cores, RAM used (total minus available) and usage of the root filesystem on Linux.
Older agents can still provide frontend traffic and certificate inventory.

The API stores one row per observed minute per server for seven days. Each row
contains the highest sampled sum of frontend req_rate and scur, independently.
The 1h, 24h and 7d charts use one, ten and sixty minute buckets. Missing data is
left blank. Peaks between heartbeats can be missed.

## Configuration snapshots

The agent checks haproxy.cfg once per minute and immediately before deployments.
Changed files are saved under /var/lib/haproxy-guard/backups with mode 0600.
The agent keeps the latest 20 snapshots. Override HG_BACKUP_DIR in the agent
environment to move the destination. A failed backup blocks a new deployment.
The snapshots include only the main configuration. Protect any secrets embedded
in it. Back up certificates, maps and other dependencies separately.

## Notifications

In Alerts & channels, enable monitoring, review the thresholds and add a channel.
The defaults are 30, 14, 7 and 1 days before expiry. Offline status depends on
heartbeats, independently of the HAProxy service state. Polling and failure
delays apply before notifications are queued.

Configure SMTP using HG_SMTP_HOST, HG_SMTP_PORT, HG_SMTP_USERNAME,
HG_SMTP_PASSWORD, HG_SMTP_FROM and HG_SMTP_TLS in the control plane environment.
For Telegram, set HG_TELEGRAM_BOT_TOKEN in the private .env file on the API host.
Recreate the API container after changing environment variables. Enter only the
chat ID or @channel in the UI. Confirm that the destination can receive bot
messages and review deliveries after testing. Never put bot tokens in webhook URLs.
