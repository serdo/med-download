from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from med_download.paths import get_config_dir, get_default_download_dir


@dataclass
class AppConfig:
    download_dir: str
    max_concurrent_downloads: int = 3
    connections_per_file: int = 8
    max_download_speed_kbps: int = 0  # 0 = Sınırsız
    language: str = "tr"
    check_updates_on_start: bool = True
    show_extension_prompt_on_start: bool = True

    @classmethod
    def default(cls) -> "AppConfig":
        return cls(download_dir=str(get_default_download_dir()))


class ConfigManager:
    def __init__(self, config_path: Path | None = None) -> None:
        self.config_path = config_path or (get_config_dir() / "settings.json")

    def load(self) -> AppConfig:
        if not self.config_path.exists():
            cfg = AppConfig.default()
            self.save(cfg)
            return cfg

        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            defaults = asdict(AppConfig.default())
            defaults.update({k: v for k, v in raw.items() if k in defaults})
            return AppConfig(**defaults)
        except (json.JSONDecodeError, OSError, TypeError):
            cfg = AppConfig.default()
            self.save(cfg)
            return cfg

    def save(self, config: AppConfig) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(asdict(config), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
