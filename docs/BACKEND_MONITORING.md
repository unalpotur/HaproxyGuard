# Backend monitoring

Open **Overview**, choose a server, and use **Backend health → Manage**. Operators
and administrators can change one backend on one server. These settings never
stop HAProxy or change routing.

| Mode | Active incidents | Notifications |
| --- | --- | --- |
| Normal | One availability incident per pool plus a separate traffic warning if applicable | Existing channel rules |
| Maintenance | Only the traffic warning | Existing channel rules |
| Ignored | Neither availability nor traffic | None |
| Mute notifications | No change to active incidents | Paused for this pool |

Choose 15 minutes, one hour, four hours, 24 hours or until changed. Maintenance
and mute have independent expiry times. Save **Monitor normally** with **Mute
notifications** unchecked to clear the policy. Existing node-wide and channel
silences still apply. The backend list refreshes every ten seconds.

**Down** means HAProxy reports the pool DOWN. **Degraded** means the pool is UP
but at least one server is DOWN. **Healthy** means UP without reported DOWN
members. Unknown, stale or unavailable pool telemetry cannot prove recovery.
The panel preserves the reported state alongside the chosen policy.

When two consecutive reports show a DOWN pool and its cumulative session
or HTTP response counters increase, the panel displays a traffic warning
for five minutes after the last increase. Counter resets and configuration
changes establish a new baseline. Agent 2.7.1 adds session and 3xx counters.
Older agents only expose a subset of HTTP responses. Health probes and other
automated requests may also contribute. The signal does not identify callers.
Normal polling and debounce settings govern notification delivery.

Settings are stored on the management server. Back up PostgreSQL before
deploying. Upgrade with Alembic revision 0007. No HAProxy restart is required
to edit monitoring preferences.
