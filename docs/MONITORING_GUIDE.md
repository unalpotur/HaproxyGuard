# İzleme ve bildirim kılavuzu

Bu kılavuz, kontrol sunucusunun kalıcı izleme ve bildirim ayarlarını açıklar. SMTP sırlarını yalnızca sunucudaki root erişimli `/etc/haproxy-guard/control-plane.env` dosyasında tutun; gerçek alıcı adreslerini ekiplerinize göre arayüzde tanımlayın.

## SMTP e-postası

Debian paketindeki env dosyasına `HG_SMTP_HOST`, `HG_SMTP_PORT`, `HG_SMTP_USERNAME`, `HG_SMTP_PASSWORD`, `HG_SMTP_FROM`, `HG_SMTP_TLS` ve `HG_SMTP_TIMEOUT` değerlerini girin. Mod `starttls` (varsayılan), `ssl` veya `plain` olabilir; `plain` yalnızca güvenilir ağlarda kullanılmalıdır. Port varsayılanı 587'dir; SSL için 465 seçin. Kimlik doğrulama kullanmıyorsanız kullanıcı adı ve parola boş bırakılabilir. Dosya izinlerini `root:root` ve `0600` olarak koruyun. Değişiklikten sonra `sudo systemctl restart haproxy-guard` çalıştırıp servisin durumunu ve günlüklerini inceleyin. Teslimat geçmişinde başarılı/başarısız gönderimleri ve yeniden denemeleri kontrol edin; yalnızca kaydedilmiş ayarlar e-posta teslim edildiğini kanıtlamaz.

## Alarm davranışı

Kalıcı scheduler değerlendirme döngüsü API başlatılırken kurulur; ancak arka plan değerlendirme ve bildirim yalnızca UI'da izlemeyi etkinleştirip ayarları kaydettikten sonra çalışır. Varsayılan durum kapalıdır. Yoklama aralığı 30 saniyedir (5–3600 arasında ayarlanabilir). Tek API worker kullanılması önerilir.

Sertifika bitiş uyarıları 30, 14, 7 ve 1 gün kala; süresi dolmuş sertifikalar için ayrıca kritik olay olarak üretilir. Backend DOWN geçişi 30 saniye, UP recovery geçişi 10 saniye debounce uygular. Aynı olay tekilleştirilir; varsayılan hatırlatma aralığı 24 saattir (en az 60 saniye). Node çevrimdışıysa üye bildirimleri bastırılır. Acknowledge, mevcut koşul ve recovery e-postalarını susturur; sertifika uyarısı daha acil eşiğe yükselirse, önem seviyesi artarsa veya olay yeniden oluşursa bildirimler tekrar başlar. Zamanlı bakım penceresi bitene kadar eşleşen e-postalar ertelenir.

Her alıcı için kalıcı kuyruk ve teslimat geçmişi tutulur. Başarısız denemeler 30 saniyeden başlayıp en fazla bir saate çıkan artan aralıklarla, en çok sekiz kez denenir. Kısmi alıcı kabulü tekrar gönderilmez. SMTP teslimatı en az bir kezdir; süreç çökmesinde SMTP kabul edilmiş bir e-posta yinelenebilir. Çoklu olay özeti gönderilmez.

## Otomatik sertifika yenileme

Otomatik yenileme agent env dosyasında `CERT_AUTO_RENEW=1` ile açıkça etkinleştirilir; `CERT_RENEW_CONFIG=/etc/haproxy-guard/renewals.json` yolunu kullanın; varsayılanı `0`'dır. `CERT_RENEW_INTERVAL` saniye cinsindendir (varsayılan `43200`, en az `300`). Yenileme ilkeleri UI'da yönetilmez. Root tarafından okunabilir `/etc/haproxy-guard/renewals.json` dosyasında mevcut Certbot lineage adı ile hedef PEM yolunu açıkça eşleyin:

```json
{"certificates":[{"lineage":"example.com","pem_path":"/etc/haproxy/certs/site.pem","verify_host":"example.com","verify_port":443,"server_name":"example.com"}]}
```

`verify_host` isteğe bağlıdır. Verilmezse dışarıdan sunulan sertifika kontrolü `not_configured` olur; dağıtımın başarıyla doğrulandığı iddiası yapılmaz. Verilirse `verify_port` varsayılanı 443, `server_name` varsayılanı `verify_host` olur. Doğrulama adresi doğrudan bu HAProxy node'una ulaşmalıdır, aradaki başka yük dengeleyiciye değil. Lineage önceden mevcut olmalı; Certbot ve challenge/yenileme ayarları node'da çalışır durumda olmalıdır. PEM hedefi açıkça belirtilir; Guard dosya adını lineage'dan tahmin etmez. Docker HAProxy kullanıyorsanız hedef dosya agent hostundan bind mount ile görünür olmalıdır.

Agent yenilemeden sonra PEM'i doğrular, HAProxy yapılandırmasını kontrol eder ve reload eder; başarısızlıkta önceki dosyayı geri yükler. Yeni sertifika üretimi yine elle başlatılan `cert-issue` işlemidir.

## Geri alma ve doğrulama sınırları

Bir ayar değişikliğinden önce mevcut server/agent env dosyalarını, `renewals.json` dosyasını ve monitoring UI değerlerini güvenli yedekleyin. Sorun çıkarsa önceki değerleri geri yükleyip servisi yeniden başlatın; agent env dosyasında `CERT_AUTO_RENEW=0` yapın ve agent/HAProxy durumunu kontrol edin. Sertifika dosyalarını elle geri yüklemek gerekirse önceki PEM yedeğini ve HAProxy yapılandırma doğrulamasını kullanın.

Bu kılavuz kurulum ortamında canlı SMTP teslimatı, gerçek backend geçişi veya ACME yenilemesi doğrulamaz. Uygulamadan sonra kontrollü test bildirimi, olay geçmişi, servis günlükleri ve gerçek dış TLS kontrolüyle her katmanı ayrı doğrulayın.




## Geli?tirme do?rulamas?

180 backend testi ge?ti; 4 test ortam gereksinimleri nedeniyle atland?. 46 ger?ek taray?c? kontrol? ve 2 paket i?erik testi ge?ti. ?zole veritaban? ve localhost SMTP/webhook al?c?lar?yla 8 entegrasyon senaryosu do?ruland?. D?? SMTP, ger?ek ACME ve Ubuntu canl? kurulum testi yap?lmad?.
