from __future__ import annotations

import json
import os
import platform
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from med_download.paths import get_local_bin_dir
from med_download.tools import locate_tool

GITHUB_LATEST_API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
GITHUB_DOWNLOAD_BASE = "https://github.com/yt-dlp/yt-dlp/releases/latest/download"


class UpdaterError(RuntimeError):
    """yt-dlp güncelleme hatası."""


@dataclass(frozen=True)
class UpdateCheckResult:
    current_version: str | None
    current_source: str
    latest_version: str
    update_available: bool
    asset_name: str


def _select_linux_asset() -> str:
    arch = platform.machine().lower()
    if arch in ("x86_64", "amd64"):
        return "yt-dlp_linux"
    if arch in ("aarch64", "arm64"):
        return "yt-dlp_linux_aarch64"
    return "yt-dlp"


def fetch_latest_ytdlp_version(timeout: int = 10) -> str:
    """GitHub Releases üzerinden en güncel yt-dlp sürüm etiketini okur."""
    req = urllib.request.Request(
        GITHUB_LATEST_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Med-Download-Updater",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise UpdaterError(f"Güncel sürüm bilgisi alınamadı: {exc}") from exc

    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        raise UpdaterError("GitHub yanıtında sürüm etiketi bulunamadı.")
    return tag


def check_ytdlp_update() -> UpdateCheckResult:
    """Mevcut yt-dlp sürümü ile en son sürümü karşılaştırır."""
    status = locate_tool("yt-dlp")
    latest = fetch_latest_ytdlp_version()
    current = status.version.strip() if status.version else None
    update_available = current != latest
    return UpdateCheckResult(
        current_version=current,
        current_source=status.source,
        latest_version=latest,
        update_available=update_available,
        asset_name=_select_linux_asset(),
    )


def update_ytdlp(
    on_status: Callable[[str], None] | None = None,
    timeout: int = 60,
) -> str:
    """En güncel yt-dlp ikili dosyasını yerel araç dizinine indirir ve doğrular."""
    if on_status:
        on_status("En güncel yt-dlp sürümü kontrol ediliyor...")

    check = check_ytdlp_update()
    target_dir = get_local_bin_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / "yt-dlp"

    if not check.update_available and check.current_source == "yerel" and target_path.is_file():
        return f"yt-dlp zaten en güncel sürümde ({check.latest_version})."

    download_url = f"{GITHUB_DOWNLOAD_BASE}/{check.asset_name}"
    tmp_path = target_dir / "yt-dlp.download.tmp"

    if on_status:
        on_status(f"yt-dlp {check.latest_version} indiriliyor...")

    req = urllib.request.Request(
        download_url,
        headers={"User-Agent": "Med-Download-Updater"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, tmp_path.open("wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if on_status and total > 0:
                    pct = (downloaded / total) * 100.0
                    on_status(f"yt-dlp {check.latest_version} indiriliyor... %{pct:.0f}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        tmp_path.unlink(missing_ok=True)
        raise UpdaterError(f"İndirme başarısız oldu: {exc}") from exc

    try:
        os.chmod(tmp_path, 0o755)
        verify = subprocess.run(
            [str(tmp_path), "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if verify.returncode != 0:
            raise UpdaterError("İndirilen yt-dlp dosyası doğrulanamadı.")
        verified_version = (verify.stdout or "").strip().splitlines()[0]
        tmp_path.replace(target_path)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise UpdaterError(f"Dosya yerleştirme hatası: {exc}") from exc

    return f"yt-dlp başarıyla güncellendi: {verified_version}"
