"""Settings, paths and brand defaults for Studio 124 Media Lab."""
from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "Studio 124 Media Lab"
APP_VERSION = "1.4.0"


def resource_dir() -> Path:
    """Folder holding bundled assets (fonts, icon). Works from source and from a PyInstaller exe."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    """Folder the program runs from (where a bundled ffmpeg folder lives)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def fonts_dir() -> Path:
    return resource_dir() / "assets" / "fonts"


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / "Studio124MediaLab"
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_output_root() -> str:
    videos = Path.home() / "Videos"
    return str((videos if videos.exists() else Path.home()) / "Studio 124 Deliveries")


@dataclass
class Settings:
    # Brand
    studio_name: str = "Studio 124"
    tagline: str = "Media Preservation"
    owners: str = "Kelsey & Dylan"
    address: str = "124 Main St · Crane, Missouri"
    website: str = "visitstudio124.com"
    email: str = "hello@visitstudio124.com"
    logo_path: str = ""
    color_bg: str = "#1d1b1a"
    color_text: str = "#f1ebe1"
    color_accent: str = "#c9a56a"
    # Output
    output_root: str = field(default_factory=default_output_root)
    capture_dir: str = ""
    resolution: str = "720x540"          # 720x540 native SD or 1440x1080 HD upscale
    region: str = "NTSC"                 # NTSC (29.97) or PAL (25)
    crf: int = 18
    field_order: str = "auto"            # auto | tff | bff (for deinterlacing)
    intro_seconds: float = 5.0
    outro_seconds: float = 4.0
    # Capture
    capture_video_device: str = ""
    capture_audio_device: str = ""
    capture_quality: str = "high"        # high (x264) | prores (ProRes 422 HQ) | lossless (FFV1)
    capture_premiere: bool = True        # turn finished recordings into .mov for Premiere Pro
    capture_extra: str = ""
    capture_input: str = ""              # "" = card's current input, else crossbar input name e.g. "Video Composite"
    # Tools
    ffmpeg_path: str = ""

    @property
    def fps(self) -> str:
        return "30000/1001" if self.region == "NTSC" else "25"

    @property
    def size(self) -> tuple[int, int]:
        w, h = self.resolution.split("x")
        return int(w), int(h)

    def effective_capture_dir(self) -> str:
        return self.capture_dir or str(Path(self.output_root) / "_Raw Captures")


def settings_file() -> Path:
    return data_dir() / "settings.json"


def load_settings() -> Settings:
    s = Settings()
    try:
        data = json.loads(settings_file().read_text(encoding="utf-8"))
        for k, v in data.items():
            if hasattr(s, k):
                setattr(s, k, v)
    except (OSError, ValueError):
        pass
    return s


def save_settings(s: Settings) -> None:
    settings_file().write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")


def find_ffmpeg(s: Settings) -> tuple[str, str]:
    """Return (ffmpeg, ffprobe) paths. Order: settings, bundled ./ffmpeg/bin, PATH."""
    exe = ".exe" if os.name == "nt" else ""
    candidates = []
    if s.ffmpeg_path:
        p = Path(s.ffmpeg_path)
        candidates.append(p.parent if p.is_file() else p)
    for sub in ("ffmpeg/bin", "ffmpeg", "bin", "."):
        candidates.append(app_dir() / sub)
    for c in candidates:
        ff, fp = c / f"ffmpeg{exe}", c / f"ffprobe{exe}"
        if ff.exists() and fp.exists():
            return str(ff), str(fp)
    return shutil.which("ffmpeg") or "", shutil.which("ffprobe") or ""
