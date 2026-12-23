# HAProxy Guard kullanım kılavuzu

## İlk oturum

Panelin HTTPS adresini açın. Giriş ekranındaki Türkçe veya English düğmesi dili değiştirir. Tercih bu tarayıcıda saklanır. Kılavuz düğmesi giriş ekranında ve yan menüde bulunur.

Demo bağlantısı (`/?demo=1`) örnek bir mağazayı açar. Normal trafik, bir üyenin kapalı olması ve tüm üyelerin kapanması senaryolarını deneyin. Örnek ölçümler tarayıcıda üretilir. Çıkış düğmesi panele döner.

Oturum açıkken sunucu seçicisinden hedefi doğrulayın. Oturum tabanlı panelde kullanıcı adı ve parolanızı kullanın. API anahtarı isteyen eski kurulumlarda yöneticinin verdiği yetkiye uygun API anahtarını yalnızca güvenilir bir tarayıcıya girin. Bu mod anahtarı tarayıcının yerel deposuna kaydeder. Ajanın NODE_TOKEN değeri sadece ilgili sunucu içindir.

## İzleme ve dağıtım

1. Genel bakışta son bildirim zamanını ve HAProxy durumunu kontrol edin. Çevrimdışı bir ajanın ölçümleri eski olabilir.
2. Havuz üyelerini inceleyin. Planlı kapanışta bakım süresini belirleyin. Alarmı susturmak trafiği değiştirmez. Süresiz istisnaları düzenli gözden geçirin.
3. Sertifika sürelerinde bitiş tarihini ve envanterin son okunma zamanını kontrol edin. Otomatik yenileme için alan adı doğrulamasının erişilebilir olması gerekir.
4. Dağıtımdan önce hedefi ve geçerli yapılandırmanın yedeğini doğrulayın. Farkları inceleyip doğrulamayı çalıştırın. Dağıtım sonrasında sürüm, servis durumu ve trafik metriklerini kontrol edin. Hata varsa geri dönüş sonucunu ve ajan günlüğünü inceleyin.

## Linux ajanı

Komutlar yönetim sunucusunda, projenin ana dizininde çalıştırılır. Docker Compose API hizmeti çalışmalı ve komutu çalıştıran hesap Docker erişimine sahip olmalıdır. Hedefte Python 3, curl, systemd, çalışan HAProxy ve standart /etc/haproxy/haproxy.cfg dosyası gerekir. SSH sunucu kimliğini doğrulayın ve known_hosts kaydını hazırlayın. SSH anahtarı etkileşimsiz çalışmalı, hedef hesap gerekli sudo işlemlerini parola istemeden yapabilmelidir.

Yeni sunucu için örnek adresleri, kullanıcıyı, anahtar yolunu ve hedefin güvendiği API adresini değiştirin. HTTPS adresi ajan isteklerine izin vermelidir.

```sh
python3 scripts/update-agent.py 192.0.2.20 --user ubuntu --identity ~/.ssh/edge --install --endpoint https://guard.example.org
```

Önceden kurulmuş yerel tünelde hedef açısından erişilebilir bir http://127.0.0.1:PORT adresi de kullanılabilir. Komut tünel oluşturmaz. Kurulum hedefi kontrol eder, kayıt açar ve servisi başlatır. Kayıt sonrasında işlem yarıda kalırsa tekrar kayıt açmadan önce paneldeki düğümü ve hedefteki servis dosyalarını inceleyin. Mevcut kayıtlı sunucuda --install paketle gelen sürümü uygular. Aynı dosya zaten kuruluysa işlem yapmaz.

## Panelden ajan güncelleme

**Küme → Ajan yönetimi** bölümünde imzalı paket sürümü ve her sunucunun mevcut sürümü görüntülenir. İşlem için yönetici hesabı gerekir. Ajanlar güncellemeleri mevcut kimlik doğrulamalı bağlantılarından alır. Panelde güncelleme için SSH parolası veya özel anahtar girilmez.

- Tek ajan için satırdaki **Güncelle** düğmesine basın. İşlem hemen sıraya girer.
- Birden fazla ajanın solundaki kutuları işaretleyip **Seçilenleri güncelle** düğmesine basın. Hedef IP listesini doğrulayın. Her hedef ilk uygun bağlantısında paketi alır. Aynı anda yeniden başlayabildikleri için kritik sistemlerde önce tek bir sunucuda deneyin.
- **Otomatik** açıkken daha yeni imzalı sürüm ilk uygun bağlantıda kurulur. Kapatmak başlamış işlemi iptal etmez. Başarısız bir paket aynı sunucuda otomatik olarak tekrar denenmez.
- **Güncelleme geçmişi** her ajan için son 30 girişimi saklar. Veriler üç saniyede bir yenilenir. Onay gelmezse ajan sürümünü ve hedefteki ajan günlüğünü kontrol edin.
- **İlk kurulum gerekli** eski ajan veya imza anahtarı uyumsuzluğu anlamına gelir. Hedefte systemd, OpenSSL, flock ve kök yetkili standart ajan servisi bulunmalıdır. Güvenilir yönetim bağlantısıyla güncel ajanı ve doğruladığınız açık anahtarı /opt/haproxy-guard/agent-release.pem konumuna kurun. Anahtar ve betik root sahipliğinde, grup ve diğer kullanıcılar için yazmaya kapalı olmalıdır. Yeni --install kurulumları yönetim sunucusundaki açık anahtarı da aktarır.

### Yönetici için paket hazırlama

İlk kurulumda OpenSSL ile en az 3072 bit RSA imzalama anahtarı oluşturun. Özel anahtarı proje ve konteyner dışında, yalnızca sahibi okuyabilecek şekilde saklayın. Mevcut anahtarı değiştirmek ajanlarda güvenilen açık anahtarın da güvenli kanaldan yeniden kurulmasını gerektirir.

İncelenen scripts/haproxy_guard_agent.py sürüm numarasını artırıp test ettikten sonra proje ana dizininde çalıştırın.

```sh
python3 scripts/publish-agent.py ~/.config/haproxy-guard/agent-release.key
```

Komut scripts/agent-release.pem ve scripts/agent-release.json üretir. API bu dosyaları salt okunur bağlanan scripts dizininden okur. Otomatik güncelleme etkin ajanlar için bu işlem dağıtımı başlatır. Ajan imzayı ve artan sürüm numarasını denetler. Yerel zamanlayıcı yeni sürümün bağlantısı doğrulanmazsa yaklaşık 100 saniye sonra önceki betiği geri yükleyip ajanı yeniden başlatır. Normal bildirim aralığı 5–10 saniyedir. Sürüm 2.9.1 iki başarılı bildirim bekler.

## Alternatif SSH zamanlayıcısı (eski yöntem)

Aynı ajan için panel otomasyonu ve SSH zamanlayıcısını birlikte çalıştırmayın.


Aşağıdaki örnekler yalnızca laboratuvar sunucusunu hedefler. İlk komut ön kontrol yapar. İkinci komut incelenmiş yerel ajan dosyasını bu IP için hazırlar. Üçüncü komut yönetim sunucusunda saatlik kontrolü açar ve burada da parolasız sudo gerektirir.

```sh
python3 scripts/update-agent.py 192.0.2.20 --user ubuntu --identity ~/.ssh/edge
python3 scripts/update-agent.py 192.0.2.20 --user ubuntu --identity ~/.ssh/edge --stage
python3 scripts/update-agent.py 192.0.2.20 --user ubuntu --identity ~/.ssh/edge --enable-auto
systemctl list-timers hg-rollout-192.0.2.20.timer
journalctl -u hg-rollout-192.0.2.20.service -n 20
```

Zamanlayıcı yalnızca daha yeni bir sürüm numarası taşıyan onaylı yerel ajanı yükler. Her yeni sürüm için --stage işlemini tekrarlayın. Proje dizinini, SSH anahtarını ve ~/.local/share/haproxy-guard/releases dizinini yetkisiz yazmaya karşı koruyun. Ajan güncellemesi doğrulanamazsa hedefteki geri dönüş zamanlayıcısı önceki dosyayı geri yükler.

Saatlik kontrolü kapatmak için aşağıdaki komutu çalıştırın.

```sh
python3 scripts/update-agent.py 192.0.2.20 --user ubuntu --identity ~/.ssh/edge --disable-auto
```


## Güvenlik ve üretim hazırlığı

### Panel ağı

Linux üzerinde paneli kurarken ikinci ve sonraki bağımsız değişkenlere izin verilen CIDR ağlarını yazın. İlk kurulumda liste verilmezse sunucunun IPv4 /24 ağı kullanılır. Sonraki çalıştırmalarda mevcut liste, yeni bir liste belirtilene kadar korunur. Erişimi değiştirmeden önce bağlı olduğunuz yönetim adresinin kapsamda olduğunu doğrulayın.

```sh
python3 scripts/setup-panel.py 192.0.2.10 192.0.2.0/24
docker compose -f docker-compose.yml -f docker-compose.panel.yml up -d --build db api web
```

Ağ listesi ~/.config/haproxy-guard/tls/access.conf dosyasındadır. Listeyi elle değiştirdikten sonra `docker compose exec -T web nginx -t` ve ardından `docker compose exec -T web nginx -s reload` çalıştırın. Nginx bağlantıyı kuran adresi kontrol eder. Doğrudan API portu ajan ve API anahtarı trafiği için ayrıdır. Panel oturumları yalnızca tanımlı HTTPS geçidi üzerinden açılır. API portunu güvenilir ağlarda tutun. Genel internet erişimi için ayrıca güvenlik duvarı ve güvenilir TLS sertifikası planlayın.

### İki adımlı doğrulama

1. Yönetici olarak Güvenlik bölümünde panel parolanızı girip **Kuruluma başla** seçeneğine basın.
2. Doğrulama uygulamasına ekrandaki anahtarı zaman tabanlı, 6 haneli ve 30 saniyelik kod olarak ekleyin.
3. Beş dakika içinde panel parolanızı tekrar girin. Uygulamadaki güncel kodla **Doğrula ve aç** seçeneğine basın.
4. Sekiz tek kullanımlık kurtarma kodunu parola yöneticinize kaydedin. Kurulumda kullandığınız kodu yeniden kullanamazsınız. Yeni oturum açarken bir sonraki kodu bekleyin.
5. Telefon değişiminde mevcut kod veya kurtarma koduyla doğrulamayı kapatıp yeni cihazda yeniden kurun. Saat senkronizasyonu açık olmalıdır.

Panel oturumları tek API çalışanının belleğindedir. Yeniden başlatma oturumları sonlandırır. İkinci faktör ayrı bir şifrelenmiş dosyada saklanır. ~/.config/haproxy-guard/panel-state ve panel.env dosyasını yetkisiz erişime kapalı ve birbirinden ayrı yedekleyin.

### API hesapları

Güvenlik bölümünde her entegrasyona ayrı bir hesap oluşturun. İzleyici okuma, operatör dağıtım ve yönetici erişim yönetimi için kullanılır. API anahtarı yalnızca oluşturulurken gösterilir. Rolü açılır listeden değiştirebilir, **Erişimi kaldır** ile anahtarı iptal edebilirsiniz. API hesapları interaktif panel parolası sağlamaz. API anahtarlarını oturum açma kodları gibi koruyun. Ana yönetici ve kendi hesabınız arayüzden silinemez.

### PostgreSQL yedekleme ve geri yükleme

GnuPG, OpenSSL, flock ve Docker Compose gereklidir. Komutları yönetim sunucusunda projenin ana dizininde çalıştırın.

```sh
bash scripts/schedule-backup.sh
systemctl list-timers hg-db-backup.timer
journalctl -u hg-db-backup.service -n 20
archive=$(bash scripts/database-backup.sh backup)
bash scripts/database-backup.sh verify "$archive"
bash scripts/database-backup.sh restore "$archive" hg_restore_review
```

Zamanlayıcı her gün yerel saatle 03.15’te çalışır. Otuz günü dolduran eski arşivler başarılı yedeklerden sonra temizlenir. Arşivler ~/.local/share/haproxy-guard/backups, çözme anahtarı ~/.config/haproxy-guard/database.key altındadır. Şifreli arşivlerin ve anahtarın ayrı, güvenli, sunucu dışı kopyalarını saklayın. PostgreSQL yedeği panel durum dosyalarını, ajan imzalama anahtarını, .env dosyasını, HAProxy dosyalarını veya sertifikaları içermez.

**verify** yeni bir geçici veritabanına tam geri yükleme yapar ve test veritabanını kaldırır. **restore** yalnızca yeni bir hg_restore_ adlı veritabanı oluşturur. Çalışan veritabanını değiştirmez. Kurtarma sırasında şema ve kayıtları doğrulayın. Gerçek geçişten önce yazmaları durdurun, güncel yedek alın ve API bağlantısını doğrulanan veritabanına yönlendirin. Sonraki yedekleme işini de seçilen veritabanına göre düzenleyin.

## Küme işlemleri

### Erişilebilirlik ve SLA

Küme ekranında 1, 7 veya 30 günlük dönemi ve hedef oranı seçin. PDF ve Excel düğmeleri seçilen dilde rapor oluşturur. Tamamlanan her UTC dakikasında ajan tarafından bildirilen HAProxy çalışma durumu esas alınır. Aynı dakikada durdu bildirimi alınırsa o dakika kapalı sayılır. Ölçüm kayıtları yaklaşık 31 gün tutulur.

Gösterilen yüzde, aktif dakika sayısının ölçüm alınan aktif ve kapalı dakikaların toplamına bölünmesiyle hesaplanır. Kayıttan önceki süre değerlendirilmez. Ölçüm alınmayan dakika varsa hedef sonucu eksik görünür. HTTP yanıt sürelerini veya son kullanıcının hizmete erişimini ölçmek için ayrıca dış izleme kullanın.

### Canlı karşılaştırma

Karşılaştır sekmesinde çevrimiçi iki farklı sunucu seçin. Operatör veya yönetici, A ve B sunucularındaki haproxy.cfg dosyalarını okuyabilir. Eksi işaretli satırlar A'da, artı işaretli satırlar B'de bulunur. Harita ve sertifika içerikleri karşılaştırmaya dahil edilmez. Çalışma kopyası değişmez. Ekran görüntülerini paylaşmadan önce gizli değerleri kontrol edin.

### Zamanlanmış ve kademeli dağıtım

Çalışma kopyasını hazırlayıp hedef sürümler ve dosya bağımlılıklarını inceleyin. Dağıtım planları sekmesinde hedeflere sırayla tıklayın. İlk denemede grup boyutunu 1 seçin. Başlangıcı tarayıcının yerel saatine göre belirleyin veya hemen başlamak için boş bırakın. Grup aralığı saniye cinsindendir. Onay penceresinde adresleri tekrar kontrol edin.

Plan PostgreSQL'de saklanır. Zamanlayıcı çalışma anında yetkiyi, hedefin ilk yapılandırma özetini, çevrimiçi durumunu ve hedefte doğrulama desteğini kontrol eder. Önceki gruplar beklenen sürümü ve özeti bildirmeden sonraki grup gönderilmez. Hata, çakışma veya 180 saniyelik onay süresi aşımında plan durur. Başlama zamanı beş dakikadan fazla geçmiş grup atlanır ve plan durur. Başarılı gruplar çalışmaya devam eder. İptal yalnız gönderilmemiş grupları etkiler. Gönderilmiş işin son durumunu sunucu geçmişinde doğrulayın.

### Sürüm yönetimi

Panelden yalnız yetkili yöneticiler bakım isteği oluşturabilir. Yönetim makinesindeki görev dosyası ve onay listesi API konteyneri dışında tutulur. Bu kurulum varsayılan haproxyguard_api:latest ve haproxyguard_web:latest Compose imaj adlarını kullanır. Docker soketi API konteynerine bağlanmaz.

1. Yönetim kullanıcısının ~/.config/haproxy-guard/maintenance-hosts.json dosyasına yalnız izin verilen hedefleri ekleyin. Örnek biçim aşağıdadır.

```json
{
  "192.0.2.10": "local",
  "192.0.2.11": {"user":"ubuntu","identity":"/home/operator/.ssh/lab"}
}
```

2. Önceden doğrulanmış SSH makine anahtarlarını, oturum açma yetkisini, Docker erişimini ve parolasız sudo gereksinimini kontrol edin. Bakım betiklerini ve proje dizinini yetkisiz yazmaya karşı koruyun. Yönetim kullanıcısı ile proje dizininde `bash scripts/enable-maintenance.sh` çalıştırın.
3. HAProxy paketini kontrol etmeden önce hedefteki APT dizinini güncelleyin. **Sürümleri kontrol et** mevcut yerel dizini okur ve mevcut yapılandırmayı doğrular. Yalnızca daha yeni aday paket varsa yükseltme açılır. Ubuntu, systemd ve standart /etc/haproxy/haproxy.cfg yolu desteklenir. Ek paket değişimi gerektiren işlemler engellenir. Eski ve yeni paketler indirilemez veya iki ikili dosya da doğrulamayı geçemezse kurulum yapılmaz. İşlem HAProxy servisini yeniden başlatır. Bakım penceresi kullanın. Sağlık kontrolü başarısız olursa eski pakete dönüş denenir.
4. Panel güncellemesi için yerel olarak doğrulanmış API ve web imajlarını ayrı etiketlerle hazırlayın. Örneğin `python3 scripts/maintenance.py stage 5.0.2 hg-api:candidate hg-web:candidate` çalıştırın. Aynı sürüm etiketini farklı imajlar için tekrar kullanmayın. Seçilen etiket, bu kurulumun yerel dağıtım numarasıdır.
5. **Paneli güncelle** ile onaylanan imajları devreye alın. Yedek alındıktan sonra servisler güncellenir, HTTPS sağlık, giriş ve çalışan imaj kontrolleri yapılır. Başarısız olursa eski imajlara dönülür. Veritabanı şeması otomatik geri alınmaz. Şema değişikliklerinin eski sürümle uyumunu önceden sınayın. Bakım sırasında panel ve API kısa süreli erişilemez olabilir. Tekrar oturum açmanız gerekebilir.
6. Sonucu Sürüm yönetimi sekmesinden veya `journalctl -u hg-maintenance.service` ile inceleyin. Bu işlev ajan güncelleme kanalından bağımsızdır.
