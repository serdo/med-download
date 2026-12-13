from __future__ import annotations

from med_download.media import MediaError, build_format_options


def test_quality_ordering() -> None:
    sample_info = {
        "formats": [
            {"format_id": "18", "vcodec": "avc1", "acodec": "mp4a", "height": 360, "width": 640, "ext": "mp4", "filesize": 5_000_000},
            {"format_id": "137", "vcodec": "avc1", "acodec": "none", "height": 1080, "width": 1920, "fps": 60, "ext": "mp4", "filesize": 25_000_000},
            {"format_id": "313", "vcodec": "vp9", "acodec": "none", "height": 2160, "width": 3840, "fps": 30, "ext": "webm", "filesize": 90_000_000},
            {"format_id": "22", "vcodec": "avc1", "acodec": "mp4a", "height": 720, "width": 1280, "ext": "mp4", "filesize": 12_000_000},
            {"format_id": "140", "vcodec": "none", "acodec": "mp4a", "filesize": 3_000_000},
        ]
    }

    options = build_format_options(sample_info)
    heights = [opt.height for opt in options]
    assert heights == [2160, 1080, 720, 360, 0], f"Beklenen sıralama [2160, 1080, 720, 360, 0], gelen {heights}"
    assert "4K Ultra HD" in options[0].label
    assert "60fps" in options[1].label
    assert "Sadece Ses" in options[-1].label
    print("1. Kalite sıralama testi BAŞARILI:")
    for opt in options:
        print(f"   - {opt.label}")


def test_drm_protection_block() -> None:
    drm_info = {
        "formats": [
            {"format_id": "1", "vcodec": "avc1", "acodec": "none", "height": 1080, "has_drm": True},
        ]
    }
    try:
        build_format_options(drm_info)
    except MediaError as exc:
        assert "DRM" in str(exc)
        print(f"2. DRM koruma tespiti BAŞARILI: {exc}")
        return
    raise AssertionError("DRM korumalı akış hata vermeliydi.")


def main() -> None:
    test_quality_ordering()
    test_drm_protection_block()
    print("\nSONUÇ: Medya analiz ve DRM doğrulama testleri BAŞARILI.")


if __name__ == "__main__":
    main()
