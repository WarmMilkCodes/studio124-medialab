# Studio 124 Media Lab

Branded media-preservation software for Studio 124 — capture tapes, convert and clean them up,
wrap them in Studio 124 title cards, and hand customers a polished, branded delivery.

## Install (Windows 10/11)

**Easiest:** download `Studio124MediaLab-win64.zip` from the latest GitHub release, unzip it to
`C:\Studio124MediaLab` (not Program Files), and run `Studio124MediaLab.exe`. Nothing to build.

**Updates:** the app checks for new releases when it opens. Click **Update to x.y.z** in the header
(or Settings → Check for updates); it downloads, swaps its files and restarts. Settings are kept.

Releasing (for developers): bump APP_VERSION in medialab/config.py, add a CHANGELOG entry and push to
main. GitHub Actions builds the Windows app and publishes the release automatically.

### Build it yourself (optional)

1. Install **Python 3.11+** from python.org (tick **Add python.exe to PATH**).
2. Unzip this folder, double-click **build.bat**. It installs what it needs, downloads ffmpeg,
   and builds `dist\Studio124MediaLab\Studio124MediaLab.exe` (about 5 minutes the first time).
3. Move the `dist\Studio124MediaLab` folder wherever you like and pin the exe to the taskbar.

Want to try it without building? Double-click **run_from_source.bat** (needs ffmpeg on PATH or set in Settings).

## Daily workflow

**Capture** — recordings are saved as Premiere Pro–ready .mov files. Record straight from the capture card (close OBS first), or keep using OBS.
Pick the tape length (T-120 etc.) and it stops by itself. Watch the dropped-frames counter.
When done, click **Send to Convert**.

**Convert** — choose customer, title (e.g. "Christmas 1994"), optional subtitle ("Tape 3 of 12"),
media type and source file. Add as many items as you want, then **Start queue** and walk away.

| Media | What it does |
|---|---|
| VHS / VHS-C, Hi8 | Deinterlace, crop the noisy bottom edge, light denoise, level audio, 4:3 |
| MiniDV / Digital8 | Deinterlace only |
| Film reels | Keeps progressive frames, softens grain/dust |
| Audio cassette / reel | Rumble + hiss reduction, levelled; MP3 with Studio 124 cover art + FLAC master |
| Photos / slides / negatives | Auto-rotate, rename in order, negative inversion, share-size copies, branded slideshow |

Every video gets a Studio 124 intro card (title, customer, tape number) and outro card (address,
website, email). Trim lets you cut the blue screen/static at the start and end.

**Deliver** — pick a customer and click **Build branded welcome page**. It creates
"Open Me - Your Studio 124 Files.html" with thumbnails, durations, care tips and your contact details,
then **Copy to USB drive** copies everything (checks free space first).

## Customer folder layout

```
Studio 124 Deliveries\
  The Johnson Family\
    Open Me - Your Studio 124 Files.html
    README.txt
    Videos\            Christmas 1994.mp4 ...
    Audio\             Grandpa's Stories.mp3, Lossless Masters (FLAC)\
    Photos\            Wedding Slides 1965\Full Resolution, Share Size
    Archive Masters\   (optional raw captures - not copied to USB)
    _assets\           thumbnails + fonts for the welcome page
  _Raw Captures\       recordings from the Capture tab
```

## Branding

Settings → Brand: name, tagline, address, website, email, colours and a logo PNG. **Preview intro**
shows the title card instantly. Fonts: Cardo + DM Sans (SIL Open Font License, bundled).

## Tips

- If motion looks jittery after deinterlacing, set Settings → Field order to `bff`.
- If the card captures the wrong input (composite vs S-Video), add to Settings → Capture extras:
  `-crossbar_video_input_pin_number 1` (try 0, 1, 2).
- 1440×1080 output looks better on large TVs; 720×540 keeps files smaller.
- Settings are stored in `%APPDATA%\Studio124MediaLab\settings.json`.
