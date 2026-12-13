#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

echo "=== Med Download Kurulum Sihirbazı ==="

install_system_deps() {
  if command -v apt-get >/dev/null 2>&1; then
    echo "[1/4] Debian / Ubuntu / Linux Mint algılandı. Sistem paketleri kuruluyor..."
    sudo apt-get update
    sudo apt-get install -y python3 python3-venv python3-pip aria2 ffmpeg yt-dlp libxcb-cursor0 xdg-utils
  elif command -v pacman >/dev/null 2>&1; then
    echo "[1/4] Arch / Manjaro algılandı. Sistem paketleri kuruluyor..."
    sudo pacman -Sy --needed --noconfirm python python-pip aria2 ffmpeg yt-dlp xcb-util-cursor xdg-utils
  elif command -v dnf >/dev/null 2>&1; then
    echo "[1/4] Fedora algılandı. Sistem paketleri kuruluyor..."
    sudo dnf install -y python3 python3-pip aria2 ffmpeg yt-dlp xcb-util-cursor xdg-utils
  else
    echo "[Uyarı] Bilinen bir paket yöneticisi (apt, pacman, dnf) bulunamadı."
    echo "Lütfen python3, aria2, ffmpeg, yt-dlp ve libxcb-cursor bağımlılıklarını manuel kurun."
  fi
}

install_system_deps

echo "[2/4] Python sanal ortamı (.venv) hazırlanıyor..."
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

echo "[3/4] PySide6 ve Med Download paketleri kuruluyor..."
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e .

echo "[4/4] Masaüstü ve uygulama menüsü kısayolları oluşturuluyor..."
if [ -f "install_desktop.sh" ]; then
  chmod +x install_desktop.sh
  ./install_desktop.sh
fi

echo ""
echo "Kurulum tamamlandı! Masaüstündeki 'Med Download' simgesinden veya"
echo "'$APP_DIR/.venv/bin/python -m med_download.gui' komutuyla başlatabilirsiniz."
