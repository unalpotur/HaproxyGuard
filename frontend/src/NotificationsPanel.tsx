import { translate, locale } from './i18n'
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  alertsEvaluate, alertsDispatch, alertChannels, addAlertChannel, removeAlertChannel, whoami,
  monitoringSettings, saveMonitoringSettings, monitoringStatus, monitoringIncidents,
  acknowledgeIncident, monitoringSilences, addMonitoringSilence, removeMonitoringSilence,
  monitoringDeliveries,
  type Alert, type AlertChannel, type DispatchResult, type Principal,
  type MonitoringSettings, type MonitoringStatus, type MonitoringIncident,
  type MonitoringSilence, type MonitoringDelivery,
} from './api'

const VIEWS = ['Incidents', 'Channels', 'Automation', 'Maintenance', 'Delivery history', 'Manual evaluation'] as const
type View = typeof VIEWS[number]
const SEV_COLOR: Record<string, string> = {
  critical: 'var(--red)', high: 'var(--amber)', medium: 'var(--amber)', low: 'var(--accent)', info: 'var(--muted)',
}
const errorMessage = (e: unknown) => e instanceof Error ? e.message : String(e)
const timestamp = (value: string | null | undefined) => {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString(locale(), { dateStyle: 'medium', timeStyle: 'short' })
}
const localDateTime = (date: Date) => {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000)
  return local.toISOString().slice(0, 16)
}

export default function NotificationsPanel({ config, logs, readServerFiles = false }: { config: string; logs?: string; readServerFiles?: boolean }) {
  const [view, setView] = useState<View>('Incidents')
  const [principal, setPrincipal] = useState<Principal | null>(null)
  const [settings, setSettings] = useState<MonitoringSettings | null>(null)
  const [draft, setDraft] = useState<MonitoringSettings | null>(null)
  const [thresholds, setThresholds] = useState('30, 14, 7, 1')
  const [status, setStatus] = useState<MonitoringStatus | null>(null)
  const [incidents, setIncidents] = useState<MonitoringIncident[] | null>(null)
  const [silences, setSilences] = useState<MonitoringSilence[] | null>(null)
  const [deliveries, setDeliveries] = useState<MonitoringDelivery[] | null>(null)
  const [channels, setChannels] = useState<AlertChannel[] | null>(null)
  const [loadErrors, setLoadErrors] = useState<Record<string, string>>({})
  const [refreshing, setRefreshing] = useState(false)
  const [refreshedAt, setRefreshedAt] = useState<Date | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [filter, setFilter] = useState('active')
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [type, setType] = useState('email')
  const [minSev, setMinSev] = useState('high')
  const [silenceName, setSilenceName] = useState('')
  const [nodeId, setNodeId] = useState('')
  const [kind, setKind] = useState('')
  const [startsAt, setStartsAt] = useState(() => localDateTime(new Date()))
  const [endsAt, setEndsAt] = useState(() => localDateTime(new Date(Date.now() + 3600000)))
  const [confirmRemove, setConfirmRemove] = useState<string | null>(null)
  const [alerts, setAlerts] = useState<Alert[] | null>(null)
  const [dispatch, setDispatch] = useState<DispatchResult | null>(null)
  const [readCerts, setReadCerts] = useState(false)
  const [certExpiryDays, setCertExpiryDays] = useState(30)
  const [evaluatedAt, setEvaluatedAt] = useState<Date | null>(null)
  const refreshId = useRef(0)
  const actionLock = useRef(false)
  const draftLoaded = useRef(false)
  const errorBox = useRef<HTMLDivElement>(null)

  const canOperate = principal?.role === 'operator' || principal?.role === 'admin'
  const canAdmin = principal?.role === 'admin'
  const settingsDirty = draft !== null && settings !== null &&
    (JSON.stringify(draft) !== JSON.stringify(settings) || thresholds !== settings.cert_expiry_days.join(', '))

  const refresh = useCallback(async (includeConfiguration = false) => {
    const id = ++refreshId.current
    setRefreshing(true)
    const errors: Record<string, string> = {}
    const get = async <T,>(resource: string, fn: () => Promise<T>, apply: (value: T) => void) => {
      try {
        const value = await fn()
        if (id === refreshId.current) apply(value)
      } catch (e) { errors[resource] = errorMessage(e) }
    }
    const tasks = [
      get('Scheduler status', monitoringStatus, setStatus),
      get('Incidents', monitoringIncidents, setIncidents),
      get('Maintenance windows', monitoringSilences, setSilences),
      get('Delivery history', monitoringDeliveries, setDeliveries),
    ]
    if (includeConfiguration) {
      tasks.push(get('Delivery channels', alertChannels, setChannels))
      tasks.push(get('Access permissions', whoami, setPrincipal))
      tasks.push(get('Automation settings', monitoringSettings, value => {
        setSettings(value)
        if (!draftLoaded.current) {
          setDraft(value); setThresholds(value.cert_expiry_days.join(', ')); draftLoaded.current = true
        }
      }))
    }
    await Promise.all(tasks)
    if (id !== refreshId.current) return
    setLoadErrors(previous => {
      const next = { ...previous }
      for (const key of ['Scheduler status', 'Incidents', 'Maintenance windows', 'Delivery history',
        ...(includeConfiguration ? ['Delivery channels', 'Access permissions', 'Automation settings'] : [])]) delete next[key]
      return { ...next, ...errors }
    })
    if (Object.keys(errors).length === 0) setRefreshedAt(new Date())
    setRefreshing(false)
  }, [])

  useEffect(() => {
    const initial = setTimeout(() => void refresh(true), 0)
    const poll = setInterval(() => {
      if (!document.hidden && !actionLock.current) void refresh()
    }, 15000)
    return () => { clearTimeout(initial); clearInterval(poll); refreshId.current += 1 }
  }, [refresh])

  const perform = async (action: string, fn: () => Promise<void>) => {
    if (actionLock.current) return
    actionLock.current = true
    setBusy(action); setError(null); setNotice(null)
    try { await fn() }
    catch (e) { setError(errorMessage(e)); requestAnimationFrame(() => errorBox.current?.focus()) }
    finally { actionLock.current = false; setBusy(null) }
  }
  const saveSettings = () => perform('settings', async () => {
    if (!draft) return
    const rawDays = thresholds.split(',').map(value => value.trim())
    if (rawDays.some(value => !/^\d+$/.test(value))) throw new Error('Certificate warning days must be whole numbers separated by commas.')
    const days = rawDays.map(Number)
    if (!days.length || days.length > 12 || days.some(day => day < 1 || day > 3650)) throw new Error('Enter 1–12 certificate warning thresholds, each between 1 and 3650 days.')
    const saved = await saveMonitoringSettings({ ...draft, cert_expiry_days: days })
    setSettings(saved); setDraft(saved); setThresholds(saved.cert_expiry_days.join(', '))
    setNotice(translate("Automation settings saved. The scheduler will use them on its next cycle."))
    await refresh()
  })
  const acknowledge = (incident: MonitoringIncident) => perform(`ack-${incident.id}`, async () => {
    const updated = await acknowledgeIncident(incident.id, !incident.acknowledged)
    setIncidents(previous => previous?.map(item => item.id === updated.id ? updated : item) ?? null)
    setNotice(updated.acknowledged ? translate("Incident acknowledged. Notifications are paused until cleared, a new occurrence or an escalation.") : translate("Acknowledgement removed."))
  })
  const addChannel = () => perform('channel', async () => {
    await addAlertChannel(name.trim(), type, url.trim(), minSev)
    setChannels(await alertChannels()); setName(''); setUrl(''); setNotice(translate("Delivery channel added."))
  })
  const removeChannel = (channel: AlertChannel) => perform(`channel-${channel.id}`, async () => {
    await removeAlertChannel(channel.id)
    setChannels(previous => previous?.filter(item => item.id !== channel.id) ?? null)
    setConfirmRemove(null); setNotice(`Removed channel ${channel.name}.`)
  })
  const addSilence = () => perform('silence', async () => {
    const start = new Date(startsAt), end = new Date(endsAt)
    if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime()) || end <= start) throw new Error('The maintenance end must be after its start.')
    await addMonitoringSilence({ name: silenceName.trim(), node_id: nodeId.trim() || null,
      kind: kind || null, starts_at: start.toISOString(), ends_at: end.toISOString() })
    setSilences(await monitoringSilences()); setSilenceName(''); setNotice(translate("Maintenance window added. Matching incident notifications will be suppressed during the window."))
  })
  const removeSilence = (silence: MonitoringSilence) => perform(`silence-${silence.id}`, async () => {
    await removeMonitoringSilence(silence.id)
    setSilences(previous => previous?.filter(item => item.id !== silence.id) ?? null)
    setConfirmRemove(null); setNotice(`Removed maintenance window ${silence.name}.`)
  })
  const evaluate = () => perform('evaluate', async () => {
    setDispatch(null)
    setAlerts(await alertsEvaluate(config, logs ?? '', { readCerts: readServerFiles && readCerts, certExpiryDays }))
    setEvaluatedAt(new Date())
  })
  const send = () => perform('send', async () => {
    const result = await alertsDispatch(config, logs ?? '', { readCerts: readServerFiles && readCerts, certExpiryDays })
    setDispatch(result); setAlerts(result.alerts); setEvaluatedAt(new Date())
  })
  const changeSetting = <K extends keyof MonitoringSettings,>(key: K, value: MonitoringSettings[K]) =>
    setDraft(previous => previous ? { ...previous, [key]: value } : previous)
  const visibleIncidents = incidents?.filter(incident => filter === 'all' || (filter === 'active' ? incident.status !== 'resolved' : incident.status === filter))
  const channelName = (id: string) => channels?.find(channel => channel.id === id)?.name ?? id
  const incidentTitle = (id: string) => incidents?.find(incident => incident.id === id)?.title ?? id
  const accessHint = !principal ? translate("Access permissions are being checked.") : canAdmin ? translate("Administrator access") : `${principal.role} access · ${canOperate ? translate("settings and channels require an administrator") : translate("read only")}`

  return <div className="alerts-panel monitoring-panel">
    <div className="monitoring-heading"><div><h2>{translate("Monitoring & notifications")}</h2><p>{translate("Certificate expiry, backend availability and delivery activity.")}</p></div><button onClick={() => void refresh()} disabled={refreshing || busy !== null}>{refreshing ? translate("Refreshing…") : translate("Refresh status")}</button></div>
    <div className="monitoring-summary" aria-label={translate("Monitoring status")}>
      <div><span>{translate("Scheduler")}</span><strong className={status?.running ? 'monitoring-good' : ''}>{status ? status.running ? translate("Running") : settings?.enabled ? translate("Waiting") : translate("Paused") : '—'}</strong><small>{translate("Last cycle")} {timestamp(status?.last_run)}</small></div>
      <div><span>{translate("Active incidents")}</span><strong>{status?.active_incidents ?? '—'}</strong><small>{translate("Confirmed conditions")}</small></div>
      <div><span>{translate("Delivery queue")}</span><strong>{status?.pending_deliveries ?? '—'}</strong><small>{translate("Pending notification attempts")}</small></div>
      <div><span>{translate("Email transport")}</span><strong>{status ? status.smtp_configured ? translate("Configured") : translate("Not configured") : '—'}</strong><small>{translate("SMTP credentials stay on the server")}</small></div>
    </div>
    {status?.last_error && <div className="monitoring-inline-error" role="alert"><strong>{translate("Scheduler reported a problem")}</strong><p>{status.last_error}</p></div>}
    {Object.keys(loadErrors).length > 0 && <div className="monitoring-inline-error" role="alert"><strong>{translate("Some monitoring data could not be refreshed")}</strong><ul>{Object.entries(loadErrors).map(([resource, message]) => <li key={resource}>{resource}: {message}</li>)}</ul><p>{translate("Existing values remain visible. Check your access key and server connection.")}</p><button onClick={() => void refresh(true)} disabled={refreshing}>{translate("Retry")}</button></div>}
    <div className="monitoring-meta"><span>{accessHint}</span><span>{refreshedAt ? `${translate("Last refreshed")} ${refreshedAt.toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' })}` : translate("Waiting for monitoring data")}</span></div>
    <nav className="monitoring-views" aria-label={translate("Monitoring views")}>{VIEWS.map(item => <button key={item} aria-current={view === item ? 'page' : undefined} onClick={() => { setView(item); setError(null); setNotice(null); setConfirmRemove(null) }}>{translate(item)}</button>)}</nav>
    {error && <div ref={errorBox} tabIndex={-1} className="monitoring-inline-error" role="alert"><strong>{translate("Could not complete this action")}</strong><p>{error}</p></div>}
    {notice && <p className="monitoring-notice" role="status">{notice}</p>}

    {view === 'Incidents' && <section aria-labelledby="incidents-heading">
      <div className="panel-section-head"><h2 id="incidents-heading">{translate("Incident timeline")}</h2><label className="monitoring-filter">{translate("Show")}<select value={filter} onChange={e => setFilter(e.target.value)}><option value="active">{translate("Active & pending")}</option><option value="firing">{translate("Firing")}</option><option value="pending">{translate("Pending confirmation")}</option><option value="resolved">{translate("Resolved")}</option><option value="all">{translate("All states")}</option></select></label></div>
      <p className="monitoring-description">{translate("A condition is confirmed after the configured delay. Acknowledgement pauses its notifications until cleared, a new occurrence or an escalation. Recovery remains tracked.")}</p>
      {incidents === null ? <p className="empty-block">{loadErrors.Incidents ? translate("Incident data is unavailable.") : translate("Loading incident timeline…")}</p> : visibleIncidents?.length === 0 ? <p className="empty-block">{translate("No incidents match this view.")} {settings?.enabled ? translate("New conditions will appear after the next monitoring cycle.") : translate("Background monitoring is paused. Enable it in Automation when your channels are ready.")}</p> : <div className="monitoring-incidents">{visibleIncidents?.map(incident => <article className="monitoring-incident" key={incident.id}><div className="monitoring-incident-meta"><span className={`monitoring-state is-${incident.status}`}>{incident.status === 'pending' ? translate("Pending confirmation") : incident.status === 'firing' ? translate("Firing") : translate("Resolved")}</span><span>{incident.kind}</span><time dateTime={incident.last_seen}>{timestamp(incident.last_seen)}</time></div><div className="monitoring-incident-title"><h3>{incident.title}</h3><span style={{ color: SEV_COLOR[incident.severity] ?? 'var(--muted)' }}>{incident.severity}</span></div><p>{incident.detail}</p><div className="monitoring-target">{incident.node_id && <span>{translate("Node")} {incident.node_id}</span>}<span>{incident.target}</span></div><div className="monitoring-incident-foot"><small>{translate("First observed")} {timestamp(incident.first_seen)}{incident.resolved_at ? ` · Recovered ${timestamp(incident.resolved_at)}` : ''}{incident.acknowledged ? ` · Acknowledged${incident.acknowledged_by ? ` by ${incident.acknowledged_by}` : ''}` : ''}</small>{incident.status === 'firing' && <button disabled={!canOperate || busy !== null} title={!canOperate ? translate("Operator access is required") : undefined} onClick={() => void acknowledge(incident)}>{busy === `ack-${incident.id}` ? translate("Saving…") : incident.acknowledged ? translate("Remove acknowledgement") : translate("Acknowledge")}</button>}</div></article>)}</div>}
      {incidents !== null && <p className="monitoring-footnote">{translate("Showing the latest")} {incidents.length} {translate("incident records (maximum 100). Missing telemetry does not prove recovery.")}</p>}
    </section>}

    {view === 'Channels' && <section aria-labelledby="channels-heading">
      <div className="panel-section-head"><h2 id="channels-heading">{translate("Delivery channels")}</h2><span>{channels === null ? translate("Loading…") : `${channels.length} configured`}</span></div>
      <p className="monitoring-description">{translate("Use SMTP email, Telegram, Slack or an HTTP webhook. Incident notifications and recovery messages use the configured channels.")}</p>
      {!status?.smtp_configured && <div className="capability-note"><div><strong>{translate("Email requires SMTP configuration")}</strong><p>{translate("Set HG_SMTP_HOST, HG_SMTP_FROM and the appropriate TLS credentials on the API server. The transport status above confirms configuration, not successful delivery.")}</p></div></div>}
      {channels === null ? <p className="empty-block">{loadErrors['Delivery channels'] ? translate("Delivery channels are unavailable.") : translate("Loading delivery channels…")}</p> : channels.length === 0 ? <div className="empty-block"><strong>{translate("No delivery channels yet")}</strong>{translate("Add recipients or a webhook before enabling notifications.")}</div> : channels.map(channel => <div key={channel.id} className="channel-card"><div><strong>{channel.name}</strong><small>{channel.url}</small></div><span>{channel.type} · {channel.min_severity}+</span>{confirmRemove === `channel-${channel.id}` ? <div className="monitoring-confirm"><span>{translate("Remove")} {channel.name}?</span><button className="warn" disabled={busy !== null} onClick={() => void removeChannel(channel)}>{translate("Remove")}</button><button disabled={busy !== null} onClick={() => setConfirmRemove(null)}>{translate("Cancel")}</button></div> : <button disabled={!canAdmin || busy !== null} onClick={() => setConfirmRemove(`channel-${channel.id}`)} aria-label={`Remove channel ${channel.name}`}>{translate("Remove")}</button>}</div>)}
      <form className="channel-form" onSubmit={e => { e.preventDefault(); void addChannel() }}>
        <label>{translate("Channel name")}<input required disabled={!canAdmin || busy !== null} placeholder={translate("Operations team")} value={name} onChange={e => setName(e.target.value)} maxLength={128} /></label>
        <label>{translate("Delivery method")}<select disabled={!canAdmin || busy !== null} value={type} onChange={e => { setType(e.target.value); setUrl('') }}><option value="email">{translate("SMTP email")}</option><option value="telegram">Telegram</option><option value="webhook">HTTP webhook</option><option value="slack">Slack</option></select></label>
        <label className="wide-field">{type === 'email' ? translate("Email recipients") : type === 'telegram' ? translate("Telegram chat ID (set HG_TELEGRAM_BOT_TOKEN on the API)") : translate("Webhook URL")}<input required disabled={!canAdmin || busy !== null} type={type === 'email' ? 'email' : type === 'telegram' ? 'text' : 'url'} multiple={type === 'email'} placeholder={type === 'email' ? translate("Comma-separated team email addresses") : type === 'telegram' ? '-100123456789 or @channel' : translate("Paste the channel webhook URL")} value={url} onChange={e => setUrl(e.target.value)} /></label>
        <label>{translate("Minimum severity")}<select disabled={!canAdmin || busy !== null} value={minSev} onChange={e => setMinSev(e.target.value)}><option value="critical">{translate("Critical only")}</option><option value="high">{translate("High and critical")}</option><option value="medium">{translate("Medium and above")}</option><option value="low">{translate("Low and above")}</option><option value="info">{translate("All severities")}</option></select></label>
        <button type="submit" disabled={!canAdmin || busy !== null || !name.trim() || !url.trim()}>{busy === 'channel' ? translate("Adding…") : translate("Add channel")}</button>
      </form>
      {!canAdmin && <p className="monitoring-footnote">{translate("An administrator can add and remove delivery channels.")}</p>}
    </section>}

    {view === 'Automation' && <section aria-labelledby="automation-heading">
      <div className="panel-section-head"><h2 id="automation-heading">{translate("Background monitoring")}</h2><span>{settingsDirty ? translate("Unsaved changes") : settings ? translate("Saved configuration") : translate("Loading…")}</span></div>
      <p className="monitoring-description">{translate("Monitoring runs on the API server even when this screen is closed. It reads cluster telemetry and the server config path below, rather than the editor working copy.")}</p>
      {draft ? <form className="monitoring-settings" onSubmit={e => { e.preventDefault(); void saveSettings() }}>
        <label className="monitoring-switch"><input type="checkbox" disabled={!canAdmin || busy !== null} checked={draft.enabled} onChange={e => changeSetting('enabled', e.target.checked)} /><span><strong>{translate("Enable background monitoring")}</strong><small>{translate("Persist incidents and queue notifications for eligible channels.")}</small></span></label>
        <div className="monitoring-fields">
          <label>{translate("Check interval")} <span>{translate("Seconds · 5–3600")}</span><input required type="number" min={5} max={3600} disabled={!canAdmin || busy !== null} value={draft.poll_interval_seconds} onChange={e => changeSetting('poll_interval_seconds', Number(e.target.value))} /></label>
          <label>{translate("Failure confirmation delay")} <span>{translate("Seconds · 0–86400")}</span><input required type="number" min={0} max={86400} disabled={!canAdmin || busy !== null} value={draft.failure_delay_seconds} onChange={e => changeSetting('failure_delay_seconds', Number(e.target.value))} /></label>
          <label>{translate("Recovery confirmation delay")} <span>{translate("Seconds · 0–86400")}</span><input required type="number" min={0} max={86400} disabled={!canAdmin || busy !== null} value={draft.recovery_delay_seconds} onChange={e => changeSetting('recovery_delay_seconds', Number(e.target.value))} /></label>
          <label>{translate("Reminder interval")} <span>{translate("Seconds · 60–604800")}</span><input required type="number" min={60} max={604800} disabled={!canAdmin || busy !== null} value={draft.repeat_interval_seconds} onChange={e => changeSetting('repeat_interval_seconds', Number(e.target.value))} /></label>
          <label className="monitoring-field-wide">{translate("Certificate warning days")} <span>{translate("Comma-separated thresholds before expiry")}</span><input id="monitoring-thresholds" required disabled={!canAdmin || busy !== null} value={thresholds} onChange={e => setThresholds(e.target.value)} aria-describedby="monitoring-threshold-hint" /><small id="monitoring-threshold-hint">{translate("Each threshold can trigger one event as expiry approaches, for example 30, 14, 7, 1.")}</small></label>
          <label className="monitoring-field-wide">{translate("API host configuration path")}<input required maxLength={1024} disabled={!canAdmin || busy !== null} value={draft.config_path} onChange={e => changeSetting('config_path', e.target.value)} /></label>
        </div>
        <label className="scan-toggle"><input type="checkbox" disabled={!canAdmin || busy !== null} checked={draft.read_local_certs} onChange={e => changeSetting('read_local_certs', e.target.checked)} />{translate("Read API host certificate files")}</label>
        <p className="monitoring-footnote">{translate("Remote certificate metadata comes from the host agent. Automatic certificate renewal is configured on each agent; enabling this scheduler only enables monitoring and notifications.")}</p>
        <div className="monitoring-form-footer"><span>{canAdmin ? translate("Changes apply after you save.") : translate("Administrator access is required to change automation.")}</span><button className="primary" type="submit" disabled={!canAdmin || busy !== null || !settingsDirty}>{busy === 'settings' ? translate("Saving…") : translate("Save automation settings")}</button></div>
      </form> : <p className="empty-block">{loadErrors['Automation settings'] ? translate("Automation settings are unavailable.") : translate("Loading automation settings…")}</p>}
    </section>}

    {view === 'Maintenance' && <section aria-labelledby="maintenance-heading">
      <div className="panel-section-head"><h2 id="maintenance-heading">{translate("Maintenance windows")}</h2><span>{silences?.length ?? '—'} {translate("windows")}</span></div>
      <p className="monitoring-description">{translate("Keep tracking incidents while suppressing matching notifications during planned work. Blank filters match all nodes or all incident kinds.")}</p>
      {silences === null ? <p className="empty-block">{loadErrors['Maintenance windows'] ? translate("Maintenance windows are unavailable.") : translate("Loading maintenance windows…")}</p> : silences.length === 0 ? <p className="empty-block">{translate("No maintenance windows are scheduled.")}</p> : <div className="monitoring-silences">{silences.map(silence => <article key={silence.id}><div><h3>{silence.name}</h3><p>{timestamp(silence.starts_at)} → {timestamp(silence.ends_at)}</p><small>{silence.node_id ? `Node ${silence.node_id}` : translate("All nodes")} · {silence.kind || translate('All incident kinds')} {translate("· by")} {silence.created_by}</small></div>{confirmRemove === `silence-${silence.id}` ? <div className="monitoring-confirm"><span>{translate("Resume matching notifications?")}</span><button className="warn" disabled={busy !== null} onClick={() => void removeSilence(silence)}>{translate("Remove window")}</button><button disabled={busy !== null} onClick={() => setConfirmRemove(null)}>{translate("Cancel")}</button></div> : <button disabled={!canOperate || busy !== null} onClick={() => setConfirmRemove(`silence-${silence.id}`)}>{translate("Remove")}</button>}</article>)}</div>}
      <form className="monitoring-settings" onSubmit={e => { e.preventDefault(); void addSilence() }}>
        <h3>{translate("Schedule a maintenance window")}</h3>
        <div className="monitoring-fields"><label className="monitoring-field-wide">{translate("Window name")}<input required maxLength={128} disabled={!canOperate || busy !== null} value={silenceName} onChange={e => setSilenceName(e.target.value)} placeholder={translate("Planned HAProxy maintenance")} /></label><label>{translate("Starts at")} <span>{translate("Your local time")}</span><input required type="datetime-local" disabled={!canOperate || busy !== null} value={startsAt} onChange={e => setStartsAt(e.target.value)} /></label><label>{translate("Ends at")} <span>{translate("Your local time")}</span><input required type="datetime-local" min={startsAt} disabled={!canOperate || busy !== null} value={endsAt} onChange={e => setEndsAt(e.target.value)} /></label><label>{translate("Node ID")} <span>{translate("Optional · blank for all nodes")}</span><input maxLength={64} disabled={!canOperate || busy !== null} value={nodeId} onChange={e => setNodeId(e.target.value)} /></label><label>{translate("Incident kind")} <span>{translate("Optional · blank for all kinds")}</span><input list="monitoring-kinds" maxLength={64} disabled={!canOperate || busy !== null} value={kind} onChange={e => setKind(e.target.value)} /><datalist id="monitoring-kinds">{[...new Set(incidents?.map(incident => incident.kind) ?? [])].map(item => <option key={item} value={item} />)}</datalist></label></div>
        <div className="monitoring-form-footer"><span>{canOperate ? translate("Times are stored with a timezone.") : translate("Operator access is required to manage maintenance.")}</span><button type="submit" disabled={!canOperate || busy !== null || !silenceName.trim()}>{busy === 'silence' ? translate("Scheduling…") : translate("Schedule window")}</button></div>
      </form>
    </section>}

    {view === 'Delivery history' && <section aria-labelledby="history-heading"><div className="panel-section-head"><h2 id="history-heading">{translate("Delivery history")}</h2><span>{translate("Latest")} {deliveries?.length ?? '—'} {translate("records")}</span></div><p className="monitoring-description">{translate("Each channel keeps its own delivery state. Pending attempts are retried by the server; successful channels do not need to resend.")}</p>{deliveries === null ? <p className="empty-block">{loadErrors['Delivery history'] ? translate("Delivery history is unavailable.") : translate("Loading delivery history…")}</p> : deliveries.length === 0 ? <p className="empty-block">{translate("No notifications have been queued yet.")}</p> : <div className="monitoring-deliveries">{deliveries.map(delivery => <article key={delivery.id}><div className="monitoring-delivery-head"><strong>{channelName(delivery.channel_id)}</strong><span className={`monitoring-state is-${delivery.status}`}>{delivery.status}</span></div><p>{incidentTitle(delivery.incident_id)}</p><div className="monitoring-delivery-meta"><span>{delivery.event}</span><span>{delivery.attempts} {translate("attempt(s)")}</span><time dateTime={delivery.sent_at ?? delivery.created_at}>{timestamp(delivery.sent_at ?? delivery.created_at)}</time></div>{delivery.status === 'pending' && <small>{translate("Next attempt")} {timestamp(delivery.next_attempt)}</small>}{delivery.last_error && <p className="monitoring-delivery-error">{delivery.last_error}</p>}</article>)}</div>}<p className="monitoring-footnote">{translate("The latest 100 records are shown. Configured SMTP is not a guarantee that mail reached the recipient’s inbox.")}</p></section>}

    {view === 'Manual evaluation' && <section aria-labelledby="manual-heading">
      <div className="section-intro"><div><h2 id="manual-heading">{translate("Evaluate a working configuration")}</h2><p>{translate("Check the current editor config and optional access logs without changing background monitoring settings.")}</p></div><span className="manual-badge">{translate("On demand")}</span></div>
      <div className="evaluation-settings"><label className="scan-toggle"><input type="checkbox" checked={readServerFiles && readCerts} disabled={!readServerFiles} onChange={e => setReadCerts(e.target.checked)} />{translate("Read certificate files on the API host")}</label><label className="expiry-threshold">{translate("Expiry warning")}<input aria-label={translate("Certificate expiry warning in days")} type="number" min={1} max={365} value={certExpiryDays} onChange={e => setCertExpiryDays(Math.max(1, Math.min(365, Number(e.target.value) || 1)))} />{translate("days")}</label><p>{translate("Expiry checks require readable certificate files on the API host. Remote host certificates are collected by the agent.")}</p></div>
      <div className="notification-actions"><button onClick={() => void evaluate()} disabled={busy !== null || !config.trim()}>{busy === 'evaluate' ? translate("Evaluating…") : translate("Evaluate alerts")}</button><button className="primary" onClick={() => void send()} disabled={!canOperate || busy !== null || !channels?.length || !config.trim()}>{busy === 'send' ? translate("Sending…") : translate("Evaluate & notify")}</button></div>
      {dispatch && <div className="dispatch-results" aria-live="polite">{dispatch.results.map(result => <p key={result.channel_id} className={result.ok ? 'ok' : 'fail'}><strong>{result.name}</strong> · {result.ok ? `${result.sent} alert(s) sent` : translate("Delivery failed")}<small>{result.message}</small></p>)}</div>}
      {alerts !== null && <section className="evaluated-alerts"><div className="panel-section-head"><h2>{translate("Evaluation results ·")} {alerts.length}</h2><span>{evaluatedAt?.toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' })}</span></div>{alerts.length === 0 ? <p className="empty-block">{translate("No alerts were found in this evaluation. This is a snapshot of the checked inputs.")}</p> : alerts.map((alert, i) => <div className="evaluated-alert" key={`${alert.title}-${i}`}><div><span style={{ color: SEV_COLOR[alert.severity] }}>{alert.severity}</span><span>{alert.source}</span></div><strong>{alert.title}</strong><p>{alert.detail}</p></div>)}</section>}
    </section>}
  </div>
}
