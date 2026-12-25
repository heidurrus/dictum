# Hyperframes Composition Brief: Dictum

## Objective
Create a short launch-style brag video for Dictum.

## Output
- Composition directory: `composition/`
- Rendered video: `brag.mp4`
- Format: landscape — 1920x1080, 30 fps
- Duration: 21.5 s

## Source Material
- Project root: the gigaam-transcriber repository (Dictum 6.1)
- Primary files read: README.md, site/index.html (copy), frontend/src/tokens-m.css, app.css (identity), the screens (Meetings, Meeting, Whisper, Settings → MCP)
- Product name: Dictum
- Tagline / strongest claim: "The meeting, on record." / "0 BYTES · Sent by Dictum."
- Key UI to show: the real app, captured at 3200×1800 from the running frontend: `assets/ui/live.png` (recording), `meeting-brief.png`, `meeting-actions.png`, `whisper-before.png`, `whisper-after.png`, `mcp-before-top.png`, `mcp-after-top.png`; element rects in `assets/ui/measure.json` (CSS px of a 1600×900 viewport; ×2 for image px)
- Copy that must appear verbatim:
  - The meeting, on record.
  - Records any call. Transcribes it on your machine.
  - 0 BYTES / Sent by Dictum.
  - The meeting, in three shapes.
  - A voice inbox.
  - Ask your own AI.
  - Dictum · Free · Mac & Windows · Open source · getdictum.app

## Creative Direction
- Tone preset: default
- Creative direction: a tape recorder's launch film, played straight
- Interpretation: fast moves that land and hold; red only for recording
- Angle, hook, outro: see `brag-plan.md`
- Avoid: generic SaaS language, abstract filler, redesigning the UI

## Visual Identity
- Background: #0B0B0C; stage #050506 with a 5 px dot texture (radial-gradient rgba(237,237,234,.07) 1px)
- Text: #EDEDEA; secondary #A3A29C
- Accent: #FF453A
- Display font: Inter 700; numbers Doto (`assets/fonts/doto.woff2`, the app's own file)
- Body font: Inter; JetBrains Mono for spaced caps

## Storyboard
Use the storyboard in `brag-plan.md` as the creative contract.
1. Hook — 3.0 s — rebuilt REC display, "The meeting, on record."
2. Record → text — 4.5 s — the real recording screen, three lines arriving
3. Private — 2.5 s — 0 BYTES / Sent by Dictum.
4. Recap — 3.5 s — recap points, the click on Actions
5. Whisper — 3.0 s — ⌥ Space, typing, the reminder lands
6. MCP — 2.0 s — Connect on Claude Desktop
7. Outro — 3.0 s — icon, name, line, URL

## Audio
- Audio role: rhythmic bed, calmer for the logo
- Music: `assets/music/happy-beats-business-moves-vol-1-by-ende-dot-app.mp3` (CC BY 4.0, Sascha Ende, ende.app), `data-media-start` 15.02, volume ~0.36, fade out at the end
- Music cue guidance: preset cue JSON in the /brag skill; strong cues at video 1.0, 2.0, 3.0, 5.0, 6.0, 7.0, 8.0, 10.0, 12.0, 13.0, 14.0; beat grid every 0.5 s from 0
- Audio-reactive treatment: subtle; `assets/audio-data.json` (extracted with media-use's extract-audio-data.py from the used stretch of the track; frame i = video frame i) drives the SYS/MIC meters of the REC display
- Audio-coupled moments: key ticks on typing, mouse clicks at 12.0 and 17.0, drops on lines and the reminder, an impact under 0 BYTES, a bell on the icon
- SFX: `assets/sfx/…` (Kenney CC0, keypresses CC0), low HF-risk picks from the /brag sfx-analysis
- Exact SFX choice: per the implemented animation

## Hyperframes Instructions
Per `/brag` step 3; `check` is the gate; local creation and render only.
