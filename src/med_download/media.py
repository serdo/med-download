from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from med_download.bridge import get_captured_headers
from med_download.config import ConfigManager
from med_download.tools import locate_tool

AUTH_RETRY_KEYWORDS = (
    "403", "forbidden", "sign in", "login", "logged-in", "cookies",
    "bot", "captcha", "429", "rate-limit", "unauthorized", "age", "confirm",
)
GENERIC_STREAM_TITLES = {
    "master", "index", "playlist", "chunklist", "manifest", "video", "stream", "media", "player", "embed"
}
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
NATIVE_EXTRACTOR_DOMAINS = (
    "youtube.com", "youtu.be", "instagram.com", "x.com", "twitter.com",
    "dailymotion.com", "dai.ly", "tiktok.com", "facebook.com", "fb.watch",
    "vimeo.com", "twitch.tv", "reddit.com",
)
STANDARD_LADDER = (1080, 720, 480, 360)

_WORKING_BROWSER_CACHE: dict[str, str] = {}
_ACTIVE_JOBS: dict[int, dict[str, Any]] = {}
_ACTIVE_JOBS_LOCK = threading.Lock()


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


def _kill_process_tree(proc: subprocess.Popen[Any] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.terminate()
        except OSError:
            pass
    try:
        proc.wait(timeout=0.6)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except OSError:
                pass


def cancel_media_job(record_id: int) -> None:
    """Aktif medya indirme sürecini anında sonlandırır ve geçici dosyalarını siler."""
    with _ACTIVE_JOBS_LOCK:
        job = _ACTIVE_JOBS.get(record_id)
        if job is not None:
            job["cancelled"] = True
            proc = job.get("proc")
            staging_dir = job.get("staging_dir")
        else:
            proc = None
            staging_dir = None

    _kill_process_tree(proc)
    if staging_dir:
        shutil.rmtree(staging_dir, ignore_errors=True)


def _is_job_cancelled(record_id: int | None) -> bool:
    if record_id is None:
        return False
    with _ACTIVE_JOBS_LOCK:
        job = _ACTIVE_JOBS.get(record_id)
        return bool(job and job.get("cancelled"))


def _register_job_proc(record_id: int | None, proc: subprocess.Popen[Any], staging_dir: Path) -> bool:
    if record_id is None:
        return True
    with _ACTIVE_JOBS_LOCK:
        job = _ACTIVE_JOBS.setdefault(record_id, {"cancelled": False})
        if job.get("cancelled"):
            return False
        job["proc"] = proc
        job["staging_dir"] = staging_dir
        return True


def cleanup_media_artifacts(
    target_dir: str | Path,
    title_hint: str | None = None,
    filepath_hint: str | None = None,
    delete_completed: bool = False,
) -> None:
    """Hedef klasörde kalmış .part, -Frag*, .ytdl ve isteğe bağlı tamamlanmış dosyaları temizler."""
    folder = Path(target_dir)
    if not folder.is_dir():
        return

    prefixes: set[str] = set()
    if title_hint:
        clean_hint = title_hint.strip()
        if clean_hint:
            prefixes.add(clean_hint)
    if filepath_hint:
        fp = Path(filepath_hint)
        if fp.stem:
            prefixes.add(fp.stem)
        if delete_completed and fp.is_file():
            fp.unlink(missing_ok=True)

    for entry in folder.iterdir():
        if not entry.is_file():
            continue
        name = entry.name
        if prefixes and not any(name.startswith(p) for p in prefixes):
            continue
        is_partial = (
            ".part" in name
            or "-Frag" in name
            or name.endswith((".ytdl", ".aria2", ".temp.mp4", ".temp.m4a", ".tmp"))
        )
        if is_partial or delete_completed:
            entry.unlink(missing_ok=True)


def _sanitize_title(raw_title: str) -> str:
    cleaned = re.sub(r'[\\/*?:"<>|\r\n\t]+', " ", raw_title or "").strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned[:160] if cleaned else "İsimsiz Medya"


def _resolve_best_title(url: str, extracted_title: str | None) -> str:
    captured = get_captured_headers(url)
    tab_title = (captured.get("Title") or "").strip()
    ext_title = (extracted_title or "").strip()

    if ext_title and ext_title.lower() not in GENERIC_STREAM_TITLES and not ext_title.lower().startswith("http"):
        return _sanitize_title(ext_title)
    if tab_title and tab_title.lower() not in GENERIC_STREAM_TITLES:
        return _sanitize_title(tab_title)
    if ext_title:
        return _sanitize_title(ext_title)
    return "İsimsiz Medya"


def _detect_cookie_browsers() -> list[str]:
    home = Path.home()
    candidates = [
        ("brave", home / ".config" / "BraveSoftware" / "Brave-Browser"),
        ("chrome", home / ".config" / "google-chrome"),
        ("chromium", home / ".config" / "chromium"),
        ("firefox", home / ".mozilla" / "firefox"),
    ]
    return [name for name, profile_dir in candidates if profile_dir.is_dir()]


def _is_native_extractor_url(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    path = (parts.path or "").lower()
    if path.endswith((".m3u8", ".mpd", ".mp4", ".webm", ".mkv", ".flv", ".mov", ".ts")):
        return False
    return any(host == d or host.endswith("." + d) for d in NATIVE_EXTRACTOR_DOMAINS)


def _build_subproc_env() -> dict[str, str]:
    env = os.environ.copy()
    extra_paths = [str(Path.home() / ".local" / "bin")]
    nvm_dir = Path.home() / ".nvm" / "versions" / "node"
    if nvm_dir.is_dir():
        node_bins = sorted(nvm_dir.glob("*/bin"), reverse=True)
        extra_paths.extend(str(p) for p in node_bins if p.is_dir())
    env["PATH"] = ":".join(extra_paths) + ":" + env.get("PATH", "")
    return env


def _build_browser_header_args(url: str) -> list[str]:
    if _is_native_extractor_url(url):
        return []
    captured = get_captured_headers(url)
    parts = urlsplit(url)
    fallback_referer = f"{parts.scheme}://{parts.netloc}/" if parts.scheme and parts.netloc else url
    referer = captured.get("Referer") or fallback_referer
    user_agent = captured.get("User-Agent") or DEFAULT_USER_AGENT
    args = [
        "--user-agent", user_agent,
        "--add-header", f"Referer:{referer}",
        "--add-header", "Accept-Language:tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    ]
    if captured.get("Cookie"):
        args.extend(["--add-header", f"Cookie:{captured['Cookie']}"])
    return args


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


def _estimate_format_bytes(fmt: dict[str, Any], duration_seconds: float | None) -> int:
    exact = int(fmt.get("filesize") or fmt.get("filesize_approx") or 0)
    if exact > 0:
        return exact
    tbr = float(fmt.get("tbr") or fmt.get("vbr") or fmt.get("abr") or 0.0)
    if tbr > 0 and duration_seconds and duration_seconds > 0:
        return int((tbr * 1000.0 / 8.0) * duration_seconds)
    return 0


def _extract_height(fmt: dict[str, Any]) -> int:
    h = int(fmt.get("height") or 0)
    if h > 0:
        return h
    for field in ("resolution", "format_note", "format_id"):
        val = str(fmt.get(field) or "")
        m = re.search(r"(\d{3,4})p", val, re.IGNORECASE)
        if m:
            return int(m.group(1))
        m2 = re.search(r"\d{3,4}x(\d{3,4})", val)
        if m2:
            return int(m2.group(1))
    return 0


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


def build_format_options(info: dict[str, Any]) -> list[MediaFormatOption]:
    """Ham yt-dlp format listesini en yüksekten en düşüğe düzenler."""
    raw_formats: list[dict[str, Any]] = list(info.get("formats") or [])
    if not raw_formats:
        return [
            MediaFormatOption(
                format_selector="best",
                label="Orijinal Akış (En Yüksek Kalite - MP4)",
                resolution="Otomatik",
                height=1080,
                fps=None,
                ext="mp4",
                filesize_bytes=None,
                has_video=True,
                has_audio=True,
                requires_merge=False,
            ),
            MediaFormatOption(
                format_selector="ffmpeg_scale:720|best",
                label="720p MP4 (HD - Dönüştür) - Video + Ses",
                resolution="1280x720",
                height=720,
                fps=None,
                ext="mp4",
                filesize_bytes=None,
                has_video=True,
                has_audio=True,
                requires_merge=True,
            ),
            MediaFormatOption(
                format_selector="ffmpeg_scale:480|best",
                label="480p MP4 (SD - Dönüştür) - Video + Ses",
                resolution="854x480",
                height=480,
                fps=None,
                ext="mp4",
                filesize_bytes=None,
                has_video=True,
                has_audio=True,
                requires_merge=True,
            ),
            MediaFormatOption(
                format_selector="ffmpeg_scale:360|best",
                label="360p MP4 (SD - Dönüştür) - Video + Ses",
                resolution="640x360",
                height=360,
                fps=None,
                ext="mp4",
                filesize_bytes=None,
                has_video=True,
                has_audio=True,
                requires_merge=True,
            ),
        ]

    raw_duration = info.get("duration")
    duration_sec = float(raw_duration) if isinstance(raw_duration, (int, float)) and raw_duration > 0 else None

    best_audio_size = 0
    for f in raw_formats:
        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        if vcodec == "none" and acodec != "none":
            size = _estimate_format_bytes(f, duration_sec)
            if size > best_audio_size:
                best_audio_size = size

    by_height: dict[int, dict[str, Any]] = {}
    for f in raw_formats:
        vcodec = f.get("vcodec")
        height = _extract_height(f)
        if vcodec == "none" or height <= 0:
            continue

        existing = by_height.get(height)
        tbr = float(f.get("tbr") or 0.0)
        fps = float(f.get("fps") or 0.0)
        ext_score = 1 if f.get("ext") in ("mp4", "webm", "mkv") else 0
        score = (ext_score, fps, tbr)

        if existing is None or score > existing["_score"]:
            candidate = dict(f)
            candidate["_score"] = score
            candidate["_resolved_height"] = height
            by_height[height] = candidate

    options: list[MediaFormatOption] = []
    for height in sorted(by_height.keys(), reverse=True):
        f = by_height[height]
        acodec = f.get("acodec") or "none"
        has_embedded_audio = acodec != "none"
        fps_val = f.get("fps")
        fps = float(fps_val) if fps_val else None
        raw_size = _estimate_format_bytes(f, duration_sec)
        total_size = (raw_size + (0 if has_embedded_audio else best_audio_size)) or None

        if has_embedded_audio:
            selector = f"bestvideo[height={height}]+bestaudio/best[height={height}]/best[height<={height}]/best"
        else:
            selector = f"bestvideo[height={height}]+bestaudio/best[height<={height}]/best"

        fps_text = f" {int(fps)}fps" if fps and fps > 30 else ""
        tag = _quality_tag(height)
        size_text = _format_size(total_size)
        label = f"{height}p MP4 ({tag}){fps_text} - Video + Ses [{size_text}]"

        options.append(
            MediaFormatOption(
                format_selector=selector,
                label=label,
                resolution=f"{f.get('width') or '?'}x{height}",
                height=height,
                fps=fps,
                ext="mp4",
                filesize_bytes=total_size,
                has_video=True,
                has_audio=True,
                requires_merge=True,
            )
        )

    if not options:
        best_any = max(raw_formats, key=lambda x: float(x.get("tbr") or 0.0))
        size = _estimate_format_bytes(best_any, duration_sec) or None
        options.append(
            MediaFormatOption(
                format_selector=str(best_any.get("format_id", "best")),
                label=f"Orijinal Akış - Video + Ses [{_format_size(size)}]",
                resolution=str(best_any.get("resolution") or "Otomatik"),
                height=int(best_any.get("height") or 1080),
                fps=None,
                ext="mp4",
                filesize_bytes=size,
                has_video=True,
                has_audio=True,
                requires_merge=False,
            )
        )

    video_heights = {o.height for o in options if o.has_video and o.height > 0}
    if len(video_heights) == 1:
        top_opt = options[0]
        top_h = top_opt.height
        for target_h in STANDARD_LADDER:
            if target_h < top_h and target_h not in video_heights:
                est_size = int(top_opt.filesize_bytes * ((target_h / top_h) ** 1.6)) if top_opt.filesize_bytes else None
                options.append(
                    MediaFormatOption(
                        format_selector=f"ffmpeg_scale:{target_h}|{top_opt.format_selector}",
                        label=f"{target_h}p MP4 ({_quality_tag(target_h)} - Dönüştür) - Video + Ses [{_format_size(est_size)}]",
                        resolution=f"?x{target_h}",
                        height=target_h,
                        fps=top_opt.fps,
                        ext="mp4",
                        filesize_bytes=est_size,
                        has_video=True,
                        has_audio=True,
                        requires_merge=True,
                    )
                )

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


def analyze_url(url: str, timeout: int = 35) -> MediaInfo:
    """Verilen URL'yi yt-dlp ile analiz eder; 403/giriş engellerinde tarayıcı çerezlerini dener."""
    yt_dlp = locate_tool("yt-dlp")
    if not yt_dlp.found or not yt_dlp.path:
        raise MediaError("yt-dlp bulunamadı. Lütfen aracı kurun veya güncelleyin.")

    netloc = urlsplit(url).netloc
    cached_browser = _WORKING_BROWSER_CACHE.get(netloc)
    detected_browsers = _detect_cookie_browsers()

    if cached_browser:
        cookie_candidates: list[str | None] = [cached_browser, None]
    else:
        cookie_candidates = [None, *detected_browsers]

    header_args = _build_browser_header_args(url)
    stdout_text = ""
    last_stderr = ""

    for browser in cookie_candidates:
        cmd = [
            yt_dlp.path,
            "--dump-single-json",
            "--no-warnings",
            "--no-playlist",
            "--no-check-certificates",
            "--geo-bypass",
            *header_args,
        ]
        if browser:
            cmd.extend(["--cookies-from-browser", browser])
        cmd.append(url)

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env=_build_subproc_env(),
            )
        except subprocess.TimeoutExpired as exc:
            raise MediaError("Bağlantı analizi zaman aşımına uğradı.") from exc
        except OSError as exc:
            raise MediaError(f"yt-dlp çalıştırılamadı: {exc}") from exc

        if proc.returncode == 0:
            stdout_text = proc.stdout
            if browser and netloc:
                _WORKING_BROWSER_CACHE[netloc] = browser
            break

        last_stderr = proc.stderr or ""
        err_lower = last_stderr.lower()
        if browser is None and not any(k in err_lower for k in AUTH_RETRY_KEYWORDS):
            break

    if not stdout_text:
        return MediaInfo(
            url=url,
            title=_resolve_best_title(url, None),
            uploader=netloc or None,
            duration_seconds=None,
            is_live=False,
            formats=build_format_options({}),
        )

    try:
        info = json.loads(stdout_text)
    except json.JSONDecodeError as exc:
        raise MediaError("Medya bilgisi okunamadı (geçersiz JSON çıktısı).") from exc

    options = build_format_options(info)
    duration = info.get("duration")
    resolved_title = _resolve_best_title(url, info.get("title"))

    return MediaInfo(
        url=url,
        title=resolved_title,
        uploader=info.get("uploader") or info.get("channel"),
        duration_seconds=int(duration) if isinstance(duration, (int, float)) else None,
        is_live=bool(info.get("is_live")),
        formats=options,
    )


def _run_ytdlp_download(
    yt_dlp_path: str,
    ffmpeg_path: str | None,
    url: str,
    format_selector: str,
    output_template: str,
    audio_only: bool,
    cookie_browser: str | None,
    on_progress: Callable[[float, str], None] | None,
    record_id: int | None = None,
    staging_dir: Path | None = None,
) -> tuple[int, Path | None, str]:
    if _is_job_cancelled(record_id):
        raise MediaError("İndirme kullanıcı tarafından iptal edildi.")

    cmd = [
        yt_dlp_path,
        "--no-quiet",
        "--progress",
        "--newline",
        "--no-playlist",
        "--no-check-certificates",
        "--geo-bypass",
        "--retries", "10",
        "--fragment-retries", "10",
        "--concurrent-fragments", "6",
        *_build_browser_header_args(url),
        "-f", format_selector,
        "-o", output_template,
        "--print", "after_move:FILEPATH:%(filepath)s",
    ]

    if cookie_browser:
        cmd.extend(["--cookies-from-browser", cookie_browser])
    if ffmpeg_path:
        cmd.extend(["--ffmpeg-location", ffmpeg_path])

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
            env=_build_subproc_env(),
            start_new_session=True,
        )
    except OSError as exc:
        raise MediaError(f"Medya indirme başlatılamadı: {exc}") from exc

    if staging_dir and not _register_job_proc(record_id, proc, staging_dir):
        _kill_process_tree(proc)
        raise MediaError("İndirme kullanıcı tarafından iptal edildi.")

    final_path: Path | None = None
    last_line = ""
    progress_re = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")

    assert proc.stdout is not None
    for raw_line in proc.stdout:
        if _is_job_cancelled(record_id):
            _kill_process_tree(proc)
            raise MediaError("İndirme kullanıcı tarafından iptal edildi.")

        line = raw_line.strip()
        if not line:
            continue
        last_line = line

        if line.startswith("FILEPATH:"):
            final_path = Path(line.removeprefix("FILEPATH:").strip())
            continue

        if "[Merger]" in line or "[ExtractAudio]" in line or "[Fixup" in line:
            if on_progress:
                on_progress(99.0, "FFmpeg ile MP4 dosyası birleştiriliyor...")
            continue

        match = progress_re.search(line)
        if match and on_progress:
            pct = float(match.group(1))
            on_progress(pct, f"MP4 indiriliyor... %{pct:.1f}")

    code = proc.wait()
    if _is_job_cancelled(record_id):
        raise MediaError("İndirme kullanıcı tarafından iptal edildi.")
    return code, final_path, last_line


def _ffmpeg_direct_fallback(
    ffmpeg_path: str,
    url: str,
    output_path: Path,
    target_height: int | None,
    on_progress: Callable[[float, str], None] | None,
    record_id: int | None = None,
    staging_dir: Path | None = None,
) -> Path:
    if _is_job_cancelled(record_id):
        raise MediaError("İndirme kullanıcı tarafından iptal edildi.")

    captured = get_captured_headers(url)
    ua = captured.get("User-Agent") or DEFAULT_USER_AGENT
    ref = captured.get("Referer") or ""
    cookie = captured.get("Cookie") or ""

    header_lines = [f"User-Agent: {ua}"]
    if ref:
        header_lines.append(f"Referer: {ref}")
    if cookie:
        header_lines.append(f"Cookie: {cookie}")
    headers_str = "\r\n".join(header_lines) + "\r\n"

    cmd = [
        ffmpeg_path, "-y",
        "-headers", headers_str,
        "-reconnect", "1",
        "-reconnect_streamed", "1",
        "-reconnect_delay_max", "5",
        "-i", url,
    ]
    if target_height:
        cmd.extend(["-vf", f"scale=-2:{target_height}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac"])
    else:
        cmd.extend(["-c", "copy", "-bsf:a", "aac_adtstoasc"])
    cmd.append(str(output_path))

    if on_progress:
        on_progress(15.0, "FFmpeg doğrudan akış yakalanıyor...")

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_build_subproc_env(),
        start_new_session=True,
    )
    if staging_dir and not _register_job_proc(record_id, proc, staging_dir):
        _kill_process_tree(proc)
        raise MediaError("İndirme kullanıcı tarafından iptal edildi.")

    _, stderr_text = proc.communicate()
    if _is_job_cancelled(record_id):
        raise MediaError("İndirme kullanıcı tarafından iptal edildi.")
    if proc.returncode == 0 and output_path.is_file() and output_path.stat().st_size > 0:
        return output_path
    err = (stderr_text or "FFmpeg akışı yakalayamadı").strip().splitlines()[-1]
    raise MediaError(f"Akış indirilemedi: {err}")


def _scale_downloaded_file(
    ffmpeg_path: str,
    src_path: Path,
    target_height: int,
    on_progress: Callable[[float, str], None] | None,
    record_id: int | None = None,
    staging_dir: Path | None = None,
) -> Path:
    if _is_job_cancelled(record_id):
        raise MediaError("İndirme kullanıcı tarafından iptal edildi.")
    if on_progress:
        on_progress(92.0, f"FFmpeg ile {target_height}p kalitesine dönüştürülüyor...")
    scaled_path = src_path.with_name(f"{src_path.stem} [{target_height}p].mp4")
    cmd = [
        ffmpeg_path, "-y",
        "-i", str(src_path),
        "-vf", f"scale=-2:{target_height}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k",
        str(scaled_path),
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_build_subproc_env(),
        start_new_session=True,
    )
    if staging_dir and not _register_job_proc(record_id, proc, staging_dir):
        _kill_process_tree(proc)
        raise MediaError("İndirme kullanıcı tarafından iptal edildi.")
    proc.communicate()
    if _is_job_cancelled(record_id):
        raise MediaError("İndirme kullanıcı tarafından iptal edildi.")
    if proc.returncode == 0 and scaled_path.is_file() and scaled_path.stat().st_size > 0:
        src_path.unlink(missing_ok=True)
        return scaled_path
    return src_path


def download_media(
    url: str,
    format_selector: str,
    download_dir: str | None = None,
    audio_only: bool = False,
    on_progress: Callable[[float, str], None] | None = None,
    custom_title: str | None = None,
    record_id: int | None = None,
) -> Path:
    """Seçilen kalitedeki video/ses akışını geçici havuzda indirip tamamlanınca hedef klasöre taşır."""
    yt_dlp = locate_tool("yt-dlp")
    ffmpeg = locate_tool("ffmpeg")
    if not yt_dlp.found or not yt_dlp.path:
        raise MediaError("yt-dlp bulunamadı.")

    target_scale_height: int | None = None
    actual_selector = format_selector
    if format_selector.startswith("ffmpeg_scale:") and "|" in format_selector:
        prefix, actual_selector = format_selector.split("|", 1)
        try:
            target_scale_height = int(prefix.split(":", 1)[1])
        except ValueError:
            target_scale_height = None

    cfg = ConfigManager().load()
    target_dir = Path(download_dir or cfg.download_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    job_key = f"job_{record_id}" if record_id is not None else f"job_{uuid.uuid4().hex[:8]}"
    staging_dir = target_dir / ".med-tmp" / job_key
    staging_dir.mkdir(parents=True, exist_ok=True)

    if record_id is not None:
        with _ACTIVE_JOBS_LOCK:
            existing = _ACTIVE_JOBS.get(record_id)
            if existing and existing.get("cancelled"):
                shutil.rmtree(staging_dir, ignore_errors=True)
                raise MediaError("İndirme kullanıcı tarafından iptal edildi.")
            _ACTIVE_JOBS[record_id] = {"cancelled": False, "proc": None, "staging_dir": staging_dir}

    safe_title = _resolve_best_title(url, custom_title)
    if audio_only:
        output_template = str(staging_dir / f"{safe_title} [Ses].%(ext)s")
    else:
        output_template = str(staging_dir / f"{safe_title} [%(height)sp].%(ext)s")

    netloc = urlsplit(url).netloc
    cached_browser = _WORKING_BROWSER_CACHE.get(netloc)
    cookie_candidates: list[str | None] = [cached_browser, None] if cached_browser else [None, *_detect_cookie_browsers()]

    try:
        last_line = ""
        for browser in cookie_candidates:
            if _is_job_cancelled(record_id):
                raise MediaError("İndirme kullanıcı tarafından iptal edildi.")

            code, final_path, last_line = _run_ytdlp_download(
                yt_dlp_path=yt_dlp.path,
                ffmpeg_path=ffmpeg.path if ffmpeg.found else None,
                url=url,
                format_selector=actual_selector,
                output_template=output_template,
                audio_only=audio_only,
                cookie_browser=browser,
                on_progress=on_progress,
                record_id=record_id,
                staging_dir=staging_dir,
            )
            if code == 0 and final_path and final_path.exists():
                if browser and netloc:
                    _WORKING_BROWSER_CACHE[netloc] = browser
                if target_scale_height and ffmpeg.found and ffmpeg.path:
                    final_path = _scale_downloaded_file(
                        ffmpeg.path, final_path, target_scale_height, on_progress, record_id, staging_dir
                    )
                if _is_job_cancelled(record_id):
                    raise MediaError("İndirme kullanıcı tarafından iptal edildi.")
                dest_path = target_dir / final_path.name
                shutil.move(str(final_path), str(dest_path))
                return dest_path

            err_lower = last_line.lower()
            if browser is None and not any(k in err_lower for k in AUTH_RETRY_KEYWORDS):
                break

        if ffmpeg.found and ffmpeg.path and not audio_only:
            suffix = f" [{target_scale_height}p]" if target_scale_height else ""
            staged_out = staging_dir / f"{safe_title}{suffix}.mp4"
            staged_out = _ffmpeg_direct_fallback(
                ffmpeg.path, url, staged_out, target_scale_height, on_progress, record_id, staging_dir
            )
            if _is_job_cancelled(record_id):
                raise MediaError("İndirme kullanıcı tarafından iptal edildi.")
            dest_path = target_dir / staged_out.name
            shutil.move(str(staged_out), str(dest_path))
            return dest_path

        raise MediaError(f"Medya indirme hatası: {last_line}")
    finally:
        if record_id is not None:
            with _ACTIVE_JOBS_LOCK:
                _ACTIVE_JOBS.pop(record_id, None)
        shutil.rmtree(staging_dir, ignore_errors=True)
        tmp_root = target_dir / ".med-tmp"
        if tmp_root.is_dir() and not any(tmp_root.iterdir()):
            tmp_root.rmdir()
