from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.parse import urlsplit

from med_download import __app_name__, __version__

DEFAULT_BRIDGE_HOST = "127.0.0.1"
DEFAULT_BRIDGE_PORT = 17890

_HEADERS_LOCK = threading.Lock()
_CAPTURED_HEADERS: dict[str, dict[str, str]] = {}


def remember_captured_headers(url: str, headers: dict[str, str]) -> None:
    clean = {k: v for k, v in headers.items() if v}
    if not url or not clean:
        return
    netloc = urlsplit(url).netloc
    with _HEADERS_LOCK:
        _CAPTURED_HEADERS[url] = dict(clean)
        if netloc:
            _CAPTURED_HEADERS[f"host:{netloc}"] = dict(clean)


def get_captured_headers(url: str) -> dict[str, str]:
    if not url:
        return {}
    netloc = urlsplit(url).netloc
    with _HEADERS_LOCK:
        if url in _CAPTURED_HEADERS:
            return dict(_CAPTURED_HEADERS[url])
        if netloc and f"host:{netloc}" in _CAPTURED_HEADERS:
            return dict(_CAPTURED_HEADERS[f"host:{netloc}"])
    return {}


@dataclass(frozen=True)
class CaptureRequest:
    url: str
    mode: str = "file"  # "file" veya "media"
    filename: str | None = None
    referer: str | None = None
    user_agent: str | None = None
    cookie: str | None = None
    title: str | None = None


class _BridgeHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        on_capture: Callable[[CaptureRequest], None],
    ) -> None:
        super().__init__(server_address, _BridgeRequestHandler)
        self.on_capture = on_capture


class _BridgeRequestHandler(BaseHTTPRequestHandler):
    server: _BridgeHTTPServer

    def log_message(self, format: str, *args) -> None:
        return

    def _send_json(self, status_code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self._send_json(204, {})

    def do_GET(self) -> None:
        if self.path.rstrip("/") == "/health":
            self._send_json(
                200,
                {
                    "ok": True,
                    "app": __app_name__,
                    "version": __version__,
                },
            )
            return
        self._send_json(404, {"ok": False, "error": "Bulunamadı"})

    def do_POST(self) -> None:
        if self.path.rstrip("/") != "/capture":
            self._send_json(404, {"ok": False, "error": "Bulunamadı"})
            return

        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 262_144:
            self._send_json(400, {"ok": False, "error": "Geçersiz istek boyutu"})
            return

        try:
            raw = self.rfile.read(length).decode("utf-8")
            data = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(400, {"ok": False, "error": "Geçersiz JSON verisi"})
            return

        url = str(data.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            self._send_json(400, {"ok": False, "error": "Geçersiz URL"})
            return

        mode = str(data.get("mode") or "file").strip().lower()
        if mode not in ("file", "media"):
            mode = "file"

        referer = str(data.get("referer") or "").strip() or None
        user_agent = str(data.get("user_agent") or "").strip() or None
        cookie = str(data.get("cookie") or "").strip() or None
        title = str(data.get("title") or "").strip() or None

        captured_map: dict[str, str] = {}
        if referer:
            captured_map["Referer"] = referer
        if user_agent:
            captured_map["User-Agent"] = user_agent
        if cookie:
            captured_map["Cookie"] = cookie
        remember_captured_headers(url, captured_map)

        req = CaptureRequest(
            url=url,
            mode=mode,
            filename=str(data.get("filename") or "").strip() or None,
            referer=referer,
            user_agent=user_agent,
            cookie=cookie,
            title=title,
        )
        self.server.on_capture(req)
        self._send_json(202, {"ok": True, "accepted": True, "mode": mode})


class BrowserBridgeServer:
    """Tarayıcı eklentisinden gelen istekleri dinleyen yerel HTTP köprüsü."""

    def __init__(
        self,
        on_capture: Callable[[CaptureRequest], None],
        host: str = DEFAULT_BRIDGE_HOST,
        port: int = DEFAULT_BRIDGE_PORT,
    ) -> None:
        self.on_capture = on_capture
        self.host = host
        self.port = port
        self._httpd: _BridgeHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._httpd is not None and self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.is_running:
            return True
        try:
            self._httpd = _BridgeHTTPServer((self.host, self.port), self.on_capture)
        except OSError:
            self._httpd = None
            return False

        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="med-browser-bridge",
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
