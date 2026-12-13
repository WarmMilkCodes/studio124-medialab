"""Conversion jobs: turn one customer item into finished, branded files."""
from __future__ import annotations

import shutil
import subprocess
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import ff
from .config import Settings, data_dir, find_ffmpeg
from .photos import PhotoOptions, collect_images, process_photos, write_concat_list


@dataclass
class Job:
    customer: str
    label: str                       # e.g. "Christmas 1994"
    preset: str                      # key in ff.PRESETS
    inputs: list[str]
    subtitle: str = ""               # e.g. "Tape 3 of 12"
    video: ff.VideoOptions = field(default_factory=ff.VideoOptions)
    photo: PhotoOptions = field(default_factory=PhotoOptions)
    audio_denoise: str = "light"
    audio_normalize: bool = True
    audio_flac: bool = True
    archive_original: bool = False
    status: str = "Queued"
    progress: float = 0.0
    outputs: list[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])


class Cancelled(Exception):
    pass


def customer_folder(s: Settings, customer: str) -> Path:
    return Path(s.output_root) / ff.safe_name(customer)


def unique_path(p: Path) -> Path:
    if not p.exists():
        return p
    n = 2
    while True:
        c = p.with_name(f"{p.stem} ({n}){p.suffix}")
        if not c.exists():
            return c
        n += 1


class JobRunner:
    def __init__(self, s: Settings, log: Callable[[str], None], progress: Callable[[float], None]):
        self.s = s
        self.log = log
        self.progress = progress
        self.cancel_event = threading.Event()
        self.proc: subprocess.Popen | None = None
        self.ffmpeg, self.ffprobe = find_ffmpeg(s)

    # ------------------------------------------------------------------ helpers
    def cancel(self):
        self.cancel_event.set()
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except OSError:
                pass

    def _check(self):
        if self.cancel_event.is_set():
            raise Cancelled()

    def run_ff(self, cmd: list[str], cwd: Path | None = None, total: float = 0.0,
               span: tuple[float, float] = (0.0, 1.0)) -> None:
        self._check()
        tail: deque[str] = deque(maxlen=25)
        self.proc = subprocess.Popen(cmd, cwd=str(cwd) if cwd else None, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                     encoding="utf-8", errors="replace", creationflags=ff.NO_WINDOW)

        def read_err():
            for line in self.proc.stderr:
                tail.append(line.rstrip())
        t = threading.Thread(target=read_err, daemon=True)
        t.start()
        lo, hi = span
        for line in self.proc.stdout:
            if total > 0 and line.startswith("out_time_us="):
                try:
                    us = int(line.split("=", 1)[1])
                    self.progress(lo + (hi - lo) * min(1.0, us / 1e6 / total))
                except ValueError:
                    pass
        rc = self.proc.wait()
        t.join(timeout=2)
        self._check()
        if rc != 0:
            raise RuntimeError("ffmpeg failed:\n" + "\n".join(tail))
        self.progress(hi)

    # ------------------------------------------------------------------ entry
    def run(self, job: Job) -> list[str]:
        if not self.ffmpeg:
            raise RuntimeError("ffmpeg was not found. Set its location in Settings.")
        self.cancel_event.clear()
        work = data_dir() / "work" / job.id
        work.mkdir(parents=True, exist_ok=True)
        try:
            kind = ff.PRESETS[job.preset].kind
            if kind == "video":
                return self._video(job, work)
            if kind == "audio":
                return self._audio(job, work)
            return self._photos(job, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _comment(self) -> str:
        s = self.s
        return f"Preserved by {s.studio_name} - {s.website}"

    def _cards(self, job: Job, work: Path) -> None:
        s = self.s
        self.log("Making Studio 124 title cards…")
        self.run_ff(ff.card_cmd(self.ffmpeg, s, work, "intro.mp4", "intro", job.label,
                                " · ".join(x for x in (job.customer, job.subtitle) if x)), cwd=work)
        self.run_ff(ff.card_cmd(self.ffmpeg, s, work, "outro.mp4", "outro"), cwd=work)

    def _archive(self, job: Job, dest: Path) -> None:
        if not job.archive_original:
            return
        arch = dest / "Archive Masters"
        arch.mkdir(parents=True, exist_ok=True)
        for src in job.inputs:
            p = Path(src)
            if p.is_file():
                self.log(f"Copying original to Archive Masters: {p.name}")
                shutil.copy2(p, unique_path(arch / f"{ff.safe_name(job.label)}{p.suffix}"))

    # ------------------------------------------------------------------ video
    def _video(self, job: Job, work: Path) -> list[str]:
        s = self.s
        src = job.inputs[0]
        info = ff.probe(self.ffprobe, src)
        dur = ff.duration_of(info)
        end = job.video.trim_end or dur
        main = max(0.1, end - job.video.trim_start)
        has_audio = ff.has_stream(info, "audio")
        self.log(f"Source: {Path(src).name}  ({ff.fmt_dur(dur)}, audio: {'yes' if has_audio else 'no'})")
        ff.prepare_workdir(work, {"studio": s.studio_name.upper()})  # fonts for watermark
        if job.video.branding:
            self._cards(job, work)
        dest = customer_folder(s, job.customer)
        vids = dest / "Videos"
        vids.mkdir(parents=True, exist_ok=True)
        out = unique_path(vids / f"{ff.safe_name(job.label)}.mp4")
        total = main + ((s.intro_seconds + s.outro_seconds) if job.video.branding else 0)
        self.log(f"Converting → {out.name}")
        cmd = ff.video_cmd(self.ffmpeg, s, src, str(out), job.video, has_audio, main,
                           f"{job.label} — {job.customer}", self._comment())
        self.run_ff(cmd, cwd=work, total=total, span=(0.02, 0.97))
        self._poster(out, (s.intro_seconds if job.video.branding else 0) + main * 0.2)
        self._archive(job, dest)
        return [str(out)]

    def _poster(self, video: Path, at: float) -> None:
        assets = video.parent.parent / "_assets"
        assets.mkdir(exist_ok=True)
        try:
            self.run_ff(ff.poster_cmd(self.ffmpeg, str(video), at, str(assets / f"{video.stem}.jpg")))
        except RuntimeError:
            pass

    # ------------------------------------------------------------------ audio
    def _audio(self, job: Job, work: Path) -> list[str]:
        s = self.s
        src = job.inputs[0]
        dur = ff.duration_of(ff.probe(self.ffprobe, src))
        main = max(0.1, (job.video.trim_end or dur) - job.video.trim_start)
        dest = customer_folder(s, job.customer)
        adir = dest / "Audio"
        adir.mkdir(parents=True, exist_ok=True)
        mp3 = unique_path(adir / f"{ff.safe_name(job.label)}.mp3")
        flac = None
        if job.audio_flac:
            (adir / "Lossless Masters (FLAC)").mkdir(exist_ok=True)
            flac = str(unique_path(adir / "Lossless Masters (FLAC)" / f"{ff.safe_name(job.label)}.flac"))
        self.log("Making cover art…")
        self.run_ff(ff.cover_cmd(self.ffmpeg, s, work, job.label,
                                 " · ".join(x for x in (job.customer, job.subtitle) if x), "cover.jpg"), cwd=work)
        (dest / "_assets").mkdir(exist_ok=True)
        shutil.copy(work / "cover.jpg", dest / "_assets" / f"{mp3.stem}.jpg")
        cmds = ff.audio_cmds(self.ffmpeg, s, str(Path(src).resolve()), str(mp3.resolve()), flac,
                             job.audio_denoise, job.audio_normalize, job.video.trim_start,
                             job.video.trim_end, job.label, job.customer, self._comment())
        n = len(cmds)
        for i, c in enumerate(cmds):
            self.log(f"Encoding {'FLAC master' if (flac and i == 0) else 'MP3'}…")
            self.run_ff(c, cwd=work, total=main, span=(0.05 + 0.9 * i / n, 0.05 + 0.9 * (i + 1) / n))
        self._archive(job, dest)
        return [str(mp3)] + ([flac] if flac else [])

    # ------------------------------------------------------------------ photos
    def _photos(self, job: Job, work: Path) -> list[str]:
        s = self.s
        files = collect_images(job.inputs)
        if not files:
            raise RuntimeError("No image files found in the selected files/folders.")
        dest = customer_folder(s, job.customer)
        pdir = dest / "Photos" / ff.safe_name(job.label)
        self.log(f"Processing {len(files)} images…")
        span = 0.6 if job.photo.slideshow else 0.98
        written = process_photos(files, pdir, ff.safe_name(job.label), job.photo,
                                 lambda i, n: self.progress(span * i / n), self.cancel_event.is_set)
        self._check()
        outs = [str(pdir)]
        if job.photo.slideshow and written:
            self.log("Building slideshow…")
            lst = work / "slides.txt"
            write_concat_list(written, job.photo.seconds_per_photo, lst)
            slides_secs = job.photo.seconds_per_photo * len(written)
            self.run_ff(ff.slideshow_cmd(self.ffmpeg, s, str(lst), "slides.mp4"), cwd=work,
                        total=slides_secs, span=(0.6, 0.75))
            ff.prepare_workdir(work, {"studio": s.studio_name.upper()})
            self._cards(job, work)
            vids = dest / "Videos"
            vids.mkdir(parents=True, exist_ok=True)
            out = unique_path(vids / f"{ff.safe_name(job.label)} - Slideshow.mp4")
            opts = ff.VideoOptions(deinterlace=False, denoise="off", keep_audio=False, branding=True, tape_4x3=False)
            cmd = ff.video_cmd(self.ffmpeg, s, "slides.mp4", str(out), opts, False, slides_secs,
                               f"{job.label} — {job.customer}", self._comment())
            self.run_ff(cmd, cwd=work, total=slides_secs + s.intro_seconds + s.outro_seconds, span=(0.75, 0.97))
            self._poster(out, s.intro_seconds + 0.5)
            outs.append(str(out))
        return outs
