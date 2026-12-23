import { translate, locale } from './i18n'
import { useEffect, useRef, useState } from 'react'
import { backendStates, saveBackendPolicy, whoami, type BackendMode, type BackendState, type ClusterNode } from './api'

const labels = { down: 'Down', degraded: 'Degraded', maintenance: 'Maintenance', ignored: 'Ignored', healthy: 'Healthy', unknown: 'Unknown' }
const statuses = Object.keys(labels) as (keyof typeof labels)[]
const stateOf = (row: BackendState) => row.mode === 'normal' ? row.status : row.mode
const when = (value: string) => new Date(value).toLocaleString(locale(), { dateStyle: 'medium', timeStyle: 'short' })
const expiry = (value: string) => !value ? null : value.includes('T') ? value : new Date(Date.now() + Number(value) * 60000).toISOString()

function Duration({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return <label>{translate(label)}<select value={value} onChange={e => onChange(e.target.value)}>
    {value.includes('T') && <option value={value}>{translate("Keep until")} {when(value)}</option>}
    <option value="15">{translate("15 minutes")}</option><option value="60">{translate("1 hour")}</option>
    <option value="240">{translate("4 hours")}</option><option value="1440">{translate("24 hours")}</option>
    <option value="">{translate("Until changed")}</option>
  </select></label>
}

function EditPolicy({ node, row, close, saved }: { node: ClusterNode; row: BackendState; close: () => void; saved: (data: BackendState[]) => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const [mode, setMode] = useState(row.mode)
  const [muted, setMuted] = useState(row.muted)
  const [duration, setDuration] = useState(row.until ?? (row.mode === 'maintenance' ? '' : '60'))
  const [muteDuration, setMuteDuration] = useState(row.mute_until ?? (row.muted ? '' : '60'))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const element = ref.current!
    element.showModal()
    return () => element.close()
  }, [])
  async function submit() {
    setBusy(true)
    try {
      saved(await saveBackendPolicy(node.id, { pool: row.name, mode, muted: mode !== 'ignored' && muted,
        until: mode === 'maintenance' ? expiry(duration) : null, mute_until: mode !== 'ignored' && muted ? expiry(muteDuration) : null }))
    } catch (e) {
      setError(e instanceof Error ? e.message : translate("Could not save monitoring preferences."))
      setBusy(false)
    }
  }
  return <dialog ref={ref} className="hg-setup hg-policy" aria-labelledby="policy-title" onCancel={e => busy ? e.preventDefault() : close()}>
    <small>{node.name} {translate("· Backend monitoring")}</small><h2 id="policy-title">{row.name}</h2>
    <form onSubmit={e => { e.preventDefault(); void submit() }}>
      <label>{translate("Monitoring mode")}<select value={mode} disabled={busy} onChange={e => setMode(e.target.value as BackendMode)}>
        <option value="normal">{translate("Monitor normally")}</option><option value="maintenance">{translate("Maintenance")}</option><option value="ignored">{translate("Ignore backend")}</option>
      </select></label>
      {mode === 'maintenance' && <Duration label="Maintenance duration" value={duration} onChange={setDuration} />}
      <p>{mode === 'maintenance' ? translate("Availability alerts pause. New traffic to a down pool still triggers a warning.") :
        mode === 'ignored' ? translate("Exclude this pool from active alarms and notifications, including traffic warnings.") :
        translate("Monitor availability, member failures and traffic to an unavailable pool.")}</p>
      {mode !== 'ignored' && <>
        <label className="hg-check"><input type="checkbox" checked={muted} disabled={busy} onChange={e => setMuted(e.target.checked)} />{translate("Mute notifications")}</label>
        {muted && <Duration label="Mute duration" value={muteDuration} onChange={setMuteDuration} />}
      </>}
      <p>{translate("Only monitoring changes. HAProxy continues routing traffic.")}</p>
      {error && <p role="alert">{error}</p>}
      <footer><button type="button" disabled={busy} onClick={close}>{translate("Cancel")}</button>
        <button className="primary" disabled={busy}>{busy ? translate("Saving…") : translate("Save settings")}</button></footer>
    </form>
  </dialog>
}

export default function BackendHealth({ node }: { node: ClusterNode }) {
  const [data, setData] = useState<BackendState[]>()
  const [edit, setEdit] = useState<BackendState>()
  const [filter, setFilter] = useState('all')
  const [search, setSearch] = useState('')
  const [canEdit, setCanEdit] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    void whoami().then(p => { if (!signal.aborted) setCanEdit(p.role !== 'viewer') }).catch(() => setCanEdit(false))
    async function load() {
      try {
        const result = await backendStates(node.id, AbortSignal.any([signal, AbortSignal.timeout(8000)]))
        if (!signal.aborted) { setData(result); setFailed(false) }
      } catch { if (!signal.aborted) setFailed(true) }
    }
    void load()
    const timer = setInterval(load, 10000)
    return () => { controller.abort(); clearInterval(timer) }
  }, [node.id, refresh])
  const rows = (data ?? []).filter(r => (filter === 'all' || stateOf(r) === filter) && r.name.toLowerCase().includes(search.toLowerCase()))
    .sort((a,b) => statuses.indexOf(stateOf(a)) - statuses.indexOf(stateOf(b)) || a.name.localeCompare(b.name))
  return <section className="dash-card hg-backends">
    <div className="dash-card-head"><h4>{translate("Backend health")}</h4><small>{node.name} · {data?.length ?? '—'} {translate("pools")}</small></div>
    {failed ? <p role="alert">{translate("Refresh failed. Previous data may be stale.")} <button onClick={() => setRefresh(x => x+1)}>{translate("Retry")}</button></p> :
      !data ? <p>{translate("Loading backend status…")}</p> : !data.length && <p>{translate("No backend statistics received.")}</p>}
    {!!data?.length && <>
      <div className="hg-filters"><button aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>{translate("All")}</button>
        {statuses.map(key => {
          const count = data.filter(r => stateOf(r) === key).length
          return count || filter === key ? <button key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}>{translate(labels[key])} · {count}</button> : null
        })}
        <input type="search" aria-label={translate("Find backend")} placeholder={translate("Find backend")} value={search} onChange={e => setSearch(e.target.value)} />
      </div>
      {!rows.length && <p>{translate("No matching backends.")}</p>}
      {rows.slice(0, expanded ? rows.length : 6).map(row => <div className="hg-pool" key={row.name}>
        <div><strong>{row.name}</strong><small>{row.down.length ? translate('Down: ') + row.down.join(', ') : row.members + translate(' members')}</small></div>
        <div><b className={'hg-state ' + stateOf(row)}>{translate(labels[stateOf(row)])}</b>
          {row.mode !== 'normal' && <small>{translate("Reported:")} {translate(labels[row.status])}{row.until && translate(' · Until ') + when(row.until)}</small>}
          {row.muted && <small>{translate("Muted")}{row.mute_until && ' until ' + when(row.mute_until)}</small>}
          {row.traffic && row.mode !== 'ignored' && <small className="hg-state down">{translate("Traffic detected while down · last 5 min")}</small>}
        </div>
        {canEdit && <button aria-label={translate('Manage') + ' ' + row.name} onClick={() => setEdit(row)}>{translate("Manage")}</button>}
      </div>)}
      {rows.length > 6 && <button onClick={() => setExpanded(!expanded)}>{expanded ? translate("Show fewer") : translate('Show all ') + rows.length}</button>}
    </>}
    {edit && <EditPolicy row={edit} node={node} close={() => setEdit(undefined)} saved={result => {
      setData(result); setEdit(undefined); setFilter('all'); setRefresh(x => x+1)
    }} />}
  </section>
}
