import test from 'node:test'
import assert from 'node:assert/strict'
import { certificateExpiry, readCertificates, remainingTime, sortedCertificates, matchesCertificate } from '../src/certificateExpiry.ts'
import type { NodeCert } from '../src/api.ts'

const NOW = Date.parse('2026-11-11T12:00:00Z')
const DAY = 86_400_000
const cert = (not_after: string, name = 'edge.example.test'): NodeCert => ({
  path: `/etc/haproxy/${name}.pem`, subject_cn: name, issuer_cn: 'Test CA', not_after, days_remaining: 999,
  sans: [name, 'www.example.test'],
})
const at = (days: number, extra = 0) => new Date(NOW + days * DAY + extra).toISOString()

test('expiry status follows actual timestamp, including exact 7/30-day boundaries', () => {
  assert.equal(certificateExpiry(cert(at(-1)), NOW).status, 'expired')
  assert.equal(certificateExpiry(cert(at(0)), NOW).status, 'expired')
  assert.equal(certificateExpiry(cert(at(0.5)), NOW).status, 'critical')
  assert.equal(certificateExpiry(cert(at(7)), NOW).status, 'critical')
  assert.equal(certificateExpiry(cert(at(7, 1)), NOW).status, 'warning')
  assert.equal(certificateExpiry(cert(at(30)), NOW).status, 'warning')
  assert.equal(certificateExpiry(cert(at(30, 1)), NOW).status, 'valid')
})

test('date-only certificates expire at the end of their stated date', () => {
  const today = certificateExpiry(cert('2026-11-11'), NOW)
  assert.equal(today.status, 'critical')
  assert.equal(today.daysLeft, 0)
  assert.equal(remainingTime(today), 'Expires today')
  assert.equal(certificateExpiry(cert('2026-11-10'), NOW).status, 'expired')
})

test('unknown expiry is not healthy and a stale days_remaining value is ignored', () => {
  assert.equal(certificateExpiry(cert(''), NOW).status, 'unknown')
  assert.equal(certificateExpiry(cert('not-a-date'), NOW).daysLeft, null)
  assert.equal(remainingTime(certificateExpiry(cert(''), NOW)), 'Unknown')
  assert.equal(certificateExpiry(cert(at(-1)), NOW).status, 'expired')
})

test('nearest dates sort first and unknown dates last without modifying source order', () => {
  const source = [cert(at(60), 'later'), cert('unknown', 'missing'), cert(at(-2), 'expired'), cert(at(2), 'soon')]
  const result = sortedCertificates(source, NOW)
  assert.deepEqual(result.map(c => c.subject_cn), ['expired', 'soon', 'later', 'missing'])
  assert.equal(source[0].subject_cn, 'later')
})

test('status filters match their dashboard counts and search includes SAN, path and issuer', () => {
  const values = sortedCertificates([cert(at(-1)), cert(at(2)), cert(at(14)), cert(at(60)), cert('unknown')], NOW)
  assert.equal(values.filter(c => matchesCertificate(c, 'soon', '')).length, 2)
  assert.equal(values.filter(c => matchesCertificate(c, 'warning', '')).length, 1)
  assert.equal(values.filter(c => matchesCertificate(c, 'critical', '')).length, 1)
  assert.equal(values.filter(c => matchesCertificate(c, 'unknown', '')).length, 1)
  assert.equal(values.filter(c => matchesCertificate(c, 'all', 'WWW.EXAMPLE.TEST')).length, 5)
  assert(matchesCertificate(values[0], 'all', '/etc/haproxy/'))
  assert(matchesCertificate(values[0], 'all', 'test ca'))
  assert.equal(matchesCertificate(values[0], 'all', 'missing-domain'), false)
})

test('public inventory normalizes malformed values and prefers full expiry timestamps', () => {
  const values = readCertificates([null, 'invalid', {path:'/cert.pem',not_after:'2026-11-11',not_after_full:'2026-11-11T15:30:00Z',sans:['example.test',42],private_key:'never-render'}])
  assert.equal(values.length, 1)
  assert.equal(values[0].not_after, '2026-11-11T15:30:00Z')
  assert.deepEqual(values[0].sans, ['example.test'])
  assert.equal('private_key' in values[0], false)
})
