# Changelog

## 1.4.0
- Premiere Pro: recordings are saved as .mov when you stop (recorded safely as .mkv, then rewrapped — no quality loss).
- New "Editing master (ProRes 422 HQ)" capture quality.
- "Make Premiere copies of existing files…" converts older .mkv captures (FFV1 is converted to ProRes).

## 1.3.0
- Live sound meter under the preview picture.
- Sound check after every recording: warns if the file is silent or has no audio track, with fixes.
- Find devices picks the capture card's own audio device instead of the PC microphone.
- Asks before recording with no audio device; no longer changes the card's audio routing.

## 1.2.0
- Updates itself: checks GitHub on launch, one-click install and restart.
- Capture: choose the card's input (Composite / S-Video), "Card settings…" opens the driver's own input/standard windows.
- Warns when the live picture is black and explains what to check.

## 1.1.0
- Live picture while recording, plus Preview without recording.
- Asks the card which video modes it supports; falls back to card defaults if it refuses.

## 1.0.0
- First release: capture, convert (VHS, Hi8, MiniDV, film, cassette, photos), branded title cards, delivery page.
