"""Writes the Hyperframes composition for the Dictum brag: index.html (scene hosts, music, effects) and one file per
scene in compositions/. Run from the output folder: python3 work/build.py"""
import json
import os

C = "composition"
M = json.load(open(f"{C}/assets/ui/measure.json"))
AUDIO = json.load(open(f"{C}/assets/audio-data.json"))
os.makedirs(f"{C}/compositions", exist_ok=True)

SCENES = [  # id, start, duration
    ("hook", 0.0, 3.0), ("record", 3.0, 4.5), ("private", 7.5, 2.5), ("recap", 10.0, 3.5),
    ("whisper", 13.5, 3.0), ("mcp", 16.5, 2.0), ("outro", 18.5, 3.0),
]
TOTAL = 21.5

TYPED = "«Remind me on Friday at ten to send Anna the photos»"
TYPE_START, TYPE_END = 14.0, 15.2

# ── effects: (file, start, volume); every one lands one frame after its picture ──
F = 1 / 30
SFX = [
    ("impact/impactSoft_medium_001.ogg", 0.0 + F, 0.6),          # REC lands
    ("interface/drop_001.ogg", 4.0 + F, 0.45),                   # transcript lines
    ("interface/drop_002.ogg", 5.0 + F, 0.45),
    ("interface/drop_003.ogg", 6.0 + F, 0.45),
    ("impact/impactSoft_medium_003.ogg", 8.0 + F, 0.8),          # 0 BYTES
    ("ui/mouseclick1.ogg", 12.0, 0.85),                          # click on Actions
    ("keyboard/keypress-003.wav", 13.5 + F, 0.6),                # ⌥
    ("keyboard/keypress-022.wav", 14.0 + F, 0.6),                # Space
    ("interface/drop_002.ogg", 15.65 + F, 0.6),                  # the reminder lands
    ("ui/mouseclick1.ogg", 17.0, 0.85),                          # click on Connect
    ("interface/bong_001.ogg", 18.5 + F, 0.5),                   # the icon
]
KEYS = ["003", "007", "011", "014", "018", "022", "026", "030"]
n = len(TYPED)
for i in range(1, n, 3):                                          # a tick every third character, rotating takes
    SFX.append((f"keyboard/keypress-{KEYS[i % len(KEYS)]}.wav", TYPE_START + (TYPE_END - TYPE_START) * i / n + F, 0.3))
DUR = {"impactSoft_medium_001": 0.18, "impactSoft_medium_003": 0.14, "bong_001": 0.12, "drop_001": 0.11, "drop_002": 0.19,
       "drop_003": 0.19, "mouseclick1": 0.06}


def dur(f):
    stem = os.path.splitext(os.path.basename(f))[0]
    return DUR.get(stem, 0.25)


# Lanes: one effects lane, another only where two overlap.
lanes = []
audio_tags = []
for k, (f, t, v) in enumerate(sorted(SFX, key=lambda x: x[1])):
    d = dur(f)
    lane = next((i for i, end in enumerate(lanes) if end <= t), None)
    if lane is None:
        lanes.append(0); lane = len(lanes) - 1
    lanes[lane] = t + d
    audio_tags.append(f'      <audio id="sfx-{k:02d}" class="clip" data-start="{t:.3f}" data-duration="{d}" data-track-index="{11 + lane}" '
                      f'data-volume="{v}" src="assets/sfx/{f}"></audio>')

hosts = "\n".join(
    f'      <div id="{sid}" data-composition-id="{sid}" data-composition-src="compositions/{sid}.html" data-start="{s}" '
    f'data-duration="{d}" data-track-index="1" data-track-kind="graphics" data-width="1920" data-height="1080"></div>'
    for sid, s, d in SCENES)

FONTS = """
      @font-face { font-family: "Doto"; src: url("assets/fonts/doto.woff2") format("woff2"); font-weight: 100 900; font-display: block; }"""

index = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1920, height=1080" />
    <script src="assets/vendor/gsap.min.js"></script>
    <style>{FONTS}
      :root {{ --ground: #050506; --ink: #EDEDEA; --ink-2: #A3A29C; --rec: #FF453A; --font-display: "Inter", sans-serif; }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ margin: 0; width: 1920px; height: 1080px; overflow: hidden; background: var(--ground); }}
      #root {{ width: 100%; height: 100%; position: relative; font-family: var(--font-display); }}
      #stage {{ position: absolute; inset: 0; background-color: #050506;
        background-image: radial-gradient(rgba(237,237,234,.07) 1.5px, transparent 2px); background-size: 8px 8px; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{TOTAL}" data-width="1920" data-height="1080">
      <div id="stage"></div>
{hosts}
      <audio id="music" class="clip" data-start="0" data-duration="{TOTAL}" data-media-start="15.02" data-volume="0.36"
             data-fade-out="1.0" data-track-index="10" src="assets/music/happy-beats-business-moves-vol-1-by-ende-dot-app.mp3"></audio>
{chr(10).join(audio_tags)}
    </div>
    <script>
      window.__timelines = window.__timelines || {{}};
      window.__timelines["main"] = gsap.timeline({{ paused: true }});
    </script>
  </body>
</html>
"""
open(f"{C}/index.html", "w").write(index)

# ── shared bits for the scenes ───────────────────────────────────────────────
CAPTION_CSS = """
    .cap-band { position: absolute; left: 0; right: 0; bottom: 0; height: 300px;
      background: linear-gradient(to top, rgba(5,5,6,.96) 0%, rgba(5,5,6,.85) 45%, rgba(5,5,6,0) 100%); }
    .cap { position: absolute; left: 120px; right: 120px; bottom: 92px; color: #EDEDEA; font: 700 64px/1.08 "Inter", sans-serif;
      letter-spacing: -0.03em; }
    .cap span { display: inline-block; white-space: pre; }
    .shot { position: absolute; left: 0; top: 0; width: 1600px; height: 900px; }
    .shot img { position: absolute; left: 0; top: 0; width: 1600px; height: 900px; display: block; }
    .cursor { position: absolute; left: 0; top: 0; width: 44px; height: 44px; }
    .cover { position: absolute; background: #0E0E10; }"""
CURSOR = """<svg class="cursor" id="{id}" viewBox="0 0 26 26"><path d="M3 2.5v19.2l5.1-4.6 3.4 7.4 3.3-1.5-3.3-7.2 6.9-.3z" fill="#fff" stroke="#0B0B0C" stroke-width="1.4" stroke-linejoin="round"/></svg>"""
HELPERS = """
    // camera: the CSS-px rect r of the 1600×900 shot lands centred on (cx, cy) at s video px per CSS px
    const cam = (r, s, cx, cy) => ({ x: cx - s * (r[0] + r[2] / 2), y: cy - s * (r[1] + r[3] / 2), scale: s });
    const at = (c, px, py) => ({ x: c.x + c.scale * px, y: c.y + c.scale * py });
    // a caption: word by word, blur to sharp, 0.07 s apart
    const caption = (tl, sel, t) => tl.fromTo(sel + " span", { opacity: 0, filter: "blur(8px)" },
      { opacity: 1, filter: "blur(0px)", duration: 0.16, ease: "power4.out", stagger: 0.07 }, t);"""


def words(text):
    return "".join(f"<span>{w}{' ' if i < len(text.split()) - 1 else ''}</span>" for i, w in enumerate(text.split()))


def scene(sid, dur, css, body, script):
    return f"""<template>
  <style>
    #root {{ position: absolute; inset: 0; overflow: hidden; }}{CAPTION_CSS}{css}
  </style>
  <div id="root" data-composition-id="{sid}" data-width="1920" data-height="1080">
{body}
  </div>
  <script>
    (() => {{{HELPERS}
    const tl = gsap.timeline({{ paused: true }});
{script}
    window.__timelines["{sid}"] = tl;
    }})();
  </script>
</template>
"""


def write(sid, html):
    open(f"{C}/compositions/{sid}.html", "w").write(html)


# ── 1 · hook (0–3): the REC display, rebuilt in the app's own look; the meters follow the music ──
meter = [[round(f["bands"][1], 3) for f in AUDIO["frames"][:90]], [round(f["bands"][3], 3) for f in AUDIO["frames"][:90]]]
bars = "".join(f'<i data-r="{r}" data-k="{k}"></i>' for r in range(2) for k in range(14))
write("hook", scene("hook", 3.0, """
    @font-face { font-family: "Doto"; src: url("assets/fonts/doto.woff2") format("woff2"); font-weight: 100 900; font-display: block; }
    #hk-screen { position: absolute; left: 50%; top: 210px; width: 1120px; height: 330px; margin-left: -560px; border-radius: 40px;
      border: 2px solid #2A1614; background-color: #070505; background-image: radial-gradient(rgba(255,69,58,.12) 2px, transparent 2.6px);
      background-size: 12px 12px; display: flex; align-items: center; gap: 56px; padding: 0 64px; }
    #hk-time { display: flex; flex-direction: column; gap: 10px; }
    .px { font-family: "Doto", monospace; font-weight: 900; color: #FF453A; letter-spacing: .02em; font-variant-numeric: tabular-nums; }
    #hk-rec { font-size: 44px; letter-spacing: .14em; }
    #hk-clock { font-size: 168px; line-height: 0.9; }
    #hk-meters { display: grid; grid-template-columns: 70px 1fr; row-gap: 34px; align-items: center; }
    #hk-meters b { font: 500 30px "JetBrains Mono", monospace; color: #8A8984; letter-spacing: .08em; }
    .bars { display: flex; gap: 8px; align-items: center; height: 60px; }
    .bars i { width: 14px; height: 60px; border-radius: 4px; background: #EDEDEA; transform-origin: 50% 50%; }
    #hk-title { position: absolute; left: 0; right: 0; top: 640px; text-align: center; color: #EDEDEA;
      font: 700 118px/1.05 "Inter", sans-serif; letter-spacing: -0.04em; }
    #hk-title span { display: inline-block; white-space: pre; }""",
f"""    <div id="hk-screen">
      <div id="hk-time"><div class="px" id="hk-rec">● REC</div><div class="px" id="hk-clock">00:00</div></div>
      <div id="hk-meters"><b>SYS</b><div class="bars" id="hk-sys">{''.join('<i></i>' for _ in range(14))}</div>
        <b>MIC</b><div class="bars" id="hk-mic">{''.join('<i></i>' for _ in range(14))}</div></div>
    </div>
    <div id="hk-title">{words("The meeting, on record.")}</div>""",
f"""    const LEVEL = {json.dumps(meter)};          // music bands 1 and 3 per frame (media-use extract-audio-data)
    // on screen from frame 0 (the thumbnail), landing with a small settle
    tl.fromTo("#hk-screen", {{ scale: 1.06 }}, {{ scale: 1, duration: 0.4, ease: "expo.out" }}, 0);
    // REC blinks on the beat; the clock counts the seconds   // beat-locked: 0.0, 1.0, 2.0
    for (let b = 0; b < 6; b++) tl.set("#hk-rec", {{ opacity: b % 2 ? 0.25 : 1 }}, b * 0.5);
    for (let s = 0; s < 3; s++) tl.set("#hk-clock", {{ textContent: "00:0" + s }}, s);
    // the meters: each bar's height from the music's energy, shaped across the row (seek-safe sets per frame)
    const rows = [document.querySelectorAll("#hk-sys i"), document.querySelectorAll("#hk-mic i")];
    for (let f = 0; f < 90; f++) rows.forEach((bars, r) => bars.forEach((bar, k) => {{
      const shape = 0.55 + 0.45 * Math.abs(Math.sin((k + 1) * (r ? 1.7 : 1.3) + f * 0.21));
      tl.set(bar, {{ scaleY: Math.max(0.08, Math.min(1, LEVEL[r][f] * 1.25 * shape)) }}, f / 30);
    }}));
    // the headline, a word per eighth from the strong beat at 1.0   // beat-locked: 1.0
    tl.fromTo("#hk-title span", {{ opacity: 0, filter: "blur(10px)" }}, {{ opacity: 1, filter: "blur(0px)", duration: 0.16, ease: "power4.out", stagger: 0.12 }}, 1.0);
    // out: the display rushes towards the camera into the app's own REC display
    tl.to("#hk-screen", {{ scale: 2.4, opacity: 0, filter: "blur(14px)", duration: 0.3, ease: "power3.in" }}, 2.7);
    tl.to("#hk-title", {{ opacity: 0, filter: "blur(8px)", duration: 0.2, ease: "power2.in" }}, 2.78);"""))

# ── 2 · record (3–7.5, local 0–4.5): the real recording screen, the lines arrive ──
L = M["live"]
covers = "".join(f'<div class="cover" id="rc-c{i}" style="left:{r[0]}px;top:{r[1]}px;width:{r[2]}px;height:{r[3]}px"></div>'
                 for i, r in enumerate(L["lines"]))
write("record", scene("record", 4.5, "", f"""    <div class="shot" id="rc-shot"><img src="assets/ui/live.png" alt="">{covers}</div>
    <div class="cap-band" id="rc-band"></div>
    <div class="cap" id="rc-cap">{words("Records any call. Transcribes it on your machine.")}</div>""",
f"""    const close = cam({json.dumps(L["recscreen"])}, 3.6, 960, 375);
    const wide = cam([260, 100, 1010, 330], 1.8, 960, 430);      // the title and the REC display above, the lines large
    const push = cam([260, 100, 1010, 330], 1.86, 960, 430);
    tl.set("#rc-shot", {{ transformOrigin: "0 0" }}, 0);
    tl.fromTo("#rc-shot", {{ ...close, filter: "blur(10px)" }}, {{ filter: "blur(0px)", duration: 0.25, ease: "power2.out" }}, 0);
    tl.to("#rc-shot", {{ ...wide, duration: 0.9, ease: "power3.inOut" }}, 0.15);
    tl.to("#rc-shot", {{ ...push, duration: 3.4, ease: "none" }}, 1.05);
    // the lines arrive on every other beat (video 4.0, 5.0, 6.0), wiped in left to right   // beat-grid: 4.0, 5.0, 6.0
    [0, 1, 2].forEach(i => tl.fromTo("#rc-c" + i, {{ scaleX: 1, transformOrigin: "100% 50%" }}, {{ scaleX: 0, duration: 0.45, ease: "power2.out" }}, 1.0 + i));
    tl.fromTo("#rc-band", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.3 }}, 1.1);
    caption(tl, "#rc-cap", 1.25);"""))

# ── 3 · private (7.5–10, local 0–2.5) ──
write("private", scene("private", 2.5, """
    @font-face { font-family: "Doto"; src: url("assets/fonts/doto.woff2") format("woff2"); font-weight: 100 900; font-display: block; }
    #pv-wrap { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; }
    #pv-k { font: 500 30px "JetBrains Mono", monospace; letter-spacing: .3em; color: #8A8984; margin-bottom: 26px; }
    #pv-big { font-family: "Doto", monospace; font-weight: 900; font-size: 300px; line-height: 0.95; color: #EDEDEA; letter-spacing: .02em; }
    #pv-sub { margin-top: 46px; font: 700 96px/1.05 "Inter", sans-serif; letter-spacing: -0.035em; color: #EDEDEA; }
    #pv-sub span { display: inline-block; white-space: pre; }""",
f"""    <div id="pv-wrap"><div id="pv-k">TODAY</div><div id="pv-big">0 BYTES</div><div id="pv-sub">{words("Sent by Dictum.")}</div></div>""",
"""    tl.fromTo("#pv-k", { opacity: 0, filter: "blur(6px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.2, ease: "power4.out" }, 0.05);
    // the slam on the strong beat at video 8.0   // beat-locked: 8.0
    tl.fromTo("#pv-big", { opacity: 0, scale: 1.35, filter: "blur(16px)" }, { opacity: 1, scale: 1, filter: "blur(0px)", duration: 0.22, ease: "expo.out" }, 0.5);
    caption(tl, "#pv-sub", 1.0);"""))

# ── 4 · recap (10–13.5, local 0–3.5): points land; a click on Actions ──
R, RA = M["meeting"], M["meetingActions"]
cov_b = "".join(f'<div class="cover" id="rp-b{i}" style="left:{r[0] - 4}px;top:{r[1] - 2}px;width:{r[2] + 8}px;height:{r[3] + 4}px"></div>'
                for i, r in enumerate(R["recap"]))
cov_a = "".join(f'<div class="cover" id="rp-a{i}" style="left:{r[0] - 4}px;top:{r[1]}px;width:{r[2] + 8}px;height:{r[3]}px"></div>'
                for i, r in enumerate(RA["recap"]))
write("recap", scene("recap", 3.5, "", f"""    <div class="shot" id="rp-shot"><img src="assets/ui/meeting-brief.png" alt="">{cov_b}
      <div class="shot" id="rp-act" style="opacity:0"><img src="assets/ui/meeting-actions.png" alt="">{cov_a}</div></div>
    {CURSOR.format(id="rp-cur")}
    <div class="cap-band"></div>
    <div class="cap" id="rp-cap">{words("The meeting, in three shapes.")}</div>""",
f"""    const view = cam([1216, 190, 360, 320], 2.0, 1180, 460);
    const end = cam([1216, 190, 360, 320], 2.06, 1180, 460);
    tl.set("#rp-shot", {{ transformOrigin: "0 0", ...view }}, 0);
    tl.fromTo("#rp-shot", {{ opacity: 0, filter: "blur(10px)" }}, {{ opacity: 1, filter: "blur(0px)", duration: 0.25, ease: "power2.out" }}, 0);
    tl.to("#rp-shot", {{ ...end, duration: 3.5, ease: "none" }}, 0);
    // the brief, point by point on the half beats, then held   // beat-grid: video 10.25 … 11.5
    {json.dumps(list(range(len(R["recap"]))))}.forEach(i => tl.fromTo("#rp-b" + i, {{ opacity: 1 }}, {{ opacity: 0, duration: 0.2, ease: "power2.out" }}, 0.25 + 0.25 * i));
    // the cursor to Actions, the click on the strong beat at video 12.0   // beat-locked: 12.0
    const tab = {json.dumps(R["actionsTab"])};
    const p = at(end, tab[0] + tab[2] / 2, tab[1] + tab[3] / 2);
    tl.fromTo("#rp-cur", {{ x: p.x + 380, y: p.y + 420, opacity: 0 }}, {{ x: p.x - 6, y: p.y - 4, opacity: 1, duration: 0.55, ease: "power3.inOut" }}, 1.4);
    tl.to("#rp-cur", {{ scale: 0.82, duration: 0.06, ease: "power2.out" }}, 1.97);
    tl.to("#rp-cur", {{ scale: 1, duration: 0.12, ease: "power2.out" }}, 2.05);
    // match cut on the click: the Actions recap comes in slightly large and settles
    tl.set("#rp-act", {{ opacity: 1 }}, 2.0);
    tl.fromTo("#rp-act", {{ scale: 1.012, transformOrigin: "1400px 240px" }}, {{ scale: 1, duration: 0.3, ease: "power3.out" }}, 2.0);
    [0, 1, 2].forEach(i => tl.fromTo("#rp-a" + i, {{ opacity: 1 }}, {{ opacity: 0, duration: 0.2, ease: "power2.out" }}, 2.1 + 0.22 * i));
    tl.to("#rp-cur", {{ opacity: 0, duration: 0.2 }}, 3.0);
    caption(tl, "#rp-cap", 0.25);"""))

# ── 5 · whisper (13.5–16.5, local 0–3): ⌥ Space, the thought types itself, the reminder lands ──
WH = M["whisper"]
s0, inbox = WH["said"], WH["inbox"]
chars = "".join(f'<span>{c if c != " " else "&nbsp;"}</span>' for c in TYPED)
write("whisper", scene("whisper", 3.0, f"""
    #wh-said {{ position: absolute; left: {s0[0]}px; top: {s0[1] - 3}px; width: {s0[2] + 60}px; color: #EDEDEA;
      font: 400 18px/1.5 "Inter", sans-serif; white-space: nowrap; }}
    #wh-said span {{ opacity: 0; }}
    #wh-caret {{ display: inline-block; width: 2px; height: 20px; background: #EDEDEA; vertical-align: -4px; margin-left: 1px; }}
    .key-press {{ position: absolute; border-radius: 8px; background: rgba(237,237,234,.18); opacity: 0; }}
    #wh-after {{ clip-path: inset(0 0 0 {inbox[0] - 2}px); opacity: 0; }}
    #wh-glow {{ position: absolute; border-radius: 10px; box-shadow: 0 0 0 2px rgba(237,237,234,.55); opacity: 0; }}""",
f"""    <div class="shot" id="wh-shot"><img src="assets/ui/whisper-before.png" alt="">
      <div class="shot" id="wh-after"><img src="assets/ui/whisper-after.png" alt=""></div>
      {''.join(f'<div class="key-press" id="wh-k{i}" style="left:{k[0]}px;top:{k[1]}px;width:{k[2]}px;height:{k[3]}px"></div>' for i, k in enumerate(WH["keys"]))}
      <div id="wh-said">{chars}<i id="wh-caret"></i></div>
      <div id="wh-glow" style="left:{WH['item'][0] - 8}px;top:{WH['item'][1] - 4}px;width:{WH['item'][2] + 16}px;height:{WH['item'][3] + 8}px"></div>
    </div>
    <div class="cap-band"></div>
    <div class="cap" id="wh-cap">{words("A voice inbox.")}</div>""",
f"""    // close on the voice panel while it listens, then across to the inbox as the reminder lands
    const voice = cam({json.dumps(WH["voice"])}, 2.0, 960, 430);
    const inbox = cam({json.dumps(WH["inbox"])}, 1.72, 960, 450);
    tl.set("#wh-shot", {{ transformOrigin: "0 0", ...voice }}, 0);
    tl.fromTo("#wh-shot", {{ opacity: 0, filter: "blur(10px)" }}, {{ opacity: 1, filter: "blur(0px)", duration: 0.25, ease: "power2.out" }}, 0);
    tl.to("#wh-shot", {{ ...inbox, duration: 0.45, ease: "power3.inOut" }}, 1.8);
    // ⌥ then Space, pressed on the beat   // beat-grid: video 13.5, 14.0
    [0, 1].forEach(i => {{ tl.set("#wh-k" + i, {{ opacity: 1 }}, 0.0 + 0.5 * i); tl.set("#wh-k" + i, {{ opacity: 0 }}, 0.14 + 0.5 * i); }});
    // the words as they are said, a letter at a time
    const letters = document.querySelectorAll("#wh-said span");
    letters.forEach((el, i) => tl.set(el, {{ opacity: 1 }}, {TYPE_START - 13.5} + {TYPE_END - TYPE_START} * (i + 1) / letters.length));
    for (let b = 0; b < 6; b++) tl.set("#wh-caret", {{ opacity: b % 2 ? 0 : 1 }}, 0.5 + b * 0.25);
    tl.set("#wh-caret", {{ opacity: 0 }}, 1.85);
    // the reminder drops into the inbox at video 15.5
    tl.fromTo("#wh-after", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.18, ease: "power2.out" }}, 2.15);
    tl.fromTo("#wh-glow", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.15 }}, 2.15);
    tl.to("#wh-glow", {{ opacity: 0, duration: 0.45, ease: "power2.in" }}, 2.5);
    caption(tl, "#wh-cap", 0.25);"""))

# ── 6 · MCP (16.5–18.5, local 0–2): Connect on Claude Desktop ──
MC = M["mcp"]
write("mcp", scene("mcp", 2.0, """
    #mc-shot, #mc-after { width: 1600px; height: 530px; }
    #mc-shot img, #mc-after img { height: 530px; }""",
f"""    <div class="shot" id="mc-shot"><img src="assets/ui/mcp-before-top.png" alt="">
      <div class="shot" id="mc-after" style="opacity:0"><img src="assets/ui/mcp-after-top.png" alt=""></div></div>
    {CURSOR.format(id="mc-cur")}
    <div class="cap-band"></div>
    <div class="cap" id="mc-cap">{words("Ask your own AI.")}</div>""",
f"""    const view = cam({json.dumps(MC["card"])}, 1.85, 960, 455);
    const end = cam({json.dumps(MC["card"])}, 1.92, 960, 455);
    tl.set("#mc-shot", {{ transformOrigin: "0 0", ...view }}, 0);
    tl.fromTo("#mc-shot", {{ opacity: 0, filter: "blur(10px)" }}, {{ opacity: 1, filter: "blur(0px)", duration: 0.25, ease: "power2.out" }}, 0);
    tl.to("#mc-shot", {{ ...end, duration: 2.0, ease: "none" }}, 0);
    const b = {json.dumps(MC["connect"])};
    const p = at(end, b[0] + b[2] / 2, b[1] + b[3] / 2);
    tl.fromTo("#mc-cur", {{ x: p.x - 420, y: p.y + 360, opacity: 0 }}, {{ x: p.x - 6, y: p.y - 4, opacity: 1, duration: 0.4, ease: "power3.inOut" }}, 0.05);
    // the click on the beat at video 17.0   // beat-grid: 17.0
    tl.to("#mc-cur", {{ scale: 0.82, duration: 0.06 }}, 0.47);
    tl.to("#mc-cur", {{ scale: 1, duration: 0.12 }}, 0.55);
    tl.set("#mc-after", {{ opacity: 1 }}, 0.5);
    tl.to("#mc-cur", {{ x: p.x + 60, y: p.y + 90, opacity: 0, duration: 0.5, ease: "power2.in" }}, 1.2);
    caption(tl, "#mc-cap", 0.25);"""))

# ── 7 · outro (18.5–21.5, local 0–3) ──
write("outro", scene("outro", 3.0, """
    #ou-wrap { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; }
    #ou-icon { width: 260px; height: 260px; filter: drop-shadow(0 30px 70px rgba(0,0,0,.65)); }
    #ou-name { margin-top: 34px; font: 700 132px/1 "Inter", sans-serif; letter-spacing: -0.045em; color: #EDEDEA; }
    #ou-line { margin-top: 30px; font: 500 28px "JetBrains Mono", monospace; letter-spacing: .2em; color: #A3A29C; }
    #ou-url { margin-top: 40px; font: 700 42px "Inter", sans-serif; color: #EDEDEA; padding: 16px 40px; border: 2px solid #303035; border-radius: 999px; }""",
"""    <div id="ou-wrap"><img id="ou-icon" src="assets/ui/dictum-icon.svg" alt="">
      <div id="ou-name">Dictum</div><div id="ou-line">FREE · MAC &amp; WINDOWS · OPEN SOURCE</div><div id="ou-url">getdictum.app</div></div>""",
"""    tl.fromTo("#ou-icon", { opacity: 0, scale: 0.55 }, { opacity: 1, scale: 1, duration: 0.6, ease: "back.out(1.6)" }, 0);
    tl.fromTo("#ou-name", { opacity: 0, filter: "blur(10px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.2, ease: "power4.out" }, 0.25);
    tl.fromTo("#ou-line", { opacity: 0, filter: "blur(6px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.2, ease: "power4.out" }, 0.5);
    tl.fromTo("#ou-url", { opacity: 0, filter: "blur(6px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.2, ease: "power4.out" }, 0.75);"""))
print("wrote", C, len(audio_tags), "effects on", len(lanes), "lanes")
