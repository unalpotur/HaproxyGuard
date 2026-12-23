import { translate, locale } from './i18n'
import { useEffect, useState } from 'react'
import { trafficHistory, type ClusterNode, type TrafficPoint } from './api'

type Metric = 'requests' | 'sessions'
const format = (at: number, days = false) => new Date(at * 1000).toLocaleString(locale(),
  days ? { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' } : { hour: '2-digit', minute: '2-digit' })

function History({ id, hours }: { id: string; hours: number }) {
  const [points, setPoints] = useState<TrafficPoint[] | null>(null)
  const [metric, setMetric] = useState<Metric>('requests')
  const [failed, setFailed] = useState(false)
  const [retry, setRetry] = useState(0)
  const [selected, setSelected] = useState<number>()
  const [end, setEnd] = useState(() => Math.floor(Date.now() / 1000))
  useEffect(() => {
    const controller = new AbortController()
    async function refresh() {
      try {
        const data = await trafficHistory(id, hours, AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]))
        if (controller.signal.aborted) return
        setPoints(data); setFailed(false); setEnd(Math.floor(Date.now() / 1000))
      } catch { if (!controller.signal.aborted) setFailed(true) }
    }
    void refresh()
    const timer = setInterval(refresh, 15000)
    return () => { controller.abort(); clearInterval(timer) }
  }, [id, hours, retry])
  const width = 760
  const span = hours * 3600
  const start = end - span
  const valid = (points ?? []).filter(p => p[metric] !== null)
  const peak = Math.max(0, ...valid.map(p => p[metric]!))
  const timeX = (t: number) => Math.max(2, Math.min(width - 2, (t - start) / span * width))
  const current = valid.find(p => p.at === selected) ?? valid.at(-1)
  const unit = metric === 'requests' ? 'req/s' : 'sessions'
  return <>
    <div className="hg-curve-tools">
      <select aria-label={translate("Traffic metric")} value={metric} onChange={e => setMetric(e.target.value as Metric)}>
        <option value="requests">{translate("Requests per second")}</option>
        <option value="sessions">{translate("Concurrent sessions")}</option>
      </select>
      {current && <span aria-live="polite">{format(current.at, hours > 1)} · <b>{current[metric]} {unit}</b> {translate("· Peak")} {peak}</span>}
    </div>
    {failed && <p role="alert">{translate("Refresh failed.")} {points && translate('Showing previous samples.')} <button onClick={() => setRetry(n => n + 1)}>{translate("Retry")}</button></p>}
    {!points && !failed && <p role="status">{translate("Loading history…")}</p>}
    {points && !current && <p>{translate("No samples for this period. Check the HAProxy stats socket.")}</p>}
    {current && <>
      <svg className="hg-curve" viewBox="0 0 760 128" preserveAspectRatio="none" role="img"
        aria-label={`Observed peaks, maximum ${peak} ${unit}`}
        onPointerMove={e => {
          const box = e.currentTarget.getBoundingClientRect()
          const at = start + span * (e.clientX - box.left) / box.width
          setSelected(valid.reduce((a, b) => Math.abs(a.at - at) < Math.abs(b.at - at) ? a : b).at)
        }} onPointerLeave={() => setSelected(undefined)}>
        {[6, 46, 86, 126].map(y => <line key={y} x1="0" x2={width} y1={y} y2={y} stroke="var(--border)" />)}
        {valid.map(p => {
          const height = peak ? 118 * p[metric]! / peak : 0
          return <line key={p.at} x1={timeX(p.at)} x2={timeX(p.at)} y1={126} y2={124-height}
            stroke={p.at === current.at ? '#a1eed6' : '#77aeea'} strokeWidth={hours === 1 ? 7 : 3} />
        })}
      </svg>
      <div className="hg-axis"><span>{format(start, hours > 1)}</span><span>{format(end, hours > 1)}</span></div>
      <details><summary>{translate("Observed peaks ·")} {hours === 1 ? '1 minute' : hours === 24 ? '10 minutes' : '1 hour'} {translate("per bar")}</summary>
        <div className="hg-samples">{valid.slice().reverse().map(p => <div key={p.at}>{format(p.at, true)} · {p[metric]} {unit}</div>)}</div>
      </details>
    </>}
  </>
}

export default function Operations({ node }: { node: ClusterNode }) {
  const [hours, setHours] = useState(1)
  const host = node.metrics.host as Record<string, number> | undefined
  const backup = node.metrics.backup as { at?: number; count?: number; error?: string } | undefined
  return <section className="dash-card hg-operations">
    <div className="dash-card-head"><h4>{translate("Host resources")}</h4><small>{node.status !== 'online' ? translate("Last reported · offline") : host ? translate("Agent telemetry") : translate("Requires agent 2.7 or later")}</small></div>
    <div className="hg-resources">
      {['cpu', 'ram', 'disk'].map(k => {
        const v = host?.[k]
        return <div key={k}><span>{k === 'disk' ? 'Disk /' : k.toUpperCase()}</span>
          <strong>{v == null ? '—' : v.toFixed(1) + '%'}</strong>
          {v != null && <meter aria-label={k + ' usage'} min={0} max={100} value={v} low={75} high={90} optimum={0} />}
          {k === 'disk' && host?.free_bytes != null && <small>{(host.free_bytes/2**30).toFixed(1)} {translate("GiB free")}</small>}
        </div>
      })}
    </div>
    <p className="hg-backups">{translate("Local config backups ·")} {backup?.error || (backup?.at ? `${backup.count} ${translate("saved · Latest")} ${format(backup.at, true)}` : translate("No report"))}</p>
    <div className="dash-card-head"><h4>{translate("Traffic history")}</h4>
      <div className="hg-range">{[1, 24, 168].map(h => <button key={h} aria-pressed={h === hours} onClick={() => setHours(h)}>{h === 168 ? translate('7d') : h + translate('h')}</button>)}</div>
    </div>
    <History key={node.id + '-' + hours} id={node.id} hours={hours} />
  </section>
}
