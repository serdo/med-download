from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from med_download.storage import DownloadStorage


def main() -> None:
    temp_dir = Path(tempfile.mkdtemp(prefix="med-download-db-"))
    try:
        storage = DownloadStorage(db_path=temp_dir / "test_downloads.db")

        rec1 = storage.add_record(
            url="https://example.com/arsiv.zip",
            filename="arsiv.zip",
            filepath=str(temp_dir / "arsiv.zip"),
            media_type="file",
            status="active",
            status_tr="İndiriliyor",
            aria2_gid="gid001",
        )
        rec2 = storage.add_record(
            url="https://example.com/video",
            filename="ornek-video.mp4",
            filepath=str(temp_dir / "ornek-video.mp4"),
            media_type="media",
            format_selector="bestvideo[height=1080]+bestaudio",
            status="waiting",
            status_tr="Sırada Bekliyor",
        )
        print(f"1. Kayıt ekleme BAŞARILI: {len(storage.list_records())} kayıt oluşturuldu.")

        storage.update_progress(
            record_id=rec1.id,
            status="active",
            status_tr="İndiriliyor",
            completed_bytes=512_000,
            total_bytes=1_024_000,
            percent=50.0,
        )
        updated = storage.get_record(rec1.id)
        assert updated is not None and updated.percent == 50.0
        print(f"2. İlerleme güncelleme BAŞARILI: {updated.filename} -> %{updated.percent}")

        recovered = storage.mark_interrupted_as_paused()
        assert recovered == 2, f"Beklenen kurtarılan kayıt 2, gelen {recovered}"
        paused_rec = storage.get_record(rec1.id)
        assert paused_rec is not None and paused_rec.status_tr == "Duraklatıldı"
        print(f"3. Oturum kurtarma BAŞARILI: {recovered} yarım kalan indirme 'Duraklatıldı' yapıldı.")

        storage.delete_record(rec2.id)
        assert len(storage.list_records()) == 1
        print("4. Kayıt silme BAŞARILI: Kalan kayıt sayısı 1.")

        print("\nSONUÇ: Kalıcı veritabanı ve oturum kurtarma testleri BAŞARILI.")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
