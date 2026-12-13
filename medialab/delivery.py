"""Branded delivery sheet + README for a customer's folder."""
from __future__ import annotations

import html
import shutil
from datetime import date
from pathlib import Path

from . import ff
from .config import Settings, find_ffmpeg, fonts_dir

SHEET_NAME = "Open Me - Your Studio 124 Files.html"


def _size(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("bytes", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def folder_size(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def build_delivery(s: Settings, folder: Path) -> Path:
    folder = Path(folder)
    customer = folder.name
    _, ffprobe = find_ffmpeg(s)
    assets = folder / "_assets"
    assets.mkdir(exist_ok=True)
    for f in ("Cardo-Regular.ttf", "Cardo-Italic.ttf", "DMSans.ttf"):
        if not (assets / f).exists():
            shutil.copy(fonts_dir() / f, assets / f)
    if s.logo_path and Path(s.logo_path).exists():
        shutil.copy(s.logo_path, assets / ("logo" + Path(s.logo_path).suffix))

    def media_rows(sub: str, exts: tuple[str, ...], square: bool = False) -> list[str]:
        d = folder / sub
        rows = []
        if not d.exists():
            return rows
        for f in sorted(p for p in d.iterdir() if p.suffix.lower() in exts):
            dur = ff.duration_of(ff.probe(ffprobe, str(f))) if ffprobe else 0
            poster = assets / f"{f.stem}.jpg"
            sq = ' style="aspect-ratio:1"' if square else ""
            img = (f'<img src="_assets/{html.escape(poster.name)}"{sq} alt="">' if poster.exists()
                   else '<div class="ph"></div>')
            rel = f"{sub}/{f.name}"
            rows.append(
                f'<a class="item" href="{html.escape(rel)}">{img}<div class="meta">'
                f'<div class="t">{html.escape(f.stem)}</div>'
                f'<div class="d">{ff.fmt_dur(dur) if dur else ""} · {_size(f.stat().st_size)}</div>'
                f'</div></a>')
        return rows

    videos = media_rows("Videos", (".mp4", ".mov", ".mkv"))
    audio = media_rows("Audio", (".mp3", ".m4a", ".wav"), square=True)
    photo_sets = []
    pdir = folder / "Photos"
    if pdir.exists():
        for d in sorted(x for x in pdir.iterdir() if x.is_dir()):
            full, share = d / "Full Resolution", d / "Share Size"
            imgs = sorted(full.glob("*.jpg")) if full.exists() else sorted(d.rglob("*.jpg"))
            if not imgs:
                continue
            thumb_src = sorted(share.glob("*.jpg")) if share.exists() else imgs
            thumbs = "".join(
                f'<img src="{html.escape(str(p.relative_to(folder)).replace(chr(92), "/"))}" alt="">'
                for p in thumb_src[:6])
            photo_sets.append(
                f'<a class="pset" href="{html.escape(str(d.relative_to(folder)).replace(chr(92), "/"))}">'
                f'<div class="strip">{thumbs}</div><div class="t">{html.escape(d.name)}</div>'
                f'<div class="d">{len(imgs)} photos</div></a>')

    logo = next(iter(sorted(assets.glob("logo.*"))), None)
    logo_html = f'<img class="logo" src="_assets/{logo.name}" alt="">' if logo else ""
    total = _size(folder_size(folder))

    def section(title: str, rows: list[str], cls: str = "grid") -> str:
        return f'<h2>{title}</h2><div class="{cls}">{"".join(rows)}</div>' if rows else ""

    c_bg, c_tx, c_ac = s.color_bg, s.color_text, s.color_accent
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(customer)} — {html.escape(s.studio_name)}</title>
<style>
@font-face{{font-family:Cardo;src:url(_assets/Cardo-Regular.ttf)}}
@font-face{{font-family:Cardo;font-style:italic;src:url(_assets/Cardo-Italic.ttf)}}
@font-face{{font-family:DMSans;src:url(_assets/DMSans.ttf)}}
*{{box-sizing:border-box}}
body{{margin:0;background:{c_bg};color:{c_tx};font-family:DMSans,Segoe UI,sans-serif;line-height:1.55}}
.wrap{{max-width:980px;margin:0 auto;padding:56px 28px 80px}}
header{{text-align:center;padding-bottom:36px;border-bottom:1px solid #ffffff1a}}
.logo{{max-height:90px;margin-bottom:14px}}
.studio{{font-family:Cardo,Georgia,serif;font-size:44px;letter-spacing:.18em}}
.rule{{width:70px;height:2px;background:{c_ac};margin:14px auto}}
.for{{font-family:Cardo,Georgia,serif;font-style:italic;font-size:28px}}
.sub{{color:{c_ac};font-size:14px;letter-spacing:.08em;text-transform:uppercase}}
h2{{font-family:Cardo,Georgia,serif;font-weight:normal;font-size:28px;margin:44px 0 16px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:18px}}
a{{color:inherit;text-decoration:none}}
.item,.pset{{display:block;background:#ffffff0a;border:1px solid #ffffff14;border-radius:10px;overflow:hidden;transition:.15s}}
.item:hover,.pset:hover{{border-color:{c_ac};transform:translateY(-2px)}}
.item img,.ph{{width:100%;aspect-ratio:4/3;object-fit:cover;display:block;background:#00000040}}
.meta{{padding:12px 14px}}
.t{{font-size:16px}} .d{{font-size:13px;opacity:.65}}
.pset{{padding-bottom:12px}} .pset .t,.pset .d{{padding:0 14px}}
.strip{{display:grid;grid-template-columns:repeat(3,1fr);gap:2px;margin-bottom:10px}}
.strip img{{width:100%;aspect-ratio:1;object-fit:cover;display:block}}
.care{{margin-top:48px;padding:26px 28px;border-left:2px solid {c_ac};background:#ffffff08;border-radius:0 10px 10px 0}}
.care h3{{font-family:Cardo,Georgia,serif;font-weight:normal;font-size:22px;margin:0 0 8px}}
.care li{{margin:6px 0}}
footer{{margin-top:56px;text-align:center;font-size:14px;opacity:.75}}
footer .studio{{font-size:22px}}
</style></head><body><div class="wrap">
<header>{logo_html}<div class="studio">{html.escape(s.studio_name.upper())}</div>
<div class="sub">{html.escape(s.tagline)}</div><div class="rule"></div>
<div class="for">Prepared for {html.escape(customer)}</div>
<div class="sub" style="opacity:.7;margin-top:6px">{date.today():%B} {date.today().day}, {date.today().year} · {total}</div></header>
{section("Your Videos", videos)}
{section("Your Audio", audio)}
{section("Your Photos", photo_sets)}
<div class="care"><h3>Keeping your memories safe</h3><ul>
<li>Click any item above to play or open it. Videos are standard MP4 and play on phones, computers and smart TVs.</li>
<li>Copy this whole folder to your computer, then keep a <b>second copy</b> somewhere else — an external drive or cloud storage (Google Photos, iCloud, OneDrive, Dropbox).</li>
<li>Your original tapes and photos are fragile. Store them upright, cool and dry, away from magnets and sunlight.</li>
<li>Questions or want more copies? We're happy to help.</li></ul></div>
<footer><div class="studio">{html.escape(s.studio_name.upper())}</div><div class="rule"></div>
{html.escape(s.address)}<br>{html.escape(s.website)} · {html.escape(s.email)}</footer>
</div></body></html>"""
    out = folder / SHEET_NAME
    out.write_text(page, encoding="utf-8")
    _readme(s, folder, len(videos), len(audio), len(photo_sets))
    return out


def _readme(s: Settings, folder: Path, nv: int, na: int, np: int) -> None:
    text = f"""{s.studio_name.upper()} — {s.tagline}
Prepared for: {folder.name}
Date: {date.today().isoformat()}

Start here: open "{SHEET_NAME}" in any web browser.

What's inside
  Videos/   {nv} video file(s) (MP4 — plays almost anywhere)
  Audio/    {na} audio file(s) (MP3, plus lossless FLAC masters if included)
  Photos/   {np} photo set(s) — Full Resolution and Share Size copies

Please keep at least two copies of these files in different places.

{s.address}
{s.website}  ·  {s.email}
"""
    (folder / "README.txt").write_text(text, encoding="utf-8")
