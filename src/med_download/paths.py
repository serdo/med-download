from __future__ import annotations

import os
from pathlib import Path

APP_SLUG = "med-download"


def get_config_dir() -> Path:
    """Kullanıcı yapılandırma dizini (~/.config/med-download)."""
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    path = base / APP_SLUG
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_data_dir() -> Path:
    """Kalıcı uygulama verileri ve yerel ikililer (~/.local/share/med-download)."""
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    path = base / APP_SLUG
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_cache_dir() -> Path:
    """Geçici önbellek dizini (~/.cache/med-download)."""
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    path = base / APP_SLUG
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_local_bin_dir() -> Path:
    """Uygulama içi güncellenen araçlar (ör. yt-dlp) için yerel bin dizini."""
    path = get_data_dir() / "bin"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_default_download_dir() -> Path:
    """Sistemin varsayılan İndirilenler klasörünü tespit eder."""
    for candidate in (Path.home() / "İndirilenler", Path.home() / "Downloads"):
        if candidate.exists() and candidate.is_dir():
            return candidate
    fallback = Path.home() / "Downloads"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback
