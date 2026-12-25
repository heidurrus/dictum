"""Seeds a throwaway DICTUM_DATA_DIR with the site's fictional sample meeting (Tom and You, the spring launch).
Run from the repo root: DICTUM_DATA_DIR=<tmp> .venv/bin/python brag-output/work/seed.py"""
import json
import os
import sys
import time
import wave

import numpy as np

sys.path.insert(0, os.getcwd())
from core.store import Store  # noqa: E402

s = Store()
pid = s.current_project()["id"]
s.update_project(pid, name="Spring launch", language="en")

LINES = [  # (speaker, start, text): the sample call from getdictum.app
    ("SPEAKER_00", 0, "Quick update. The venue confirmed the fourteenth of March, so the launch moves there."),
    ("BA", 5, "Great. Does that change catering?"),
    ("SPEAKER_00", 11, "Catering stays at sixty people. The balcony is drinks only."),
    ("BA", 16, "Fine. The speaker asked if her talk can be filmed. Do we know a crew?"),
    ("SPEAKER_00", 23, "I do, the one from the autumn event. I'll ask them for an estimate by Friday."),
    ("BA", 29, "Perfect. Last thing: who signs off the printed programme?"),
    ("SPEAKER_00", 35, "Not sure. Let's ask Marta on Thursday."),
    ("BA", 39, "Okay. I'll send the recap."),
]
END = 42.0


def wav(path, seconds):
    rng = np.random.default_rng(7)
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes((rng.standard_normal(int(16000 * seconds)) * 200).astype(np.int16).tobytes())


now = time.time()
for title, lines in (("Venue walkthrough", 3), ("Call with the print shop", 4)):
    src = s.create_source(pid, "recording", title, status="processing")
    s.save_transcript(src["id"], {"segments": [{"speaker": "BA" if i % 2 else "SPEAKER_00", "start": i * 6.0, "end": i * 6.0 + 5,
                                                "text": "Placeholder line."} for i in range(lines)]})

src = s.create_source(pid, "recording", "Spring launch · planning", status="processing")
segs = [{"speaker": who, "start": float(at), "end": float(LINES[i + 1][1] if i + 1 < len(LINES) else END) - 0.4, "text": text}
        for i, (who, at, text) in enumerate(LINES)]
s.save_transcript(src["id"], {"segments": segs, "diarized": True, "channels": True})
s.rename_speaker(src["id"], "SPEAKER_00", "Tom")
wav(os.path.join(s.source_dir(src), "mixed.wav"), END)
s.update_source(src["id"], audio_file="mixed.wav", duration=END)
s.add_summary(src["id"], "local", "gemma-4-12b",
              "## Decisions\n- The launch moves to **14 March** [Tom, 00:00]\n- Catering stays at 60; the balcony is drinks only [Tom, 00:11]\n"
              "- A film crew is being priced [Tom, 00:23]\n\n## Open\n- Who signs off the printed programme [You, 00:29]\n",
              style="brief", through_idx=len(LINES) - 1)
s.add_summary(src["id"], "local", "gemma-4-12b",
              "- Tom: film crew estimate by Friday [Tom, 00:23]\n- Ask Marta on Thursday about the printed programme [Tom, 00:35]\n"
              "- You: send the recap [You, 00:39]\n",
              style="actions", through_idx=len(LINES) - 1)
s.update_notes(src["id"], lambda _: "- Venue confirmed: **14 March**\n- Ask Marta about the programme\n")

friday = time.localtime(now + ((4 - time.localtime(now).tm_wday) % 7 or 7) * 86400)
due = time.mktime((friday.tm_year, friday.tm_mon, friday.tm_mday, 10, 0, 0, 0, 0, -1))
s.add_whispers([{"kind": "idea", "title": "Wall of photos from the last five launches", "text": "a wall of photos", "project_id": pid},
                {"kind": "task", "title": "Draft the welcome speech", "text": "draft the welcome speech", "project_id": pid}], "seed")
s.add_whispers([{"kind": "remind", "title": "Send Anna the photos", "text": "send Anna the photos", "due_at": due, "project_id": pid}],
               "Remind me on Friday at ten to send Anna the photos")
print(json.dumps({"meeting": src["id"]}))
