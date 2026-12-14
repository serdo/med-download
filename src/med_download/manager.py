from __future__ import annotations

import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

from med_download.config import ConfigManager
from med_download.engine import Aria2Engine, EngineError
from med_download.media import (
    MediaError,
    MediaInfo,
    analyze_url,
    cancel_media_job,
    cleanup_media_artifacts,
    download_media,
)
from med_download.storage import DownloadRecord, DownloadStorage


class ManagerError(RuntimeError):
    """İndirme yöneticisi işlem hatası."""


@dataclass
class DownloadItemView:
    id: int
    url: str
    filename: str
    filepath: str
    media_type: str
    status: str
    status_tr: str
    total_bytes: int
    completed_bytes: int
    percent: float
    speed_bps: int
    eta_seconds: int | None
    connections: int
    error_message: str | None


def _guess_filename_from_url(url: str) -> str:
    parsed = urlparse(url)
    candidate = unquote(Path(parsed.path).name).strip()
    return candidate if candidate else "indirilen-dosya"


class DownloadManager:
    """Motor, medya analizörü ve kalıcı veritabanını koordine eden ana katman."""

    def __init__(
        self,
        config_manager: ConfigManager | None = None,
        storage: DownloadStorage | None = None,
        engine: Aria2Engine | None = None,
    ) -> None:
        self.config_manager = config_manager or ConfigManager()
        self.storage = storage or DownloadStorage()
        self.engine = engine or Aria2Engine(self.config_manager)
        self._lock = threading.Lock()
        self._live_metrics: dict[int, tuple[int, int | None, int]] = {}
        self.storage.mark_interrupted_as_paused()
        cfg = self.config_manager.load()
        shutil.rmtree(Path(cfg.download_dir) / '.med-tmp', ignore_errors=True)

    def start(self) -> None:
        """Arka plan indirme motorunu başlatır."""
        try:
            self.engine.start()
        except EngineError as exc:
            raise ManagerError(str(exc)) from exc

    def shutdown(self) -> None:
        """Uygulama kapanırken motoru güvenli şekilde durdurur."""
        self.engine.stop()

    def inspect_media(self, url: str) -> MediaInfo:
        """Video/akış bağlantısını analiz edip kalite seçeneklerini döner."""
        try:
            return analyze_url(url)
        except MediaError as exc:
            raise ManagerError(str(exc)) from exc

    def start_file_download(
        self,
        url: str,
        download_dir: str | None = None,
        filename: str | None = None,
        headers: dict[str, str] | None = None,
        connections: int | None = None,
    ) -> DownloadRecord:
        """Çok parçalı dosya indirme görevi başlatır ve veritabanına kaydeder."""
        clean_url = url.strip()
        if not clean_url:
            raise ManagerError("Lütfen geçerli bir indirme bağlantısı girin.")

        cfg = self.config_manager.load()
        target_dir = Path(download_dir or cfg.download_dir)
        target_dir.mkdir(parents=True, exist_ok=True)

        resolved_name = (filename or _guess_filename_from_url(clean_url)).strip()
        target_path = str(target_dir / resolved_name)

        record = self.storage.add_record(
            url=clean_url,
            filename=resolved_name,
            filepath=target_path,
            media_type="file",
            status="waiting",
            status_tr="Başlatılıyor...",
        )

        try:
            gid = self.engine.add_download(
                url=clean_url,
                download_dir=str(target_dir),
                filename=filename,
                headers=headers,
                connections=connections,
            )
        except EngineError as exc:
            self.storage.update_progress(
                record_id=record.id,
                status="error",
                status_tr="Hata Oluştu",
                completed_bytes=0,
                total_bytes=0,
                percent=0.0,
                error_message=str(exc),
            )
            raise ManagerError(str(exc)) from exc

        self.storage.update_progress(
            record_id=record.id,
            status="active",
            status_tr="İndiriliyor",
            completed_bytes=0,
            total_bytes=0,
            percent=0.0,
            aria2_gid=gid,
        )
        updated = self.storage.get_record(record.id)
        assert updated is not None
        return updated

    def start_media_download(
        self,
        url: str,
        title: str,
        format_selector: str,
        audio_only: bool = False,
        download_dir: str | None = None,
    ) -> DownloadRecord:
        """Seçilen kalitedeki video/ses akışını arka planda indirir ve birleştirir."""
        clean_url = url.strip()
        cfg = self.config_manager.load()
        target_dir = Path(download_dir or cfg.download_dir)
        target_dir.mkdir(parents=True, exist_ok=True)

        ext = "m4a" if audio_only else "mp4"
        safe_title = "".join(c for c in title if c not in '/\\:*?"<>|').strip() or "medya"
        display_name = f"{safe_title}.{ext}"

        record = self.storage.add_record(
            url=clean_url,
            filename=display_name,
            filepath=str(target_dir / display_name),
            media_type="media",
            format_selector=format_selector,
            status="active",
            status_tr="Akış hazırlanıyor...",
        )

        worker = threading.Thread(
            target=self._run_media_worker,
            args=(record.id, clean_url, format_selector, str(target_dir), audio_only),
            daemon=True,
        )
        worker.start()
        return record

    def _run_media_worker(
        self,
        record_id: int,
        url: str,
        format_selector: str,
        target_dir: str,
        audio_only: bool,
    ) -> None:
        def on_progress(pct: float, status_text: str) -> None:
            current = self.storage.get_record(record_id)
            if not current or current.status == "removed":
                return
            self.storage.update_progress(
                record_id=record_id,
                status="active",
                status_tr=status_text,
                completed_bytes=current.completed_bytes,
                total_bytes=current.total_bytes,
                percent=round(pct, 1),
            )

        try:
            final_path = download_media(
                url=url,
                format_selector=format_selector,
                download_dir=target_dir,
                audio_only=audio_only,
                on_progress=on_progress,
            )
            current = self.storage.get_record(record_id)
            if not current or current.status == "removed":
                final_path.unlink(missing_ok=True)
                return
            size = final_path.stat().st_size if final_path.is_file() else 0
            self.storage.update_progress(
                record_id=record_id,
                status="complete",
                status_tr="Tamamlandı",
                completed_bytes=size,
                total_bytes=size,
                percent=100.0,
                filepath=str(final_path),
                filename=final_path.name,
            )
        except Exception as exc:
            self.storage.update_progress(
                record_id=record_id,
                status="error",
                status_tr="Hata Oluştu",
                completed_bytes=0,
                total_bytes=0,
                percent=0.0,
                error_message=str(exc),
            )

    def pause(self, record_id: int) -> None:
        """Aktif bir dosya indirmesini duraklatır."""
        record = self.storage.get_record(record_id)
        if not record:
            return
        if record.media_type != "file":
            raise ManagerError("Akış birleştirme görevleri duraklatılamaz; iptal edip yeniden başlatabilirsiniz.")
        if record.aria2_gid and self.engine.is_running:
            try:
                self.engine.pause(record.aria2_gid)
            except EngineError:
                pass
        with self._lock:
            self._live_metrics.pop(record_id, None)
        self.storage.update_progress(
            record_id=record_id,
            status="paused",
            status_tr="Duraklatıldı",
            completed_bytes=record.completed_bytes,
            total_bytes=record.total_bytes,
            percent=record.percent,
        )

    def resume(self, record_id: int) -> None:
        """Duraklatılmış veya yarıda kalmış bir indirmeyi kaldığı yerden sürdürür."""
        record = self.storage.get_record(record_id)
        if not record:
            return

        if record.media_type == "media":
            if not record.format_selector:
                raise ManagerError("Bu medya kaydı için kalite bilgisi bulunamadı.")
            target_dir = str(Path(record.filepath).parent)
            audio_only = record.filepath.endswith(".m4a")
            self.storage.update_progress(
                record_id=record_id,
                status="active",
                status_tr="Akış yeniden başlatılıyor...",
                completed_bytes=0,
                total_bytes=0,
                percent=0.0,
            )
            worker = threading.Thread(
                target=self._run_media_worker,
                args=(record.id, record.url, record.format_selector, target_dir, audio_only),
                daemon=True,
            )
            worker.start()
            return

        if not self.engine.is_running:
            self.start()

        resumed = False
        if record.aria2_gid:
            try:
                self.engine.resume(record.aria2_gid)
                resumed = True
            except EngineError:
                resumed = False

        if not resumed:
            target_path = Path(record.filepath)
            try:
                new_gid = self.engine.add_download(
                    url=record.url,
                    download_dir=str(target_path.parent),
                    filename=target_path.name,
                )
            except EngineError as exc:
                raise ManagerError(f"İndirme sürdürülemedi: {exc}") from exc

            self.storage.update_progress(
                record_id=record_id,
                status="active",
                status_tr="İndiriliyor",
                completed_bytes=record.completed_bytes,
                total_bytes=record.total_bytes,
                percent=record.percent,
                aria2_gid=new_gid,
            )
            return

        self.storage.update_progress(
            record_id=record_id,
            status="active",
            status_tr="İndiriliyor",
            completed_bytes=record.completed_bytes,
            total_bytes=record.total_bytes,
            percent=record.percent,
        )

    def remove(self, record_id: int, delete_files: bool = False) -> None:
        """İndirme görevini listeden siler, aktif süreci durdurur ve yarım parçaları temizler."""
        record = self.storage.get_record(record_id)
        if not record:
            return
        if record.media_type == "media":
            cancel_media_job(record_id)
        if record.aria2_gid and self.engine.is_running:
            try:
                self.engine.remove(record.aria2_gid, delete_files=(delete_files or record.status != "complete"))
            except EngineError:
                pass
        if record.filepath:
            target = Path(record.filepath)
            cleanup_media_artifacts(
                target_dir=target.parent,
                title_hint=target.stem,
                filepath_hint=record.filepath,
                delete_completed=(delete_files or record.status != "complete"),
            )

        with self._lock:
            self._live_metrics.pop(record_id, None)
        self.storage.delete_record(record_id)

    def sync_and_list(self) -> list[DownloadItemView]:
        """Motor verilerini veritabanıyla eşitleyip arayüz listesini döner."""
        engine_by_gid = {}
        if self.engine.is_running:
            try:
                for item in self.engine.list_all():
                    engine_by_gid[item.gid] = item
            except EngineError:
                pass

        records = self.storage.list_records()
        views: list[DownloadItemView] = []

        for rec in records:
            speed_bps = 0
            eta_seconds: int | None = None
            connections = 0

            if rec.media_type == "file" and rec.aria2_gid and rec.aria2_gid in engine_by_gid:
                prog = engine_by_gid[rec.aria2_gid]
                speed_bps = prog.speed_bps if prog.status == "active" else 0
                eta_seconds = prog.eta_seconds if prog.status == "active" else None
                connections = prog.connections if prog.status == "active" else 0

                with self._lock:
                    self._live_metrics[rec.id] = (speed_bps, eta_seconds, connections)

                changed = (
                    rec.status != prog.status
                    or rec.completed_bytes != prog.completed_bytes
                    or rec.total_bytes != prog.total_bytes
                    or (prog.filename and prog.filename != "Bilinmeyen dosya" and rec.filename != prog.filename)
                    or rec.error_message != prog.error_message
                )
                if changed:
                    new_name = prog.filename if prog.filename != "Bilinmeyen dosya" else rec.filename
                    new_path = prog.filepath or rec.filepath
                    self.storage.update_progress(
                        record_id=rec.id,
                        status=prog.status,
                        status_tr=prog.status_tr,
                        completed_bytes=prog.completed_bytes,
                        total_bytes=prog.total_bytes,
                        percent=prog.percent,
                        filepath=new_path,
                        filename=new_name,
                        error_message=prog.error_message,
                    )
                    rec = self.storage.get_record(rec.id) or rec
            else:
                with self._lock:
                    speed_bps, eta_seconds, connections = self._live_metrics.get(rec.id, (0, None, 0))

            views.append(
                DownloadItemView(
                    id=rec.id,
                    url=rec.url,
                    filename=rec.filename,
                    filepath=rec.filepath,
                    media_type=rec.media_type,
                    status=rec.status,
                    status_tr=rec.status_tr,
                    total_bytes=rec.total_bytes,
                    completed_bytes=rec.completed_bytes,
                    percent=rec.percent,
                    speed_bps=speed_bps,
                    eta_seconds=eta_seconds,
                    connections=connections,
                    error_message=rec.error_message,
                )
            )

        return views
