"""Photo / slide / negative scan processing (Pillow)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image, ImageOps

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}


@dataclass
class PhotoOptions:
    invert_negatives: bool = False
    auto_contrast: bool = False
    share_copies: bool = True        # 2048px versions for texting / social
    slideshow: bool = True
    seconds_per_photo: float = 5.0


def collect_images(paths: list[str]) -> list[Path]:
    found: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            found += sorted(x for x in p.rglob("*") if x.suffix.lower() in IMAGE_EXTS)
        elif p.suffix.lower() in IMAGE_EXTS:
            found.append(p)
    return found


def _fix_negative(img: Image.Image) -> Image.Image:
    """Invert a colour/B&W negative and stretch each channel, which removes most of the orange mask."""
    img = ImageOps.invert(img.convert("RGB"))
    channels = [ImageOps.autocontrast(c, cutoff=0.5) for c in img.split()]
    return Image.merge("RGB", channels)


def process_photos(files: list[Path], out_dir: Path, base_name: str, opts: PhotoOptions,
                   progress: Callable[[int, int], None], cancelled: Callable[[], bool]) -> list[Path]:
    full_dir = out_dir / "Full Resolution"
    share_dir = out_dir / "Share Size"
    full_dir.mkdir(parents=True, exist_ok=True)
    if opts.share_copies:
        share_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    digits = max(3, len(str(len(files))))
    for i, src in enumerate(files, 1):
        if cancelled():
            break
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ("I;16", "I;16B", "I"):
                im = im.point(lambda v: v / 256).convert("L")
            im = im.convert("RGB")
            if opts.invert_negatives:
                im = _fix_negative(im)
            elif opts.auto_contrast:
                im = ImageOps.autocontrast(im, cutoff=0.3)
            name = f"{base_name} {str(i).zfill(digits)}.jpg"
            dst = full_dir / name
            im.save(dst, "JPEG", quality=95, subsampling=0)
            written.append(dst)
            if opts.share_copies:
                sm = im.copy()
                sm.thumbnail((2048, 2048), Image.LANCZOS)
                sm.save(share_dir / name, "JPEG", quality=88)
        progress(i, len(files))
    return written


def write_concat_list(images: list[Path], seconds: float, list_path: Path) -> None:
    lines = []
    for p in images:
        esc = str(p).replace("\\", "/").replace("'", "'\\''")
        lines += [f"file '{esc}'", f"duration {seconds}"]
    if images:  # concat demuxer needs the last file repeated for its duration to count
        esc = str(images[-1]).replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{esc}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
