"""Self-update from GitHub Releases.

Each release (tag vX.Y.Z) carries a built app zip, made by .github/workflows/release.yml.
The app downloads it, then a small batch script waits for the app to close, copies the new
files over the install folder and restarts it. Settings live in %APPDATA%, so they're kept.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import APP_VERSION, app_dir

UPDATE_REPO = "WarmMilkCodes/studio124-medialab"
ASSET_NAME = "Studio124MediaLab-win64.zip"
EXE_NAME = "Studio124MediaLab.exe"


@dataclass
class Release:
    version: str
    notes: str
    url: str
    size: int


def _ver(v: str) -> tuple[int, ...]:
    parts = []
    for p in v.lstrip("vV").split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple(parts + [0] * (3 - len(parts)))


def can_self_update() -> bool:
    return bool(getattr(sys, "frozen", False)) and os.name == "nt"


def check_latest(repo: str = UPDATE_REPO, timeout: float = 8.0) -> Release | None:
    """Newest release if it's newer than this app, else None."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json",
                                          "User-Agent": "Studio124MediaLab"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    tag = data.get("tag_name", "")
    if _ver(tag) <= _ver(APP_VERSION):
        return None
    asset = next((a for a in data.get("assets", []) if a.get("name") == ASSET_NAME), None)
    if not asset:
        return None
    return Release(tag.lstrip("vV"), data.get("body") or "", asset["browser_download_url"], asset.get("size", 0))


def download_and_stage(rel: Release, progress: Callable[[float], None]) -> Path:
    """Download + unzip into a temp folder. Returns the folder holding the new app files."""
    tmp = Path(tempfile.mkdtemp(prefix="s124update_"))
    zpath = tmp / ASSET_NAME
    req = urllib.request.Request(rel.url, headers={"User-Agent": "Studio124MediaLab"})
    with urllib.request.urlopen(req, timeout=60) as r, open(zpath, "wb") as f:
        total = int(r.headers.get("Content-Length") or rel.size or 1)
        done = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            progress(min(0.95, done / total * 0.95))
    new = tmp / "new"
    with zipfile.ZipFile(zpath) as z:
        z.extractall(new)
    zpath.unlink()
    # zip may contain a top-level folder
    exe = next(new.rglob(EXE_NAME), None)
    if exe is None:
        raise RuntimeError("Downloaded update doesn't contain the app.")
    progress(1.0)
    return exe.parent


def launch_installer_and_quit(new_files: Path) -> None:
    """Write and start a batch script that swaps files once this process exits, then relaunches."""
    target = app_dir()
    pid = os.getpid()
    tmp_root = next((p for p in [new_files, *new_files.parents] if p.name.startswith("s124update_")), new_files)
    bat = Path(tempfile.gettempdir()) / "studio124_update.bat"
    bat.write_text(f"""@echo off
title Updating Studio 124 Media Lab
:wait
tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul
if not errorlevel 1 (
  timeout /t 1 /nobreak >nul
  goto wait
)
robocopy "{new_files}" "{target}" /E /R:5 /W:1 /NFL /NDL /NJH /NJS /NP >nul
start "" "{target / EXE_NAME}"
rmdir /s /q "{tmp_root}"
del "%~f0"
""", encoding="utf-8")
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=0x08000000 | 0x00000008,  # no window, detached
                     close_fds=True)
