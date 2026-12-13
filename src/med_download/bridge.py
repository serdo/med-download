from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

from med_download import __app_name__, __version__

DEFAULT_BRIDGE_HOST = "127.0.0.1"
DEFAULT_BRIDGE_PORT = 17890


@dataclass(frozen=True)
class CaptureRequest:
    url: str
    mode: str = "file"  # "file" veya "media"
    filename: str | None = None
    referer: str | None = None
    user_agent: str | None = None


class _BridgeHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        on_capture: Callable[[CaptureRequest], None] | None,
    ) -> None:
        super().__init__(server_address, handler_cls)
        self.on_capture = on_capture


class _BridgeRequestHandler(BaseHTTPRequestHandler):
    server: _BridgeHTTPServer

    def log_message(self, format: str, *args: object) -> None:
        return  # Konsolu gereksiz HTTP günlükleriyle doldurma

    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        if self.path == "/api/ping":
            self._send_json(
                200,
                {
                    "ok": True,
                    "app": __app_name__,
                    "version": __version__,
                    "status": "Hazır",
                },
            )
            return

        self._send_json(404, {"ok": False, "error": "Bilinmeyen uç nokta."})

    def do_POST(self) -> None:
        if self.path != "/api/capture":
            self._send_json(404, {"ok": False, "error": "Bilinmeyen uç nokta."})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            data = json.loads(raw_body)
        except (ValueError, json.JSONDecodeError):
            self._send_json(400, {"ok": False, "error": "Geçersiz JSON verisi."})
            return

        url = str(data.get("url") or "").strip()
        if not url or not (url.startswith("http://") or url.startswith("https://")):
            self._send_json(400, {"ok": False, "error": "Geçerli bir HTTP/HTTPS bağlantısı gerekli."})
            return

        mode = str(data.get("mode") or "file").strip().lower()
        if mode not in ("file", "media"):
            mode = "file"

        filename = str(data["filename"]).strip() if data.get("filename") else None
        referer = str(data["referer"]).strip() if data.get("referer") else None
        user_agent = str(data["user_agent"]).strip() if data.get("user_agent") else None

        req = CaptureRequest(
            url=url,
            mode=mode,
            filename=filename,
            referer=referer,
            user_agent=user_agent,
        )

        if self.server.on_capture:
            try:
                self.server.on_capture(req)
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": f"İstek işlenemedi: {exc}"})
                return

        self._send_json(
            200,
            {
                "ok": True,
                "message": "Bağlantı Med Download uygulamasına iletildi.",
            },
        )


class BrowserBridgeServer:
    """Tarayıcı eklentisi ile masaüstü uygulaması arasındaki yerel HTTP köprüsü."""

    def __init__(
        self,
        host: str = DEFAULT_BRIDGE_HOST,
        port: int = DEFAULT_BRIDGE_PORT,
        on_capture: Callable[[CaptureRequest], None] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.on_capture = on_capture
        self._server: _BridgeHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._server is not None and self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        """Yerel köprü sunucusunu arka planda başlatır."""
        if self.is_running:
            return True
        try:
            self._server = _BridgeHTTPServer(
                (self.host, self.port),
                _BridgeRequestHandler,
                self.on_capture,
            )
        except OSError:
            self._server = None
            return False

        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="med-download-bridge",
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        """Yerel köprü sunucusunu temiz şekilde kapatır."""
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        self._thread = None
