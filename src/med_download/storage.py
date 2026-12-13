from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from med_download.paths import get_data_dir


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class DownloadRecord:
    id: int
    url: str
    filename: str
    filepath: str
    media_type: str  # "file" veya "media"
    format_selector: str | None
    status: str
    status_tr: str
    total_bytes: int
    completed_bytes: int
    percent: float
    aria2_gid: str | None
    error_message: str | None
    created_at: str
    updated_at: str


class DownloadStorage:
    """İndirme geçmişi ve kuyruk durumunu SQLite üzerinde kalıcı olarak tutar."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (get_data_dir() / "downloads.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS downloads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    filepath TEXT NOT NULL,
                    media_type TEXT NOT NULL DEFAULT 'file',
                    format_selector TEXT,
                    status TEXT NOT NULL DEFAULT 'waiting',
                    status_tr TEXT NOT NULL DEFAULT 'Sırada Bekliyor',
                    total_bytes INTEGER NOT NULL DEFAULT 0,
                    completed_bytes INTEGER NOT NULL DEFAULT 0,
                    percent REAL NOT NULL DEFAULT 0.0,
                    aria2_gid TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> DownloadRecord:
        return DownloadRecord(
            id=int(row["id"]),
            url=str(row["url"]),
            filename=str(row["filename"]),
            filepath=str(row["filepath"]),
            media_type=str(row["media_type"]),
            format_selector=row["format_selector"],
            status=str(row["status"]),
            status_tr=str(row["status_tr"]),
            total_bytes=int(row["total_bytes"]),
            completed_bytes=int(row["completed_bytes"]),
            percent=float(row["percent"]),
            aria2_gid=row["aria2_gid"],
            error_message=row["error_message"],
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def add_record(
        self,
        url: str,
        filename: str,
        filepath: str,
        media_type: str = "file",
        format_selector: str | None = None,
        status: str = "waiting",
        status_tr: str = "Sırada Bekliyor",
        aria2_gid: str | None = None,
    ) -> DownloadRecord:
        """Yeni bir indirme kaydı ekler ve oluşturulan kaydı döner."""
        now = _utc_now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO downloads (
                    url, filename, filepath, media_type, format_selector,
                    status, status_tr, aria2_gid, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    url,
                    filename,
                    filepath,
                    media_type,
                    format_selector,
                    status,
                    status_tr,
                    aria2_gid,
                    now,
                    now,
                ),
            )
            record_id = int(cursor.lastrowid or 0)
        record = self.get_record(record_id)
        assert record is not None
        return record

    def get_record(self, record_id: int) -> DownloadRecord | None:
        """Kimliğe göre tek bir indirme kaydını getirir."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM downloads WHERE id = ?",
                (record_id,),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def update_progress(
        self,
        record_id: int,
        status: str,
        status_tr: str,
        completed_bytes: int,
        total_bytes: int,
        percent: float,
        filepath: str | None = None,
        filename: str | None = None,
        aria2_gid: str | None = None,
        error_message: str | None = None,
    ) -> None:
        """Mevcut bir indirme kaydının durum ve ilerleme bilgilerini günceller."""
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE downloads
                SET status = ?,
                    status_tr = ?,
                    completed_bytes = ?,
                    total_bytes = ?,
                    percent = ?,
                    filepath = COALESCE(?, filepath),
                    filename = COALESCE(?, filename),
                    aria2_gid = COALESCE(?, aria2_gid),
                    error_message = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    status_tr,
                    completed_bytes,
                    total_bytes,
                    percent,
                    filepath,
                    filename,
                    aria2_gid,
                    error_message,
                    now,
                    record_id,
                ),
            )

    def list_records(self, status_filter: str | None = None) -> list[DownloadRecord]:
        """Tüm indirme kayıtlarını en yeniden en eskiye doğru listeler."""
        with self._connect() as conn:
            if status_filter:
                rows = conn.execute(
                    "SELECT * FROM downloads WHERE status = ? ORDER BY id DESC",
                    (status_filter,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM downloads ORDER BY id DESC"
                ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def delete_record(self, record_id: int) -> None:
        """Kaydı veritabanından siler."""
        with self._connect() as conn:
            conn.execute("DELETE FROM downloads WHERE id = ?", (record_id,))

    def mark_interrupted_as_paused(self) -> int:
        """Önceki oturumda açık kalan indirmeleri duraklatıldı olarak işaretler."""
        now = _utc_now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE downloads
                SET status = 'paused',
                    status_tr = 'Duraklatıldı',
                    updated_at = ?
                WHERE status IN ('active', 'waiting')
                """,
                (now,),
            )
            return int(cursor.rowcount)
