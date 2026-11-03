# Debian / Ubuntu paketleri

İki paket üretilir:

- `haproxy-guard-agent`: Python ajanı ve systemd unit dosyası. Python dışında
  Python bağımlılığı yoktur. Mevcut native HAProxy veya Docker HAProxy ile çalışır.
- `haproxy-guard`: mevcut Docker Compose tabanlı yönetim sunucusu ve systemd unit
  dosyası. Bu paket Docker'ı kaldırmaz veya uygulamayı native servislere dönüştürmez.
  İlk başlatmada imajlar build edilir; internet ve yeterli disk alanı gerekir.

Hedef: Python 3.11+ ve systemd kullanan Debian 12/13, Ubuntu 24.04+.
Docker Compose v2 gereklidir. `apt` bağımlılık adları dağıtımın depolarında
bulunmuyorsa önce Docker'ın resmi apt deposundan Engine ve Compose plugin kurun.
Yapılandırılmadan servisler otomatik başlatılmaz veya enable edilmez.

## Paket üretimi

Windows, Linux veya macOS üzerinde Python 3.11+ ile:

```console
python packaging/debian/build.py
```

Çıktı: `dist/debian/haproxy-guard-agent_0.1.0-3_all.deb` ve
`dist/debian/haproxy-guard_0.1.0-3_all.deb`.
Bu sürüm `0.1.0-3` değerini kullanır; sonraki sürüm için build betiğine yeni `--version` değeri verin. Paketler `Architecture: all`;
kontrol sunucusunun Docker imajları kurulan makinenin mimarisinde build edilir.
Üretici yalnızca izin listesindeki kaynakları alır; `.env`, yerel DB, sanal
ortam, indeks, test verisi veya kimlik bilgisi pakete eklenmez.

## Yönetim sunucusu

```bash
sudo apt install ./haproxy-guard_0.1.0-3_all.deb
sudoedit /etc/haproxy-guard/control-plane.env
# GUARD_PUBLIC_URL: ajanların erişebildiği sunucu URL'sini yazın.
sudo systemctl enable --now haproxy-guard
sudo journalctl -u haproxy-guard -f
```

İlk kurulumda benzersiz `HG_ADMIN_KEY` ve `HG_DB_PASSWORD` üretilir; dosya
root:root ve 0600 modundadır. UI varsayılan `http://sunucu:8080` adresindedir;
UI'daki API key alanına bu dosyadaki `HG_ADMIN_KEY` değerini girin.
API doğrudan 8000 portunda da yayınlanır. Var olan DB'de anahtar/parola değişimi
ayrı yönetilir; env dosyasını değiştirmek mevcut admin tokenını veya PostgreSQL
parolasını değiştirmez. Yükseltmelerde mevcut değerler korunur.

Bu oneshot servis Compose yaşam döngüsünü yönetir. `active (exited)` konteynerlerin
kesintisiz sağlıklı olduğunun garantisi değildir; `docker compose ... ps` kullanın.
`systemctl stop haproxy-guard` konteynerleri durdurur, DB volume'unu silmez.
Bir paket yükseltmesi çalışan sunucuyu yeniden başlatabilir; bakım penceresi kullanın.
SMTP bildirimleri için `/etc/haproxy-guard/control-plane.env` içindeki `HG_SMTP_HOST`, `HG_SMTP_PORT`, `HG_SMTP_USERNAME`, `HG_SMTP_PASSWORD`, `HG_SMTP_FROM`, `HG_SMTP_TLS` (`starttls`, `ssl` veya açıkça seçilen `plain`) ve `HG_SMTP_TIMEOUT` değerlerini ayarlayın. Değişiklikten sonra servisi yeniden başlatın. İzleme UI'da etkinleştirilene kadar varsayılan olarak kapalıdır.

## Ajan

HAProxy'yi ayrıca kurun veya mevcut HAProxy'yi kullanın. Paket native HAProxy'yi
durdurmaz, yeniden yapılandırmaz ve Docker HAProxy konteyneri oluşturmaz.

```bash
sudo apt install ./haproxy-guard-agent_0.1.0-3_all.deb
sudoedit /etc/haproxy-guard-agent.env
# GUARD_URL, NODE_ID, NODE_TOKEN: Cluster > Enroll sonucundan doldurun.
# MANAGE_MODE=systemd veya docker; Docker için CONTAINER_NAME de ayarlayın.
sudo systemctl enable --now haproxy-guard-agent
sudo journalctl -u haproxy-guard-agent -f
```

### Otomatik sertifika yenileme

İsteğe bağlıdır ve varsayılan olarak kapalıdır. Node'da çalışan Certbot'un mevcut lineage ve challenge ayarları gerekir; yeni sertifika issuance akışı yine Cluster üzerinden elle başlatılır. Agent env dosyasında `CERT_AUTO_RENEW=1` ve isteğe bağlı `CERT_RENEW_INTERVAL=43200` (saniye, en az 300) ayarlanır. `/etc/haproxy-guard/renewals.json` içine lineage ile hedef PEM yolunu tam olarak eşleyin; dosya root tarafından okunabilir olmalıdır:

```json
{"certificates":[{"lineage":"example.com","pem_path":"/etc/haproxy/certs/site.pem","verify_host":"example.com","verify_port":443,"server_name":"example.com"}]}
```

`verify_host` isteğe bağlıdır; belirtilmezse served-certificate doğrulaması `not_configured` kalır. Varsa `verify_port` varsayılan 443, `server_name` ise `verify_host` değeridir. Endpoint bu HAProxy node'una yönlenmelidir. PEM yolu desteklenen dizinlerde olmalı; Docker HAProxy'de bind mount ile agent hostundan görünmelidir. Yenileme başarısız olursa deploy geri alınır. Agent env dosyasında `CERT_RENEW_CONFIG=/etc/haproxy-guard/renewals.json` bırakın; agent paketi `openssl` bağımlılığını kurar.

Native modda `haproxy`, Docker modunda `docker` ayrıca gereklidir. Ajan HAProxy
dosyalarına yazdığı ve servis yönettiği için root olarak çalışır. Kimlik durumu
`/var/lib/haproxy-guard-agent/state.json` altında saklanır. Eski otomatik enrollment
kurulumundan geçerken root'un `~/.haproxy-guard-agent/state.json` dosyasını bu yola
0600 moduyla taşıyın veya `NODE_ID` + `NODE_TOKEN` değerlerini env dosyasına yazın.

Docker HAProxy için config **dizinini** mount edin:
`-v /etc/haproxy:/usr/local/etc/haproxy:ro`. Ajan host dosyasını günceller;
eşleşen bind mount varsa üzerine `docker cp` çalıştırmaz.
Compose üretim profilinde özel dizin için `HAPROXY_CONFIG_DIR` kullanın; dosyanın
bu dizinde `haproxy.cfg` adında bulunması gerekir. Eski `HAPROXY_CFG` Compose mount
ayarının yerine bu değişken geçmiştir; ajan tarafındaki `HAPROXY_CFG` hâlâ dosya yoludur.

## Güncelleme ve kaldırma

Yeni `.deb` dosyasını yine `apt install ./dosya.deb` ile kurun. `/etc` dosyaları
dpkg conffile olarak korunur; yerel değişiklik varsa dpkg seçiminizi sorabilir.
Paket unit dosyaları `/usr/lib/systemd/system` altındadır; yerel unit değişikliği
için `systemctl edit` kullanın.

```bash
sudo apt remove haproxy-guard-agent   # servis durur; /etc ayarları kalır
sudo apt purge haproxy-guard-agent    # paketin /etc ayarları da silinir
sudo apt remove haproxy-guard         # sunucu durur; DB volume'u kalır
```

HAProxy konfigürasyonu, ajan kimlik durumu ve Docker DB volume'ları purge sırasında
da otomatik silinmez. Bu verileri silmek ayrı ve bilinçli bir işlemdir.

## Mevcut kurulumlardan geçiş

Manuel kurulum `/etc/systemd/system/haproxy-guard-agent.service` oluşturmuşsa
bu unit paket unit'ini gölgeler. Önce mevcut unit/env/state dosyalarını yedekleyin,
ajanı durdurun, eski unit'i `/etc/systemd/system` dışına taşıyın ve
`systemctl daemon-reload` çalıştırın. Ardından paketi kurup env dosyasını doldurun.

Mevcut Compose kurulumunu aynı makinede ikinci kez başlatmayın: port çakışması
ve farklı proje adına bağlı yeni DB volume'u oluşabilir. Önce DB yedeği alın,
eski Compose proje/volume adını ve kimlik bilgilerini belirleyip bir veri taşıma
planıyla geçin. Paket servisi `haproxy-guard` Compose proje adını kullanır.

`scripts/install.sh`, `scripts/bootstrap.sh` ve UI'ın SSH otomatik kurulum yolu
henüz eski akışlardır; `.deb` kullanmak için yukarıdaki paket kurulumunu seçin.
Özellikle bootstrap/SSH akışının HAProxy konteynerini değiştiren adımlarını
mevcut trafik taşıyan makinelerde paket geçiş yöntemi olarak kullanmayın.

Linux'ta gerçek dpkg/systemd/Docker yaşam döngüsü doğrulaması ayrı gereklidir.
CI'ya dpkg kurulum/yükseltme/kaldırma kontrolleri eklenmiştir; yerel Windows
doğrulaması arşiv yapısını ve ajan regresyonlarını kapsar.
