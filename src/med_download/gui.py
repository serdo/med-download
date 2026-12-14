from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QCloseEvent, QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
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
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from med_download import __app_name__, __version__
from med_download.bridge import BrowserBridgeServer, CaptureRequest
from med_download.config import AppConfig, ConfigManager
from med_download.i18n import tr, translate_status_text
from med_download.icon import (
    build_app_icon,
    install_desktop_icon_and_entry,
    render_instagram_icon,
    render_med_icon_pixmap,
    sync_browser_extension_icons,
)
from med_download.manager import DownloadItemView, DownloadManager, ManagerError
from med_download.media import MediaFormatOption, MediaInfo
from med_download.tools import locate_tool
from med_download.updater import UpdaterError, update_ytdlp

INSTAGRAM_HANDLE = "@serdarname0"
INSTAGRAM_URL = "https://www.instagram.com/serdarname0"

VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".flv", ".m4v", ".ts", ".3gp", ".ogv"}
AUDIO_EXTS = {".mp3", ".m4a", ".flac", ".wav", ".ogg", ".aac", ".opus", ".wma"}
PROGRAM_EXTS = {
    ".deb", ".rpm", ".appimage", ".exe", ".msi", ".apk", ".dmg", ".pkg",
    ".iso", ".img", ".bin", ".run", ".sh", ".snap", ".flatpak",
}
DOC_EXTS = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".txt", ".csv", ".md", ".epub", ".odt", ".ods", ".rtf",
    ".zip", ".rar", ".7z", ".tar", ".gz", ".xz", ".bz2",
}

CATEGORIES: list[tuple[str, str, str]] = [
    ("all", "Tümü", "◈"),
    ("video", "Video", "▶"),
    ("music", "Müzik", "♪"),
    ("docs", "Belgelerim", "▤"),
    ("programs", "Programlar", "⚙"),
    ("completed", "Tamamlananlar", "✓"),
]

DARK_STYLESHEET = """
QMainWindow, QDialog, QWidget {
    background-color: #0f1117;
    color: #e6edf3;
    font-family: 'Segoe UI', 'Noto Sans', 'Ubuntu', sans-serif;
    font-size: 13px;
}
QFrame#sidebar {
    background-color: #161922;
    border-right: 1px solid #252a37;
}
QFrame#brandCard {
    background-color: #1c212e;
    border: 1px solid #2a3142;
    border-radius: 10px;
}
QLabel#brandTitle {
    font-size: 15px;
    font-weight: 700;
    color: #fbbf24;
    background: transparent;
}
QLabel#brandSub {
    font-size: 11px;
    color: #8b949e;
    background: transparent;
}
QPushButton#signatureBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2a1832, stop:1 #1e2436);
    color: #f9a8d4;
    border: 1px solid #831843;
    border-radius: 7px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 700;
}
QPushButton#signatureBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #500724, stop:1 #311042);
    color: #fbcfe8;
    border-color: #ec4899;
}
QLabel#sidebarSectionTitle {
    font-size: 11px;
    font-weight: 700;
    color: #6e7681;
    padding-left: 6px;
    background: transparent;
}
QListWidget#categoryList {
    background-color: transparent;
    border: none;
    outline: none;
}
QListWidget#categoryList::item {
    color: #c9d1d9;
    padding: 9px 12px;
    margin: 2px 0px;
    border-radius: 8px;
    font-weight: 500;
}
QListWidget#categoryList::item:hover {
    background-color: #212634;
    color: #ffffff;
}
QListWidget#categoryList::item:selected {
    background-color: #1f3a60;
    color: #ffffff;
    border-left: 3px solid #fbbf24;
    font-weight: 700;
}
QFrame#bridgeCard, QFrame#browserRowCard {
    background-color: #131720;
    border: 1px solid #252a37;
    border-radius: 8px;
}
QLineEdit {
    background-color: #161922;
    color: #f0f6fc;
    border: 1px solid #2d3343;
    border-radius: 8px;
    padding: 8px 12px;
    selection-background-color: #2563eb;
}
QLineEdit:focus {
    border: 1px solid #3b82f6;
    background-color: #1a1f2b;
}
QPushButton {
    background-color: #1e2330;
    color: #e6edf3;
    border: 1px solid #2e3546;
    border-radius: 8px;
    padding: 6px 9px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #283042;
    border-color: #3e485f;
}
QPushButton:pressed {
    background-color: #171b26;
}
QPushButton:disabled {
    background-color: #14171f;
    color: #555d6e;
    border-color: #202430;
}
QPushButton#primaryBtn {
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #3b82f6;
}
QPushButton#primaryBtn:hover {
    background-color: #1d4ed8;
}
QPushButton#successBtn {
    background-color: #15803d;
    color: #ffffff;
    border: 1px solid #22c55e;
}
QPushButton#successBtn:hover {
    background-color: #166534;
}
QPushButton#accentBtn {
    background-color: #b45309;
    color: #fef3c7;
    border: 1px solid #d97706;
}
QPushButton#accentBtn:hover {
    background-color: #92400e;
}
QPushButton#dangerBtn:hover {
    background-color: #7f1d1d;
    border-color: #ef4444;
    color: #fecaca;
}
QTableWidget {
    background-color: #13161f;
    alternate-background-color: #171b26;
    color: #e6edf3;
    gridline-color: #212634;
    border: 1px solid #252a37;
    border-radius: 10px;
    selection-background-color: #1e3a5f;
    selection-color: #ffffff;
    outline: none;
}
QTableWidget::item {
    padding: 6px 8px;
    border-bottom: 1px solid #1d2230;
}
QHeaderView::section {
    background-color: #181c27;
    color: #9ba3b0;
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid #2a3142;
    border-right: 1px solid #212634;
    font-weight: 700;
    font-size: 12px;
}
QListWidget {
    background-color: #161922;
    color: #e6edf3;
    border: 1px solid #2a3142;
    border-radius: 8px;
    padding: 4px;
}
QListWidget::item {
    padding: 8px 10px;
    border-radius: 6px;
}
QListWidget::item:selected {
    background-color: #2563eb;
    color: #ffffff;
}
QGroupBox {
    border: 1px solid #282e3d;
    border-radius: 8px;
    margin-top: 10px;
    padding-top: 12px;
    font-weight: 700;
    color: #fbbf24;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
}
QSpinBox {
    background-color: #161922;
    color: #f0f6fc;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 10px;
}
QSpinBox::up-button, QSpinBox::down-button {
    background-color: #252c3d;
    border-left: 1px solid #334155;
    width: 20px;
}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {
    background-color: #3b82f6;
}
QCheckBox {
    spacing: 8px;
    color: #e6edf3;
    padding: 4px 0px;
}
QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid #475569;
    background-color: #161922;
}
QCheckBox::indicator:hover {
    border-color: #60a5fa;
}
QCheckBox::indicator:checked {
    background-color: #2563eb;
    border-color: #3b82f6;
}
QStatusBar {
    background-color: #12151d;
    color: #8b949e;
    border-top: 1px solid #222736;
    font-size: 12px;
}
QMenu {
    background-color: #181c27;
    color: #e6edf3;
    border: 1px solid #2d3343;
    border-radius: 6px;
}
QMenu::item:selected {
    background-color: #2563eb;
}
QScrollBar:vertical {
    background: #12151d;
    width: 10px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #2e3546;
    min-height: 24px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background: #47526b;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""


@dataclass(frozen=True)
class BrowserSpec:
    key: str
    name: str
    subtitle: str
    binaries: tuple[str, ...]
    extensions_url: str
    is_firefox: bool = False


TARGET_BROWSERS: tuple[BrowserSpec, ...] = (
    BrowserSpec(
        key="brave",
        name="Brave Browser",
        subtitle="Manifest V3 • Otomatik yükleme & uzantı sayfası",
        binaries=("brave-browser", "brave"),
        extensions_url="brave://extensions",
        is_firefox=False,
    ),
    BrowserSpec(
        key="chrome",
        name="Google Chrome",
        subtitle="Manifest V3 • Otomatik yükleme & uzantı sayfası",
        binaries=("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"),
        extensions_url="chrome://extensions",
        is_firefox=False,
    ),
    BrowserSpec(
        key="firefox",
        name="Mozilla Firefox",
        subtitle="WebExtension • Hata ayıklama & eklenti yöneticisi",
        binaries=("firefox", "firefox-esr"),
        extensions_url="about:debugging#/runtime/this-firefox",
        is_firefox=True,
    ),
)


EXTRA_BROWSER_PATHS: dict[str, tuple[str, ...]] = {
    "brave": (
        "/usr/bin/brave-browser",
        "/usr/bin/brave-browser-stable",
        "/opt/brave.com/brave/brave-browser",
        "/var/lib/flatpak/exports/bin/com.brave.Browser",
    ),
    "chrome": (
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/opt/google/chrome/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ),
    "firefox": (
        "/usr/bin/firefox",
        "/usr/lib/firefox/firefox",
        "/usr/bin/firefox-esr",
    ),
}


def _resolve_browser_binary(spec: BrowserSpec) -> str | None:
    candidates = [shutil.which(cmd) for cmd in spec.binaries] + list(EXTRA_BROWSER_PATHS.get(spec.key, ()))
    for candidate in candidates:
        if not candidate:
            continue
        p = Path(candidate)
        if not p.exists():
            continue
        # Ubuntu/Mint'in sahte snap yönlendirme betiğini ele
        try:
            if p.stat().st_size < 4096 and "snap" in p.read_text(encoding="utf-8", errors="ignore"):
                continue
        except OSError:
            pass
        return str(p)
    return None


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


def _matches_category(item: DownloadItemView, category_key: str) -> bool:
    if category_key == "all":
        return True
    if category_key == "completed":
        return item.status == "complete"

    ext = Path(item.filename).suffix.lower()
    if category_key == "music":
        return ext in AUDIO_EXTS
    if category_key == "video":
        if ext in AUDIO_EXTS or ext in PROGRAM_EXTS or ext in DOC_EXTS:
            return False
        return item.media_type == "media" or ext in VIDEO_EXTS
    if category_key == "programs":
        return ext in PROGRAM_EXTS
    if category_key == "docs":
        return ext in DOC_EXTS
    return True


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
        self.progress_label.setStyleSheet("color: #60a5fa; font-weight: bold;")
        layout.addWidget(self.progress_label)

        btn_row = QHBoxLayout()
        self.btn_update = QPushButton("Şimdi Güncelle")
        self.btn_update.setObjectName("primaryBtn")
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
        self.progress_label.setStyleSheet("color: #4ade80; font-weight: bold;")
        self.progress_label.setText(msg)
        self._refresh_current_info()

    def _on_failed(self, err: str) -> None:
        self.btn_update.setEnabled(True)
        self.btn_close.setEnabled(True)
        self.progress_label.setStyleSheet("color: #f87171; font-weight: bold;")
        self.progress_label.setText(err)


class BrowserExtensionDialog(QDialog):
    """Brave, Google Chrome ve Mozilla Firefox için tek tıkla eklenti yükleme ve etkinleştirme penceresi."""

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

        self.setWindowTitle("Tarayıcı Eklentileri (Brave • Chrome • Mozilla) - Med Download")
        self.setMinimumWidth(620)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        intro = QLabel(
            "<b>Tarayıcı Eklentisi Kurulum Rehberi:</b><br>"
            "Tarayıcı güvenlik kuralları gereği yerel eklentiler tek adımlık kullanıcı onayıyla etkinleştirilir. "
            "Aşağıdaki düğmeye bastığınızda ilgili sayfa açılır ve gerekli dosya yolu panonuza kopyalanır."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        # 1. Tarayıcı Kartları (Brave, Google Chrome, Mozilla Firefox)
        browsers_group = QGroupBox("1. Tarayıcı Seçin ve Etkinleştirin")
        browsers_layout = QVBoxLayout(browsers_group)
        browsers_layout.setSpacing(8)

        for spec in TARGET_BROWSERS:
            binary = _resolve_browser_binary(spec)
            card = QFrame()
            card.setObjectName("browserRowCard")
            row = QHBoxLayout(card)
            row.setContentsMargins(12, 10, 12, 10)
            row.setSpacing(10)

            info_col = QVBoxLayout()
            info_col.setSpacing(2)
            state_badge = "● Kurulu" if binary else "○ Sistemde bulunamadı"
            state_color = "#4ade80" if binary else "#94a3b8"
            title_lbl = QLabel(f"<b>{spec.name}</b> &nbsp;&nbsp;<span style='color:{state_color}; font-size:11px;'>{state_badge}</span>")
            sub_lbl = QLabel(spec.subtitle)
            sub_lbl.setStyleSheet("color: #8b949e; font-size: 11px;")
            info_col.addWidget(title_lbl)
            info_col.addWidget(sub_lbl)

            install_btn = QPushButton("Yükle ve Etkinleştir")
            install_btn.setObjectName("successBtn" if binary else "")
            install_btn.setMinimumWidth(165)
            install_btn.clicked.connect(lambda _checked=False, s=spec: self._install_and_activate(s))

            row.addLayout(info_col, 1)
            row.addWidget(install_btn)
            browsers_layout.addWidget(card)

        layout.addWidget(browsers_group)

        # 2. Eklenti Klasör Yolu
        path_group = QGroupBox("2. Eklenti Klasör Konumu")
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

        self.feedback_label = QLabel("")
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setStyleSheet("color: #4ade80; font-weight: bold;")
        layout.addWidget(self.feedback_label)

        bottom_row = QHBoxLayout()
        self.dont_show_checkbox = QCheckBox("Program açılışında bu pencereyi bir daha gösterme")
        self.dont_show_checkbox.setChecked(not self.config.show_extension_prompt_on_start)
        bottom_row.addWidget(self.dont_show_checkbox, 1)

        close_label = "Kapat" if not startup_mode else "Tamam / Kapat"
        btn_close = QPushButton(close_label)
        btn_close.clicked.connect(self._save_and_close)
        bottom_row.addWidget(btn_close)
        layout.addLayout(bottom_row)

    def _install_and_activate(self, spec: BrowserSpec) -> None:
        if not self.extension_dir.is_dir():
            QMessageBox.warning(self, "Klasör Bulunamadı", f"Eklenti klasörü bulunamadı: {self.extension_dir}")
            return

        binary = _resolve_browser_binary(spec)
        if not binary:
            QApplication.clipboard().setText(str(self.extension_dir))
            self.feedback_label.setStyleSheet("color: #fbbf24; font-weight: bold;")
            self.feedback_label.setText(
                f"{spec.name} sistemde bulunamadı. Eklenti klasör yolu panoya kopyalandı."
            )
            return

        if spec.is_firefox:
            xpi_path = self.extension_dir.parent / "dist" / "med-download-firefox.xpi"
            xpi_path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(xpi_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for item in self.extension_dir.rglob("*"):
                    if item.is_file():
                        zf.write(item, item.relative_to(self.extension_dir))

            manifest_path = str(self.extension_dir / "manifest.json")
            QApplication.clipboard().setText(manifest_path)
            try:
                subprocess.Popen(
                    [binary, "--new-tab", spec.extensions_url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.feedback_label.setStyleSheet("color: #fbbf24; font-weight: bold;")
                self.feedback_label.setText(
                    "1) Firefox'ta açılan sayfada 'Geçici eklenti yükle...' düğmesine basın.\n"
                    "2) Açılan dosya penceresinde Ctrl+V yapıp Enter'a basın (manifest.json yolu panonuza kopyalandı).\n"
                    "Not: Mozilla güvenlik politikası gereği imzasız yerel eklentiler yalnızca geçici modda çalışır."
                )
            except OSError as exc:
                self.feedback_label.setStyleSheet("color: #f87171; font-weight: bold;")
                self.feedback_label.setText(f"Firefox başlatılamadı: {exc}")
            return

        # Brave / Google Chrome: Uzantılar sekmesini aç ve klasör yolunu panoya kopyala
        ext_path_str = str(self.extension_dir)
        QApplication.clipboard().setText(ext_path_str)
        try:
            subprocess.Popen(
                [binary, f"--load-extension={ext_path_str}", spec.extensions_url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.feedback_label.setStyleSheet("color: #4ade80; font-weight: bold;")
            self.feedback_label.setText(
                f"✓ {spec.name} açıldı ve eklenti klasör yolu panoya kopyalandı! "
                "Açılan sayfada sağ üstten 'Geliştirici modu'nu açın → 'Paketlenmemiş öğe yükle'ye tıklayın → "
                "Ctrl+V yapıp Enter'a basın."
            )
        except OSError as exc:
            self.feedback_label.setStyleSheet("color: #f87171; font-weight: bold;")
            self.feedback_label.setText(f"{spec.name} başlatılamadı: {exc}")

    def _copy_extension_path(self) -> None:
        QApplication.clipboard().setText(str(self.extension_dir))
        self.feedback_label.setStyleSheet("color: #60a5fa; font-weight: bold;")
        self.feedback_label.setText("Eklenti klasör yolu panoya kopyalandı.")

    def _open_extension_dir(self) -> None:
        if self.extension_dir.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.extension_dir)))
            self.feedback_label.setStyleSheet("color: #60a5fa; font-weight: bold;")
            self.feedback_label.setText("Eklenti klasörü dosya yöneticisinde açıldı.")
        else:
            QMessageBox.warning(self, "Klasör Bulunamadı", f"Klasör mevcut değil: {self.extension_dir}")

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
        self.setMinimumWidth(580)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        title_label = QLabel(f"<b>Başlık:</b> {media_info.title}")
        title_label.setWordWrap(True)
        layout.addWidget(title_label)

        uploader = media_info.uploader or "Bilinmiyor"
        duration = _format_duration(media_info.duration_seconds)
        meta_label = QLabel(f"<b>Kanal / Kaynak:</b> {uploader} &nbsp;&nbsp;|&nbsp;&nbsp; <b>Süre:</b> {duration}")
        meta_label.setStyleSheet("color: #9ba3b0;")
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
        start_btn.setObjectName("primaryBtn")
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

        lang = getattr(self.config, "language", "tr")
        self.setWindowTitle(tr(lang, "settings_title"))
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.lang_combo = QComboBox()
        self.lang_combo.addItem("Türkçe (TR)", "tr")
        self.lang_combo.addItem("Kurdî - Kurmancî (KU)", "ku")
        idx = self.lang_combo.findData(lang)
        if idx >= 0:
            self.lang_combo.setCurrentIndex(idx)
        form.addRow(tr(lang, "settings_lang"), self.lang_combo)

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

        autostart_file = Path.home() / ".config" / "autostart" / "med-download.desktop"
        self.autostart_checkbox = QCheckBox("Bilgisayar açıldığında Med Download'ı otomatik başlat")
        self.autostart_checkbox.setChecked(autostart_file.is_file())
        form.addRow("", self.autostart_checkbox)

        layout.addLayout(form)

        buttons = QDialogButtonBox()
        save_btn = buttons.addButton("Kaydet", QDialogButtonBox.ButtonRole.AcceptRole)
        save_btn.setObjectName("primaryBtn")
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
        self.config.language = str(self.lang_combo.currentData() or "tr")
        self.config_manager.save(self.config)

        autostart_dir = Path.home() / ".config" / "autostart"
        autostart_file = autostart_dir / "med-download.desktop"
        src_desktop = Path.home() / ".local" / "share" / "applications" / "med-download.desktop"
        if self.autostart_checkbox.isChecked():
            autostart_dir.mkdir(parents=True, exist_ok=True)
            if src_desktop.is_file():
                shutil.copy2(src_desktop, autostart_file)
        else:
            autostart_file.unlink(missing_ok=True)

        self.accept()


class MainWindow(QMainWindow):
    """Med Download modern koyu masaüstü penceresi."""

    def __init__(self) -> None:
        super().__init__()
        self.config_manager = ConfigManager()
        self.manager = DownloadManager(config_manager=self.config_manager)
        self._inspect_worker: MediaInspectWorker | None = None
        self._items_by_id: dict[int, DownloadItemView] = {}
        self._current_category: str = "all"
        self._search_query: str = ""
        self._lang: str = getattr(self.config_manager.load(), "language", "tr")

        self._bridge_emitter = BridgeSignalEmitter(self)
        self._bridge_emitter.capture_received.connect(self._on_browser_capture)
        self.bridge = BrowserBridgeServer(on_capture=self._bridge_emitter.capture_received.emit)

        self.setWindowTitle(f"{__app_name__} v{__version__} • {INSTAGRAM_HANDLE}")
        self.resize(1020, 560)
        self.setMinimumSize(820, 480)

        app_icon = build_app_icon()
        self.setWindowIcon(app_icon)

        self._build_ui()
        self._apply_language()
        self._setup_tray(app_icon)

        try:
            self.manager.start()
            bridge_active = self.bridge.start()
            bridge_note = "Tarayıcı köprüsü aktif." if bridge_active else "Tarayıcı köprüsü başlatılamadı."
            self.status_bar.showMessage(f"İndirme motoru hazır. {bridge_note}  |  Geliştirici: {INSTAGRAM_HANDLE}")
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
        shell = QHBoxLayout(central)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # Sol Kategori Kenar Çubuğu
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(205)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(12, 14, 12, 14)
        side_layout.setSpacing(10)

        # Marka kartı
        brand_card = QFrame()
        brand_card.setObjectName("brandCard")
        brand_row = QHBoxLayout(brand_card)
        brand_row.setContentsMargins(10, 10, 10, 10)
        brand_row.setSpacing(10)

        logo_label = QLabel()
        logo_label.setPixmap(render_med_icon_pixmap(44))
        logo_label.setFixedSize(44, 44)
        logo_label.setStyleSheet("background: transparent;")

        brand_texts = QVBoxLayout()
        brand_texts.setSpacing(1)
        title_lbl = QLabel(__app_name__)
        title_lbl.setObjectName("brandTitle")
        self.sub_lbl = QLabel(tr(self._lang, "linux_edition", version=__version__))
        sub_lbl = self.sub_lbl
        sub_lbl.setObjectName("brandSub")
        brand_texts.addWidget(title_lbl)
        brand_texts.addWidget(sub_lbl)

        brand_row.addWidget(logo_label)
        brand_row.addLayout(brand_texts, 1)
        side_layout.addWidget(brand_card)

        # Instagram İmza Rozeti (@serdarname0)
        self.signature_btn = QPushButton(f"  {INSTAGRAM_HANDLE}")
        self.signature_btn.setIcon(render_instagram_icon(20))
        self.signature_btn.setIconSize(QSize(20, 20))
        self.signature_btn.setObjectName("signatureBtn")
        self.signature_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.signature_btn.setToolTip(f"Instagram hesabını aç: {INSTAGRAM_URL}")
        self.signature_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(INSTAGRAM_URL)))
        side_layout.addWidget(self.signature_btn)

        self.lang_btn = QPushButton(tr(self._lang, "lang_switch_btn"))
        self.lang_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lang_btn.clicked.connect(self._toggle_language)
        side_layout.addWidget(self.lang_btn)

        self.cat_header = QLabel(tr(self._lang, "categories"))
        cat_header = self.cat_header
        cat_header.setObjectName("sidebarSectionTitle")
        side_layout.addWidget(cat_header)

        self.category_list = QListWidget()
        self.category_list.setObjectName("categoryList")
        self.category_list.setIconSize(QSize(18, 18))
        for key, label, symbol in CATEGORIES:
            item = QListWidgetItem(f"{symbol}   {label}")
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.category_list.addItem(item)
        self.category_list.setCurrentRow(0)
        self.category_list.currentItemChanged.connect(self._on_category_changed)
        side_layout.addWidget(self.category_list, 1)

        # Alt köprü durumu kartı
        bridge_card = QFrame()
        bridge_card.setObjectName("bridgeCard")
        bridge_layout = QVBoxLayout(bridge_card)
        bridge_layout.setContentsMargins(10, 8, 10, 8)
        bridge_layout.setSpacing(2)
        self.side_bridge_label = QLabel("● Köprü: Kontrol ediliyor...")
        self.side_bridge_label.setStyleSheet("color: #4ade80; font-weight: 600; font-size: 12px; background: transparent;")
        self.side_speed_label = QLabel("Hız: -")
        self.side_speed_label.setStyleSheet("color: #8b949e; font-size: 11px; background: transparent;")
        bridge_layout.addWidget(self.side_bridge_label)
        bridge_layout.addWidget(self.side_speed_label)
        side_layout.addWidget(bridge_card)

        shell.addWidget(sidebar)

        # Sağ Ana Çalışma Alanı
        right_panel = QWidget()
        root = QVBoxLayout(right_panel)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)

        # Üst URL giriş çubuğu + Panodan Yapıştır
        url_row = QHBoxLayout()
        url_row.setSpacing(8)
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("Dosya veya video bağlantısını (URL) buraya yapıştırın...")
        self.url_input.returnPressed.connect(self.handle_analyze_media)

        self.btn_paste_url = QPushButton("Yapıştır")
        self.btn_paste_url.setToolTip("Panodaki bağlantıyı yapıştır")
        self.btn_paste_url.clicked.connect(self._paste_from_clipboard)

        self.btn_analyze_media = QPushButton("Video / Akış Analiz Et")
        self.btn_analyze_media.setObjectName("primaryBtn")
        self.btn_analyze_media.clicked.connect(self.handle_analyze_media)

        self.btn_download_file = QPushButton("Dosya İndir")
        self.btn_download_file.setObjectName("accentBtn")
        self.btn_download_file.clicked.connect(self.handle_file_download)

        url_row.addWidget(self.url_input, 1)
        url_row.addWidget(self.btn_paste_url)
        url_row.addWidget(self.btn_analyze_media)
        url_row.addWidget(self.btn_download_file)
        root.addLayout(url_row)

        # Araç düğmeleri çubuğu
        action_row = QHBoxLayout()
        action_row.setSpacing(4)
        self.btn_pause = QPushButton("Duraklat")
        self.btn_pause.clicked.connect(self.handle_pause)

        self.btn_resume = QPushButton("Sürdür")
        self.btn_resume.clicked.connect(self.handle_resume)

        self.btn_remove = QPushButton("Sil / İptal")
        self.btn_remove.setObjectName("dangerBtn")
        self.btn_remove.clicked.connect(self.handle_remove)

        self.btn_clear_done = QPushButton("Bitenleri Temizle")
        self.btn_clear_done.setToolTip("Tamamlanan kayıtları listeden temizler (dosyalar silinmez)")
        self.btn_clear_done.clicked.connect(self.handle_clear_completed)

        self.btn_open_folder = QPushButton("Klasörü Aç")
        self.btn_open_folder.clicked.connect(self.handle_open_folder)

        self.btn_extension = QPushButton("Tarayıcı Eklentileri")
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
        action_row.addWidget(self.btn_clear_done)
        action_row.addWidget(self.btn_open_folder)
        action_row.addStretch(1)
        action_row.addWidget(self.btn_extension)
        action_row.addWidget(self.btn_update_ytdlp)
        action_row.addWidget(self.btn_settings)
        action_row.addWidget(self.btn_tray)
        root.addLayout(action_row)

        # Aktif kategori başlık bandı + Anlık Arama Kutusu
        cat_bar = QHBoxLayout()
        self.active_cat_label = QLabel("Kategori: Tümü")
        self.active_cat_label.setStyleSheet("font-weight: 700; color: #fbbf24; font-size: 13px;")

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Listede ara (dosya adı)...")
        self.search_input.setMaximumWidth(210)
        self.search_input.textChanged.connect(self._on_search_changed)

        self.active_count_label = QLabel("0 kayıt")
        self.active_count_label.setStyleSheet("color: #8b949e; font-size: 12px;")

        cat_bar.addWidget(self.active_cat_label)
        cat_bar.addStretch(1)
        cat_bar.addWidget(self.search_input)
        cat_bar.addWidget(self.active_count_label)
        root.addLayout(cat_bar)

        # İndirme listesi tablosu
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Dosya Adı", "Durum", "İlerleme", "Boyut", "Hız", "Kalan Süre"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_table_context_menu)
        self.table.doubleClicked.connect(self._open_selected_file)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 6):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

        root.addWidget(self.table, 1)
        shell.addWidget(right_panel, 1)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)


    def _toggle_language(self) -> None:
        self._lang = "ku" if self._lang == "tr" else "tr"
        cfg = self.config_manager.load()
        cfg.language = self._lang
        self.config_manager.save(cfg)
        self._apply_language()

    def _apply_language(self) -> None:
        L = self._lang
        self.lang_btn.setText(tr(L, "lang_switch_btn"))
        self.sub_lbl.setText(tr(L, "linux_edition", version=__version__))
        self.cat_header.setText(tr(L, "categories"))
        self.url_input.setPlaceholderText(tr(L, "url_placeholder"))
        self.search_input.setPlaceholderText(tr(L, "search_placeholder"))
        self.btn_paste_url.setText(tr(L, "btn_paste"))
        self.btn_analyze_media.setText(tr(L, "btn_analyze"))
        self.btn_download_file.setText(tr(L, "btn_download_file"))
        self.btn_pause.setText(tr(L, "btn_pause"))
        self.btn_resume.setText(tr(L, "btn_resume"))
        self.btn_remove.setText(tr(L, "btn_remove"))
        self.btn_clear_done.setText(tr(L, "btn_clear_done"))
        self.btn_open_folder.setText(tr(L, "btn_open_folder"))
        self.btn_extension.setText(tr(L, "btn_extensions"))
        self.btn_update_ytdlp.setText(tr(L, "btn_update_ytdlp"))
        self.btn_settings.setText(tr(L, "btn_settings"))
        self.btn_tray.setText(tr(L, "btn_tray"))
        self.table.setHorizontalHeaderLabels([
            tr(L, "col_name"),
            tr(L, "col_status"),
            tr(L, "col_progress"),
            tr(L, "col_size"),
            tr(L, "col_speed"),
            tr(L, "col_eta"),
        ])
        cat_title = tr(L, f"cat_{self._current_category}")
        self.active_cat_label.setText(tr(L, "cat_prefix", name=cat_title))
        self.refresh_downloads()

    def _paste_from_clipboard(self) -> None:
        text = (QApplication.clipboard().text() or "").strip()
        if text:
            self.url_input.setText(text)
            self.url_input.setFocus()

    def _on_search_changed(self, text: str) -> None:
        self._search_query = text.strip().lower()
        self.refresh_downloads()

    def _on_category_changed(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if not current:
            return
        self._current_category = str(current.data(Qt.ItemDataRole.UserRole) or "all")
        cat_title = tr(self._lang, f"cat_{self._current_category}")
        self.active_cat_label.setText(tr(self._lang, "cat_prefix", name=cat_title))
        self.refresh_downloads()

    def _show_table_context_menu(self, pos) -> None:
        rec_id = self._selected_record_id()
        if rec_id is None or rec_id not in self._items_by_id:
            return
        item = self._items_by_id[rec_id]

        menu = QMenu(self)
        act_open = menu.addAction("Dosyayı Aç / Oynat")
        act_folder = menu.addAction("Klasörde Göster")
        act_copy_url = menu.addAction("İndirme Bağlantısını Kopyala")
        menu.addSeparator()
        act_resume = menu.addAction("Sürdür / Yeniden Başlat")
        act_remove = menu.addAction("Sil / İptal Et")

        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen == act_open:
            self._open_selected_file()
        elif chosen == act_folder:
            self.handle_open_folder()
        elif chosen == act_copy_url:
            QApplication.clipboard().setText(item.url)
        elif chosen == act_resume:
            self.handle_resume()
        elif chosen == act_remove:
            self.handle_remove()

    def _open_selected_file(self) -> None:
        rec_id = self._selected_record_id()
        if rec_id is None or rec_id not in self._items_by_id:
            return
        fp = Path(self._items_by_id[rec_id].filepath)
        if fp.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(fp)))
        else:
            QMessageBox.information(self, "Bilgi", "Dosya henüz tamamlanmadı veya diskte bulunamadı.")

    def handle_clear_completed(self) -> None:
        completed_ids = [it.id for it in self._items_by_id.values() if it.status == "complete"]
        if not completed_ids:
            return
        for rid in completed_ids:
            self.manager.remove(rid, delete_files=False)
        self.refresh_downloads()

    def _setup_tray(self, icon) -> None:
        self.tray_icon = QSystemTrayIcon(icon, self)
        self.tray_icon.setToolTip(f"{__app_name__} ({INSTAGRAM_HANDLE})")

        tray_menu = QMenu()
        show_action = QAction("Pencereyi Göster", self)
        show_action.triggered.connect(self._restore_from_tray)
        ext_action = QAction("Tarayıcı Eklentileri", self)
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
        all_items = self.manager.sync_and_list()
        self._items_by_id = {item.id: item for item in all_items}

        for idx, (key, _label, symbol) in enumerate(CATEGORIES):
            count = sum(1 for it in all_items if _matches_category(it, key))
            loc_label = tr(self._lang, f"cat_{key}")
            list_item = self.category_list.item(idx)
            if list_item:
                list_item.setText(f"{symbol}   {loc_label} ({count})")

        filtered_items = [
            it
            for it in all_items
            if _matches_category(it, self._current_category)
            and (not self._search_query or self._search_query in it.filename.lower())
        ]
        self.active_count_label.setText(tr(self._lang, "records_shown", count=len(filtered_items)))

        self.table.setRowCount(len(filtered_items))
        total_speed = 0
        active_count = 0

        for item in all_items:
            if item.status == "active":
                active_count += 1
                total_speed += item.speed_bps

        for row_idx, item in enumerate(filtered_items):
            name_cell = QTableWidgetItem(item.filename)
            name_cell.setData(Qt.ItemDataRole.UserRole, item.id)
            name_cell.setToolTip(item.url)
            name_font = QFont()
            name_font.setBold(True)
            name_cell.setFont(name_font)

            status_text = translate_status_text(self._lang, item.status_tr)
            if item.status == "error" and item.error_message:
                err_prefix = "Çewtî" if self._lang == "ku" else "Hata"
                status_text = f"{err_prefix}: {item.error_message[:40]}"

            status_cell = QTableWidgetItem(status_text)
            if item.status == "complete":
                status_cell.setForeground(QColor("#4ade80"))
            elif item.status == "active":
                status_cell.setForeground(QColor("#60a5fa"))
            elif item.status == "paused":
                status_cell.setForeground(QColor("#fbbf24"))
            elif item.status == "error":
                status_cell.setForeground(QColor("#f87171"))

            if item.error_message:
                status_cell.setToolTip(item.error_message)

            progress_cell = QTableWidgetItem(f"%{item.percent:.1f}")
            progress_cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            progress_cell.setForeground(QColor("#fbbf24" if item.status == "active" else "#cbd5e1"))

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
        self.side_bridge_label.setText(f"● {bridge_tag}")
        self.side_bridge_label.setStyleSheet(
            f"color: {'#4ade80' if self.bridge.is_running else '#f87171'}; font-weight: 600; font-size: 12px; background: transparent;"
        )
        self.side_speed_label.setText(f"Aktif: {active_count}  |  Hız: {_format_speed(total_speed)}")
        self.status_bar.showMessage(
            f"Aktif indirme: {active_count}  |  Toplam hız: {_format_speed(total_speed)}  |  Toplam kayıt: {len(all_items)}  |  {bridge_tag}  |  {INSTAGRAM_HANDLE}"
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
            self._lang = getattr(cfg, "language", "tr")
            self._apply_language()
            if self.manager.engine.is_running:
                self.manager.engine.set_global_speed_limit(cfg.max_download_speed_kbps)
            self.status_bar.showMessage(tr(self._lang, "status_saved"))

    def closeEvent(self, event: QCloseEvent) -> None:
        self.refresh_timer.stop()
        self.hide()
        if hasattr(self, "tray_icon"):
            self.tray_icon.hide()

        def _cleanup_backend() -> None:
            try:
                self.bridge.stop()
            except Exception:
                pass
            try:
                self.manager.shutdown()
            except Exception:
                pass

        threading.Thread(target=_cleanup_backend, daemon=True).start()
        event.accept()


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setDesktopFileName("med-download")
    app.setStyleSheet(DARK_STYLESHEET)

    repo_root = Path(__file__).resolve().parents[2]
    install_desktop_icon_and_entry(repo_root)
    sync_browser_extension_icons(repo_root / "browser-extension")
    app.setWindowIcon(build_app_icon())

    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
