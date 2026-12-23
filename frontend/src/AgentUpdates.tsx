import { useEffect, useState } from 'react'
import { agentUpdates, updateAgents, type AgentOverview, type ClusterNode } from './api'
import { local, locale } from './i18n'

function statusText(value: string) {
  const states: Record<string, string> = {
    queued: local('Queued', 'Sırada'), installing: local('Installing', 'Kuruluyor'),
    verifying: local('Checking heartbeat', 'Bağlantı doğrulanıyor'),
    success: local('Updated', 'Güncellendi'), failed: local('Failed', 'Başarısız'),
    rolled_back: local('Rolled back', 'Geri alındı'), timeout: local('No confirmation', 'Onay gelmedi'),
    superseded: local('Release changed', 'Paket değişti'),
  }
  return states[value] ?? value
}

export default function AgentUpdates({ nodes }: { nodes: ClusterNode[] }) {
  const [data, setData] = useState<AgentOverview>()
  const [selected, select] = useState<string[]>([])
  const [offline, setOffline] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)
  const [revision, refresh] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function read() {
      try {
        const result = await agentUpdates(AbortSignal.any([controller.signal, AbortSignal.timeout(9000)]))
        if (!controller.signal.aborted) {
          setData(result)
          setOffline(false)
          select(ids => ids.filter(id => result.agents.some(a => a.id === id && a.ready)))
        }
      } catch {
        if (!controller.signal.aborted) setOffline(true)
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(read, 3000)
      }
    }
    void read()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [revision])
  const rows = data?.agents.flatMap(a => {
    const node = nodes.find(n => n.id === a.id)
    return node ? [{ ...a, node }] : []
  }) ?? []
  const targets = rows.filter(a => a.ready && selected.includes(a.id))
  const locked = busy || offline || !data?.admin
  async function submit(ids: string[], automatic?: boolean) {
    if (locked || !ids.length || !data) return
    setBusy(true)
    setError(false)
    try {
      await updateAgents(ids, data.digest, automatic)
      if (automatic === undefined) select(previous => previous.filter(id => !ids.includes(id)))
    } catch { setError(true) }
    finally { setBusy(false); refresh(i => i + 1) }
  }
  const history = rows.flatMap(a => a.history.map(job => ({ ...job, node: a.node }))).sort((a,b) => b.at - a.at)
  return <section className="agent-rollout" aria-labelledby="agent-heading">
    <header><div><h3 id="agent-heading">{local('Agent management', 'Ajan yönetimi')}</h3>
      <small>{data?.version ? local('Signed release', 'İmzalı sürüm') + ' · ' + data.version :
        data ? local('No verified release', 'Doğrulanmış paket yok') : local('Checking release…', 'Sürüm kontrol ediliyor…')}</small></div>
      {data?.admin && <button className="primary" disabled={locked || !targets.length} onClick={() => {
        if (window.confirm(local('Update selected agents to ', 'Seçili ajanları güncelle · ') + data.version + '?\n' + targets.map(a => a.node.address).join('\n'))) void submit(targets.map(a => a.id))
      }}>{local('Update selected', 'Seçilenleri güncelle')} ({targets.length})</button>}
    </header>
    <p className="rollout-note">{local('Auto installs the latest signed release at the next heartbeat. Older agents need a one-time setup.', 'Otomatik güncelleme açıkken ajan, ilk bağlantıda en yeni imzalı paketi yükler. Eski ajanlarda bir defalık kurulum gerekir.')}</p>
    {offline && <p role="alert">{local('Update status unavailable. Retrying…', 'Güncelleme bilgisi alınamadı. Tekrar deneniyor…')}</p>}
    {error && <p role="alert">{local('Request could not be confirmed. Check the release, permissions and history.', 'İşlem doğrulanamadı. Sürümü, yetkinizi ve geçmişi kontrol edin.')}</p>}
    {data && !data.admin && <p>{local('Only administrators can change agents.', 'Ajanları yalnızca yöneticiler güncelleyebilir.')}</p>}
    {rows.map(a => {
      const job = a.history[0]
      const active = job && ['queued', 'installing', 'verifying'].includes(job.status)
      const message = active ? statusText(job.status) : a.node.status !== 'online' ? local('Offline', 'Çevrimdışı')
        : !data?.version ? '—' : !a.capable ? local('Setup required', 'İlk kurulum gerekli')
        : job && job.version === data.version && job.status !== 'success' ? statusText(job.status)
        : a.version === data.version ? local('Up to date', 'Güncel') : a.ready ? local('Available', 'Güncelleme var') : local('Not ready', 'Hazır değil')
      return <div className="agent-line" key={a.id} data-address={a.node.address}>
        <label><input type="checkbox" disabled={locked || !a.ready} checked={a.ready && selected.includes(a.id)}
          onChange={e => select(e.target.checked ? [...selected,a.id] : selected.filter(id => id !== a.id))} />
          <span><strong>{a.node.name}</strong><small>{a.node.address}</small></span></label>
        <span className="agent-version">{active ? job.previous : a.version || '—'}{(a.ready || active) && ' → ' + (active ? job.version : data?.version)}</span>
        <span role="status" className={active ? 'progressing' : a.version === data?.version ? 'current' : ''}>{message}</span>
        <label title={local('Apply signed releases on the next heartbeat', 'İmzalı sürümleri sonraki bağlantıda uygula')}>
          <input type="checkbox" role="switch" checked={a.automatic} disabled={locked || (!a.capable && !a.automatic)}
            aria-label={local('Automatic updates', 'Otomatik güncelleme') + ' · ' + a.node.address}
            onChange={e => void submit([a.id], e.target.checked)} />{local('Auto', 'Otomatik')}</label>
        <button disabled={locked || !a.ready} onClick={() => void submit([a.id])}>{local('Update', 'Güncelle')}</button>
      </div>
    })}
    <details><summary>{local('Update history', 'Güncelleme geçmişi')} ({history.length})</summary>
      {!history.length && <p>{local('No updates yet.', 'Henüz güncelleme yok.')}</p>}
      {history.map(job => <div key={job.id}><time>{new Date(job.at * 1000).toLocaleString(locale())}</time>
        <b>{job.node.address}</b><span>{job.previous} → {job.version}</span>
        <span>{job.automatic ? local('Auto', 'Otomatik') : local('Manual', 'Elle')} · {statusText(job.status)}</span></div>)}
    </details>
  </section>
}
