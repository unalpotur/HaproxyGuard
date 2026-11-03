# HAProxy Guard — kod tabanı incelemesi

İnceleme tarihi: 2026-11-03. Kaynak commit: `38b5dd7e`.
Bu belge statik kaynak incelemesini ve yerel Graphify indeks doğrulamasını kapsar.
Uygulama testleri, build ve canlı HAProxy dağıtımı çalıştırılmadı.

## Mimari ve giriş noktaları

| Bileşen | Kaynak | Sorumluluk |
|---|---|---|
| API | `backend/app/main.py` | FastAPI yaşam döngüsü, 47 HTTP/WebSocket rotası, servislerin birleştirilmesi |
| Parser | `backend/app/parser/` | HAProxy konfigürasyonunu `HaproxyConfig` modeline dönüştürme |
| Analyzer | `backend/app/analyzer/` | Kural kaydı, kategori bazlı kurallar ve `Finding` üretimi |
| Auto-fix | `backend/app/autofix/` | Düzeltme önerisi, diff, doğrulama ve DB'de rollback anlık görüntüsü |
| Kalıcılık | `backend/app/db.py`, `orm.py`, `backend/alembic/` | Async SQLAlchemy; yerelde SQLite, Compose'ta PostgreSQL |
| Operasyon | `cluster/`, `metrics/`, `alerts/`, `versions/` | Ajan yönetimi, stats socket, metrik yayını, bildirim ve sürümleme |
| Güvenlik | `authz/`, `security/`, `sslmgr/` | Principal/rol ve audit, konfigürasyon güvenliği, sertifika incelemesi |
| Asistan | `backend/app/assistant/` | Heuristik analiz; isteğe bağlı Anthropic anlatımı ve sanitizasyon |
| UI | `frontend/src/App.tsx`, `api.ts` | React 19, TypeScript 6, Vite 8; 11 sekme, ortak API istemcisi |
| Topoloji | `frontend/src/TopologyView.tsx` | React Flow ile HAProxy bağlantılarının gösterimi |
| Host ajanı | `scripts/haproxy_guard_agent.py` | Enrollment, heartbeat, HAProxy servis/config işlemleri |
| Dağıtım | `docker-compose.yml`, `docker/` | PostgreSQL + API + nginx/UI; geliştirme ve üretim HAProxy profilleri |

Temel akış: konfigürasyon metni → parser → analyzer → bulgular/topoloji →
auto-fix preview → düzeltilmiş metin ve diff. `FixEngine.apply()` başlangıç
metnini veritabanına kaydeder ve öneriyi döndürür; hosta gerçek dağıtım için
cluster/ajan akışı ayrıca incelenmelidir.

## İncelemede görülen noktalar

- `backend/app/main.py:157`: `/api/local-config` endpoint'i principal dependency
  kullanmadan yerel HAProxy konfigürasyonunu ve başvurulan map dosyalarını döndürüyor.
  Ayrıca `/api/fix/apply` ve `/api/fix/rollback` endpoint'lerinde de principal/rol
  kontrolü bulunmuyor. RBAC kapsamının endpoint bazında tamamlanması değerlendirilmeli.
- `backend/app/authz/registry.py`: hiç principal yoksa açık mod etkin ve istekler
  anonim admin sayılıyor. `HG_ADMIN_KEY` başlangıçta admin oluşturuyor; bu,
  yetki dependency'si olmayan endpoint'lere kendiliğinden koruma eklemiyor.
- `backend/app/autofix/engine.py`: `apply()` önerinin validation sonucunu bir
  engelleme koşulu olarak kullanmıyor. Bu yöntem hosta yazmıyor ancak geçersiz
  öneri için de sürüm kaydı oluşturabiliyor; çağıran akışların davranışı gözden geçirilmeli.
- `haproxyguard_analysis.md` eski durumu anlatıyor: veritabanı artık aktif;
  DB destekli servisler, Alembic ve Compose PostgreSQL servisi mevcut. Frontend'in
  mevcut stil kaynağı `frontend/src/App.css`; package manifestinde Tailwind yok.
- API yönlendirmeleri ve orchestration tek `main.py` dosyasında toplanmış.
  Alan bazlı `APIRouter` modülleri yetki sınırlarını ve bakım işini kolaylaştırabilir.

## Test envanteri

`backend/tests/test_*.py` altında 13 dosya ve AST ile sayılmış 139 test fonksiyonu
bulunuyor. Bu sayı parametrizasyon sonrası çalıştırılan test sayısı değildir.
`conftest.py`, DB kullanan testler için izole bellek içi SQLite sağlar.
CI backend pytest ve frontend build adımlarını içerir.

## Graphify indeksi

- Mod: yerel AST, `--code-only`; harici LLM çağrısı yapılmadı.
- Taranan kod dosyası: 106.
- `graphify-out/graph.json`: 1.175 düğüm, 3.285 ham ilişki.
- Kümeleme: 57 topluluk; raporun basitleştirilmiş grafiğinde 2.977 kenar.
- `graphify-out/GRAPH_REPORT.md`: graf raporu.
- `graphify-out/graph.html`: etkileşimli grafik.
- Doğrulama: `graphify query "FixEngine" --budget 500` kaynak/test bağlantılarını buldu.
- `diagnose multigraph`: eksik veya bulunamayan ilişki ucu yok.
- Kapsam sınırı: belgeler, görseller ve desteklenmeyen dosyalar indekslenmedi.
  Dört kod dosyasında sembol çıkarılmadı: `backend/pyproject.toml`,
  `frontend/eslint.config.js`, `frontend/src/main.tsx`, `frontend/vite.config.ts`.

Güncelleme: proje kökünde `graphify update .`.

## CodebaseMemory durumu

Bu oturumun kullanılabilir MCP araçlarında CodebaseMemory bulunamadı.
PATH, mevcut Codex MCP yapılandırması ve ilgili yerel süreçlerde de çalıştırılabilir
bir CodebaseMemory servisi tespit edilemedi. Bu nedenle CodebaseMemory indeksi
oluşturulmuş sayılmamalıdır; kurulum yolu veya çalıştırma komutu gerekli.
