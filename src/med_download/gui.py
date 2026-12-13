from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStatusBar,
    QStyle,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from med_download import __app_name__, __version__
from med_download.bridge import BrowserBridgeServer, CaptureRequest
from med_download.config import AppConfig, ConfigManager
from med_download.manager import DownloadItemView, DownloadManager, ManagerError
from med_download.media import MediaFormatOption, MediaInfo
from med_download.tools import locate_tool
from med_download.updater import UpdaterError, update_ytdlp


@dataclass(frozen=True)
class DetectedBrowser:
    name: str
    binary: str
    extensions_url: str
    is_firefox: bool = False


def _detect_installed_browsers() -> list[DetectedBrowser]:
    candidates = [
        ("Brave", ("brave-browser", "brave"), "brave://extensions", False),
        ("Google Chrome", ("google-chrome", "google-chrome-stable"), "chrome://extensions", False),
        ("Chromium", ("chromium", "chromium-browser"), "chrome://extensions", False),
        ("Firefox", ("firefox", "firefox-esr"), "about:debugging#/runtime/this-firefox", True),
    ]
    found: list[DetectedBrowser] = []
    for name, binaries, ext_url, is_ff in candidates:
        for cmd in binaries:
            resolved = shutil.which(cmd)
            if resolved:
                found.append(
                    DetectedBrowser(
                        name=name,
                        binary=resolved,
                        extensions_url=ext_url,
                        is_firefox=is_ff,
                    )
                )
                break
    return found


def _resolve_extension_dir() -> Path:
    repo_candidate = Path(__file__).resolve().parents[2] / "browser-extension"
    if repo_candidate.is_dir():
        return repo_candidate
    cwd_candidate = Path.cwd() / "browser-extension"
    if cwd_candidate.is_dir():
        return cwd_candidate
    return repo_candidate


def _format_bytes(num: int) -> str:
    if num <= 0:
        return "-"
    units = ("B", "KB", "MB", "GB", "TB")
    val = float(num)
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return "-"


def _format_speed(bps: int) -> str:
    if bps <= 0:
        return "-"
    return f"{_format_bytes(bps)}/sn"


def _format_eta(seconds: int | None) -> str:
    if seconds is None or seconds < 0:
        return "-"
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours} sa {mins} dk"
    if mins > 0:
        return f"{mins} dk {secs} sn"
    return f"{secs} sn"


def _format_duration(seconds: int | None) -> str:
    if not seconds or seconds <= 0:
        return "Canlı / Bilinmiyor"
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


class BridgeSignalEmitter(QObject):
    """Arka plan HTTP köprüsünden gelen yakalamaları ana Qt iş parçacığına taşır."""

    capture_received = Signal(object)


class MediaInspectWorker(QThread):
    """Video/akış bağlantısını arayüzü dondurmadan arka planda analiz eder."""

    finished_info = Signal(object)
    failed = Signal(str)

    def __init__(self, manager: DownloadManager, url: str) -> None:
        super().__init__()
        self.manager = manager
        self.url = url

    def run(self) -> None:
        try:
            info = self.manager.inspect_media(self.url)
            self.finished_info.emit(info)
        except ManagerError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Beklenmeyen analiz hatası: {exc}")


class YtDlpUpdateWorker(QThread):
    """yt-dlp güncellemesini arka planda indirir ve doğrular."""

    status_changed = Signal(str)
    finished_ok = Signal(str)
    failed = Signal(str)

    def run(self) -> None:
        try:
            result_msg = update_ytdlp(on_status=self.status_changed.emit)
            self.finished_ok.emit(result_msg)
        except UpdaterError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Beklenmeyen güncelleme hatası: {exc}")


class YtDlpUpdaterDialog(QDialog):
    """yt-dlp sürüm bilgisi ve tek tıkla güncelleme penceresi."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._worker: YtDlpUpdateWorker | None = None

        self.setWindowTitle("yt-dlp Güncelleme Yöneticisi - Med Download")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        info = QLabel(
            "Video ve yayın siteleri zamanla altyapılarını değiştirebilir. "
            "Medya analizinin sorunsuz çalışması için <b>yt-dlp</b> bileşenini buradan güncelleyebilirsiniz."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        self.current_label = QLabel()
        self.current_label.setWordWrap(True)
        layout.addWidget(self.current_label)
        self._refresh_current_info()

        self.progress_label = QLabel("Güncellemek için aşağıdaki düğmeye basın.")
        self.progress_label.setWordWrap(True)
        self.progress_label.setStyleSheet("color: #1c7ed6; font-weight: bold;")
        layout.addWidget(self.progress_label)

        btn_row = QHBoxLayout()
        self.btn_update = QPushButton("Şimdi Güncelle")
        self.btn_update.clicked.connect(self._start_update)

        self.btn_close = QPushButton("Kapat")
        self.btn_close.clicked.connect(self.accept)

        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_update)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

    def _refresh_current_info(self) -> None:
        status = locate_tool("yt-dlp")
        if status.found:
            self.current_label.setText(
                f"<b>Mevcut Sürüm:</b> {status.version or 'Bilinmiyor'} ({status.source})<br>"
                f"<b>Konum:</b> <code>{status.path}</code>"
            )
        else:
            self.current_label.setText("<b>Mevcut Sürüm:</b> Kurulu değil (güncelleme ile yerel dizine kurulacak)")

    def _start_update(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.btn_update.setEnabled(False)
        self.btn_close.setEnabled(False)
        self._worker = YtDlpUpdateWorker(self)
        self._worker.status_changed.connect(self.progress_label.setText)
        self._worker.finished_ok.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_done(self, msg: str) -> None:
        self.btn_update.setEnabled(True)
        self.btn_close.setEnabled(True)
        self.progress_label.setStyleSheet("color: #2b8a3e; font-weight: bold;")
        self.progress_label.setText(msg)
        self._refresh_current_info()

    def _on_failed(self, err: str) -> None:
        self.btn_update.setEnabled(True)
        self.btn_close.setEnabled(True)
        self.progress_label.setStyleSheet("color: #c92a2a; font-weight: bold;")
        self.progress_label.setText(err)


class BrowserExtensionDialog(QDialog):
    """Tarayıcı eklentisini kolayca yüklemek için rehber ve yardımcı pencere."""

    def __init__(
        self,
        config_manager: ConfigManager,
        startup_mode: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config_manager = config_manager
        self.config = config_manager.load()
        self.extension_dir = _resolve_extension_dir()
        self.browsers = _detect_installed_browsers()

        self.setWindowTitle("Tarayıcı Eklentisi Kurulumu - Med Download")
        self.setMinimumWidth(580)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        intro = QLabel(
            "<b>Tarayıcınızdan tek tıkla dosya ve video yakalamak için Med Download eklentisini yükleyin.</b><br>"
            "Eklenti yüklendiğinde program açıkken 5 MB üzeri dosyalar otomatik yakalanır ve video sayfalarına "
            "sağ tıklayıp kalite seçebilirsiniz."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        # Klasör yolu kutusu
        path_group = QGroupBox("1. Eklenti Klasörü")
        path_layout = QHBoxLayout(path_group)
        self.path_edit = QLineEdit(str(self.extension_dir))
        self.path_edit.setReadOnly(True)

        btn_copy_path = QPushButton("Yolu Kopyala")
        btn_copy_path.clicked.connect(self._copy_extension_path)

        btn_open_dir = QPushButton("Klasörü Aç")
        btn_open_dir.clicked.connect(self._open_extension_dir)

        path_layout.addWidget(self.path_edit, 1)
        path_layout.addWidget(btn_copy_path)
        path_layout.addWidget(btn_open_dir)
        layout.addWidget(path_group)

        # Algılanan tarayıcılar kutusu
        browser_group = QGroupBox("2. Tarayıcı Uzantılar Sayfasını Aç")
        browser_layout = QVBoxLayout(browser_group)

        if self.browsers:
            browser_layout.addWidget(
                QLabel("Bilgisayarınızda algılanan tarayıcılar (tıklayınca uzantı adresi panoya kopyalanır ve tarayıcı açılır):")
            )
            btn_row = QHBoxLayout()
            for browser in self.browsers:
                btn = QPushButton(f"{browser.name} Uzantılarını Aç")
                btn.clicked.connect(lambda _checked=False, b=browser: self._launch_browser(b))
                btn_row.addWidget(btn)
            browser_layout.addLayout(btn_row)
        else:
            browser_layout.addWidget(
                QLabel("Otomatik tarayıcı algılanamadı. Tarayıcınızı açıp adres çubuğuna aşağıdakilerden birini yazın:")
            )
            fallback_row = QHBoxLayout()
            for label, url_text in (
                ("Brave Adresini Kopyala", "brave://extensions"),
                ("Chrome Adresini Kopyala", "chrome://extensions"),
                ("Firefox Adresini Kopyala", "about:debugging#/runtime/this-firefox"),
            ):
                btn = QPushButton(label)
                btn.clicked.connect(lambda _checked=False, u=url_text: self._copy_url_only(u))
                fallback_row.addWidget(btn)
            browser_layout.addLayout(fallback_row)

        layout.addWidget(browser_group)

        # Kurulum adımları özeti
        steps_group = QGroupBox("3. Kurulum Adımları (Tek Seferlik)")
        steps_layout = QVBoxLayout(steps_group)
        steps_label = QLabel(
            "• <b>Brave / Chrome / Chromium:</b> Adres çubuğuna <code>brave://extensions</code> veya "
            "<code>chrome://extensions</code> yapıştırın → Sağ üstten <b>Geliştirici modu</b>nu açın → "
            "<b>Paketlenmemiş öğe yükle</b> deyip yukarıdaki <code>browser-extension</code> klasörünün içindeyken "
            "sağ alttan <b>Seç</b> düğmesine basın.<br>"
            "• <b>Firefox:</b> Adres çubuğuna <code>about:debugging#/runtime/this-firefox</code> yapıştırın → "
            "<b>Geçici Eklenti Yükle</b> deyip klasör içindeki <code>manifest.json</code> dosyasını seçin."
        )
        steps_label.setWordWrap(True)
        steps_layout.addWidget(steps_label)
        layout.addWidget(steps_group)

        self.feedback_label = QLabel("")
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setStyleSheet("color: #1c7ed6; font-weight: bold;")
        layout.addWidget(self.feedback_label)

        # Alt satır: bir daha gösterme + kapat
        bottom_row = QHBoxLayout()
        self.dont_show_checkbox = QCheckBox("Program açılışında bu pencereyi bir daha gösterme")
        self.dont_show_checkbox.setChecked(not self.config.show_extension_prompt_on_start)
        bottom_row.addWidget(self.dont_show_checkbox, 1)

        close_label = "Daha Sonra / Kapat" if startup_mode else "Kapat"
        btn_close = QPushButton(close_label)
        btn_close.clicked.connect(self._save_and_close)
        bottom_row.addWidget(btn_close)
        layout.addLayout(bottom_row)

    def _copy_extension_path(self) -> None:
        QApplication.clipboard().setText(str(self.extension_dir))
        self.feedback_label.setText("Eklenti klasör yolu panoya kopyalandı.")

    def _open_extension_dir(self) -> None:
        if self.extension_dir.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.extension_dir)))
            self.feedback_label.setText("Eklenti klasörü dosya yöneticisinde açıldı.")
        else:
            QMessageBox.warning(self, "Klasör Bulunamadı", f"Klasör mevcut değil: {self.extension_dir}")

    def _copy_url_only(self, ext_url: str) -> None:
        QApplication.clipboard().setText(ext_url)
        self.feedback_label.setText(f"'{ext_url}' panoya kopyalandı. Tarayıcı adres çubuğuna yapıştırıp Enter'a basın.")

    def _launch_browser(self, browser: DetectedBrowser) -> None:
        QApplication.clipboard().setText(browser.extensions_url)
        try:
            subprocess.Popen([browser.binary], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.feedback_label.setText(
                f"{browser.name} açıldı ve '{browser.extensions_url}' panoya kopyalandı. "
                "Adres çubuğuna Ctrl+V ile yapıştırıp Enter'a basın."
            )
        except OSError as exc:
            self.feedback_label.setText(
                f"Tarayıcı başlatılamadı ({exc}), ancak '{browser.extensions_url}' panoya kopyalandı."
            )

    def _save_and_close(self) -> None:
        self.config.show_extension_prompt_on_start = not self.dont_show_checkbox.isChecked()
        self.config_manager.save(self.config)
        self.accept()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.config.show_extension_prompt_on_start = not self.dont_show_checkbox.isChecked()
        self.config_manager.save(self.config)
        event.accept()


class QualitySelectionDialog(QDialog):
    """Analiz edilen video/akış için kalite seçim penceresi."""

    def __init__(self, media_info: MediaInfo, default_dir: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.media_info = media_info
        self.selected_option: MediaFormatOption | None = None
        self.selected_dir: str = default_dir

        self.setWindowTitle("Kalite ve Format Seçimi - Med Download")
        self.setMinimumWidth(560)

        layout = QVBoxLayout(self)

        title_label = QLabel(f"<b>Başlık:</b> {media_info.title}")
        title_label.setWordWrap(True)
        layout.addWidget(title_label)

        uploader = media_info.uploader or "Bilinmiyor"
        duration = _format_duration(media_info.duration_seconds)
        meta_label = QLabel(f"<b>Kanal / Kaynak:</b> {uploader} &nbsp;&nbsp;|&nbsp;&nbsp; <b>Süre:</b> {duration}")
        layout.addWidget(meta_label)

        layout.addWidget(QLabel("İndirmek istediğiniz kaliteyi seçin (en yüksekten en düşüğe):"))

        self.format_list = QListWidget()
        for opt in media_info.formats:
            item = QListWidgetItem(opt.label)
            item.setData(Qt.ItemDataRole.UserRole, opt)
            self.format_list.addItem(item)

        if self.format_list.count() > 0:
            self.format_list.setCurrentRow(0)
        layout.addWidget(self.format_list)

        dir_row = QHBoxLayout()
        self.dir_input = QLineEdit(default_dir)
        self.dir_input.setReadOnly(True)
        browse_btn = QPushButton("Klasör Seç...")
        browse_btn.clicked.connect(self._choose_dir)
        dir_row.addWidget(QLabel("Kayıt Yeri:"))
        dir_row.addWidget(self.dir_input, 1)
        dir_row.addWidget(browse_btn)
        layout.addLayout(dir_row)

        buttons = QDialogButtonBox()
        start_btn = buttons.addButton("İndirmeyi Başlat", QDialogButtonBox.ButtonRole.AcceptRole)
        cancel_btn = buttons.addButton("Vazgeç", QDialogButtonBox.ButtonRole.RejectRole)
        start_btn.clicked.connect(self._accept_selection)
        cancel_btn.clicked.connect(self.reject)
        layout.addWidget(buttons)

    def _choose_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "İndirme Klasörünü Seçin", self.selected_dir)
        if chosen:
            self.selected_dir = chosen
            self.dir_input.setText(chosen)

    def _accept_selection(self) -> None:
        current = self.format_list.currentItem()
        if not current:
            QMessageBox.warning(self, "Uyarı", "Lütfen listeden bir kalite seçin.")
            return
        self.selected_option = current.data(Qt.ItemDataRole.UserRole)
        self.accept()


class SettingsDialog(QDialog):
    """Uygulama ayarları penceresi."""

    def __init__(self, config_manager: ConfigManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config_manager = config_manager
        self.config: AppConfig = config_manager.load()

        self.setWindowTitle("Ayarlar - Med Download")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        dir_box = QHBoxLayout()
        self.dir_edit = QLineEdit(self.config.download_dir)
        dir_btn = QPushButton("Gözat...")
        dir_btn.clicked.connect(self._browse_dir)
        dir_box.addWidget(self.dir_edit, 1)
        dir_box.addWidget(dir_btn)
        form.addRow("Varsayılan İndirme Klasörü:", dir_box)

        self.concurrent_spin = QSpinBox()
        self.concurrent_spin.setRange(1, 10)
        self.concurrent_spin.setValue(self.config.max_concurrent_downloads)
        form.addRow("Aynı Anda İndirme Sayısı:", self.concurrent_spin)

        self.connections_spin = QSpinBox()
        self.connections_spin.setRange(1, 16)
        self.connections_spin.setValue(self.config.connections_per_file)
        form.addRow("Dosya Başına Parça/Bağlantı:", self.connections_spin)

        self.speed_spin = QSpinBox()
        self.speed_spin.setRange(0, 1_000_000)
        self.speed_spin.setSingleStep(256)
        self.speed_spin.setSuffix(" KB/sn (0 = Sınırsız)")
        self.speed_spin.setValue(self.config.max_download_speed_kbps)
        form.addRow("Hız Limiti:", self.speed_spin)

        self.prompt_ext_checkbox = QCheckBox("Açılışta tarayıcı eklentisi kurulum penceresini göster")
        self.prompt_ext_checkbox.setChecked(self.config.show_extension_prompt_on_start)
        form.addRow("", self.prompt_ext_checkbox)

        layout.addLayout(form)

        buttons = QDialogButtonBox()
        save_btn = buttons.addButton("Kaydet", QDialogButtonBox.ButtonRole.AcceptRole)
        cancel_btn = buttons.addButton("İptal", QDialogButtonBox.ButtonRole.RejectRole)
        save_btn.clicked.connect(self._save)
        cancel_btn.clicked.connect(self.reject)
        layout.addWidget(buttons)

    def _browse_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Klasör Seçin", self.dir_edit.text())
        if chosen:
            self.dir_edit.setText(chosen)

    def _save(self) -> None:
        folder = self.dir_edit.text().strip()
        if not folder:
            QMessageBox.warning(self, "Uyarı", "İndirme klasörü boş bırakılamaz.")
            return
        Path(folder).mkdir(parents=True, exist_ok=True)
        self.config.download_dir = folder
        self.config.max_concurrent_downloads = self.concurrent_spin.value()
        self.config.connections_per_file = self.connections_spin.value()
        self.config.max_download_speed_kbps = self.speed_spin.value()
        self.config.show_extension_prompt_on_start = self.prompt_ext_checkbox.isChecked()
        self.config_manager.save(self.config)
        self.accept()


class MainWindow(QMainWindow):
    """Med Download ana masaüstü penceresi."""

    def __init__(self) -> None:
        super().__init__()
        self.config_manager = ConfigManager()
        self.manager = DownloadManager(config_manager=self.config_manager)
        self._inspect_worker: MediaInspectWorker | None = None
        self._items_by_id: dict[int, DownloadItemView] = {}

        self._bridge_emitter = BridgeSignalEmitter(self)
        self._bridge_emitter.capture_received.connect(self._on_browser_capture)
        self.bridge = BrowserBridgeServer(on_capture=self._bridge_emitter.capture_received.emit)

        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.resize(1020, 560)

        app_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowDown)
        self.setWindowIcon(app_icon)

        self._build_ui()
        self._setup_tray(app_icon)

        try:
            self.manager.start()
            bridge_active = self.bridge.start()
            bridge_note = "Tarayıcı köprüsü aktif." if bridge_active else "Tarayıcı köprüsü başlatılamadı."
            self.status_bar.showMessage(f"İndirme motoru hazır. {bridge_note}")
        except ManagerError as exc:
            QMessageBox.critical(self, "Motor Hatası", str(exc))
            self.status_bar.showMessage(f"Hata: {exc}")

        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(1000)
        self.refresh_timer.timeout.connect(self.refresh_downloads)
        self.refresh_timer.start()
        self.refresh_downloads()

        if self.config_manager.load().show_extension_prompt_on_start:
            QTimer.singleShot(350, lambda: self.handle_extension_setup(startup_mode=True))

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(10)

        # Üst URL giriş çubuğu
        url_row = QHBoxLayout()
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("Dosya veya video bağlantısını (URL) buraya yapıştırın...")
        self.url_input.returnPressed.connect(self.handle_file_download)

        self.btn_download_file = QPushButton("Dosya İndir")
        self.btn_download_file.clicked.connect(self.handle_file_download)

        self.btn_analyze_media = QPushButton("Video / Akış Analiz Et")
        self.btn_analyze_media.clicked.connect(self.handle_analyze_media)

        url_row.addWidget(self.url_input, 1)
        url_row.addWidget(self.btn_download_file)
        url_row.addWidget(self.btn_analyze_media)
        root.addLayout(url_row)

        # Araç düğmeleri çubuğu
        action_row = QHBoxLayout()
        self.btn_pause = QPushButton("Duraklat")
        self.btn_pause.clicked.connect(self.handle_pause)

        self.btn_resume = QPushButton("Sürdür")
        self.btn_resume.clicked.connect(self.handle_resume)

        self.btn_remove = QPushButton("Sil / İptal")
        self.btn_remove.clicked.connect(self.handle_remove)

        self.btn_open_folder = QPushButton("Klasörü Aç")
        self.btn_open_folder.clicked.connect(self.handle_open_folder)

        self.btn_extension = QPushButton("Tarayıcı Eklentisi")
        self.btn_extension.clicked.connect(lambda: self.handle_extension_setup(startup_mode=False))

        self.btn_update_ytdlp = QPushButton("yt-dlp Güncelle")
        self.btn_update_ytdlp.clicked.connect(self.handle_ytdlp_update)

        self.btn_settings = QPushButton("Ayarlar")
        self.btn_settings.clicked.connect(self.handle_settings)

        self.btn_tray = QPushButton("Tepsiye Küçült")
        self.btn_tray.clicked.connect(self.hide)

        action_row.addWidget(self.btn_pause)
        action_row.addWidget(self.btn_resume)
        action_row.addWidget(self.btn_remove)
        action_row.addWidget(self.btn_open_folder)
        action_row.addStretch(1)
        action_row.addWidget(self.btn_extension)
        action_row.addWidget(self.btn_update_ytdlp)
        action_row.addWidget(self.btn_settings)
        action_row.addWidget(self.btn_tray)
        root.addLayout(action_row)

        # İndirme listesi tablosu
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Dosya Adı", "Durum", "İlerleme", "Boyut", "Hız", "Kalan Süre"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 6):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

        root.addWidget(self.table, 1)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)

    def _setup_tray(self, icon) -> None:
        self.tray_icon = QSystemTrayIcon(icon, self)
        self.tray_icon.setToolTip(__app_name__)

        tray_menu = QMenu()
        show_action = QAction("Pencereyi Göster", self)
        show_action.triggered.connect(self._restore_from_tray)
        ext_action = QAction("Tarayıcı Eklentisi Kurulumu", self)
        ext_action.triggered.connect(lambda: self.handle_extension_setup(startup_mode=False))
        quit_action = QAction("Çıkış", self)
        quit_action.triggered.connect(self.close)

        tray_menu.addAction(show_action)
        tray_menu.addAction(ext_action)
        tray_menu.addSeparator()
        tray_menu.addAction(quit_action)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon.show()

    def _notify_tray(self, title: str, message: str) -> None:
        if hasattr(self, "tray_icon") and self.tray_icon.isVisible():
            self.tray_icon.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 3500)

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible():
                self.hide()
            else:
                self._restore_from_tray()

    def _selected_record_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        first_item = self.table.item(row, 0)
        if not first_item:
            return None
        return int(first_item.data(Qt.ItemDataRole.UserRole))

    def _on_browser_capture(self, request: CaptureRequest) -> None:
        """Tarayıcı eklentisinden yakalanan dosya veya video bağlantısını işler."""
        headers: dict[str, str] = {}
        if request.referer:
            headers["Referer"] = request.referer
        if request.user_agent:
            headers["User-Agent"] = request.user_agent

        if request.mode == "media":
            self._restore_from_tray()
            self.url_input.setText(request.url)
            self._notify_tray("Video Yakalandı", "Kalite seçenekleri analiz ediliyor...")
            self._start_media_inspection(request.url)
            return

        try:
            record = self.manager.start_file_download(
                url=request.url,
                filename=request.filename,
                headers=headers or None,
            )
            self.refresh_downloads()
            self._notify_tray("İndirme Başlatıldı", f"{record.filename} indiriliyor.")
        except ManagerError as exc:
            self._restore_from_tray()
            QMessageBox.critical(self, "Tarayıcı Yakalama Hatası", str(exc))

    def refresh_downloads(self) -> None:
        selected_id = self._selected_record_id()
        items = self.manager.sync_and_list()
        self._items_by_id = {item.id: item for item in items}

        self.table.setRowCount(len(items))
        total_speed = 0
        active_count = 0

        for row_idx, item in enumerate(items):
            if item.status == "active":
                active_count += 1
                total_speed += item.speed_bps

            name_cell = QTableWidgetItem(item.filename)
            name_cell.setData(Qt.ItemDataRole.UserRole, item.id)
            name_cell.setToolTip(item.url)

            status_text = item.status_tr
            if item.status == "error" and item.error_message:
                status_text = f"Hata: {item.error_message[:40]}"

            status_cell = QTableWidgetItem(status_text)
            if item.error_message:
                status_cell.setToolTip(item.error_message)

            progress_cell = QTableWidgetItem(f"%{item.percent:.1f}")
            progress_cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            if item.total_bytes > 0:
                size_str = f"{_format_bytes(item.completed_bytes)} / {_format_bytes(item.total_bytes)}"
            elif item.completed_bytes > 0:
                size_str = _format_bytes(item.completed_bytes)
            else:
                size_str = "-"
            size_cell = QTableWidgetItem(size_str)
            size_cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            speed_cell = QTableWidgetItem(_format_speed(item.speed_bps))
            speed_cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            eta_cell = QTableWidgetItem(_format_eta(item.eta_seconds))
            eta_cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            self.table.setItem(row_idx, 0, name_cell)
            self.table.setItem(row_idx, 1, status_cell)
            self.table.setItem(row_idx, 2, progress_cell)
            self.table.setItem(row_idx, 3, size_cell)
            self.table.setItem(row_idx, 4, speed_cell)
            self.table.setItem(row_idx, 5, eta_cell)

            if selected_id is not None and item.id == selected_id:
                self.table.selectRow(row_idx)

        bridge_tag = "Köprü: Aktif" if self.bridge.is_running else "Köprü: Kapalı"
        self.status_bar.showMessage(
            f"Aktif indirme: {active_count}  |  Toplam hız: {_format_speed(total_speed)}  |  Toplam kayıt: {len(items)}  |  {bridge_tag}"
        )

    def handle_file_download(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Uyarı", "Lütfen bir indirme bağlantısı yapıştırın.")
            return
        try:
            self.manager.start_file_download(url)
            self.url_input.clear()
            self.refresh_downloads()
        except ManagerError as exc:
            QMessageBox.critical(self, "İndirme Hatası", str(exc))

    def handle_analyze_media(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Uyarı", "Lütfen analiz edilecek video veya yayın bağlantısını yapıştırın.")
            return
        self._start_media_inspection(url)

    def _start_media_inspection(self, url: str) -> None:
        if self._inspect_worker is not None and self._inspect_worker.isRunning():
            QMessageBox.information(self, "Bilgi", "Şu anda başka bir bağlantı analiz ediliyor, lütfen bekleyin.")
            return

        self.btn_analyze_media.setEnabled(False)
        self.btn_analyze_media.setText("Analiz Ediliyor...")
        self.status_bar.showMessage("Bağlantı analiz ediliyor, lütfen bekleyin...")

        self._inspect_worker = MediaInspectWorker(self.manager, url)
        self._inspect_worker.finished_info.connect(self._on_media_analyzed)
        self._inspect_worker.failed.connect(self._on_media_analyze_failed)
        self._inspect_worker.start()

    def _on_media_analyzed(self, info: MediaInfo) -> None:
        self.btn_analyze_media.setEnabled(True)
        self.btn_analyze_media.setText("Video / Akış Analiz Et")
        self.status_bar.showMessage("Analiz tamamlandı.")

        cfg = self.config_manager.load()
        dialog = QualitySelectionDialog(info, cfg.download_dir, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected_option:
            opt = dialog.selected_option
            try:
                self.manager.start_media_download(
                    url=info.url,
                    title=info.title,
                    format_selector=opt.format_selector,
                    audio_only=not opt.has_video,
                    download_dir=dialog.selected_dir,
                )
                self.url_input.clear()
                self.refresh_downloads()
            except ManagerError as exc:
                QMessageBox.critical(self, "Akış İndirme Hatası", str(exc))

    def _on_media_analyze_failed(self, error_msg: str) -> None:
        self.btn_analyze_media.setEnabled(True)
        self.btn_analyze_media.setText("Video / Akış Analiz Et")
        self.status_bar.showMessage("Analiz başarısız.")
        QMessageBox.warning(self, "Medya Analiz Uyarısı", error_msg)

    def handle_pause(self) -> None:
        rec_id = self._selected_record_id()
        if rec_id is None:
            return
        try:
            self.manager.pause(rec_id)
            self.refresh_downloads()
        except ManagerError as exc:
            QMessageBox.information(self, "Bilgi", str(exc))

    def handle_resume(self) -> None:
        rec_id = self._selected_record_id()
        if rec_id is None:
            return
        try:
            self.manager.resume(rec_id)
            self.refresh_downloads()
        except ManagerError as exc:
            QMessageBox.critical(self, "Sürdürme Hatası", str(exc))

    def handle_remove(self) -> None:
        rec_id = self._selected_record_id()
        if rec_id is None:
            return
        item = self._items_by_id.get(rec_id)
        if not item:
            return

        msg = QMessageBox(self)
        msg.setWindowTitle("İndirmeyi Sil")
        msg.setText(f"'{item.filename}' kaydını listeden kaldırmak istiyor musunuz?")
        btn_list_only = msg.addButton("Sadece Listeden Sil", QMessageBox.ButtonRole.AcceptRole)
        btn_with_file = msg.addButton("Dosyayı da Diskten Sil", QMessageBox.ButtonRole.DestructiveRole)
        msg.addButton("Vazgeç", QMessageBox.ButtonRole.RejectRole)
        msg.exec()

        clicked = msg.clickedButton()
        if clicked == btn_list_only:
            self.manager.remove(rec_id, delete_files=False)
            self.refresh_downloads()
        elif clicked == btn_with_file:
            self.manager.remove(rec_id, delete_files=True)
            self.refresh_downloads()

    def handle_open_folder(self) -> None:
        rec_id = self._selected_record_id()
        if rec_id is not None and rec_id in self._items_by_id:
            target = Path(self._items_by_id[rec_id].filepath).parent
        else:
            target = Path(self.config_manager.load().download_dir)
        target.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def handle_extension_setup(self, startup_mode: bool = False) -> None:
        dialog = BrowserExtensionDialog(self.config_manager, startup_mode=startup_mode, parent=self)
        dialog.exec()

    def handle_ytdlp_update(self) -> None:
        dialog = YtDlpUpdaterDialog(self)
        dialog.exec()

    def handle_settings(self) -> None:
        dialog = SettingsDialog(self.config_manager, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            cfg = self.config_manager.load()
            if self.manager.engine.is_running:
                self.manager.engine.set_global_speed_limit(cfg.max_download_speed_kbps)
            self.status_bar.showMessage("Ayarlar kaydedildi.")

    def closeEvent(self, event: QCloseEvent) -> None:
        self.refresh_timer.stop()
        self.bridge.stop()
        self.manager.shutdown()
        if hasattr(self, "tray_icon"):
            self.tray_icon.hide()
        event.accept()


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
