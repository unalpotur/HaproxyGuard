import { translate, language, locale } from './i18n'
import { useState } from 'react'
import type { ClusterNode } from './api'
import type { CertificateInventory } from './useCertificateInventory'
import {
  EXPIRY_LABELS, expiryDate, matchesCertificate, remainingTime, sortedCertificates,
  type CertificateFilter, type ExpiryCertificate,
} from './certificateExpiry'

const FILTERS: { value: CertificateFilter; label: string }[] = [
  { value: 'all', label: 'All certificates' }, { value: 'expired', label: 'Expired' },
  { value: 'critical', label: 'Due within 7 days' }, { value: 'warning', label: 'Due in 8–30 days' }, { value: 'soon', label: 'Due within 30 days' },
  { value: 'valid', label: 'Valid beyond 30 days' }, { value: 'unknown', label: 'Expiry unavailable' },
]

function inventoryTime(at: number | null): string {
  return at === null ? translate("No completed inventory read") : `${translate("Last read")} ${new Date(at * 1000).toLocaleString(locale())}`
}

function ExpiryStatus({ cert }: { cert: ExpiryCertificate }) {
  return <span className={`expiry-status expiry-${cert.status}`}><span aria-hidden="true" />{translate(EXPIRY_LABELS[cert.status])}</span>
}

export function CertificateExpirySummary({ node, inventory, onView }: {
  node: ClusterNode; inventory: CertificateInventory; onView: (filter: CertificateFilter) => void
}) {
  const certs = sortedCertificates(inventory.certificates ?? [])
  const count = (status: string) => certs.filter(cert => cert.status === status).length
  const available = inventory.certificates !== null
  const next = certs.find(cert => cert.status !== 'expired' && cert.expiresAt !== null)
  return <section className="dash-card expiry-overview" aria-label={translate("Certificate expiry summary")}>
    <div className="dash-card-head"><div><h4>{translate("Certificate expiry")}</h4><small>{node.name} · {available ? `${certs.length} certificates` : translate("Inventory not received")}</small></div>
      <button className="ghost" onClick={() => onView('all')}>{translate("View expiry dates →")}</button>
    </div>
    {inventory.error && <p className="expiry-notice" role="status">{translate("Could not read complete inventory:")} {inventory.error}</p>}
    {inventory.stale && available && <p className="expiry-notice">{node.status !== 'online' ? translate("Agent unavailable.") : translate("Inventory is not current.")} {translate("Dates below use the last reported inventory.")}</p>}
    {available && certs.length > 0 ? <>
      <div className="expiry-totals">
        <button onClick={() => onView('expired')}><span>{translate("Expired")}</span><strong className={count('expired') ? 'expiry-negative' : ''}>{count('expired')}</strong></button>
        <button onClick={() => onView('critical')}><span>{translate("Due within 7 days")}</span><strong className={count('critical') ? 'expiry-negative' : ''}>{count('critical')}</strong></button>
        <button onClick={() => onView('warning')}><span>{translate("Due in 8–30 days")}</span><strong className={count('warning') ? 'expiry-caution' : ''}>{count('warning')}</strong></button>
      </div>
      <div className="expiry-next"><span>{translate("Next expiry")}</span>{next
        ? <strong>{next.subject_cn || next.path} · {expiryDate(next, language())} <small>({remainingTime(next, language())})</small></strong>
        : <strong>{translate("No upcoming expiry date available")}</strong>}
      </div>
      {count('unknown') > 0 && <p className="expiry-notice">{count('unknown')} {translate("certificate(s) have no usable expiry date.")}</p>}
    </> : <p className="expiry-empty">{inventory.refreshing ? translate("Reading certificate dates from this server…") : available ? translate("No certificates reported for this server.") : translate("Open expiry dates to inspect this server’s certificate inventory.")}</p>}
    <div className="expiry-freshness"><small>{inventoryTime(inventory.refreshedAt)}</small><button onClick={() => void inventory.refresh()} disabled={inventory.refreshing || node.status !== 'online'}>{inventory.refreshing ? translate("Reading…") : translate("Refresh certificates")}</button></div>
  </section>
}

export default function CertificateExpiryPanel({ node, inventory, filter, onFilterChange }: {
  node?: ClusterNode; inventory: CertificateInventory; filter: CertificateFilter; onFilterChange: (value: CertificateFilter) => void
}) {
  const [search, setSearch] = useState('')
  if (!node) return <div className="panel-empty"><h2>{translate("Select a HAProxy server")}</h2><p>{translate("Choose a registered edge above to view its certificate expiry dates. For the control plane, select its registered agent.")}</p></div>
  const certs = sortedCertificates(inventory.certificates ?? [])
  const visible = certs.filter(cert => matchesCertificate(cert, filter, search))
  const available = inventory.certificates !== null
  const expired = certs.filter(cert => cert.status === 'expired').length
  const dueSoon = certs.filter(cert => cert.status === 'critical' || cert.status === 'warning').length
  return <div className="expiry-page">
    <div className="expiry-page-heading"><div><h2>{node.name} {translate("· certificate dates")}</h2><p>{available ? `${certs.length} certificates · ${expired} expired · ${dueSoon} due within 30 days` : translate("Certificate inventory not received yet.")}</p></div>
      <button onClick={() => void inventory.refresh()} disabled={inventory.refreshing || node.status !== 'online'}>{inventory.refreshing ? translate("Reading certificates…") : translate("Refresh certificates")}</button>
    </div>
    <div className="expiry-freshness"><small>{inventoryTime(inventory.refreshedAt)}</small><small>{translate("Refreshes every 5 minutes while this view is open.")}</small></div>
    {inventory.error && <p className="expiry-notice" role="alert">{translate("Inventory read failed:")} {inventory.error} {available ? translate("Previously reported certificates remain visible.") : translate("Retry when the agent is available.")}</p>}
    {inventory.stale && available && <p className="expiry-notice">{node.status !== 'online' ? translate("Agent unavailable.") : translate("Inventory is older than 15 minutes or its read time is unknown.")} {translate("Showing the last reported inventory; recent certificate replacements may not appear.")}</p>}
    {!available && !inventory.refreshing && node.status !== 'online' && <p className="expiry-notice">{translate("Connect this server’s agent to read its certificate dates.")}</p>}
    <div className="expiry-filters">
      <div><label htmlFor="expiry-search">{translate("Find a certificate")}</label><input id="expiry-search" type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder={translate("Domain, SAN, issuer or file path")} /></div>
      <div><label htmlFor="expiry-filter">{translate("Expiry status")}</label><select id="expiry-filter" value={filter} onChange={e => onFilterChange(e.target.value as CertificateFilter)}>{FILTERS.map(option => <option key={option.value} value={option.value}>{translate(option.label)}</option>)}</select></div>
    </div>
    <p className="expiry-result-count" role="status">{visible.length} {translate("of")} {certs.length} {translate("certificates · nearest expiry first")}</p>
    {!available && inventory.refreshing ? <p className="expiry-empty" role="status">{translate("Reading certificate dates from")} {node.name}…</p>
      : visible.length === 0 ? <div className="expiry-empty"><strong>{certs.length ? translate("No matching certificates") : available ? translate("No certificates reported for this server") : translate("No certificate inventory available")}</strong><p>{certs.length ? translate("Change the search or expiry filter to see other certificates.") : available ? translate("This server’s last inventory contains no certificates.") : translate("Use Refresh certificates to read the list from this server’s agent.")}</p></div>
      : <div className="expiry-table-wrap" role="region" aria-label={translate("Certificate expiry dates")} tabIndex={0}><table className="expiry-table">
        <caption>{translate("Certificate expiry dates for")} {node.name}{translate(". Full timestamps use your browser’s time zone; date-only values are shown as supplied.")}</caption>
        <thead><tr><th scope="col">{translate("Certificate / domains")}</th><th scope="col">{translate("Expires on")}</th><th scope="col">{translate("Time remaining")}</th><th scope="col">{translate("Status")}</th><th scope="col">{translate("Issuer")}</th></tr></thead>
        <tbody>{visible.map((cert, i) => <tr key={`${cert.path}-${cert.not_after}-${i}`}>
          <td><strong>{cert.subject_cn || '(no common name)'}</strong>{cert.sans.length > 0 && <span>{cert.sans.join(', ')}</span>}<code>{cert.path || 'Path unavailable'}</code></td>
          <td><time dateTime={cert.not_after || undefined}>{expiryDate(cert, language())}</time></td>
          <td className={cert.status === 'expired' || cert.status === 'critical' ? 'expiry-negative' : cert.status === 'warning' ? 'expiry-caution' : ''}>{remainingTime(cert, language())}</td>
          <td><ExpiryStatus cert={cert} /></td><td>{cert.issuer_cn || 'Unknown issuer'}</td>
        </tr>)}</tbody>
      </table></div>}
  </div>
}
