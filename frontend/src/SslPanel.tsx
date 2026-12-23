import { translate } from './i18n'
import { useEffect, useRef, useState } from 'react'
import {
  scanSsl, analyzeCert, readNodeAction,
  type SslReport, type CertificateInfo, type CipherAssessment, type ClusterNode, type NodeCert,
} from './api'

const EXPIRY_COLOR: Record<string, string> = {
  expired: '#dc2626', critical: '#ea580c', warning: '#ca8a04', ok: '#16a34a',
}
const GRADE_COLOR: Record<string, string> = {
  A: '#16a34a', B: '#ca8a04', C: '#ea580c', F: '#dc2626',
}

function CertCard({ c }: { c: CertificateInfo }) {
  return (
    <div className="cert-card" style={{ borderLeftColor: EXPIRY_COLOR[c.expiry_status] }}>
      <div className="cert-head">
        <strong>{c.subject_cn || '(no CN)'}</strong>
        <span className="badge" style={{ background: EXPIRY_COLOR[c.expiry_status] }}>
          {c.expiry_status} · {c.days_remaining}d
        </span>
      </div>
      <small>{translate("issuer:")} {c.issuer_cn || '—'} · {c.key_type}{c.key_bits ? ` ${c.key_bits}` : ''} · {c.signature_algorithm}</small>
      {c.sans.length > 0 && <small>SAN: {c.sans.join(', ')}</small>}
      <small>{translate("valid until")} {new Date(c.not_after).toUTCString()}</small>
      {c.issues.map((i, k) => <p key={k} className="cert-issue">⚠ {i}</p>)}
    </div>
  )
}

function CipherRow({ a }: { a: CipherAssessment }) {
  return (
    <div className="cipher-row">
      <span className="grade" style={{ background: GRADE_COLOR[a.grade] }}>{a.grade}</span>
      <div>
        <strong>{a.section} · {a.bind}</strong>
        <small>{translate("min:")} {a.min_version ?? '—'} {translate("· ciphers:")} {a.ciphers ?? 'default'}</small>
        {a.issues.map((i, k) => <p key={k} className="cert-issue">⚠ {i}</p>)}
      </div>
    </div>
  )
}

export default function SslPanel({ config, node, scopeLabel, readServerFiles = false, onManageCertificates }: {
  config: string; node?: ClusterNode; scopeLabel: string; readServerFiles?: boolean; onManageCertificates?: () => void
}) {
  const [report, setReport] = useState<SslReport | null>(null)
  const [pem, setPem] = useState('')
  const [pemCerts, setPemCerts] = useState<CertificateInfo[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [serverCerts, setServerCerts] = useState<NodeCert[] | null>(null)
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [])
  const inventory = node?.metrics.certificates
  const certificates = serverCerts ?? (Array.isArray(inventory) ? inventory as NodeCert[] : null)

  const run = async (fn: () => Promise<void>) => {
    setBusy(true); setError(null)
    try { await fn() } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }

  const refreshCertificates = async () => {
    if (!node) return
    const controller = new AbortController()
    pending.current?.abort(); pending.current = controller
    const certs = JSON.parse(await readNodeAction(node.id, 'cert-list', controller.signal)) as NodeCert[]
    if (!Array.isArray(certs)) throw new Error('Server returned an invalid certificate inventory')
    setServerCerts(certs)
  }
  const scan = () => run(async () => {
    setReport(await scanSsl(config, readServerFiles))
    if (node) await refreshCertificates()
  })
  const checkPem = () => run(async () => setPemCerts(await analyzeCert(pem)))

  return (
    <div className="ssl-panel">
      <div className="section-intro"><div><h2>{translate("Certificates ·")} {scopeLabel}</h2><p>{node ? translate("Certificate metadata comes from this server’s agent. TLS grades use its current working configuration.") : readServerFiles ? translate("Inspect certificate files on the control plane host and its working configuration.") : translate("Inspect the working configuration or paste a PEM. Select a server for its certificate inventory.")}</p></div></div>
      {onManageCertificates && <div className="capability-note"><div><strong>{translate("Manage")} {scopeLabel} {translate("certificates")}</strong><p>{translate("Request or renew certificates on this server from its Cluster certificate panel.")}</p><button onClick={onManageCertificates}>{translate("Manage host certificates →")}</button></div></div>}
      <div className="ssl-actions">
        <button onClick={scan} disabled={busy || !config.trim() || (node && node.status !== 'online')}>{busy ? translate("Reading certificates…") : translate("Scan config certificates")}</button>
        {node && <button onClick={() => run(refreshCertificates)} disabled={busy || node.status !== 'online'}>{translate("Refresh server certificates")}</button>}
      </div>
      {error && <p className="error">{error}</p>}
      {node && <section aria-label={translate("Selected server certificates")}>
        <h3>{node.name} {translate("· certificate inventory")}</h3>
        {typeof node.metrics.certificate_inventory_error === 'string' && <p className="cert-issue">{node.metrics.certificate_inventory_error}</p>}
        {node.status !== 'online' && <p className="cert-issue">{translate("Agent unavailable. Showing last reported inventory.")}</p>}
        {certificates === null ? <p className="empty">{translate("No certificate inventory received. Refresh server certificates to read it from this agent.")}</p>
          : certificates.length === 0 ? <p className="empty">{translate("No certificates reported by this server.")}</p>
          : certificates.map((cert, i) => <div className="cert-card" key={`${cert.path}-${i}`}>
            <div className="cert-head"><strong>{cert.subject_cn || '(no CN)'}</strong><span>{cert.days_remaining == null ? translate("Expiry unavailable") : `${cert.days_remaining} days remaining`}</span></div>
            <code>{cert.path}</code><small>{translate("Issuer:")} {cert.issuer_cn || '—'}</small><small>{translate("Valid until:")} {cert.not_after || '—'}</small>
            {cert.sans?.length > 0 && <small>SAN: {cert.sans.join(', ')}</small>}
          </div>)}
      </section>}

      {report && (
        <>
          <div className="summary">
            {Object.entries(report.summary).filter(([, n]) => n > 0).map(([k, n]) => (
              <span key={k} className="badge"
                    style={{ background: EXPIRY_COLOR[k] ?? '#475569' }}>{k}: {n}</span>
            ))}
          </div>
          {report.alerts.length > 0 && (
            <ul className="ssl-alerts">{report.alerts.map((a, i) => <li key={i}>{a}</li>)}</ul>
          )}

          <h4>{translate("Cipher / TLS grades")}</h4>
          {report.ciphers.length === 0 && <p className="empty">{translate("No SSL binds.")}</p>}
          {report.ciphers.map((a, i) => <CipherRow key={i} a={a} />)}

          <h4>{translate("Certificate references in working configuration")}</h4>
          {report.references.length === 0 && <p className="empty">{translate("No certificate references.")}</p>}
          {!readServerFiles && report.references.map((ref, i) => <p key={`${ref.path}-${i}`}><code>{ref.path}</code> <small>{ref.kind} · {ref.section}</small></p>)}
          {report.certificates.map((e, i) => (
            <div key={i} className="cert-entry">
              <code>{e.reference.path}</code> <em>({e.reference.kind} · {e.reference.section})</em>
              {!e.readable && e.error && <p className="cert-issue">⚠ {e.error}</p>}
              {e.certificates.map((c, k) => <CertCard key={k} c={c} />)}
            </div>
          ))}
        </>
      )}

      <h4>{translate("Inspect a PEM")}</h4>
      <textarea className="pem-input" value={pem} spellCheck={false}
                onChange={(e) => setPem(e.target.value)}
                placeholder={translate("Paste a certificate (PEM) to inspect expiry & key…")} />
      <button onClick={checkPem} disabled={busy || !pem.trim()}>{translate("Inspect certificate")}</button>
      {pemCerts && pemCerts.map((c, i) => <CertCard key={i} c={c} />)}
    </div>
  )
}
