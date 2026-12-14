from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from med_download.paths import get_local_bin_dir


@dataclass(frozen=True)
class ToolStatus:
    name: str
    found: bool
    path: str | None
    version: str | None
    source: str  # "yerel", "sistem" veya "yok"
    message: str


TOOL_VERSION_ARGS: dict[str, list[str]] = {
    "aria2c": ["--version"],
    "yt-dlp": ["--version"],
    "ffmpeg": ["-version"],
}


def _read_first_line(binary: Path, args: list[str]) -> str | None:
    try:
        result = subprocess.run(
            [str(binary), *args],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        output = (result.stdout or result.stderr).strip()
        return output.splitlines()[0] if output else None
    except (OSError, subprocess.SubprocessError):
        return None


def locate_tool(name: str) -> ToolStatus:
    """Bir aracı önce yerel bin dizininde, sonra sistem PATH'inde arar."""
    local_candidate = get_local_bin_dir() / name
    if local_candidate.is_file() and os.access(local_candidate, os.X_OK):
        version = _read_first_line(local_candidate, TOOL_VERSION_ARGS.get(name, ["--version"]))
        return ToolStatus(
            name=name,
            found=True,
            path=str(local_candidate),
            version=version,
            source="yerel",
            message=f"{name} yerel dizinde bulundu.",
        )

    user_local_bin = Path.home() / ".local" / "bin" / name
    if user_local_bin.is_file() and os.access(user_local_bin, os.X_OK):
        version = _read_first_line(user_local_bin, TOOL_VERSION_ARGS.get(name, ["--version"]))
        return ToolStatus(
            name=name,
            found=True,
            path=str(user_local_bin),
            version=version,
            source="yerel",
            message=f"{name} ~/.local/bin içinde bulundu.",
        )

    system_path = shutil.which(name)
    if system_path:
        binary = Path(system_path)
        version = _read_first_line(binary, TOOL_VERSION_ARGS.get(name, ["--version"]))
        return ToolStatus(
            name=name,
            found=True,
            path=str(binary),
            version=version,
            source="sistem",
            message=f"{name} sistemde bulundu.",
        )

    return ToolStatus(
        name=name,
        found=False,
        path=None,
        version=None,
        source="yok",
        message=f"{name} bulunamadı. Lütfen sistem paket yöneticisiyle kurun veya yerel araç dizinine ekleyin.",
    )


def check_all_tools() -> dict[str, ToolStatus]:
    """Gerekli tüm dış araçların durumunu kontrol eder."""
    return {name: locate_tool(name) for name in ("aria2c", "yt-dlp", "ffmpeg")}
