from __future__ import annotations

import atexit
import json
import secrets
import socket
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from med_download.config import ConfigManager
from med_download.tools import locate_tool

STATUS_MAP_TR: dict[str, str] = {
    "active": "İndiriliyor",
    "waiting": "Sırada Bekliyor",
    "paused": "Duraklatıldı",
    "complete": "Tamamlandı",
    "error": "Hata Oluştu",
    "removed": "İptal Edildi",
}


class EngineError(RuntimeError):
    """İndirme motoru çalışma zamanı hatası."""


@dataclass
class DownloadProgress:
    gid: str
    status: str
    status_tr: str
    filename: str
    filepath: str
    total_bytes: int
    completed_bytes: int
    percent: float
    speed_bps: int
    eta_seconds: int | None
    connections: int
    error_message: str | None = None


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Aria2Engine:
    """aria2c JSON-RPC tabanlı çok parçalı indirme motoru yöneticisi."""

    def __init__(self, config_manager: ConfigManager | None = None) -> None:
        self._config_manager = config_manager or ConfigManager()
        self._proc: subprocess.Popen[str] | None = None
        self._port: int | None = None
        self._secret: str = secrets.token_hex(16)
        atexit.register(self.stop)

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        """aria2c arka plan servisini başlatır."""
        if self.is_running:
            return

        tool = locate_tool("aria2c")
        if not tool.found or not tool.path:
            raise EngineError("aria2c bulunamadı. Lütfen önce aria2 paketini kurun.")

        cfg = self._config_manager.load()
        self._port = _find_free_port()
        connections = max(1, min(16, cfg.connections_per_file))

        cmd = [
            tool.path,
            "--enable-rpc=true",
            "--rpc-listen-all=false",
            f"--rpc-listen-port={self._port}",
            f"--rpc-secret={self._secret}",
            f"--dir={cfg.download_dir}",
            "--continue=true",
            f"--max-connection-per-server={connections}",
            f"--split={connections}",
            "--min-split-size=1M",
            f"--max-concurrent-downloads={cfg.max_concurrent_downloads}",
            "--file-allocation=none",
            "--auto-file-renaming=true",
            "--allow-overwrite=false",
            "--quiet=true",
        ]

        if cfg.max_download_speed_kbps > 0:
            cmd.append(f"--max-overall-download-limit={cfg.max_download_speed_kbps}K")

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
            )
        except OSError as exc:
            raise EngineError(f"aria2c başlatılamadı: {exc}") from exc

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                err = (self._proc.stderr.read() if self._proc.stderr else "").strip()
                raise EngineError(f"aria2c beklenmedik şekilde kapandı: {err}")
            try:
                self._rpc("aria2.getVersion")
                return
            except EngineError:
                time.sleep(0.1)

        self.stop()
        raise EngineError("aria2c RPC bağlantısı zaman aşımına uğradı.")

    def stop(self) -> None:
        """aria2c servisini güvenli şekilde kapatır."""
        if not self._proc:
            return
        if self._proc.poll() is None:
            try:
                self._rpc("aria2.shutdown")
                self._proc.wait(timeout=2)
            except Exception:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
        self._proc = None

    def _rpc(self, method: str, *params: Any) -> Any:
        if not self._port:
            raise EngineError("İndirme motoru henüz başlatılmadı.")

        payload = {
            "jsonrpc": "2.0",
            "id": "med-download",
            "method": method,
            "params": [f"token:{self._secret}", *params],
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self._port}/jsonrpc",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise EngineError(f"RPC iletişim hatası ({method}): {exc}") from exc

        if "error" in body and body["error"]:
            msg = body["error"].get("message", "Bilinmeyen RPC hatası")
            raise EngineError(f"Motor hatası: {msg}")

        return body.get("result")

    def add_download(
        self,
        url: str,
        download_dir: str | None = None,
        filename: str | None = None,
        headers: dict[str, str] | None = None,
        connections: int | None = None,
    ) -> str:
        """Yeni bir HTTP/HTTPS indirme görevi ekler ve GID kimliğini döner."""
        if not self.is_running:
            self.start()

        options: dict[str, Any] = {}
        if download_dir:
            Path(download_dir).mkdir(parents=True, exist_ok=True)
            options["dir"] = download_dir
        if filename:
            options["out"] = filename
        if connections:
            c = max(1, min(16, connections))
            options["max-connection-per-server"] = str(c)
            options["split"] = str(c)
        if headers:
            options["header"] = [f"{k}: {v}" for k, v in headers.items()]

        gid: str = self._rpc("aria2.addUri", [url], options)
        return gid

    def pause(self, gid: str) -> None:
        """Aktif veya bekleyen bir indirmeyi duraklatır."""
        self._rpc("aria2.pause", gid)

    def resume(self, gid: str) -> None:
        """Duraklatılmış bir indirmeyi kaldığı yerden sürdürür."""
        self._rpc("aria2.unpause", gid)

    def remove(self, gid: str, delete_files: bool = False) -> None:
        """İndirme görevini iptal eder ve listeden kaldırır."""
        filepath: str | None = None
        if delete_files:
            try:
                filepath = self.get_status(gid).filepath
            except EngineError:
                filepath = None

        try:
            self._rpc("aria2.remove", gid)
        except EngineError:
            pass

        try:
            self._rpc("aria2.removeDownloadResult", gid)
        except EngineError:
            pass

        if delete_files and filepath:
            target = Path(filepath)
            for candidate in (target, Path(f"{filepath}.aria2")):
                if candidate.is_file():
                    candidate.unlink(missing_ok=True)

    def set_global_speed_limit(self, speed_kbps: int) -> None:
        """Genel indirme hız limitini KB/sn cinsinden ayarlar (0 = sınırsız)."""
        limit = f"{max(0, speed_kbps)}K" if speed_kbps > 0 else "0"
        self._rpc("aria2.changeGlobalOption", {"max-overall-download-limit": limit})

    def get_status(self, gid: str) -> DownloadProgress:
        """Tek bir indirme görevinin anlık ilerleme bilgisini döner."""
        raw = self._rpc("aria2.tellStatus", gid)
        return self._parse_status(raw)

    def list_all(self) -> list[DownloadProgress]:
        """Aktif, bekleyen ve tamamlanmış/durdurulmuş tüm görevleri listeler."""
        active = self._rpc("aria2.tellActive") or []
        waiting = self._rpc("aria2.tellWaiting", 0, 100) or []
        stopped = self._rpc("aria2.tellStopped", 0, 100) or []
        return [self._parse_status(item) for item in (*active, *waiting, *stopped)]

    def _parse_status(self, raw: dict[str, Any]) -> DownloadProgress:
        gid = str(raw.get("gid", ""))
        status = str(raw.get("status", "error"))
        status_tr = STATUS_MAP_TR.get(status, status)

        total = int(raw.get("totalLength", 0))
        completed = int(raw.get("completedLength", 0))
        speed = int(raw.get("downloadSpeed", 0))
        conns = int(raw.get("connections", 0))

        percent = round((completed / total) * 100.0, 2) if total > 0 else 0.0
        eta: int | None = None
        if total > completed and speed > 0:
            eta = int((total - completed) / speed)

        filepath = ""
        filename = "Bilinmeyen dosya"
        files = raw.get("files") or []
        if files:
            filepath = str(files[0].get("path", ""))
            if filepath:
                filename = Path(filepath).name
            else:
                uris = files[0].get("uris") or []
                if uris:
                    parsed = urlparse(str(uris[0].get("uri", "")))
                    candidate = Path(parsed.path).name
                    if candidate:
                        filename = candidate

        err_msg = raw.get("errorMessage") or None
        return DownloadProgress(
            gid=gid,
            status=status,
            status_tr=status_tr,
            filename=filename,
            filepath=filepath,
            total_bytes=total,
            completed_bytes=completed,
            percent=percent,
            speed_bps=speed,
            eta_seconds=eta,
            connections=conns,
            error_message=err_msg,
        )
