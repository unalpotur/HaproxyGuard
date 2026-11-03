# Tasarım ve izleme durumu

## Arayüz yönü

Merkez yönerge: `E:/Projeler/Skills/DESIGN-DEFAULTS.md`.
Kullanılan kaynaklar: `ui-ux-pro-max-skill`, `taste-skill`,
`design-motion-principles`, `typeui`.

Taste uygulama yönü: **Data terminal**, seed `1142326684`.
Bir shell redraw yapıldı: 11 hedefi olan uygulamada etiketsiz icon rail yerine
**Ruled T-frame** seçildi. Ürün işareti HAProxy'nin yönlendirme dalları ve Guard
kalkanından çizildi. Ürüne özgü ana öğe, gerçek parser çıktısıyla oluşan
frontend → backend → server topolojisidir.

UI UX Pro Max'in operasyon sorgusu teknoloji/kategori açısından ilgiliydi ancak
önerdiği marketing landing ve glassmorphism deseni bu uygulama için kullanılmadı.
Taste'ın uygulama kuralları, mevcut React/Vite yapısı ve TypeUI erişilebilirlik
ölçütleri somut kararları belirledi.

- Tek nötr koyu renk sistemi, ince seçim çizgileri ve sakin durum renkleri.
- Public Sans projede yerel asset; çalışma zamanında harici font servisine ihtiyaç yok.
  Monospace yalnızca konfigürasyon ve teknik sayılar için kullanılır.
- Gruplanmış gezinme, kapatılabilir config editörü, gerçek analiz zamanı ve eski
  analizi gösteren durum bilgisi. Yerel örnek açıkça Sample olarak işaretlidir.
- Boş/yükleniyor/hata durumları; API anahtarı değişiminden sonra ekranları yenileme.
- Emil ağırlıklı hareket: ekran giriş animasyonu ve sürekli hareket eden topoloji
  çizgisi yok; kısa kontrol geri bildirimi var. Reduced motion bunu da kaldırır.
- Mobil menü, Escape, görünür odak, klavye döngüsü ve arka plan için inert desteği.

## Şu anda gerçekten bulunan özellikler

| Özellik | Durum / sınır |
|---|---|
| Sertifika süresi, issuer, SAN, TLS incelemesi | SSL ekranında PEM veya API hostundaki dosyalar üzerinden mevcut |
| Uzak makinenin sertifikalarını listeleme | Cluster sertifika görünümü, agent `cert-list` |
| Let's Encrypt alma / yenileme | Cluster'dan elle başlatılan agent `cert-issue`; dry-run ve force seçenekleri |
| Certbot sonrası HAProxy PEM + reload | `cert-issue` işleminde mevcut; node üzerinde Certbot ve ACME yönlendirmesi gerekli |
| Sertifika yükleme / silme | Agent `cert-upload` / `cert-delete` işlemleri var; bağımsız tam UI iş akışı sınırlı |
| Config / TLS / log hata oranı / cluster offline / drift alarmları | API üzerinden değerlendirme mevcut |
| Sertifika uyarı eşiği | Alerts ekranında gün eşiği ve dosya okuma seçimi |
| Slack / HTTP webhook gönderimi | Elle Evaluate & notify ile mevcut |
| Kalıcı izleme ve SMTP | DB'de saklanan ayarlarla scheduler; başlangıçta kapalı, etkinleştirilince API sürecinde çalışır. SMTP gönderim kuyruğu, retry ve teslimat geçmişi mevcut; önerilen tek API worker. |
| Sertifika 30/14/7/1 gün uyarıları | Kalıcı izleme kurallarında mevcut |
| Backend üyesi DOWN / UP | Stats verisinden 30 sn DOWN / 10 sn UP debounce ile olay geçişleri ve recovery bildirimi; node offline olduğunda üye bildirimleri bastırılır |
| Olay gürültüsü kontrolü | Tekilleştirme, 24 saat varsayılan hatırlatma (en az 60 sn), acknowledge ve zamanlı bakım penceresi mevcut; acknowledge mevcut koşul/recovery'yi susturur, daha acil veya yeni olay yeniden bildirim başlatır. Bakım süresince e-posta bekletilir. |
| Otomatik sertifika yenileme | Agent 2.5.0'da opt-in; agent env ve açık lineage→PEM JSON eşlemesi gerekir. Dışarıdan sunulan sertifika endpoint'i ayrıca tanımlanmadıkça doğrulanmış sayılmaz. |

Certbot formundaki e-posta, ACME hesabı içindir; Guard SMTP bildirim kanalı değildir. API hostundaki sertifika taraması ile uzaktaki agent sertifika envanteri aynı veri kaynağı değildir. UI'daki izleme ayarları sertifika yenileme politikasını yönetmez.

## Önerilen ek özellikler — sonraki çalışmalar

1. **Kullanıcı açısından erişim kontrolü.** Dış HTTP/TLS probe, beklenen HTTP kodu, gecikme/P95, 5xx artışı, bağlantı kuyruğu ve kapasite alarmı. Sadece prosesin ayakta olması hizmetin gerçekten çalıştığını kanıtlamaz.
2. **Güvenli operasyon.** Rol bazlı alarm/sertifika yetkileri, etkilenen backend'lere değişiklik kaydından hızlı geçiş gibi geliştirmeler.

Mevcut uygulamalar yukarıdaki sınırlarla belgelenmiştir; burada listelenen ileri erişim kontrolleri henüz kapsam dışıdır.
## Doğrulama

Üretim build ve ESLint; `scripts/review-ui.mjs` ile gerçek API'ye karşı 32 tarayıcı
kontrolü: 11 ekran, örnek parser topolojisi, yatay taşma, alarm formunun gerçek
request parametreleri, mobil menü/Escape/odak, Tab ve reduced motion.
Bu kontroller gerçek Slack/e-posta göndermez, hostlarda sertifika yenilemez.
Taste inspector 1440/768/390 genişliklerinde çalıştırılır; ekran görüntüleri
`.taste-skill/` altında yereldir. Canlı backend telemetrisi ve üretim sertifikası
bu ortamda yok; eksik veri arayüzde başarı olarak gösterilmez.
