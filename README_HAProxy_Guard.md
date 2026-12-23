# HAProxy Guard

Debian / Ubuntu kurulum paketleri: [Paket üretimi ve kurulum](packaging/debian/README.md).
`python packaging/debian/build.py` ajan ve yönetim sunucusu için iki `.deb` üretir.

HAProxy Guard is an open-source web platform for managing, visualizing, securing and troubleshooting HAProxy deployments.

It combines:
- Real-time monitoring
- Configuration management
- Security analysis
- SSL certificate management
- Automatic configuration validation
- AI-powered recommendations
- One-click fixes

into a single interface.

## Local quickstart

Install Docker with Compose v2 and Python 3.10 or later. From the repository root run

```bash
python3 scripts/quickstart.py
```

On Windows use `py -3 scripts/quickstart.py` with Docker Desktop running Linux containers.
The first build can take several minutes. Open the printed loopback URL and choose
**Setup → Connect to servers**. Copy only the value of `HG_ADMIN_KEY` from
`.hg-quickstart/.env` into the access key field. Use a trusted browser profile.
The wizard verifies the key before saving it in browser storage. Select a server
or use **Add a server** to open Cluster. Verify its SSH host key before enrollment.

Quickstart uses a separate Compose project named `hg-quickstart`, its own PostgreSQL
volume and two free loopback ports. Keep the generated file private and retain it
between runs. Run `python3 scripts/quickstart.py --stop` to stop the instance
without deleting data. Run the original command again to restart it.
The loopback address is for local use. Remote agents need a reachable protected
endpoint or a tunnel to the API. Use the regular deployment for a shared installation.

## Features

### Dashboard
- Requests per second
- Active connections
- Backend availability
- Response times
- HTTP status distribution
- Traffic per backend
- Error rates
- Health check history

### Topology View
Internet → Frontend → ACL → Backend → Servers

### Configuration Management
- Create Frontends
- Create Backends
- Add / Remove Servers
- Configure ACLs
- Configure SSL
- Configure Timeouts
- Configure Health Checks
- Configure Load Balancing Algorithms

### Configuration Analyzer
Detect:
- Unused Backends
- Duplicate Bind Ports
- Missing Health Checks
- Invalid ACL Chains
- Unreachable Rules
- Weak SSL Configurations
- Missing Rate Limiting
- Dangerous Timeouts
- Statistics Endpoint Exposure
- Deprecated Directives

### Auto Fix Engine
Review → Approve → Apply suggested fixes safely.

### Security Center
- DDoS Protection
- Whitelist / Blacklist
- Country Restrictions
- Administrative Access Rules

### SSL Certificate Management
- Expiration monitoring
- TLS version analysis
- Cipher analysis
- Certificate deployment

### Validation Pipeline
1. Backup configuration
2. Generate changes
3. Run HAProxy validation
4. Apply changes
5. Reload HAProxy
6. Verify health

### Architecture
Frontend:
- React
- TypeScript
- Tailwind

Backend:
- FastAPI
- PostgreSQL
- SQLAlchemy
- Alembic

Deployment:
- Docker
- Docker Compose

## Quick start (Docker)

For this workstation's checked ports (UI **18780**, API **18781**), see
[Local setup](docs/LOCAL_SETUP.md). Its `.env` selects a local HAProxy network override.

The whole platform — API + web UI — runs with one command:

```bash
cp .env.example .env  # first setup only; preserve any existing .env
# Set HG_ADMIN_KEY to a strong secret in .env, then:
docker compose up --build
```

Then open **http://localhost:8080** (the nginx-served React UI; it proxies `/api`
and the metrics WebSocket to the API container). The API is also exposed directly
on http://localhost:8000.

Optional environment variables (a `.env` file next to `docker-compose.yml` works):

| Variable | Effect |
|---|---|
| `ANTHROPIC_API_KEY` | Enables the AI Assistant's written narrative (otherwise heuristic-only) |
| `HG_ADMIN_KEY` | Required on first startup; bootstraps an admin principal |
| `HG_ALLOW_ANONYMOUS=1` | Explicit local development mode when no users exist |
| `HAPROXY_STATS_ADDR` | Runtime stats socket for the live Dashboard (e.g. `127.0.0.1:9999`) |
| `HG_WEB_PORT` / `HG_API_PORT` | Override the host ports (default 8080 / 8000) |

The API image bundles the `haproxy` binary, so `haproxy -c` validation (auto-fix
and cluster deploys) runs for real inside the container.

## Development

Backend (FastAPI, port 8000):
```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/uvicorn app.main:app --reload
.venv/bin/pytest            # run tests
```

Frontend (Vite dev server, port 5173, proxies /api to the backend):
```bash
cd frontend
npm install
npm run dev                 # set HG_API_URL to override the API target
```

Live dashboard (dev HAProxy + echo backends in Docker):
```bash
docker compose --profile dev up -d haproxy echo1 echo2
HAPROXY_STATS_ADDR=127.0.0.1:9999 .venv/bin/uvicorn app.main:app   # from backend/
curl localhost:18080/        # generate some traffic
```
The Dashboard tab streams `show stat` snapshots over `/api/ws/metrics`.

API routes require `X-API-Key`; health and agent-script downloads are public,
and agent heartbeats use their node bearer token. Configure `HG_ADMIN_KEY` for
development too, or explicitly opt into `HG_ALLOW_ANONYMOUS=1` on a local machine.
For SSH auto-deploy, put verified host keys in `docker/ssh_known_hosts` before
starting the API. Unknown or changed SSH host keys are refused.

## License
Apache 2.0
