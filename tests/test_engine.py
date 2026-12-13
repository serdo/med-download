from __future__ import annotations

import shutil
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from med_download.engine import Aria2Engine

TOTAL_SIZE = 10 * 1024 * 1024  # 10 MB
PAYLOAD = b"M" * TOTAL_SIZE


class RangeTestHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return  # Test çıktısını temiz tut

    def do_HEAD(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", str(TOTAL_SIZE))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()

    def do_GET(self) -> None:
        range_header = self.headers.get("Range")
        start = 0
        end = TOTAL_SIZE - 1
        status_code = 200

        if range_header and range_header.startswith("bytes="):
            parts = range_header.replace("bytes=", "").split("-")
            if parts[0]:
                start = int(parts[0])
            if len(parts) > 1 and parts[1]:
                end = int(parts[1])
            status_code = 206

        length = end - start + 1
        self.send_response(status_code)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status_code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{TOTAL_SIZE}")
        self.end_headers()

        chunk_size = 64 * 1024
        pos = start
        try:
            while pos <= end:
                take = min(chunk_size, end - pos + 1)
                self.wfile.write(PAYLOAD[pos : pos + take])
                self.wfile.flush()
                pos += take
                time.sleep(0.015)
        except (BrokenPipeError, ConnectionResetError):
            pass


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), RangeTestHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    temp_dir = Path(tempfile.mkdtemp(prefix="med-download-test-"))
    engine = Aria2Engine()

    try:
        engine.start()
        url = f"http://127.0.0.1:{port}/deneme-dosyasi.bin"
        gid = engine.add_download(url, download_dir=str(temp_dir), connections=4)
        print(f"1. İndirme başlatıldı (GID: {gid})")

        time.sleep(0.5)
        progress = engine.get_status(gid)
        print(f"2. İlerleme durumu : {progress.status_tr} (%{progress.percent})")

        engine.pause(gid)
        time.sleep(0.3)
        paused = engine.get_status(gid)
        print(f"3. Durdurma testi  : {paused.status_tr} (%{paused.percent})")
        assert paused.status == "paused", f"Beklenen 'paused', gelen '{paused.status}'"

        engine.resume(gid)
        time.sleep(0.2)
        resumed = engine.get_status(gid)
        print(f"4. Sürdürme testi  : {resumed.status_tr} (%{resumed.percent})")

        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            current = engine.get_status(gid)
            if current.status == "complete":
                break
            time.sleep(0.2)
        else:
            raise TimeoutError("Test indirmesi zaman aşımına uğradı.")

        final = engine.get_status(gid)
        target_file = temp_dir / "deneme-dosyasi.bin"
        assert target_file.is_file(), "İndirilen dosya diskte bulunamadı."
        assert target_file.stat().st_size == TOTAL_SIZE, "Dosya boyutu eşleşmiyor."
        print(f"5. Tamamlanma      : {final.status_tr} (%{final.percent}) - {target_file.stat().st_size} bayt doğrulandı.")
        print("\nSONUÇ: Çok parçalı indirme, durdurma ve sürdürme testleri BAŞARILI.")
    finally:
        engine.stop()
        server.shutdown()
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
