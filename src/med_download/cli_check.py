from __future__ import annotations

from med_download import __app_name__, __version__
from med_download.config import ConfigManager
from med_download.paths import get_cache_dir, get_config_dir, get_data_dir
from med_download.tools import check_all_tools


def main() -> None:
    print(f"=== {__app_name__} v{__version__} Sistem Kontrolü ===\n")

    cfg_manager = ConfigManager()
    cfg = cfg_manager.load()

    print("[XDG Dizinleri]")
    print(f"  Ayarlar  : {get_config_dir()}")
    print(f"  Veri     : {get_data_dir()}")
    print(f"  Önbellek : {get_cache_dir()}")
    print(f"  İndirme  : {cfg.download_dir}\n")

    print("[Gerekli Araçlar]")
    all_ok = True
    for status in check_all_tools().values():
        icon = "TAMAM" if status.found else "EKSİK"
        if not status.found:
            all_ok = False
        print(f"  [{icon}] {status.name} ({status.source})")
        if status.path:
            print(f"          Yol   : {status.path}")
        if status.version:
            print(f"          Sürüm : {status.version}")
        if not status.found:
            print(f"          Uyarı : {status.message}")

    print()
    if all_ok:
        print("Sonuç: Tüm temel araçlar hazır.")
    else:
        print("Sonuç: Eksik araçlar var. Adım 2 ve 3 için eksik araçları kurmanız gerekir.")


if __name__ == "__main__":
    main()
