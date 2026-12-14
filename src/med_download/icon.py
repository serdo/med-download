from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)


def render_med_icon_pixmap(size: int = 256) -> QPixmap:
    """Med İmparatorluğu altın güneş/yıldız arması ile Linux rozetini birleştiren modern ikon."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    s = float(size)
    pad = s * 0.04
    box = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)
    radius = s * 0.23

    # Derin Med Kraliyet Laciverti & Obsidiyen Zemin
    bg_grad = QRadialGradient(s * 0.5, s * 0.35, s * 0.72)
    bg_grad.setColorAt(0.0, QColor("#1d4ed8"))
    bg_grad.setColorAt(0.5, QColor("#0f172a"))
    bg_grad.setColorAt(1.0, QColor("#060911"))

    bg_path = QPainterPath()
    bg_path.addRoundedRect(box, radius, radius)
    painter.fillPath(bg_path, bg_grad)

    # Çift Katmanlı Med Altın Çerçevesi
    border_grad = QLinearGradient(0, 0, s, s)
    border_grad.setColorAt(0.0, QColor("#fef08a"))
    border_grad.setColorAt(0.5, QColor("#f59e0b"))
    border_grad.setColorAt(1.0, QColor("#b45309"))
    painter.setPen(QPen(border_grad, max(1.6, s * 0.026)))
    painter.drawPath(bg_path)

    cx, cy = s * 0.5, s * 0.43

    # Med Kanatlı Güneş Kursu Kanatları
    wing_grad = QLinearGradient(s * 0.12, cy, s * 0.88, cy)
    wing_grad.setColorAt(0.0, QColor(245, 158, 11, 55))
    wing_grad.setColorAt(0.5, QColor(253, 224, 71, 145))
    wing_grad.setColorAt(1.0, QColor(245, 158, 11, 55))
    painter.setBrush(wing_grad)
    painter.setPen(Qt.PenStyle.NoPen)
    wings = QPolygonF([
        QPointF(s * 0.11, cy - s * 0.05),
        QPointF(s * 0.89, cy - s * 0.05),
        QPointF(s * 0.82, cy + s * 0.055),
        QPointF(s * 0.18, cy + s * 0.055),
    ])
    painter.drawPolygon(wings)

    # 8 Köşeli Med Yıldızı
    outer_r = s * 0.31
    inner_r = s * 0.15
    star_poly = QPolygonF()
    for i in range(16):
        angle = math.radians(i * 22.5 - 90.0)
        r = outer_r if i % 2 == 0 else inner_r
        star_poly.append(QPointF(cx + math.cos(angle) * r, cy + math.sin(angle) * r))

    gold_grad = QLinearGradient(cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r)
    gold_grad.setColorAt(0.0, QColor("#fef9c3"))
    gold_grad.setColorAt(0.45, QColor("#fbbf24"))
    gold_grad.setColorAt(1.0, QColor("#b45309"))

    painter.setBrush(gold_grad)
    painter.setPen(QPen(QColor("#fef3c7"), max(1.0, s * 0.009)))
    painter.drawPolygon(star_poly)

    # İç Madalyon
    ring_r = s * 0.165
    painter.setBrush(QColor("#090d16"))
    painter.setPen(QPen(QColor("#fbbf24"), max(1.3, s * 0.018)))
    painter.drawEllipse(QPointF(cx, cy), ring_r, ring_r)

    # İndirme Oku
    arrow_poly = QPolygonF([
        QPointF(cx - s * 0.038, cy - s * 0.088),
        QPointF(cx + s * 0.038, cy - s * 0.088),
        QPointF(cx + s * 0.038, cy + s * 0.006),
        QPointF(cx + s * 0.086, cy + s * 0.006),
        QPointF(cx, cy + s * 0.10),
        QPointF(cx - s * 0.086, cy + s * 0.006),
        QPointF(cx - s * 0.038, cy + s * 0.006),
    ])
    painter.setBrush(QColor("#fef08a"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPolygon(arrow_poly)

    # Linux Kimlik Rozeti (Alt Ortada Modern Linux Terminal Kalkanı)
    badge_w = s * 0.34
    badge_h = s * 0.21
    badge_rect = QRectF((s - badge_w) * 0.5, s * 0.72, badge_w, badge_h)
    painter.setBrush(QColor("#090d16"))
    painter.setPen(QPen(QColor("#38bdf8"), max(1.3, s * 0.016)))
    painter.drawRoundedRect(badge_rect, s * 0.06, s * 0.06)

    font = QFont("Monospace")
    font.setBold(True)
    font.setPixelSize(max(8, int(s * 0.11)))
    painter.setFont(font)
    painter.setPen(QColor("#4ade80"))
    painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, ">_")

    painter.end()
    return pixmap


def build_app_icon() -> QIcon:
    icon = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(render_med_icon_pixmap(sz))
    return icon


def _find_best_python(repo_dir: Path) -> str:
    candidates = [
        repo_dir / ".venv" / "bin" / "python",
        repo_dir / "venv" / "bin" / "python",
        Path.home() / ".local" / "share" / "med-download" / "venv" / "bin" / "python",
    ]
    for p in candidates:
        if p.is_file():
            return str(p)
    return shutil.which("python3") or "python3"


def install_desktop_icon_and_entry(repo_dir: Path) -> None:
    """PNG ikonunu tüm boyutlarda kaydeder, menü ve Masaüstü kısayolunu günceller."""
    assets_png = repo_dir / "src" / "med_download" / "assets" / "med-download.png"
    assets_png.parent.mkdir(parents=True, exist_ok=True)
    render_med_icon_pixmap(256).save(str(assets_png), "PNG")

    main_png = Path.home() / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "med-download.png"
    for sz in (48, 64, 128, 256):
        d = Path.home() / ".local" / "share" / "icons" / "hicolor" / f"{sz}x{sz}" / "apps"
        d.mkdir(parents=True, exist_ok=True)
        render_med_icon_pixmap(sz).save(str(d / "med-download.png"), "PNG")

    py_bin = _find_best_python(repo_dir)
    desktop_content = (
        "[Desktop Entry]\n"
        "Version=1.0\n"
        "Type=Application\n"
        "Name=Med Download\n"
        "GenericName=İndirme Yöneticisi\n"
        "Comment=Linux için hızlı çok parçalı dosya ve video indirme yöneticisi (@serdarname0)\n"
        f"Exec=env PYTHONPATH={repo_dir / 'src'} {py_bin} -m med_download\n"
        f"Path={repo_dir}\n"
        f"Icon={main_png}\n"
        "Terminal=false\n"
        "Categories=Network;FileTransfer;AudioVideo;\n"
        "StartupWMClass=med-download\n"
    )

    apps_dir = Path.home() / ".local" / "share" / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)
    app_desktop = apps_dir / "med-download.desktop"
    app_desktop.write_text(desktop_content, encoding="utf-8")
    app_desktop.chmod(0o755)

    for desk_name in ("Masaüstü", "Desktop"):
        desk_dir = Path.home() / desk_name
        if desk_dir.is_dir():
            desk_file = desk_dir / "med-download.desktop"
            desk_file.write_text(desktop_content, encoding="utf-8")
            desk_file.chmod(0o755)
            # Eski farklı isimli kısayol varsa onun da ikonunu güncelle
            for existing in desk_dir.glob("*med*download*.desktop"):
                existing.write_text(desktop_content, encoding="utf-8")
                existing.chmod(0o755)

    if shutil.which("gtk-update-icon-cache"):
        subprocess.run(
            ["gtk-update-icon-cache", "-f", "-t", str(Path.home() / ".local" / "share" / "icons" / "hicolor")],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    if shutil.which("xfdesktop"):
        subprocess.run(["xfdesktop", "--reload"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def render_instagram_icon(size: int = 24) -> QIcon:
    """Belirgin Instagram renk geçişli kamera ikonu üretir."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    s = float(size)
    pad = s * 0.06
    rect = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)

    grad = QLinearGradient(0, s, s, 0)
    grad.setColorAt(0.0, QColor("#facc15"))
    grad.setColorAt(0.28, QColor("#f97316"))
    grad.setColorAt(0.55, QColor("#e11d48"))
    grad.setColorAt(0.82, QColor("#c026d3"))
    grad.setColorAt(1.0, QColor("#6366f1"))

    path = QPainterPath()
    path.addRoundedRect(rect, s * 0.28, s * 0.28)
    painter.fillPath(path, grad)

    # Kamera dış çerçevesi
    cam_pad = s * 0.22
    cam_rect = QRectF(cam_pad, cam_pad, s - 2 * cam_pad, s - 2 * cam_pad)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor("#ffffff"), max(1.4, s * 0.085)))
    painter.drawRoundedRect(cam_rect, s * 0.18, s * 0.18)

    # Merkez lens halkası
    lens_r = s * 0.145
    painter.drawEllipse(QPointF(s * 0.5, s * 0.5), lens_r, lens_r)

    # Sağ üst flaş noktası
    painter.setBrush(QColor("#ffffff"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(s * 0.67, s * 0.33), s * 0.045, s * 0.045)

    painter.end()
    return QIcon(pixmap)


def sync_browser_extension_icons(ext_dir: Path) -> None:
    """Tarayıcı eklentisinin ikonlarını program ikonuyla birebir aynı olacak şekilde üretir."""
    if not ext_dir.is_dir():
        return
    icons_out = ext_dir / "icons"
    icons_out.mkdir(parents=True, exist_ok=True)
    for sz in (16, 32, 48, 128):
        render_med_icon_pixmap(sz).save(str(icons_out / f"icon{sz}.png"), "PNG")
