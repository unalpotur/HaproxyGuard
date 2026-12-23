import { useState } from 'react'
import PanelTools from './PanelTools'
import TopologyView from './TopologyView'
import { local } from './i18n'

export default function Demo() {
  const [down, change] = useState(0)
  const states = [local('Healthy', 'Sağlıklı'), local('Degraded', 'Kapasite düştü'), local('Outage', 'Kesinti')]
  const servers = ['web-01', 'web-02'].map((id, index) => ({
    id, type: 'server' as const, label: id + (index < down ? ' · DOWN' : ' · UP'), address: '192.0.2.' + (10 + index) + ':8080',
  }))
  return <main className="hg-demo">
    <header><strong>HAProxy Guard</strong><PanelTools demo /></header>
    <p>{local('Demo · Simulated data only. No live connection.', 'Demo · Yalnızca örnek veriler. Canlı bağlantı yok.')}</p>
    <h1>shop.example.com</h1>
    <section aria-live="polite">
      <div>{local('Service', 'Servis')}<strong style={{ color: ['var(--green)', 'var(--amber)', 'var(--red)'][down] }}>{states[down]}</strong></div>
      <div>{local('Available members', 'Aktif üyeler')}<strong>{2 - down} / 2</strong></div>
      <div>{local('Requests / s', 'İstek / sn')}<strong>{[824, 492, 0][down]}</strong></div>
      <div>{local('TLS validity', 'TLS geçerliliği')}<strong>18 {local('days', 'gün')}</strong></div>
    </section>
    <h2>{local('Simulate a change', 'Senaryo seçin')}</h2>
    <div className="scenario">{[local('Normal traffic', 'Normal trafik'), local('One member down', 'Bir üye kapalı'), local('Both down', 'İki üye kapalı')].map((name, i) =>
      <button key={i} aria-pressed={down === i} onClick={() => change(i)}>{name}</button>)}</div>
    <p>{[local('Traffic is shared by two servers.', 'Trafik iki sunucuya dağıtılıyor.'), local('Only web-02 serves requests. Check web-01.', 'İstekleri yalnızca web-02 karşılıyor. web-01 sunucusunu kontrol edin.'), local('No healthy members. Clients receive HTTP 503.', 'Sağlıklı üye yok. İstemciler HTTP 503 alıyor.')][down]}</p>
    <TopologyView graph={{ nodes: [
      { id: 'https', type: 'frontend', label: 'HTTPS', binds: ['*:443'] },
      { id: 'shop', type: 'backend', label: 'shop', balance: 'roundrobin' }, ...servers],
      edges: [{ source: 'https', target: 'shop', label: '' }, ...servers.map(s => ({ source: 'shop', target: s.id, label: '' }))] }} />
  </main>
}
