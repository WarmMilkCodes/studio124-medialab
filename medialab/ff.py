"""ffmpeg command builders: presets, branded title cards, video/audio processing, capture."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import Settings, fonts_dir

NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW


# --------------------------------------------------------------------------- presets
@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    kind: str                 # video | audio | photos
    deinterlace: bool = False
    crop_bottom: int = 0      # head-switching noise lines
    crop_sides: int = 0
    denoise: str = "off"      # off | light | medium
    notes: str = ""


PRESETS: dict[str, Preset] = {
    "vhs": Preset("vhs", "VHS / VHS-C", "video", True, 12, 8, "light",
                  "Deinterlaced, head-switching noise cropped, light denoise, audio levelled."),
    "hi8": Preset("hi8", "Hi8 / Video8 (analog camcorder)", "video", True, 10, 8, "light",
                  "Same as VHS, slightly smaller crop."),
    "minidv": Preset("minidv", "MiniDV / Digital8", "video", True, 0, 0, "off",
                     "Digital tape: deinterlace only, no cleanup needed."),
    "film": Preset("film", "Film reels (8mm / Super 8 / 16mm transfer)", "video", False, 0, 0, "medium",
                   "Progressive transfer, grain/dust softening."),
    "cassette": Preset("cassette", "Audio cassette / reel-to-reel", "audio", denoise="light",
                       notes="Rumble filter, hiss reduction, levelled. MP3 + FLAC master."),
    "photos": Preset("photos", "Photos, slides & negatives (scans)", "photos",
                     notes="Auto-rotate, rename, optional negative inversion, share copies + slideshow."),
}

DENOISE_V = {"off": "", "light": "hqdn3d=1.5:1.5:4:4", "medium": "hqdn3d=3:2.5:7:6"}
DENOISE_A = {"off": "", "light": "afftdn=nr=10:nf=-30", "medium": "afftdn=nr=18:nf=-25"}


# --------------------------------------------------------------------------- probing
def probe(ffprobe: str, path: str) -> dict:
    out = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
        capture_output=True, text=True, creationflags=NO_WINDOW,
    )
    try:
        return json.loads(out.stdout or "{}")
    except ValueError:
        return {}


def duration_of(info: dict) -> float:
    try:
        return float(info.get("format", {}).get("duration", 0) or 0)
    except ValueError:
        return 0.0


def has_stream(info: dict, kind: str) -> bool:
    return any(s.get("codec_type") == kind for s in info.get("streams", []))


def parse_time(text: str) -> float:
    """'1:02:03', '2:30', '95' -> seconds. Blank -> 0."""
    text = (text or "").strip()
    if not text:
        return 0.0
    parts = [float(p) for p in text.split(":")]
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return secs


def fmt_dur(seconds: float) -> str:
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def safe_name(text: str) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text).strip().rstrip(".")
    return re.sub(r"\s+", " ", text) or "Untitled"


# --------------------------------------------------------------------------- work dir
def prepare_workdir(workdir: Path, texts: dict[str, str]) -> None:
    """Copy fonts in and write text files so filtergraphs only use short relative names
    (avoids Windows drive-letter escaping problems in drawtext)."""
    workdir.mkdir(parents=True, exist_ok=True)
    for f in ("Cardo-Regular.ttf", "Cardo-Italic.ttf", "DMSans.ttf"):
        dst = workdir / f
        if not dst.exists():
            shutil.copy(fonts_dir() / f, dst)
    for name, value in texts.items():
        (workdir / f"{name}.txt").write_text(value, encoding="utf-8")


def _hex(c: str) -> str:
    return "0x" + c.lstrip("#")


def _dt(textname: str, font: str, size: float, color: str, y: str, alpha: str = "1") -> str:
    return (f"drawtext=fontfile={font}:textfile={textname}.txt:expansion=none:fontsize={int(size)}"
            f":fontcolor={_hex(color)}:x=(w-text_w)/2:y={y}:alpha='{alpha}'")


# --------------------------------------------------------------------------- title cards
def card_cmd(ff: str, s: Settings, workdir: Path, out_name: str, kind: str,
             title: str = "", subtitle: str = "") -> list[str]:
    """Build an intro or outro card clip (video + silent audio) inside workdir."""
    w, h = s.size
    dur = s.intro_seconds if kind == "intro" else s.outro_seconds
    fade = min(0.8, dur / 4)
    logo = s.logo_path if s.logo_path and Path(s.logo_path).exists() else ""
    texts: dict[str, str] = {"studio": s.studio_name.upper()}
    if kind == "intro":
        texts.update(title=title or s.tagline, subtitle=subtitle,
                     footer=f"Preserved at {s.studio_name}  ·  {s.address}")
    else:
        texts.update(pre="Preserved with care by",
                     line1=s.address,
                     line2="  ·  ".join(x for x in (s.website, s.email) if x))
    prepare_workdir(workdir, texts)

    shift = 0.10 if logo else 0.0
    accent, text = s.color_accent, s.color_text
    chain = []
    if kind == "intro":
        chain.append(_dt("studio", "Cardo-Regular.ttf", h * 0.085, text, f"h*{0.30 + shift:.3f}"))
        chain.append(f"drawbox=x=(iw-iw*0.10)/2:y=ih*{0.43 + shift:.3f}:w=iw*0.10:h={max(2, h // 360)}"
                     f":color={_hex(accent)}:t=fill")
        if texts["title"]:
            chain.append(_dt("title", "Cardo-Italic.ttf", h * 0.062, text, f"h*{0.47 + shift:.3f}"))
        if subtitle:
            chain.append(_dt("subtitle", "DMSans.ttf", h * 0.032, accent, f"h*{0.58 + shift:.3f}"))
        chain.append(_dt("footer", "DMSans.ttf", h * 0.024, text, "h*0.90", "0.6"))
    else:
        chain.append(_dt("pre", "Cardo-Italic.ttf", h * 0.040, accent, f"h*{0.30 + shift:.3f}"))
        chain.append(_dt("studio", "Cardo-Regular.ttf", h * 0.085, text, f"h*{0.37 + shift:.3f}"))
        chain.append(f"drawbox=x=(iw-iw*0.10)/2:y=ih*{0.50 + shift:.3f}:w=iw*0.10:h={max(2, h // 360)}"
                     f":color={_hex(accent)}:t=fill")
        chain.append(_dt("line1", "DMSans.ttf", h * 0.030, text, f"h*{0.55 + shift:.3f}", "0.85"))
        chain.append(_dt("line2", "DMSans.ttf", h * 0.030, accent, f"h*{0.61 + shift:.3f}"))
    chain.append(f"fade=t=in:st=0:d={fade},fade=t=out:st={dur - fade:.2f}:d={fade}")
    chain.append("format=yuv420p")

    cmd = [ff, "-hide_banner", "-y",
           "-f", "lavfi", "-i", f"color=c={_hex(s.color_bg)}:s={w}x{h}:r={s.fps}:d={dur}",
           "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    if logo:
        cmd += ["-i", logo]
        graph = (f"[2:v]scale=-1:{int(h * 0.20)},format=rgba[lg];"
                 f"[0:v][lg]overlay=(W-w)/2:H*0.10[bg];[bg]" + ",".join(chain) + "[v]")
    else:
        graph = "[0:v]" + ",".join(chain) + "[v]"
    cmd += ["-filter_complex", graph, "-map", "[v]", "-map", "1:a", "-t", f"{dur}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "16",
            "-c:a", "aac", "-b:a", "192k", out_name]
    return cmd


# --------------------------------------------------------------------------- video
@dataclass
class VideoOptions:
    deinterlace: bool = True
    crop_bottom: int = 0
    crop_sides: int = 0
    denoise: str = "light"
    normalize_audio: bool = True
    keep_audio: bool = True
    watermark: bool = False
    branding: bool = True
    tape_4x3: bool = True       # analog/DV tape: fill a 4:3 frame (captures use non-square pixels)
    trim_start: float = 0.0
    trim_end: float = 0.0       # 0 = to the end


def main_video_filter(opts: VideoOptions, s: Settings, has_audio: bool) -> tuple[str, str]:
    w, h = s.size
    v = []
    if opts.deinterlace:
        v.append(f"bwdif=mode=send_frame:parity={s.field_order}:deint=all")
    if opts.crop_bottom or opts.crop_sides:
        cs, cb = opts.crop_sides, opts.crop_bottom
        v.append(f"crop=iw-{2 * cs}:ih-{cb}:{cs}:0")
    if DENOISE_V.get(opts.denoise):
        v.append(DENOISE_V[opts.denoise])
    if opts.tape_4x3:
        v.append(f"scale={w}:{h}:flags=lanczos")
    v += [f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos",
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black", "setsar=1", f"fps={s.fps}"]
    if opts.watermark:
        v.append(_dt("studio", "Cardo-Regular.ttf", h * 0.03, s.color_text, "h-th-h*0.04", "0.35")
                 .replace("x=(w-text_w)/2", "x=w-tw-w*0.03"))
    v.append("format=yuv420p")
    a = ["aresample=48000"]
    if has_audio and opts.keep_audio:
        a.insert(0, "highpass=f=30")
        if opts.normalize_audio:
            a.append("loudnorm=I=-16:TP=-1.5:LRA=11")
    a.append("aformat=sample_fmts=fltp:channel_layouts=stereo")
    return ",".join(v), ",".join(a)


def video_cmd(ff: str, s: Settings, src: str, out: str, opts: VideoOptions,
              has_audio: bool, main_seconds: float, title: str, comment: str) -> list[str]:
    """Process the main clip and (optionally) wrap it with intro.mp4/outro.mp4 from the cwd."""
    vf, af = main_video_filter(opts, s, has_audio)
    keep = has_audio and opts.keep_audio
    cmd = [ff, "-hide_banner", "-y"]
    if opts.branding:
        cmd += ["-i", "intro.mp4"]
    if opts.trim_start:
        cmd += ["-ss", f"{opts.trim_start:.3f}"]
    if opts.trim_end:
        cmd += ["-to", f"{opts.trim_end:.3f}"]
    cmd += ["-i", src]
    if opts.branding:
        cmd += ["-i", "outro.mp4"]
    mi = 1 if opts.branding else 0
    if keep:
        main_a = f"[{mi}:a]"
    else:
        sil = 3 if opts.branding else 1
        cmd += ["-f", "lavfi", "-t", f"{max(main_seconds, 0.1):.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        main_a = f"[{sil}:a]"
    parts = [f"[{mi}:v]{vf}[mv]", f"{main_a}{af}[ma]"]
    if opts.branding:
        norm = f"setsar=1,fps={s.fps},format=yuv420p"
        anorm = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
        parts += [f"[0:v]{norm}[iv]", f"[0:a]{anorm}[ia]", f"[2:v]{norm}[ov]", f"[2:a]{anorm}[oa]",
                  "[iv][ia][mv][ma][ov][oa]concat=n=3:v=1:a=1[v][a]"]
    else:
        parts += ["[mv]null[v]", "[ma]anull[a]"]
    cmd += ["-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "slow", "-crf", str(s.crf), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            "-metadata", f"title={title}", "-metadata", f"comment={comment}",
            "-metadata", f"artist={s.studio_name}",
            "-progress", "pipe:1", "-nostats", out]
    return cmd


def poster_cmd(ff: str, src: str, at: float, out: str) -> list[str]:
    return [ff, "-hide_banner", "-y", "-ss", f"{at:.2f}", "-i", src, "-frames:v", "1",
            "-vf", "scale=480:-2", "-q:v", "3", out]


# --------------------------------------------------------------------------- audio
def cover_cmd(ff: str, s: Settings, workdir: Path, title: str, subtitle: str, out_name: str) -> list[str]:
    """Square branded cover art for audio files."""
    prepare_workdir(workdir, {"studio": s.studio_name.upper(), "title": title or "Audio Tape",
                              "subtitle": subtitle, "footer": s.website})
    n = 1400
    chain = [_dt("studio", "Cardo-Regular.ttf", n * 0.075, s.color_text, "h*0.30"),
             f"drawbox=x=(iw-iw*0.12)/2:y=ih*0.42:w=iw*0.12:h=4:color={_hex(s.color_accent)}:t=fill",
             _dt("title", "Cardo-Italic.ttf", n * 0.060, s.color_text, "h*0.47"),
             _dt("subtitle", "DMSans.ttf", n * 0.032, s.color_accent, "h*0.58"),
             _dt("footer", "DMSans.ttf", n * 0.026, s.color_text, "h*0.88", "0.6")]
    return [ff, "-hide_banner", "-y", "-f", "lavfi", "-i", f"color=c={_hex(s.color_bg)}:s={n}x{n}:d=1",
            "-vf", ",".join(chain), "-frames:v", "1", "-q:v", "2", out_name]


def audio_filter(denoise: str, normalize: bool) -> str:
    a = ["highpass=f=40", "lowpass=f=16000"]
    if DENOISE_A.get(denoise):
        a.append(DENOISE_A[denoise])
    if normalize:
        a.append("loudnorm=I=-16:TP=-1.5:LRA=11")
    a.append("aresample=48000")
    return ",".join(a)


def audio_cmds(ff: str, s: Settings, src: str, mp3_out: str, flac_out: str | None, denoise: str,
               normalize: bool, trim_start: float, trim_end: float, title: str, album: str,
               comment: str) -> list[list[str]]:
    trim = (["-ss", f"{trim_start:.3f}"] if trim_start else []) + (["-to", f"{trim_end:.3f}"] if trim_end else [])
    af = audio_filter(denoise, normalize)
    meta = ["-metadata", f"title={title}", "-metadata", f"album={album}",
            "-metadata", f"artist={s.studio_name}", "-metadata", f"comment={comment}"]
    cmds = []
    if flac_out:
        cmds.append([ff, "-hide_banner", "-y", *trim, "-i", src, "-vn", "-af", af, "-c:a", "flac",
                     "-sample_fmt", "s16", *meta, "-progress", "pipe:1", "-nostats", flac_out])
    cmds.append([ff, "-hide_banner", "-y", *trim, "-i", src, "-i", "cover.jpg",
                 "-map", "0:a", "-map", "1:v", "-af", af, "-c:a", "libmp3lame", "-b:a", "320k",
                 "-c:v", "mjpeg", "-disposition:v", "attached_pic", "-id3v2_version", "3",
                 "-metadata:s:v", "title=Album cover", *meta, "-progress", "pipe:1", "-nostats", mp3_out])
    return cmds


# --------------------------------------------------------------------------- slideshow
def slideshow_cmd(ff: str, s: Settings, list_file: str, out: str) -> list[str]:
    w, h = s.size
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color={_hex(s.color_bg)},setsar=1,fps={s.fps},format=yuv420p")
    return [ff, "-hide_banner", "-y", "-f", "concat", "-safe", "0", "-i", list_file, "-vf", vf,
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-an", "-progress", "pipe:1",
            "-nostats", out]


# --------------------------------------------------------------------------- capture (Windows DirectShow)
def list_dshow_devices(ff: str) -> tuple[list[str], list[str]]:
    out = subprocess.run([ff, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                         capture_output=True, text=True, creationflags=NO_WINDOW,
                         encoding="utf-8", errors="replace")
    video, audio, section = [], [], None
    for line in out.stderr.splitlines():
        if "DirectShow video devices" in line:
            section = video
            continue
        if "DirectShow audio devices" in line:
            section = audio
            continue
        if "Alternative name" in line:
            continue
        m = re.search(r'"([^"]+)"\s*\((video|audio|none)\)', line)
        if m:
            (video if m.group(2) == "video" else audio).append(m.group(1))
            continue
        m = re.search(r'"([^"]+)"', line)
        if m and section is not None:
            section.append(m.group(1))
    return list(dict.fromkeys(video)), list(dict.fromkeys(audio))


@dataclass
class CaptureMode:
    fmt_key: str        # "pixel_format" or "vcodec"
    fmt: str
    width: int
    height: int
    fps: str            # exactly as the card reports it, e.g. "29.97"

    def args(self) -> list[str]:
        return [f"-{self.fmt_key}", self.fmt, "-video_size", f"{self.width}x{self.height}",
                "-framerate", self.fps]

    def __str__(self) -> str:
        return f"{self.width}x{self.height} @ {self.fps} fps ({self.fmt})"


MODE_RE = re.compile(r"(pixel_format|vcodec)=(\S+)\s+min s=(\d+)x(\d+) fps=([\d.]+)\s+"
                     r"max s=(\d+)x(\d+) fps=([\d.]+)")


def list_dshow_modes(ff: str, video_dev: str) -> list[CaptureMode]:
    """Ask the card which size/frame-rate/format combinations it actually accepts."""
    out = subprocess.run([ff, "-hide_banner", "-list_options", "true", "-f", "dshow", "-i", f"video={video_dev}"],
                         capture_output=True, text=True, creationflags=NO_WINDOW,
                         encoding="utf-8", errors="replace")
    modes: list[CaptureMode] = []
    for line in out.stderr.splitlines():
        m = MODE_RE.search(line)
        if m:
            key, fmt, _w0, _h0, _f0, w, h, fmax = m.groups()
            modes.append(CaptureMode(key, fmt, int(w), int(h), fmax))
    return modes


XBAR_IN_RE = re.compile(r'Crossbar Input pin (\d+)\s*-\s*"([^"]+)"\s*related input pin (-?\d+)')


def list_crossbar_inputs(ff: str, video_dev: str) -> list[tuple[int, str, int]]:
    """Physical inputs on the card's crossbar: (pin, name, related audio pin).
    e.g. (0, 'Video Composite', 2), (1, 'Video SVideo', 2)."""
    out = subprocess.run([ff, "-hide_banner", "-loglevel", "verbose", "-list_options", "true", "-f", "dshow",
                          "-i", f"video={video_dev}"], capture_output=True, text=True, creationflags=NO_WINDOW,
                         encoding="utf-8", errors="replace")
    pins = []
    for line in out.stderr.splitlines():
        m = XBAR_IN_RE.search(line)
        if m:
            pins.append((int(m.group(1)), m.group(2), int(m.group(3))))
    return list(dict.fromkeys(pins))


def pick_mode(modes: list[CaptureMode], standard: str) -> CaptureMode | None:
    """Best mode for NTSC (720x480 ~29.97) or PAL (720x576 25). Prefers uncompressed YUV."""
    want_h, want_fps = (480, 29.97) if standard == "NTSC" else (576, 25.0)

    def score(m: CaptureMode):
        fps_err = abs(float(m.fps) - want_fps)
        if fps_err > 0.6:
            fps_err = 100 + fps_err
        size_err = abs(m.height - want_h) + abs(m.width - 720) / 4
        fmt_pref = 0 if m.fmt in ("yuyv422", "uyvy422") else (1 if m.fmt_key == "pixel_format" else 2)
        return (fps_err, size_err, fmt_pref)

    good = [m for m in modes if abs(float(m.fps) - want_fps) <= 0.6 and abs(m.height - want_h) <= 96]
    return min(good, key=score) if good else None


def _preview_graph(audio: bool) -> list[str]:
    """Small deinterlaced preview, with a live audio level meter along the bottom when audio is captured."""
    if audio:
        g = ("[0:v]yadif,scale=480:360,fps=15[pv0];"
             "[0:a]showvolume=r=15:w=440:h=10:b=2:t=0:v=0:o=h:ds=log:dm=0:p=0.6:f=0.9[vu];"
             "[pv0][vu]overlay=(W-w)/2:H-h-10,format=yuvj420p[pv]")
    else:
        g = "[0:v]yadif,scale=480:360,fps=15,format=yuvj420p[pv]"
    return ["-filter_complex", g]


PREVIEW_OUT = ["-map", "[pv]", "-c:v", "mjpeg", "-q:v", "6", "-f", "mjpeg", "pipe:1"]


def _capture_input(ff: str, s: Settings, video_dev: str, audio_dev: str, mode: CaptureMode | None,
                   extra: list[str] | tuple = ()) -> list[str]:
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "dshow", "-rtbufsize", "1500M"]
    if mode:
        cmd += mode.args()
    cmd += list(extra)
    if s.capture_extra.strip():
        cmd += s.capture_extra.split()
    src = f"video={video_dev}" + (f":audio={audio_dev}" if audio_dev else "")
    return cmd + ["-i", src]


PRORES = ["-c:v", "prores_ks", "-profile:v", "3", "-vendor", "apl0", "-pix_fmt", "yuv422p10le",
          "-flags", "+ilme+ildct"]
PREMIERE_OK = {"h264", "prores", "dvvideo", "mpeg2video", "mjpeg"}


def video_codec(ffprobe: str, path: str) -> str:
    info = probe(ffprobe, path)
    return next((st.get("codec_name", "") for st in info.get("streams", []) if st.get("codec_type") == "video"), "")


def premiere_cmd(ff: str, src: str, dst: str, vcodec: str) -> list[str]:
    """Make a .mov Premiere Pro can import. Copies the streams untouched when the codec is already
    Premiere-friendly (seconds); otherwise (e.g. FFV1 lossless) converts to ProRes 422 HQ."""
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-map", "0:v:0", "-map", "0:a?"]
    if vcodec in PREMIERE_OK:
        cmd += ["-c:v", "copy"] + (["-tag:v", "avc1"] if vcodec == "h264" else [])
    else:
        cmd += PRORES
    cmd += ["-c:a", "pcm_s16le", "-progress", "pipe:1", "-nostats", dst]
    return cmd


def capture_cmd(ff: str, s: Settings, video_dev: str, audio_dev: str, out: str,
                minutes: int, mode: CaptureMode | None, extra: list[str] | tuple = ()) -> list[str]:
    """Record to file, and send a small live preview (MJPEG frames) to stdout.
    Progress lines go to stderr."""
    cmd = _capture_input(ff, s, video_dev, audio_dev, mode, extra) + _preview_graph(bool(audio_dev))
    cmd += ["-progress", "pipe:2", "-nostats"]
    limit = ["-t", str(minutes * 60)] if minutes > 0 else []
    cmd += ["-map", "0:v"] + (["-map", "0:a"] if audio_dev else []) + limit
    if s.capture_quality == "lossless":
        cmd += ["-c:v", "ffv1", "-level", "3", "-g", "1", "-slicecrc", "1"]
    elif s.capture_quality == "prores":
        cmd += PRORES
    else:
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p",
                "-flags", "+ilme+ildct"]
    cmd += ["-c:a", "pcm_s16le", "-ar", "48000", out]
    cmd += limit + PREVIEW_OUT
    return cmd


def preview_cmd(ff: str, s: Settings, video_dev: str, audio_dev: str, mode: CaptureMode | None,
                extra: list[str] | tuple = (), dialogs: bool = False) -> list[str]:
    """Live picture only, nothing saved. dialogs=True opens the card driver's own settings windows
    (input source and video standard) before the picture starts."""
    if dialogs:
        extra = list(extra) + ["-show_video_device_dialog", "true", "-show_crossbar_connection_dialog", "true"]
    return _capture_input(ff, s, video_dev, audio_dev, mode, extra) + _preview_graph(bool(audio_dev)) + PREVIEW_OUT


def audio_check(ff: str, path: str, seconds: int = 180) -> str:
    """'' if the recording has real sound, otherwise a plain-English problem description."""
    out = subprocess.run([ff, "-hide_banner", "-t", str(seconds), "-i", path, "-map", "0:a:0?", "-af",
                          "volumedetect", "-f", "null", "-"], capture_output=True, text=True,
                         creationflags=NO_WINDOW, encoding="utf-8", errors="replace").stderr
    m = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", out)
    if not m:
        return "The recording has no audio track — no audio device was recording."
    peak = float("-inf") if m.group(1) == "-inf" else float(m.group(1))
    if peak < -50:
        return f"The recording's audio is silent (loudest point {m.group(1)} dB)."
    return ""


def split_jpegs(buf: bytearray) -> list[bytes]:
    """Pull complete JPEG frames out of an MJPEG byte stream (removes them from buf)."""
    frames = []
    while True:
        a = buf.find(b"\xff\xd8")
        if a < 0:
            buf.clear()
            break
        b = buf.find(b"\xff\xd9", a + 2)
        if b < 0:
            del buf[:a]
            break
        frames.append(bytes(buf[a:b + 2]))
        del buf[:b + 2]
    return frames
