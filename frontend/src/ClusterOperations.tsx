import { useEffect, useState } from 'react'
import { local as t, locale, language } from './i18n'
import {
  availability, cancelPlan, clusterDeployCheck, compareConfigs, decodeBase64Text,
  exportAvailability, listPlans, maintenanceStatus, queueMaintenance, readNodeAction, schedulePlan, whoami,
  type AvailabilityReport, type ClusterNode, type MaintenanceInfo, type RolloutPlan,
} from './api'

const date = (seconds: number) => new Date(seconds * 1000).toLocaleString(locale(), {dateStyle:'short', timeStyle:'medium'})
function label(code: string) {
  const labels: Record<string,string> = {
    scheduled:t('Scheduled','Planlandı'), waiting:t('Verifying','Doğrulanıyor'), paused:t('Observing','Gözlem süresi'),
    completed:t('Completed','Tamamlandı'), halted:t('Halted','Durduruldu'), cancelled:t('Cancelled','İptal edildi'),
    permissions:t('Permission changed','Yetki değişti'), rejected:t('Rejected or superseded','Reddedildi veya üzerine yazıldı'),
    health:t('Health or version mismatch','Durum veya sürüm uyuşmuyor'), timeout:t('No acknowledgement','Onay alınamadı'),
    expired:t('Start window missed','Başlangıç süresi geçti'), not_ready:t('Check target health and config drift','Hedef durumunu ve yapılandırma farkını kontrol edin'),
    partial:t('Partial data','Eksik veri'), unknown:t('No data','Veri yok'), met:t('Met','Sağlandı'), missed:t('Missed','Altında'),
    success:t('Successful','Başarılı'), failed:t('Failed','Başarısız'), rolled_back:t('Rolled back','Geri alındı'),
    refresh:t('Version check','Sürüm kontrolü'), panel:t('Panel update','Panel güncellemesi'), haproxy:'HAProxy',
  }
  return labels[code] ?? code
}

export default function ClusterOperations({nodes, content, files}: {nodes:ClusterNode[];content:string;files:Record<string,string>}) {
  const [tab, show] = useState(0)
  const [role, setRole] = useState('')
  const [plans, setPlans] = useState<RolloutPlan[]>([])
  const [maintenance, setMaintenance] = useState<MaintenanceInfo>()
  const [report, setReport] = useState<AvailabilityReport>()
  const [hours, period] = useState(24)
  const [goal, target] = useState(99.9)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const [offline, setOffline] = useState(false)
  const [revision, reload] = useState(0)
  const [left, setLeft] = useState('')
  const [right, setRight] = useState('')
  const [diff, result] = useState<string>()
  const [ids, choose] = useState<string[]>([])
  const [batch, size] = useState(1)
  const [pause, delay] = useState(30)
  const [start, schedule] = useState('')
  useEffect(() => {
    let live = true
    let timer: ReturnType<typeof setTimeout>
    async function refresh() {
      try {
        const [user, history, info, data] = await Promise.all([whoami(), listPlans(), maintenanceStatus(),
          tab === 0 ? availability(hours, goal) : undefined])
        if (!live) return
        setRole(user.role); setPlans(history); setMaintenance(info); setOffline(false)
        if (data) setReport(data)
      } catch { if (live) setOffline(true) }
      finally { if (live) timer = setTimeout(refresh, tab === 2 || tab === 3 ? 5000 : 30000) }
    }
    void refresh()
    return () => { live = false; clearTimeout(timer) }
  }, [revision, tab, hours, goal])
  async function run(fn:()=>Promise<void>) {
    setBusy(true); setFailed(false)
    try { await fn() } catch { setFailed(true) }
    finally { setBusy(false); reload(i=>i+1) }
  }
  const admin = role === 'admin'
  const write = (admin || role === 'operator') && !offline && !busy
  const options = nodes.map(n=><option key={n.id} disabled={n.status!=='online'} value={n.id}>{n.name} · {n.address}</option>)
  const titles = [t('Uptime & SLA','Erişilebilirlik ve SLA'),t('Compare','Karşılaştır'),t('Rollouts','Dağıtım planları'),t('Versions','Sürüm yönetimi')]
  const compare = () => run(async()=>{
    result(undefined)
    const [a,b] = await Promise.all([left,right].map(async id=>decodeBase64Text(await readNodeAction(id,'config-get'))))
    result((await compareConfigs(a,b)).diff)
  })
  const create = () => run(async()=>{
    const due = start ? Math.floor(new Date(start).getTime()/1000) : 0
    if (start && due <= Date.now()/1000) throw new Error()
    const check=await clusterDeployCheck(content,Object.keys(files))
    const bundle=Object.fromEntries(Object.entries(files).filter(([path])=>check.file_refs.some(ref=>ref===path || (ref.endsWith('/') && path.startsWith(ref)))))
    const addresses = ids.map(id=>nodes.find(n=>n.id===id)?.address)
    if (addresses.some(a=>!a)) throw new Error()
    const warning=check.missing.length ? t('Missing references: ','Eksik dosyalar: ')+check.missing.join(', ')+'\n' : ''
    if (!confirm(warning+t('Deploy this working copy?','Bu çalışma kopyası dağıtılsın mı?')+'\n'+addresses.join(' → ')+'\n'+(due ? date(due):t('Now','Şimdi')))) return
    await schedulePlan({ids,content,files:bundle,batch,pause,due})
    choose([]); schedule('')
  })
  const update = (action:string, address='', version='')=>run(async()=>{
    if(action!=='refresh' && !confirm(label(action)+' '+address+' → '+version+'\n'+t('The selected service may restart. Continue?', 'Seçili servis yeniden başlayabilir. Devam edilsin mi?'))) return
    await queueMaintenance(action,address,version)
  })
  return <section className="cluster-ops">
    <div className="ops-tabs">{titles.map((name,i)=><button key={i} aria-pressed={i===tab} onClick={()=>{show(i);setFailed(false)}}>{name}</button>)}</div>
    {(failed||offline) && <p role="alert">{offline?t('Status unavailable. Retrying…','Durum alınamadı. Tekrar deneniyor…'):t('Check permissions, inputs and target status.','Yetkileri, girilen değerleri ve hedef durumunu kontrol edin.')}</p>}
    {tab===0 && <>
      <div className="ops-controls">
        <label>{t('Period','Dönem')}<select value={hours} onChange={e=>period(+e.target.value)}>{[24,168,720].map(h=><option key={h} value={h}>{h/24} {t(h===24?'day':'days','gün')}</option>)}</select></label>
        <label>{t('SLA target','SLA hedefi')}<select value={goal} onChange={e=>target(+e.target.value)}>{[99,99.5,99.9,99.95,99.99].map(v=><option key={v} value={v}>{v}%</option>)}</select></label>
        {(['pdf','xlsx'] as const).map(kind=><button key={kind} disabled={busy||offline||!report||report.goal!==goal||report.hours!==hours} onClick={()=>report&&void run(()=>exportAvailability(report,kind,language()))}>{kind==='pdf'?'PDF':'Excel'} ↓</button>)}
      </div>
      <div className="ops-scroll"><table><thead><tr>{[t('Server','Sunucu'),t('Uptime','Erişilebilirlik'),t('Up · min','Aktif · dk'),t('Down · min','Kapalı · dk'),t('Unknown · min','Ölçümsüz · dk'),'SLA'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{report?.rows.map(r=><tr key={r.id}><td>{r.name}</td><td>{r.availability===null?'—':r.availability.toLocaleString(locale(),{maximumFractionDigits:4})+'%'}</td><td>{r.up}</td><td>{r.down}</td><td>{r.missing}</td><td className={r.verdict}>{label(r.verdict)}</td></tr>)}</tbody></table></div>
      <small>{t('HAProxy service by completed minute. Missing samples are excluded. SLA requires full coverage.', 'Tamamlanan dakikalarda HAProxy servis durumu ölçülür. Ölçümsüz süre orana katılmaz. Eksik veride SLA sonucu verilmez.')}</small>
    </>}
    {tab===1 && <>
      <div className="ops-controls">
        <label>A<select value={left} disabled={busy} onChange={e=>{setLeft(e.target.value);result(undefined)}}><option value="">{t('Select source','Kaynak seçin')}</option>{options}</select></label>
        <label>B<select value={right} disabled={busy} onChange={e=>{setRight(e.target.value);result(undefined)}}><option value="">{t('Select target','Hedef seçin')}</option>{options}</select></label>
        <button disabled={!write||!left||!right||left===right} onClick={compare}>{busy?t('Reading…','Okunuyor…'):t('Compare live files','Canlı dosyaları karşılaştır')}</button>
      </div>
      <small>{t('Reads haproxy.cfg only. The working copy is unchanged.', 'Yalnızca haproxy.cfg okunur. Çalışma kopyası değişmez.')}</small>
      {diff!==undefined && <pre className="ops-diff">{diff ? diff.split('\n').map((line,i)=><span key={i} className={line.startsWith('+')?'met':line.startsWith('-')?'missed':''}>{line+'\n'}</span>) : t('Files match','Dosyalar aynı')}</pre>}
    </>}
    {tab===2 && <>
      <p>{t('Select servers in rollout order. Each group must confirm health and version before the next group.', 'Sunucuları dağıtım sırasıyla seçin. Her grup sürüm ve sağlık kontrolünden sonra sıradakine geçer.')}</p>
      <div className="ops-picks">{nodes.map(n=><button key={n.id} disabled={!write||(!ids.includes(n.id)&&n.status!=='online')} aria-pressed={ids.includes(n.id)} onClick={()=>choose(ids.includes(n.id)?ids.filter(id=>id!==n.id):[...ids,n.id])}>{ids.includes(n.id)?(ids.indexOf(n.id)+1)+'. ':''}{n.address}</button>)}</div>
      <form className="ops-controls" onSubmit={e=>{e.preventDefault();void create()}}>
        <label>{t('Local start · empty for now','Yerel saat · boşsa hemen')}<input type="datetime-local" value={start} onChange={e=>schedule(e.target.value)} /></label>
        <label>{t('Group size','Grup boyutu')}<input required type="number" min={1} max={100} value={batch} onChange={e=>size(+e.target.value)} /></label>
        <label>{t('Pause · s','Bekleme · sn')}<input required type="number" min={0} max={86400} value={pause} onChange={e=>delay(+e.target.value)} /></label>
        <button disabled={!write||!ids.length||!content.trim()}>{t('Plan working copy','Çalışma kopyasını planla')}</button>
      </form>
      {!plans.length && <small>{t('No plans yet','Henüz plan yok')}</small>}
      {plans.map(p=><div key={p.id} className="ops-row"><span>{date(p.due)} · {p.actor}<small>{p.targets.map(n=>n.name).join(' → ')} · {p.digest}</small></span><b>{p.steps.length}/{p.targets.length} · {label(p.status)} {label(p.reason)}</b>
        {['waiting','paused','scheduled'].includes(p.status)&&<button disabled={!write} onClick={()=>confirm(t('Cancel unsent groups only?', 'Yalnızca gönderilmeyen gruplar iptal edilsin mi?'))&&void run(()=>cancelPlan(p.id))}>{t('Cancel remaining','Kalanı iptal et')}</button>}
      </div>)}
    </>}
    {tab===3 && (maintenance?.enabled ? <>
      <div className="ops-row"><strong>HAProxy Guard · {maintenance.version||t('Installed','Kurulu')}</strong>
        <span>{maintenance.staged||t('No approved release','Onaylı yeni sürüm yok')}</span>
        <button disabled={!admin||!write||maintenance.busy||!maintenance.staged} onClick={()=>update('panel','',maintenance.staged)}>{t('Update panel','Paneli güncelle')}</button></div>
      <div className="ops-row"><b>HAProxy</b><span>{date(maintenance.checked)}</span>
        <button disabled={!admin||!write||maintenance.busy} onClick={()=>update('refresh')}>{t('Check versions','Sürümleri kontrol et')}</button></div>
      {maintenance.nodes.map(n=><div className="ops-row" key={n.address}><b>{n.address}</b><span>{n.error?t('Check failed','Kontrol başarısız'):n.installed+(n.available?' → '+n.candidate:'')}</span>
        <button disabled={!admin||!write||!n.available||maintenance.busy} onClick={()=>update('haproxy',n.address,n.candidate)}>{n.error?'—':n.available?t('Upgrade','Yükselt'):t('Up to date','Güncel')}</button></div>)}
      <small>{t('Uses the host’s local APT index. Only approved hosts are shown.', 'Sunucunun yerel APT dizini kullanılır. Yalnızca izin verilen hedefler gösterilir.')}</small>
      <p role="status">{maintenance.busy?t('Maintenance in progress…','Bakım sürüyor…'):maintenance.last&&[date(maintenance.last.at),label(maintenance.last.action),maintenance.last.target,label(maintenance.last.result)].filter(Boolean).join(' · ')}</p>
    </>:<p>{t('Host maintenance is not configured.', 'Sunucu bakım hizmeti yapılandırılmadı.')}</p>)}
  </section>
}
