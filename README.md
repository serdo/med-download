# Med Download

Linux masaüstü dağıtımları için geliştirilmiş; çok parçalı hızlandırma, duraklat/sürdür, açık video/akış kalite seçimi ve tarayıcı yakalama desteğine sahip tam Türkçe indirme yöneticisi.

## Özellikler

- **Çok Parçalı İndirme Motoru (`aria2c` JSON-RPC):** Dosyaları birden fazla parçaya bölerek yüksek hızda indirir; duraklatma, kaldığı yerden sürdürme ve hız limiti desteği sunar.
- **Video ve Akış Analizi (`yt-dlp` + `FFmpeg`):** Açık MP4, WebM, HLS (`.m3u8`) ve DASH (`.mpd`) bağlantılarını analiz eder; **4K / 1080p / 720p** gibi seçenekleri en yüksekten en düşüğe sıralar, ayrı gelen ses ve görüntüyü FFmpeg ile kayıpsız birleştirir. DRM korumalı yayınları tespit ederek kullanıcıyı uyarır.
- **Kalıcı Veritabanı ve Oturum Kurtarma (`SQLite`):** İndirme geçmişini yerel SQLite veritabanında saklar; ani kapanma sonrasında yarım kalan indirmeleri otomatik olarak **Duraklatıldı** durumuna alıp devam ettirilebilir hale getirir.
- **Tam Türkçe Masaüstü Arayüzü (`PySide6`):** Canlı hız, yüzde, kalan süre takibi, sistem tepsisi (system tray) simgesi ve bildirimler içerir.
- **Tarayıcı Eklentisi (`Manifest V3`):** Brave, Google Chrome, Chromium ve Firefox uyumlu eklenti ile 5 MB üzeri dosyaları veya bilinen arşiv/medya uzantılarını otomatik yakalar ve sağ tık menüsü sunar.
- **Uygulama İçi `yt-dlp` Güncelleyici:** Tek tıkla en güncel `yt-dlp` sürümünü yerel araç dizinine (`~/.local/share/med-download/bin/yt-dlp`) indirip doğrular.

## Hızlı Kurulum (Debian / Ubuntu / Mint / Arch / Fedora)

```bash
git clone https://github.com/serdarname/med-download.git
cd med-download
./setup.sh
```

## Tarayıcı Eklentisi Kurulumu

1. **Med Download** uygulamasını açın ve üst çubuktaki **Tarayıcı Eklentisi** düğmesine tıklayın (ilk açılışta otomatik açılır).
2. **Brave / Chrome / Chromium** için `brave://extensions` veya `chrome://extensions` sayfasını açıp **Geliştirici modu**nu etkinleştirin, **Paketlenmemiş öğe yükle** düğmesiyle `browser-extension` klasörünü seçin.
3. **Firefox** için `about:debugging#/runtime/this-firefox` sayfasından **Geçici Eklenti Yükle** diyerek `browser-extension/manifest.json` dosyasını seçin.

## Proje Yapısı

- `src/med_download/paths.py` — XDG uyumlu yapılandırma, veri ve önbellek dizin yönetimi
- `src/med_download/config.py` — JSON tabanlı kullanıcı ayarları
- `src/med_download/tools.py` — `aria2c`, `yt-dlp` ve `ffmpeg` konum/sürüm denetimi
- `src/med_download/engine.py` — `aria2c` JSON-RPC çok parçalı indirme motoru
- `src/med_download/media.py` — Video/akış analizi, DRM kontrolü ve FFmpeg birleştirme
- `src/med_download/storage.py` — SQLite indirme geçmişi ve oturum kurtarma katmanı
- `src/med_download/manager.py` — Motor, medya analizörü ve veritabanı koordinatörü
- `src/med_download/bridge.py` — Tarayıcı eklentisi için yerel HTTP köprü sunucusu (`127.0.0.1:17890`)
- `src/med_download/updater.py` — Uygulama içi `yt-dlp` güncelleme yöneticisi
- `src/med_download/gui.py` — Tam Türkçe PySide6 masaüstü arayüzü
- `browser-extension/` — Brave, Chrome, Chromium ve Firefox uyumlu tarayıcı eklentisi
