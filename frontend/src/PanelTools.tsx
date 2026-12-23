import { useRef } from 'react'
import { local, setLanguage, useLanguage } from './i18n'

export default function PanelTools({ demo = false }) {
  const lang = useLanguage()
  const guide = useRef<HTMLDialogElement>(null)
  return <div className="panel-tools">
    <button type="button" lang={lang === 'en' ? 'tr' : 'en'} onClick={() => setLanguage(lang === 'en' ? 'tr' : 'en')}>{local('Türkçe', 'English')}</button>
    <button type="button" onClick={() => guide.current?.showModal()}>{local('Guide', 'Kılavuz')}</button>
    {demo ? <a href="/">{local('Exit demo', 'Çıkış')}</a> : <a href="/?demo=1" target="_blank" rel="noreferrer">Demo</a>}
    <dialog ref={guide} aria-labelledby="guide-heading">
      <h2 id="guide-heading">{local('Using HAProxy Guard', 'HAProxy Guard kullanımı')}</h2>
      <h3>{local('1. Connect', '1. Bağlantı')}</h3>
      <p>{local('Try Demo with sample data or sign in with your panel account. If Setup requests a key, use the API key issued by your administrator. Keep agent tokens separate.', 'Örnek veriler için Demo’yu açın veya panel hesabınızla giriş yapın. Kurulum anahtar isterse yöneticinizin verdiği API anahtarını kullanın. Ajan anahtarlarını ayrı tutun.')}</p>
      <h3>{local('2. Check service health', '2. Servisleri kontrol edin')}</h3>
      <p>{local('Select a server in Overview. Check the heartbeat, HAProxy service and pool members. Schedule maintenance for planned outages and review certificate deadlines.', 'Genel bakışta bir sunucu seçin. Son bildirimi, HAProxy hizmetini ve havuz üyelerini kontrol edin. Planlı kesintiler için bakım süresi belirleyin ve sertifika tarihlerini inceleyin.')}</p>
      <h3>{local('3. Deploy safely', '3. Güvenli dağıtım')}</h3>
      <p>{local('Check the target and save a backup. Review the diff, validate the configuration and follow deployment status. Verify service health afterwards.', 'Hedefi kontrol edip yedek alın. Farkları inceleyin, yapılandırmayı doğrulayın ve dağıtım durumunu izleyin. Ardından servis sağlığını kontrol edin.')}</p>
      <button type="button" onClick={() => guide.current?.close()}>{local('Close', 'Kapat')}</button>
    </dialog>
  </div>
}
