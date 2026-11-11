# Bu bilgisayarda yerel kurulum

8000, 8080, 80 ve 443 başka servisler tarafından kullanılıyor. Proje kökündeki
yerel `.env` şu portları seçer; kontrol sırasında IPv4 ve IPv6 üzerinde boş oldukları doğrulandı:

| Servis | Host portu | Konteyner portu |
|---|---:|---:|
| Web arayüzü | 18780 | 80 |
| API | 18781 | 8000 |
| Vite geliştirme/önizleme | 18782 | — |
| Geliştirme HAProxy HTTP | 18783 | 8080 |
| Geliştirme HAProxy stats | 18784 | 9999 |
| Yerel production HAProxy HTTP | 18785 | 80 |
| Yerel production HAProxy HTTPS | 18786 | 443 |
| Yerel production HAProxy stats | 18787 (loopback) | 9999 |

PostgreSQL ve echo servisleri host portu yayınlamaz. `docker-compose.local.yml`,
yalnızca yerel production HAProxy'yi bridge ağına geçirir; bilgisayarın mevcut
80/443 servisleriyle çakışmaz. Konteyner içindeki HAProxy config'i 80/443/9999
portlarını kullanmaya devam eder. Yerel override olmadan production profili
halen host ağı kullanır.

Yerel override, `!reset` destekleyen güncel Docker Compose gerektirir.

## Kontrol ve başlatma

Komutları proje kökünde çalıştırın:

```bash
python3 scripts/check-ports.py --dev --prod --frontend
bash scripts/start-local.sh
# İsteğe bağlı profiller:
bash scripts/start-local.sh --dev
# Hedef HAProxy config'i /etc/haproxy altında hazırsa:
bash scripts/start-local.sh --prod
```

Başlatıcı seçili profillerin portlarını tekrar kontrol eder; doluysa durur.
Port kontrolü kalıcı rezervasyon yapmaz. Kendi proje servisleri zaten çalışıyorsa
bu portların dolu görünmesi normaldir; güncelleme için `docker compose up --build -d`
kullanın. Başka uygulamalar durdurulmaz.

Web: http://localhost:18780 · API docs: http://localhost:18781/docs.
Yerel `.env` içindeki `COMPOSE_FILE` normal `docker compose` komutlarının da
yerel override'ı kullanmasını sağlar. Bu makineye özel `.env` git'e eklenmez.

## Kimlik doğrulama ve SSH

Mevcut kimlik bilgileri korunur; eksik admin/DB anahtarları rastgele oluşturulur.
`.env` dosyası yalnızca sahibi tarafından okunabilir (0600). UI'daki API key
alanına `.env` içindeki `HG_ADMIN_KEY` değerini girin; anahtarları paylaşmayın.
Kimlik doğrulaması varsayılan olarak zorunludur. `HG_ALLOW_ANONYMOUS=1` yalnızca
kasıtlı yerel geliştirme içindir ve kayıtlı kullanıcılar varken etkisizdir.

SSH otomatik kurulumu, `docker/ssh_known_hosts` içindeki doğrulanmış sunucu
anahtarlarını kullanır. Parmak izini hedef sunucunun konsolu gibi güvenilir bir
kanaldan doğrulayıp host anahtarını dosyaya ekleyin. Bilinmeyen/değişen anahtarlar
reddedilir. SSH parolası yalnızca kurulum sırasında bellekte kullanılır.
Uzak ajanlar için `GUARD_PUBLIC_URL` değerini, ajanın erişebildiği makine IP'si
ve 18780 portuyla değiştirin; `localhost` yalnızca aynı makinede uygundur.
Yerel production konteynerini yöneten host ajanında `STATS_SOCKET=127.0.0.1:18787`
ayarlayın; config içindeki 9999 konteyner portudur. `start-local.sh --prod`, API
metriklerini Compose ağı üzerinden `haproxy-prod:9999` adresine yönlendirir.

## Docker dışında geliştirme

Backend için `.env` yüklenmeli ve port açıkça seçilmelidir:

```bash
cd backend
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --env-file ../.env --port 18781
```

Frontend'de `npm run dev`, kökteki `.env` üzerinden 18782 portunu ve 18781 API
hedefini okur. Vite dolu portta sessizce başka bir porta geçmez.
Docker ve geliştirme backend'ini aynı anda aynı host portunda başlatmayın.
Docker dışında canlı dev metrikleri için `HAPROXY_STATS_ADDR=127.0.0.1:18784`
değerini uvicorn komutunun başında verin (`host.docker.internal` Docker içindir).

## Mevcut kurulumun yükseltilmesi

API imajı açılışta migration'ları çalıştırır. 0005 migration'ı eski SSH parola
sütununu kaldırır ve dağıtım dosyası snapshot'larını ekler. Dosya snapshot'ı
bulunmayan eski dağıtımlara rollback 409 ile reddedilir; config ve dosyaları
açıkça yeniden dağıtın. Güncel dosya/rollback protokolü için mevcut ajanları da
güncelleyip yeniden başlatın. Yalnızca Guard üzerinden taşınan dosyalar yönetilir.

## Sunucu seçimi

Üstteki **HAProxy server** seçimi Overview, Topology, Findings, Configuration,
Certificates & TLS, Security ve Assistant ekranlarının çalışma bağlamıdır.
**Load server config**, seçilen uzak sunucunun ajanından config ve ilişkili
dosyaları salt okunur getirir; **Control plane host** seçimi API makinesini okur.
Sunucu değiştirildiğinde analiz sonuçları temizlenir; her sunucunun çalışma
kopyası açık tarayıcı oturumu içinde ayrı tutulur. Sayfa yenilenince config
tekrar yüklenmelidir. Overview yalnızca seçilen sunucunun telemetrisini gösterir.

Uzak sunucunun sertifikaları kendi ajanından okunur. Assistant başka bir
sunucunun veya API makinesinin metriklerini bu sunucuya eklemez. Cluster'daki
sunucu envanteri, audit geçmişi, kayıtlı sürümler ve arka plan izleme ayarları
ortaktır; Cluster'da dağıtım hedefleri ayrıca açıkça seçilir. Config yüklemek,
sertifika listesini okumak veya analiz yapmak HAProxy'yi yeniden yüklemez.

## Sertifika bitiş tarihleri

**Certificate expiry** sayfası seçilen edge’in sertifikalarını bitiş tarihine
göre sıralar. Alan adı/SAN, dosya yolu, bitiş tarihi, kalan süre ve sertifikayı
veren kurum birlikte gösterilir. Overview’deki sertifika özeti bu sayfayı ilgili
filtreyle açar. Süresi dolanlar, 7 gün içinde dolacaklar ve 8–30 gün aralığındakiler
ayrı izlenir; tarihi bilinmeyen sertifikalar sağlıklı kabul edilmez.

Overview veya Certificate expiry açıkken envanter beş dakikada bir ajan üzerinden
yenilenir; ilk veri yoksa salt okunur bir sertifika listesi istenir. Eski ajanların
son okuması veritabanında saklanır. Ajan çevrimdışıysa veya envanter 15 dakikadan
eskiyse son verinin güncel olmadığı belirtilir. Sertifika olmayan sunucu boş
liste gösterir; okuma başarısızlığı boş/sağlıklı liste olarak yorumlanmaz.
