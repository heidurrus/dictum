# /brag-slim: Dictum

**What it is:** a desktop app that records any call on your Mac or PC, transcribes it on your machine, and lets your own AI read it.
**For:** people who live in calls and want the text without a bot joining or audio leaving the laptop.
**Sets it apart:** two tracks (you / the others), speech recognition on the device ("0 bytes sent by Dictum"), recaps in three shapes, a voice inbox, a local MCP server for Claude / Cursor.
**Hook:** a red dot-matrix REC starting, and the site's own line: *The meeting, on record.*
**Share caption:** see `share-copy.txt`.

**Tone:** `polished` with a little punch: the app's own look. OLED black, warm white type, red only for recording, the Doto dot-matrix for numbers. Soft dips between scenes, cuts on the beat.
**Identity (from `frontend/src/tokens-m.css`):** bg `#0B0B0C`, text `#EDEDEA`, text-2 `#A3A29C`, REC `#FF453A`; Inter, JetBrains Mono, Doto.
**Format:** landscape 1920×1080, 30 fps, 20.0 s (600 frames).
**Music:** 120 BPM (a beat every 0.5 s, a bar every 2 s), A minor, Am – F – C – G. Every cut lands on a beat.

## Material: the real app

All UI is the real Dictum 6.1 frontend (`static/app`), served by `frontend/e2e/fake_llm_server.py` on a throwaway data folder, captured frame by frame in headless Chrome at 1280×720 CSS px × 1.5. The meeting is the site's own **fictional** sample ("Spring launch · planning", Tom and You, the venue moving to 14 March), so no real person, meeting or data appears. The UI's own animations are frozen; every movement (lines appearing, the camera, the cursor, the typing) is a function of the frame time.

## Storyboard

| # | Time | Scene | On screen | Caption (read time needed → shown) |
|---|---|---|---|---|
| 1 | 0.0–3.0 | Hook | Black dot-matrix screen. Red `● REC` blinks on the beat, the Doto clock counts 00:00 → 00:02. The words of *The meeting, on record.* land one per beat from 0.5 s | 4 words, 1.2 s → settled 1.25–3.0 (1.75 s) |
| 2 | 3.0–7.0 | Record → text | The meeting page. Transcript lines (You / Tom) appear one per beat while the camera pushes in on the transcript card | *Records any call. Transcribes it on your machine.* 8 words, 2.4 s → 3.25–7.0 (3.75 s) |
| 3 | 7.0–9.5 | Private | The camera dives into the side bar's dot-matrix "Today · 0 B · sent by Dictum" (7.0–7.5), then the site's own line in Doto: **0 BYTES** · *Sent by Dictum.* | 5 words, 1.5 s → 7.75–9.5 |
| 4 | 9.5–13.0 | Recap | The recap card: the brief's points land on eighths; a cursor clicks **Actions** at 12.0 s and the to-do list lands | *The meeting, in three shapes.* 5 words, 1.5 s → 9.75–13.0 |
| 5 | 13.0–16.0 | Whisper | ⌥ + Space press on the beat, the thought types itself, the reminder drops into the inbox at 15.0 s | *A voice inbox.* → 13.25–16.0 |
| 6 | 16.0–18.0 | MCP | Settings → MCP, Claude Desktop connected; camera on the card | *Ask your own AI.* → 16.25–18.0 |
| 7 | 18.0–20.0 | Outro | The new grille icon pops in, **Dictum**, *Free · Mac & Windows*, `getdictum.app` | holds to the end |

Sum: 3 + 4 + 2.5 + 3.5 + 3 + 2 + 2 = 20 s. In the final cut scene 2 shows the app as a window on the dot-matrix stage and pushes in; the caption sits in a band above it.

## Sound

One piece at 120 BPM in A minor, synthesized here (numpy), one beat grid from frame 0:
- 0–3 s: a soft sub "power-on" at 0, a warm pad on Am, a ticking hi-hat on eighths like a clock.
- 3.0 s: the kick (four to the floor) and an eighth-note bass on the chord roots come in.
- 7.0 s: a plucked arpeggio in the key joins.
- Effects sit under the music, tuned to the key: soft air into each cut, the headline's words and the transcript lines as plucked notes of the chord, a muted keycap "tock" at 13.25 s, quiet clicks at 12.0 s and 17.0 s, a two-note chime when the reminder lands at 15.0 s.
- 18.0 s: drums stop on a final Am(add9) hit that rings out to 20 s.
Mix: kick and bass forward, pad and arp under them, effects quietest; gentle saturation and a peak at −1 dBFS.
