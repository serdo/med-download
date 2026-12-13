#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="$APP_DIR/.venv/bin/python"
ICON_PATH="$APP_DIR/assets/med-download.svg"
APPS_DIR="$HOME/.local/share/applications"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Masaüstü")"

mkdir -p "$APPS_DIR"

DESKTOP_CONTENT="[Desktop Entry]
Version=1.0
Type=Application
Name=Med Download
GenericName=İndirme Yöneticisi
Comment=Çok parçalı dosya ve video indirme yöneticisi
Exec=$PYTHON_BIN -m med_download.gui
Path=$APP_DIR
Icon=$ICON_PATH
Terminal=false
Categories=Network;FileTransfer;
StartupNotify=true"

printf "%s\n" "$DESKTOP_CONTENT" > "$APPS_DIR/med-download.desktop"
chmod +x "$APPS_DIR/med-download.desktop"

if [ -d "$DESKTOP_DIR" ]; then
  printf "%s\n" "$DESKTOP_CONTENT" > "$DESKTOP_DIR/med-download.desktop"
  chmod +x "$DESKTOP_DIR/med-download.desktop"
  gio set "$DESKTOP_DIR/med-download.desktop" metadata::trusted true 2>/dev/null || true
fi

update-desktop-database "$APPS_DIR" 2>/dev/null || true
echo "Kısayol oluşturuldu: $DESKTOP_DIR/med-download.desktop"
