# Mantık ve kurulum incelemesi — 2026-11-03

İnceleme kapsamı: ajan deploy/heartbeat akışı, cluster rollback ve mevcut
shell/SSH kurulumları. Bu, tüm projede hata bulunmadığına dair bir garanti değildir.

## Düzeltilenler

1. **Reload hatasında diskte geçersiz yeni config kalması.** Ajan eski dosyayı
   yedekliyor fakat reload/copy başarısız olunca geri yüklemiyordu. systemd ve
   Docker apply akışları şimdi dosyayı geri yükler; geri yükleme hatası ayrıca
   raporlanır. Bu, başarılı bir sinyalden sonra HAProxy worker'ının sağlık
   doğrulamasının yapıldığı anlamına gelmez.
2. **Read-only bind mount üzerine `docker cp`.** Mevcut Docker kurulumları config'i
   read-only bağlıyordu; ajan host dosyasını güncelledikten sonra aynı yere
   `docker cp` deniyordu. Ajan eşleşen bind mount'u inspect eder ve host dosyası
   üzerinden günceller. Compose üretim profili artık config dizinini bağlar.
   Ayrıca üretim konteynerinin adı, ajan/betik varsayılanıyla eşleşmesi için
   açıkça `haproxy-prod` olarak tanımlanmıştır.
3. **Heartbeat başarısızlığında işlem sonucunun kaybı.** `last_action_result`, HTTP
   isteği başarılı olmadan temizleniyordu. Artık başarılı yanıttan sonra temizlenir.
   Sunucunun yanıtı kaybolduğunda yeniden gönderilen komutların tam bir exactly-once
   garantisi hâlâ yoktur; bunun için uçtan uca action ID/ack protokolü gerekir.
4. **Aynı zaman damgasında yanlış rollback.** Cluster rollback sırası yalnızca
   `created_at` kullanıyordu. Artık pozitif dağıtım sürümleri azalan sürüm numarasıyla
   sıralanır. Testte aynı zaman damgası zorlanır.

## Devam eden önemli sorunlar

- **Yetki kapsamı eksik:** `backend/app/main.py` içindeki `/api/local-config`,
  `/api/fix/apply`, `/api/fix/rollback` gibi endpoint'lerde principal dependency
  yok. Admin anahtarı tanımlamak bu endpoint'leri kendiliğinden korumaz.
- **Ek dosyalı deploy eksik:** heartbeat `desired_files` taşıyor, ajan içinde
  `write_aux_files()` bulunuyor ancak ana deploy döngüsü bunu çağırmıyor.
  Sertifika/map dosyasına bağımlı taşımalar config validation aşamasında takılabilir.
  Config ve yardımcı dosyalar birlikte, geri alınabilir biçimde uygulanmalı.
- **Rollback hedefi başarılı sürüm garantisi vermiyor:** sürüm sırası düzeltildi
  ancak mevcut davranış ikinci en yeni aday konfigürasyonu seçer; yalnızca daha
  önce gerçekten uygulanmış sürüme dönme garantisi yok. Ayrıca eski sürümün
  yardımcı dosyaları için sürümlü snapshot bulunmuyor.
- **Eski bootstrap/SSH kurulumunun kesinti riski:** `scripts/bootstrap.sh` mevcut
  system HAProxy'yi yeni Docker HAProxy sağlığı doğrulanmadan durdurup disable eder,
  aynı adlı konteyneri kaldırır. Ajan script'ini yalnızca çalışma dizininde bulursa
  kopyalar, ancak bulamazsa bile servisi başlatmaya devam eder. Python ön kontrolü yok.
- **SSH shell üretiminde kaçış eksik:** `_ssh_deploy()` host/user/password/URL ve
  benzeri değerleri shell metnine gömüyor. Özellikle tek tırnak içeren parola akışı
  bozabilir; shell enjeksiyonu riski de var. `StrictHostKeyChecking=no` kullanılıyor.
  Bu yol `.deb` indirme + doğrulama + apt kurulumuna dönüştürülmeli; sırlar shell
  komut satırına gömülmemeli.
- **Kurulum varsayılanları tutarsız:** eski SSH/bootstrap akışı 7000 portunu
  varsayıyor, Compose UI 8080 ve API 8000. `GUARD_PUBLIC_URL` gerçek erişilebilir
  adresle ayarlanmazsa uzak ajan kendi localhost'una bağlanmayı dener.

## Yeni paket akışı

`packaging/debian/` altında iki architecture-independent `.deb` üretilir:
ajan + systemd ve mevcut Docker Compose sunucusu + systemd. İlk kurulumda
servis otomatik başlamaz; ayarlar girilip enable edilir. Paket kurulumu mevcut
HAProxy'yi durdurmaz/değiştirmez. Sunucu için benzersiz başlangıç anahtarları
oluşturulur. Bu anahtarlar yukarıdaki yetki eksiklerini tek başına çözmez.

Paket formatı ve içerik testleri yerel Windows ortamında çalıştırılır. Gerçek
apt/dpkg kurulum/yükseltme/kaldırma kontrolleri Ubuntu CI işi olarak eklenmiştir;
bu inceleme sırasında Ubuntu CI henüz çalıştırılmış değildir. Canlı systemd/Docker
ve HAProxy reload davranışı Ubuntu üzerinde ayrıca doğrulanmalıdır.

Kurulum ve geçiş: [Debian paketleri](../packaging/debian/README.md).
