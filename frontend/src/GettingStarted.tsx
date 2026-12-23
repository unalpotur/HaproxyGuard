import { translate, language } from './i18n'
import { readCertificates, remainingTime, sortedCertificates } from './certificateExpiry'
import { useEffect, useRef, useState } from 'react'
import { clusterNodes, type ClusterNode } from './api'

export function GettingStarted({ currentKey, save, finish }: {
  currentKey: string
  save: (key: string) => void
  finish: (destination?: 'sample' | 'cluster' | 'dashboard', id?: string) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [step, setStep] = useState(1)
  const [key, setKey] = useState(currentKey)
  const [servers, setServers] = useState<ClusterNode[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    const el = dialog.current!
    el.showModal()
    return () => el.close()
  }, [])
  async function verify() {
    setBusy(true)
    setError('')
    try {
      const list = await clusterNodes(key.trim(), AbortSignal.timeout(10000))
      if (!dialog.current?.open) return
      setServers(list)
      save(key.trim())
      setStep(3)
    } catch {
      setError(translate("Could not read servers. Check your access key, permissions and API connection."))
    } finally { setBusy(false) }
  }
  return <dialog className="hg-setup" ref={dialog} aria-labelledby="setup-title" onCancel={() => finish()}>
    <small>{translate("HAProxy Guard · Step")} {step} {translate("of 3")}</small>
    <h2 id="setup-title">{translate(['Get started', 'Connect to the API', 'Choose a server'][step - 1])}</h2>
    {step === 1 && <>
      <p>{translate("Connect to monitor your servers, or explore routing with a working copy. No changes are deployed.")}</p>
      <button className="primary" onClick={() => setStep(2)}>{translate("Connect to servers")}</button>
      <button onClick={() => finish('sample')}>{translate("Explore the configuration editor")}</button>
    </>}
    {step === 2 && <form onSubmit={event => { event.preventDefault(); void verify() }}>
      <label>{translate("API access key")}<input type="password" autoComplete="off" value={key} disabled={busy} onChange={e => setKey(e.target.value)} /></label>
      <p>{translate("Use the key from your installation. It will be stored in this browser after verification. Leave blank only for anonymous development.")}</p>
      {error && <p role="alert">{error}</p>}
      <button className="primary" disabled={busy}>{busy ? translate("Checking…") : translate("Verify connection")}</button>
    </form>}
    {step === 3 && <>
      <p>{servers.length ? translate("Open a server to see its health and certificate dates.") : translate("Connected. Add your first HAProxy server using SSH in Cluster.")}</p>
      {servers.map(node => <button key={node.id} onClick={() => finish('dashboard', node.id)}>{node.name} · {translate(node.status)}</button>)}
      <button onClick={() => finish('cluster')}>{translate("Add a server")}</button>
    </>}
    <footer>{step > 1 && <button disabled={busy} onClick={() => setStep(step - 1)}>{translate("Back")}</button>}
      <button onClick={() => finish()}>{translate("Close setup")}</button></footer>
  </dialog>
}

export function Fleet({ nodes, updated, stale, select, add, inspect }: {
  nodes: ClusterNode[]
  updated: string
  stale: boolean
  select: (id: string) => void
  add: () => void
  inspect: (id: string) => void
}) {
  const online = nodes.filter(n => n.status === 'online').length
  const running = nodes.filter(n => n.status === 'online' && n.service_status === 'running').length
  const needsReview = nodes.length - running
  if (!updated) return <p role="status">{stale ? translate("Server data unavailable. Check your connection or open Setup.") : translate("Loading servers…")}</p>
  if (!nodes.length) return <div className="panel-empty"><h2>{stale ? translate("Server data unavailable") : translate("No servers connected")}</h2>
    {!stale && <button onClick={add}>{translate("Add a server")}</button>}</div>
  const expiring = nodes.flatMap(node => {
    if (node.status !== 'online' || node.metrics.certificate_inventory_error) return []
    const first = sortedCertificates(readCertificates(node.metrics.certificates))
      .find(cert => ['expired', 'critical', 'warning'].includes(cert.status))
    return first ? [{ node, first }] : []
  }).sort((a, b) => a.first.expiresAt! - b.first.expiresAt!)
  const urgent = expiring[0]
  return <section className="hg-fleet" aria-label={translate("Fleet status")}>
    <header><h2>{stale ? translate("Last known status") : needsReview ? translate("Review server health") : translate("All services running")}</h2>
      <small>{stale ? translate("Refresh failed ·") : ''}{translate("Last update")} {updated}</small></header>
    <div className="hg-totals">
      <div>{translate("Agents online")}<strong>{online} / {nodes.length}</strong></div>
      <div>{translate("HAProxy running")}<strong>{running}</strong></div>
      <div>{translate("Services to review")}<strong style={{color: needsReview ? 'var(--amber)' : undefined}}>{needsReview}</strong></div>
    </div>
    <div className="hg-meter" aria-hidden="true"><i style={{width: 100 * running / nodes.length + '%'}} /></div>
    {urgent && <button className="hg-expiry" onClick={() => inspect(urgent.node.id)}>
      <b>{urgent.first.status === 'expired' ? translate("Expired certificate") : translate("Certificate due soon")}</b>
      <span>{urgent.first.subject_cn || urgent.first.path} · {urgent.node.name}</span>
      <span>{remainingTime(urgent.first, language())} {translate("· View certificates →")}</span>
    </button>}
    {nodes.map(n => <button key={n.id} onClick={() => select(n.id)}>
      <b>{n.name}</b><span>{n.address}</span><span className={'server-state ' + n.status}>{translate(n.status)}</span>
      <span>HAProxy · {translate(n.status === 'online' ? n.service_status || 'unknown' : 'unavailable')}</span>
      <span>{translate("View →")}</span></button>)}
  </section>
}
