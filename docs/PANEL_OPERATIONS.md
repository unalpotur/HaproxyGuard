# Panel operations

## HTTPS and operator login

On a Linux host with Docker Compose, set a unique HG_ADMIN_KEY in the existing
installation. Then run the following from the repository root, replacing the IP.

```sh
python3 scripts/setup-panel.py 192.0.2.10
docker compose -f docker-compose.yml -f docker-compose.panel.yml up -d --build api web
```

Include docker-compose.panel.yml last in COMPOSE_FILE for subsequent deployments.
Keep existing local overrides. Use https://192.0.2.10:19443 with the configured
IP. The initial self-signed certificate lasts 180 days. Verify its SHA-256
fingerprint through the SSH session. Install a trusted certificate and private key
as tls/tls.crt and tls/tls.key under ~/.config/haproxy-guard for shared use.
Reload nginx after replacement.

The username is admin. Retrieve the generated password on the server from
~/.config/haproxy-guard/panel-password. Keep that file private. The API reads the
salted password hash in panel.env. The web session uses a Secure HttpOnly cookie,
expires after eight hours and ends on API restart. This deployment supports a
single operator identity and one API worker. The separate API port is retained
for legacy agents. Restrict it to trusted sources and use protected transport.
The web HTTP port redirects browser traffic and rejects API requests.

## Agent rollout

Use the control plane host with a pinned SSH host key and a dedicated identity.
The target needs systemd, passwordless sudo, a running agent with NODE_ID in
/etc/haproxy-guard-agent.env, and a matching enrolled IPv4 address.

```sh
python3 scripts/update-agent.py 192.0.2.11 --user ubuntu --identity ~/.ssh/guard-edge
python3 scripts/update-agent.py 192.0.2.11 --user ubuntu --identity ~/.ssh/guard-edge --apply
```

Run one server at a time. The installer verifies the file digest, compiles it,
saves the previous agent and arms a 100-second recovery timer. It cancels the
timer after the expected version checks in and reports the original service
state. If confirmation fails, wait for recovery and check the service before retrying.

## Deployment events

Cluster shows the applied version and most recent deployment. A queued request
still needs target validation and a successful health check. A failed version
can coexist with a running service after automatic rollback. For HTTP checks,
set DEPLOY_HEALTH_PORT and DEPLOY_HEALTH_PATH on the agent to a local endpoint
that returns a 2xx response. Restart the agent after changing its environment.

The panel polls every five seconds. Background deliveries require monitoring to
be enabled and a notification channel configured. The monitor uses its existing
failure and recovery delays and deduplication rules. Short events between polls
may only appear in deployment history.
