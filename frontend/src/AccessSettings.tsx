import { useEffect, useState, type FormEvent } from 'react'
import { changeAccount, configureMfa, issueAccount, listAccounts, sessionSecurity, whoami, type Principal } from './api'
import { local } from './i18n'

export default function AccessSettings() {
  const [me, setMe] = useState<Principal>()
  const [users, setUsers] = useState<Principal[]>([])
  const [mfa, setMfa] = useState<boolean>()
  const [key, setKey] = useState('')
  const [secret, setSecret] = useState('')
  const [error, setError] = useState(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let live = true
    void whoami().then(async user => {
      if (!live) return
      setMe(user)
      if (user.role !== 'admin') return
      const [accounts, session] = await Promise.all([listAccounts(), sessionSecurity()])
      if (!live) return
      setUsers(accounts)
      if (session.authenticated && session.setup) setMfa(session.mfa)
    }).catch(() => { if (live) setError(true) })
    return () => { live = false }
  }, [])
  async function run(task: () => Promise<void>) {
    setBusy(true)
    setError(false)
    try { await task() } catch { setError(true) } finally { setBusy(false) }
  }
  function setup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    void run(async () => {
      const result = await configureMfa(mfa ? 'disable' : key ? 'confirm' : 'begin',
        String(values.get('password')), String(values.get('code') ?? ''))
      setKey(result.key ?? '')
      if (result.enabled !== undefined) setMfa(result.enabled)
      if (result.recovery) setSecret(result.recovery.join('\n'))
      form.reset()
    })
  }
  function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    void run(async () => {
      const result = await issueAccount({ name: String(values.get('name')), role: values.get('role') as Principal['role'] })
      setSecret(result.token)
      form.reset()
      setUsers(await listAccounts())
    })
  }
  const roles = <><option value="viewer">{local('Viewer','İzleyici')}</option><option value="operator">{local('Operator','Operatör')}</option><option value="admin">{local('Administrator','Yönetici')}</option></>
  if (me?.role !== 'admin') return null
  return <section className="access-settings">
    {error && <p role="alert">{local('Request failed. Check credentials, account name and permissions.', 'İşlem başarısız. Giriş bilgilerini, hesap adını ve yetkileri kontrol edin.')}</p>}
    {secret && <div role="status"><b>{local('Save securely. Shown only once.', 'Güvenli bir yere kaydedin. Yalnızca bir kez gösterilir.')}</b>
      <pre>{secret}</pre><button onClick={() => setSecret('')}>{local('Saved', 'Kaydettim')}</button></div>}
    {mfa !== undefined && <><h3>{local('Two-factor authentication', 'İki adımlı doğrulama')} · {mfa ? local('On','Açık') : local('Off','Kapalı')}</h3>
      <p>{local('Protect the panel login with an authenticator app.', 'Panel girişini doğrulama uygulamasıyla koruyun.')}</p>
      {key && <div>{local('Enter this setup key in your app. Choose time-based codes, then re-enter your password and code within 5 minutes.', 'Bu anahtarı uygulamaya girin. Zaman tabanlı kodu seçin. Beş dakika içinde parolanızı yeniden girip kodu doğrulayın.')}<pre>{key}</pre></div>}
      <form onSubmit={setup}>
        <label>{local('Panel password','Panel parolası')}<input name="password" type="password" required autoComplete="current-password" /></label>
        {(key || mfa) && <label>{local('Verification code','Doğrulama kodu')}<input name="code" required autoComplete="one-time-code" /></label>}
        <button disabled={busy || !!secret}>{mfa ? local('Disable 2FA','Doğrulamayı kapat') : key ? local('Verify and enable','Doğrula ve aç') : local('Set up 2FA','Kuruluma başla')}</button>
        {key && <button type="button" onClick={() => setKey('')}>{local('Cancel','İptal')}</button>}
      </form></>}
    <h3>{local('API accounts','API hesapları')}</h3>
    <p>{local('Viewers can read, operators can deploy and administrators manage access. API keys are independent of panel sign-in.', 'İzleyiciler okuyabilir, operatörler dağıtım yapabilir, yöneticiler erişimi yönetebilir. API anahtarları panel girişinden bağımsızdır.')}</p>
    {users.map(user => {
      const locked = busy || user.name === me.name || user.name === 'admin'
      return <div className="access-row" key={user.name}><strong>{user.name}</strong>
        <select disabled={locked} value={user.role} aria-label={user.name} onChange={event => {
          const role = event.target.value as Principal['role']
          if (confirm(user.name + ' → ' + role + '?')) void run(async () => {
            await changeAccount({ ...user, role }, false)
            setUsers(await listAccounts())
          })
        }}>{roles}</select>
        <button disabled={locked} onClick={() => {
          if (confirm(local('Revoke API access for ', 'API erişimini kaldır · ') + user.name + '?')) void run(async () => {
            await changeAccount(user, true)
            setUsers(await listAccounts())
          })
        }}>{local('Revoke','Erişimi kaldır')}</button>
      </div>
    })}
    <form onSubmit={add}>
      <label>{local('Account name','Hesap adı')}<input name="name" pattern="[a-zA-Z0-9_][a-zA-Z0-9_.\-]{0,63}" required /></label>
      <label>{local('Role','Rol')}<select name="role">{roles}</select></label>
      <button disabled={busy || !!secret}>{local('Create API key','API anahtarı oluştur')}</button>
    </form>
  </section>
}
