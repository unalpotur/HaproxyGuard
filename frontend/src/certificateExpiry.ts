import type { NodeCert } from './api'

export type ExpiryStatus = 'expired' | 'critical' | 'warning' | 'valid' | 'unknown'
export type CertificateFilter = 'all' | 'expired' | 'critical' | 'warning' | 'soon' | 'valid' | 'unknown'
export type ExpiryCertificate = NodeCert & {
  expiresAt: number | null; daysLeft: number | null; status: ExpiryStatus; dateOnly: boolean
}
const DAY = 86_400_000

export const EXPIRY_LABELS: Record<ExpiryStatus, string> = {
  expired: 'Expired', critical: 'Due within 7 days', warning: 'Due in 8–30 days', valid: 'Valid', unknown: 'Expiry unavailable',
}

export function readCertificates(value: unknown): NodeCert[] {
  if (!Array.isArray(value)) return []
  return value.filter((item): item is Record<string, unknown> => item !== null && typeof item === 'object')
    .map(item => ({
      path: typeof item.path === 'string' ? item.path : '',
      subject_cn: typeof item.subject_cn === 'string' ? item.subject_cn : '',
      issuer_cn: typeof item.issuer_cn === 'string' ? item.issuer_cn : '',
      not_after: typeof item.not_after_full === 'string' ? item.not_after_full : typeof item.not_after === 'string' ? item.not_after : '',
      days_remaining: typeof item.days_remaining === 'number' ? item.days_remaining : null,
      sans: Array.isArray(item.sans) ? item.sans.filter((s): s is string => typeof s === 'string') : [],
    }))
}

export function certificateExpiry(cert: NodeCert, now = Date.now()): ExpiryCertificate {
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(cert.not_after)
  const parsed = Date.parse(cert.not_after)
  if (!Number.isFinite(parsed)) return { ...cert, expiresAt: null, daysLeft: null, status: 'unknown', dateOnly }
  const expiresAt = dateOnly ? parsed + DAY - 1 : parsed
  const remaining = expiresAt - now
  const today = new Date(now).toISOString().slice(0, 10)
  const daysLeft = dateOnly ? Math.round((parsed - Date.parse(today)) / DAY) : Math.ceil(remaining / DAY)
  const status: ExpiryStatus = remaining <= 0 ? 'expired'
    : (dateOnly ? daysLeft <= 7 : remaining <= 7 * DAY) ? 'critical'
    : (dateOnly ? daysLeft <= 30 : remaining <= 30 * DAY) ? 'warning' : 'valid'
  return { ...cert, expiresAt, daysLeft, status, dateOnly }
}

export function expiryDate(cert: ExpiryCertificate, lang = 'en'): string {
  if (cert.expiresAt === null) return lang === 'tr' ? 'Veri yok' : 'Unavailable'
  return new Intl.DateTimeFormat(lang === 'tr' ? 'tr-TR' : 'en-GB', cert.dateOnly
    ? { dateStyle: 'medium', timeZone: 'UTC' }
    : { dateStyle: 'medium', timeStyle: 'short' }).format(cert.expiresAt)
}

export function remainingTime(cert: ExpiryCertificate, lang = 'en'): string {
  if (lang === 'tr') {
    if (cert.daysLeft === null) return 'Bilinmiyor'
    if (cert.status === 'expired') return cert.daysLeft === 0 ? 'Son 24 saatte doldu' : Math.abs(cert.daysLeft) + ' gün önce doldu'
    return cert.daysLeft === 0 ? 'Bugün doluyor' : cert.daysLeft + ' gün kaldı'
  }
  if (cert.daysLeft === null) return 'Unknown'
  if (cert.status === 'expired') {
    const days = Math.abs(cert.daysLeft)
    return days === 0 ? 'Expired less than a day ago' : `${days} ${days === 1 ? 'day' : 'days'} overdue`
  }
  if (cert.dateOnly && cert.daysLeft === 0) return 'Expires today'
  return `${cert.daysLeft} ${cert.daysLeft === 1 ? 'day' : 'days'} left`
}

export function matchesCertificate(cert: ExpiryCertificate, filter: CertificateFilter, search: string): boolean {
  const statusMatches = filter === 'all' || (filter === 'soon' ? ['critical', 'warning'].includes(cert.status)
    : filter === 'critical' ? cert.status === 'critical' : cert.status === filter)
  const text = [cert.subject_cn, cert.path, cert.issuer_cn, ...cert.sans].join(' ').toLocaleLowerCase()
  return statusMatches && text.includes(search.trim().toLocaleLowerCase())
}

export function sortedCertificates(certificates: NodeCert[], now = Date.now()): ExpiryCertificate[] {
  return certificates.map(cert => certificateExpiry(cert, now)).sort((a, b) =>
    (a.expiresAt ?? Infinity) - (b.expiresAt ?? Infinity) || (a.subject_cn || a.path).localeCompare(b.subject_cn || b.path))
}
