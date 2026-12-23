# HAProxy Guard

HAProxy Guard is a self-hosted console for operating multiple HAProxy servers. Compare live configurations, roll out changes in batches, and see which servers or TLS certificates need attention.

**Beta** · English and Turkish interface · Apache 2.0

[Quick start](#quick-start) · [Turkish user guide](docs/USER_GUIDE_TR.md) · [Monitoring](docs/MONITORING_GUIDE.md) · [License](LICENSE)

![Fleet overview with four online agents and a certificate expiring in five days](docs/screenshots/01-dashboard.png)

All screenshots use sample data. The server names, addresses and measurements are illustrative.

## From a configuration change to a verified rollout

1. **Compare** two servers’ live `haproxy.cfg` files without changing your working copy. Inspect routing and backend relationships in the topology view.
2. **Plan** a release by selecting targets in order. Choose a start time, group size and observation interval.
3. **Verify** the configuration on the target. Before advancing, Guard checks the agent heartbeat, service state, applied version and configuration hash.
4. **Investigate** a failed deployment in its history. A failed group stops the next group. Previously successful groups remain deployed. Cancelling a plan stops unsent work.

Start with a single test server. A successful configuration check cannot establish that every application route behaves as intended.

## Quick start

Use Linux with Python 3.10 or newer, Docker Engine and Docker Compose v2. Run the following commands from the machine where you want to try the console.

```bash
git clone https://github.com/unalpotur/HaproxyGuard.git
cd HaproxyGuard
python3 scripts/quickstart.py
```

The script builds the web and API containers, starts PostgreSQL, and prints a loopback URL. The first build requires internet access.

- **Explore without a server.** Append `/?demo=1` to the printed origin. Try normal traffic, one unavailable backend member, and a full outage. The demo uses simulated data without calling the management API.
- **Use your own instance.** Open the printed URL and choose **Setup**. Enter the generated `HG_ADMIN_KEY` from `.hg-quickstart/.env` in a trusted browser. Keep that file private. Local API-key mode stores the key in browser storage.
- **Stop the containers** with `python3 scripts/quickstart.py --stop`. This retains the database.

For HTTPS panel access, enrollment, two-factor authentication and recovery instructions, see the [operator guide in Turkish](docs/USER_GUIDE_TR.md).

## Certificate inventory

Filter certificates by expiry window or search by domain, SAN or file path. Review the last inventory timestamp before acting on an alert. Renewal requires a working ACME challenge route and explicit configuration on the target.

![Certificate inventory with critical, upcoming and valid certificates](docs/screenshots/02-certificates.png)

## Availability and reporting

Export PDF or Excel reports for 1, 7 or 30 days. Guard records the HAProxy service state reported by the agent for each completed minute. If a minute includes a stopped reading, it counts as down. Unobserved minutes are shown separately and excluded from the percentage. Incomplete coverage leaves the SLA verdict open.

Use external probes to measure client-facing availability, latency and application errors.

![Service minutes and SLA results for a sample fleet](docs/screenshots/03-sla.png)

## Architecture and access

| Component | Responsibility |
| --- | --- |
| React + TypeScript / Nginx | Web console, English and Turkish UI, optional HTTPS gateway |
| FastAPI / PostgreSQL | Inventory, deployment plans, monitoring, access control and audit history |
| Python agent | Sends heartbeats, validates target configuration and reports deployment results |
| Optional systemd worker | Applies locally approved panel images and manages HAProxy packages on explicitly configured Ubuntu hosts |

The control plane and agents hold sensitive configuration. Restrict network access, use trusted TLS, enable panel 2FA, and issue separate API keys with the minimum required role. Protect the API port separately from the panel allowlist. Store signing keys and backup recovery keys outside the repository.

Signed agent updates require a trusted public key on each eligible host. Panel upgrades require locally staged images. HAProxy package upgrades can restart the service. Test recovery and keep an off-host copy of encrypted database backups before production use.

## Development

Run the backend tests with Python 3.11+ and the HAProxy and OpenSSL executables available.

```bash
cd backend
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest -q
```

PDF generation uses Cairo and DejaVu Sans. The API container installs both. For frontend checks, use Node.js 22.13+ and npm from the repository root.

```bash
cd frontend
npm ci
npm run lint
npm run build
node --experimental-strip-types --test tests/certificateExpiry.test.ts
```

HAProxy Guard is an independent project licensed under the [Apache License 2.0](LICENSE).
