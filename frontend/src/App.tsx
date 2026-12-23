import PanelTools from './PanelTools'
import Demo from './Demo'
import { translate, useLanguage, local } from './i18n'
import { useEffect, useState, type FormEvent } from 'react'
import Workspace from './Workspace'

export default function App() {
  useLanguage()
  return new URLSearchParams(location.search).get('demo') === '1' ? <Demo /> : <Session />
}

function Session() {
  const [state, setState] = useState<'loading' | 'legacy' | 'login' | 'ready' | 'error'>('loading')
  const [mfa, setMfa] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    const check = async () => {
      try {
        const res = await fetch('/api/session', { cache: 'no-store', signal: AbortSignal.timeout(8000) })
        if (!res.ok) throw new Error()
        const session = await res.json()
        if (active) setMfa(!!session.mfa)
        if (active) setState(!session.enabled ? 'legacy' : session.authenticated ? 'ready' : 'login')
      } catch {
        if (active) setState(prev => prev === 'loading' ? 'error' : prev)
      }
    }
    void check()
    const timer = setInterval(check, 30000)
    return () => { active = false; clearInterval(timer) }
  }, [])
  async function signIn(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    setBusy(true); setError('')
    try {
      const res = await fetch('/api/session', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.fromEntries(form)), signal: AbortSignal.timeout(12000) })
      if (!res.ok) setError(res.status === 429 ? translate("Too many attempts. Try again in a minute.") : translate("Sign-in failed. Check your credentials and panel address."))
      else setState('ready')
    } catch { setError(translate("Cannot reach the management API.")) }
    finally { setBusy(false) }
  }
  if (state === 'legacy') return <Workspace />
  if (state === 'ready') return <Workspace signOut={async () => {
    try {
      const response = await fetch('/api/session', { method: 'DELETE' })
      if (!response.ok) throw new Error()
      const status = await fetch('/api/session', { cache: 'no-store' })
      setMfa(!!(await status.json()).mfa)
      setState('login')
    } catch { window.alert(translate("Sign-out failed. Check the connection and try again.")) }
  }} />
  if (state !== 'login') return <main className="hg-login">{state === 'error' ?
    <button onClick={() => location.reload()}>{translate("API unavailable · Retry")}</button> : translate("Connecting…")}</main>
  return <main className="hg-login"><form onSubmit={signIn}>
    <small>HAProxy Guard</small><h1>{translate("Sign in")}</h1>
    <label>{translate("Username")}<input name="username" autoComplete="username" required /></label>
    <label>{translate("Password")}<input name="password" type="password" autoComplete="current-password" required /></label>
    {mfa && <label>{local('Authenticator or recovery code', 'Doğrulama veya kurtarma kodu')}<input name="code" autoComplete="one-time-code" required maxLength={64} /></label>}
    {error && <p role="alert">{error}</p>}
    <button className="primary" disabled={busy}>{busy ? translate("Signing in…") : translate("Sign in")}</button>
    <PanelTools />
  </form></main>
}
