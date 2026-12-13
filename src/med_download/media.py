from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from med_download.config import ConfigManager
from med_download.tools import locate_tool

DRM_KEYWORDS = ("drm", "widevine", "playready", "fairplay", "protected")


class MediaError(RuntimeError):
    """Medya analizi veya akış indirme hatası."""


@dataclass(frozen=True)
class MediaFormatOption:
    format_selector: str
    label: str
    resolution: str
    height: int
    fps: float | None
    ext: str
    filesize_bytes: int | None
    has_video: bool
    has_audio: bool
    requires_merge: bool


@dataclass(frozen=True)
class MediaInfo:
    url: str
    title: str
    uploader: str | None
    duration_seconds: int | None
    is_live: bool
    formats: list[MediaFormatOption]


def _format_size(size_bytes: int | None) -> str:
    if not size_bytes or size_bytes <= 0:
        return "Tahmini boyut yok"
    units = ("B", "KB", "MB", "GB")
    value = float(size_bytes)
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            return f"~{value:.1f} {unit}"
        value /= 1024.0
    return "Tahmini boyut yok"


def _quality_tag(height: int) -> str:
    if height >= 2160:
        return "4K Ultra HD"
    if height >= 1440:
        return "2K QHD"
    if height >= 1080:
        return "Full HD"
    if height >= 720:
        return "HD"
    return "SD"


def _is_drm_protected(info: dict[str, Any]) -> bool:
    if info.get("_has_drm") or info.get("has_drm"):
        return True
    formats = info.get("formats") or []
    if not formats:
        return False
    drm_count = sum(1 for f in formats if f.get("has_drm"))
    return drm_count > 0 and drm_count == len(formats)


def build_format_options(info: dict[str, Any]) -> list[MediaFormatOption]:
    """Ham yt-dlp format listesini en yüksek kaliteden en düşüğe düzenler."""
    if _is_drm_protected(info):
        raise MediaError(
            "Bu yayın DRM (dijital telif koruması) ile korunmaktadır. "
            "Med Download yalnızca açık ve yakalanabilir akışları indirebilir."
        )

    raw_formats: list[dict[str, Any]] = [
        f for f in (info.get("formats") or []) if not f.get("has_drm")
    ]
    if not raw_formats:
        raise MediaError("Bu bağlantı için indirilebilir açık bir medya akışı bulunamadı.")

    best_audio_size = 0
    for f in raw_formats:
        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        if vcodec == "none" and acodec != "none":
            size = int(f.get("filesize") or f.get("filesize_approx") or 0)
            if size > best_audio_size:
                best_audio_size = size

    # Çözünürlük (height) bazında en iyi akışı seç
    by_height: dict[int, dict[str, Any]] = {}
    for f in raw_formats:
        vcodec = f.get("vcodec") or "none"
        height = int(f.get("height") or 0)
        if vcodec == "none" or height <= 0:
            continue

        existing = by_height.get(height)
        tbr = float(f.get("tbr") or 0.0)
        fps = float(f.get("fps") or 0.0)
        ext_score = 1 if f.get("ext") in ("mp4", "webm") else 0
        score = (ext_score, fps, tbr)

        if existing is None or score > existing["_score"]:
            candidate = dict(f)
            candidate["_score"] = score
            by_height[height] = candidate

    options: list[MediaFormatOption] = []
    for height in sorted(by_height.keys(), reverse=True):
        f = by_height[height]
        acodec = f.get("acodec") or "none"
        has_embedded_audio = acodec != "none"
        fps_val = f.get("fps")
        fps = float(fps_val) if fps_val else None
        raw_size = int(f.get("filesize") or f.get("filesize_approx") or 0)
        total_size = (raw_size + (0 if has_embedded_audio else best_audio_size)) or None
        ext = "mp4" if not has_embedded_audio else str(f.get("ext") or "mp4")

        # Ses yoksa en iyi sesle birleştirilecek yt-dlp seçicisi oluştur
        if has_embedded_audio:
            selector = f"bestvideo[height={height}]+bestaudio/best[height={height}]/best[height<={height}]"
            requires_merge = True
        else:
            selector = f"bestvideo[height={height}]+bestaudio/best[height<={height}]"
            requires_merge = True

        fps_text = f" {int(fps)}fps" if fps and fps > 30 else ""
        tag = _quality_tag(height)
        size_text = _format_size(total_size)
        label = f"{height}p ({tag}){fps_text} - Video + Ses [{size_text}]"

        options.append(
            MediaFormatOption(
                format_selector=selector,
                label=label,
                resolution=f"{f.get('width') or '?'}x{height}",
                height=height,
                fps=fps,
                ext=ext,
                filesize_bytes=total_size,
                has_video=True,
                has_audio=True,
                requires_merge=requires_merge,
            )
        )

    # Doğrudan tek parça (birleştirme gerektirmeyen) en iyi akış varsa ekle
    progressive = [
        f
        for f in raw_formats
        if (f.get("vcodec") or "none") != "none" and (f.get("acodec") or "none") != "none"
    ]
    if not options and progressive:
        best_prog = max(progressive, key=lambda x: float(x.get("tbr") or 0.0))
        size = int(best_prog.get("filesize") or best_prog.get("filesize_approx") or 0) or None
        options.append(
            MediaFormatOption(
                format_selector=str(best_prog.get("format_id", "best")),
                label=f"Standart Akış ({best_prog.get('ext', 'mp4').upper()}) - Video + Ses [{_format_size(size)}]",
                resolution=str(best_prog.get("resolution") or "Bilinmiyor"),
                height=int(best_prog.get("height") or 0),
                fps=None,
                ext=str(best_prog.get("ext") or "mp4"),
                filesize_bytes=size,
                has_video=True,
                has_audio=True,
                requires_merge=False,
            )
        )

    # Sadece ses seçeneği ekle
    if best_audio_size > 0 or any((f.get("acodec") or "none") != "none" for f in raw_formats):
        audio_size = best_audio_size or None
        options.append(
            MediaFormatOption(
                format_selector="bestaudio/best",
                label=f"Sadece Ses (En Yüksek Kalite - M4A) [{_format_size(audio_size)}]",
                resolution="Sadece Ses",
                height=0,
                fps=None,
                ext="m4a",
                filesize_bytes=audio_size,
                has_video=False,
                has_audio=True,
                requires_merge=False,
            )
        )

    return options


def analyze_url(url: str, timeout: int = 30) -> MediaInfo:
    """Verilen URL'yi yt-dlp ile analiz eder ve Türkçe MediaInfo döner."""
    yt_dlp = locate_tool("yt-dlp")
    if not yt_dlp.found or not yt_dlp.path:
        raise MediaError("yt-dlp bulunamadı. Lütfen aracı kurun veya güncelleyin.")

    cmd = [
        yt_dlp.path,
        "--dump-single-json",
        "--no-warnings",
        "--no-playlist",
        url,
    ]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise MediaError("Bağlantı analizi zaman aşımına uğradı.") from exc
    except OSError as exc:
        raise MediaError(f"yt-dlp çalıştırılamadı: {exc}") from exc

    if proc.returncode != 0:
        err_lower = (proc.stderr or "").lower()
        if any(k in err_lower for k in DRM_KEYWORDS):
            raise MediaError(
                "Bu yayın DRM (dijital telif koruması) ile korunmaktadır. "
                "Med Download yalnızca açık ve yakalanabilir akışları indirebilir."
            )
        clean_err = (proc.stderr or "Bilinmeyen analiz hatası").strip().splitlines()[-1]
        raise MediaError(f"Bağlantı çözümlenemedi: {clean_err}")

    try:
        info = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise MediaError("Medya bilgisi okunamadı (geçersiz JSON çıktısı).") from exc

    options = build_format_options(info)
    duration = info.get("duration")

    return MediaInfo(
        url=url,
        title=str(info.get("title") or "İsimsiz Medya"),
        uploader=info.get("uploader") or info.get("channel"),
        duration_seconds=int(duration) if isinstance(duration, (int, float)) else None,
        is_live=bool(info.get("is_live")),
        formats=options,
    )


def download_media(
    url: str,
    format_selector: str,
    download_dir: str | None = None,
    audio_only: bool = False,
    on_progress: Callable[[float, str], None] | None = None,
) -> Path:
    """Seçilen kalitedeki video/ses akışını indirir ve gerekirse FFmpeg ile birleştirir."""
    yt_dlp = locate_tool("yt-dlp")
    ffmpeg = locate_tool("ffmpeg")
    if not yt_dlp.found or not yt_dlp.path:
        raise MediaError("yt-dlp bulunamadı.")

    cfg = ConfigManager().load()
    target_dir = Path(download_dir or cfg.download_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    output_template = str(target_dir / "%(title)s [%(height)sp].%(ext)s")
    if audio_only:
        output_template = str(target_dir / "%(title)s [Ses].%(ext)s")

    cmd = [
        yt_dlp.path,
        "--newline",
        "--no-playlist",
        "-f",
        format_selector,
        "-o",
        output_template,
        "--print",
        "after_move:FILEPATH:%(filepath)s",
    ]

    if ffmpeg.found and ffmpeg.path:
        cmd.extend(["--ffmpeg-location", ffmpeg.path])

    if audio_only:
        cmd.extend(["-x", "--audio-format", "m4a"])
    else:
        cmd.extend(["--merge-output-format", "mp4"])

    cmd.append(url)

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        raise MediaError(f"Medya indirme başlatılamadı: {exc}") from exc

    final_path: Path | None = None
    last_line = ""
    progress_re = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")

    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.strip()
        if not line:
            continue
        last_line = line

        if line.startswith("FILEPATH:"):
            final_path = Path(line.removeprefix("FILEPATH:").strip())
            continue

        if "[Merger]" in line or "[ExtractAudio]" in line:
            if on_progress:
                on_progress(99.0, "FFmpeg ile ses ve görüntü birleştiriliyor...")
            continue

        match = progress_re.search(line)
        if match and on_progress:
            pct = float(match.group(1))
            on_progress(pct, f"Akış indiriliyor... %{pct:.1f}")

    code = proc.wait()
    if code != 0:
        if any(k in last_line.lower() for k in DRM_KEYWORDS):
            raise MediaError("DRM korumalı yayın indirilemez.")
        raise MediaError(f"Medya indirme hatası: {last_line}")

    if final_path and final_path.exists():
        return final_path

    raise MediaError("İndirme tamamlandı ancak çıktı dosyası doğrulanamadı.")
