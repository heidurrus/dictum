"""Run the app with a deterministic stand-in for the AI model, for the suites in this folder.

Usage: DICTUM_DATA_DIR=<tmp> .venv/bin/python frontend/e2e/fake_llm_server.py [port]
torch and the speech package are stubbed (tests/conftest.py); speech recognition returns one fixed line after ~3 s.
The configs of Claude Desktop, Cursor and the rest are looked for in <data>/apps (DICTUM_MCP_APPS_DIR), never in the real
place; Codex is "not installed".
"""
import json
import os
import re
import sys
import threading
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

_data_dir = os.environ.get("DICTUM_DATA_DIR")
import tests.conftest  # noqa: E402,F401  stubs torch and the speech package (it also points the data dir at a temp folder)
if _data_dir:
    os.environ["DICTUM_DATA_DIR"] = _data_dir                  # keep the folder the caller chose
os.environ["DICTUM_MCP_APPS_DIR"] = os.path.join(os.environ["DICTUM_DATA_DIR"], "apps")
for _app in ("claude", "cursor", "vscode"):
    os.makedirs(os.path.join(os.environ["DICTUM_MCP_APPS_DIR"], _app), exist_ok=True)

import app as app_module  # noqa: E402
from core import usage as usage_mod  # noqa: E402


app_module.settings.secret = lambda name: "fake-key"

# Recaps (5.0 C3): the style comes from its skill, the reply says how many transcript lines it was sent;
# every prompt is kept so a suite can check that an update sent only the new lines (GET /__fake/recaps).
RECAPS = []


def fake_recap_generate(prefs, api_key):
    def generate(system, user, on_delta):
        if SITE["on"]:
            return site_recap(system, user, on_delta)
        style = ("actions" if "list the outcomes" in system else "bullets" if "point-by-point" in system else "brief")
        incremental = "updating an existing recap" in system
        lines = len(re.findall(r"^(?:\[[^\]]*\] )?\[\d{1,2}:\d{2}", user, flags=re.M))
        RECAPS.append({"style": style, "incremental": incremental, "length": len(user), "lines": lines})
        text = f"## {style}\n- recap {style}: {lines} lines" + (" (updated)" if incremental else "")
        on_delta(text)
        # Counted like a real call (Settings → stats, e2e/settings.mjs): about four characters a token.
        usage_mod.record("llm_local" if prefs and prefs.get("llm_provider") != "claude" else "llm_cloud",
                         len(system + user) // 4, len(text) // 4)
        return text
    return generate


app_module._recap_generate = fake_recap_generate
app_module.app.add_url_rule("/__fake/recaps", "fake_recaps", lambda: app_module.jsonify(RECAPS))

def fake_transcribe(job_id, audio_path, model_name, diarize, device):
    for pct in (20, 40, 60, 80):
        for _ in range(5):
            app_module.set_progress(job_id, pct, "Transcribing…")          # a cancelled job stops here
            time.sleep(0.15)
    return {"text": "[00:00.00 - 00:03.00] Нужна выгрузка отчёта в Excel",
            "segments": [{"start": 0.0, "end": 3.0, "text": "Нужна выгрузка отчёта в Excel"}]}


app_module._transcribe = fake_transcribe
app_module._wait_for_speech_model = lambda *a, **k: None       # nothing to fetch: recognition is the fake above

# Live session (5.0 C4.1, e2e/session.mjs): FAKE_RECORDER=1 makes this a desktop window with a fake microphone and
# system audio (a steady tone, written by the real recorder into the meeting's folder) and a fake live pass that
# appends three scripted provisional lines 1 s apart. Stop runs the real stop route; the final transcription is
# fake_transcribe above, once per channel, and replaces the provisional lines.
LIVE_SCRIPT = [("BA", "Давайте начнём с заявок дилеров"), ("OTHER", "Заявки дублируются почти каждый день"),
               ("BA", "Проверяем дубли по VIN и телефону")]


def _tone(value):
    def source(stop):
        import numpy as np
        chunk = 1600                                  # 0.1 s at 16 kHz, delivered in real time
        while not stop.is_set():
            yield np.full(chunk, value, dtype=np.int16)
            time.sleep(chunk / 16000)
    return source


class FakeLive:
    def __init__(self, source_id):
        self.source_id, self.state, self._stop = source_id, "on", threading.Event()
        self._lock = threading.Lock()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        for i, (speaker, text) in enumerate(LIVE_SCRIPT):
            if self._stop.wait(1.0):
                return
            with self._lock:
                if self._stop.is_set():
                    return
                app_module.library.append_provisional_segments(self.source_id, [
                    {"speaker": speaker, "start": 2.0 * i, "end": 2.0 * i + 1.5, "text": text}])

    def turn_off(self, reason):
        self.state = "off"

    def stop(self, join_timeout=2.0):
        with self._lock:
            self._stop.set()


if os.getenv("FAKE_RECORDER"):
    app_module.IS_DESKTOP = True
    app_module.microphone_access = lambda: (True, None)
    app_module._mic_source = lambda idx: _tone(1000)
    app_module._system_source = lambda: _tone(2000)
    app_module._start_live = lambda source, folder, opts, recorder: FakeLive(source["id"])
    app_module.app.view_functions["api_audio_devices"] = lambda: app_module.jsonify([{"index": 0, "name": "Fake microphone"}])

# Шепнуть (5.0 C7, e2e/whisper.mjs): with FAKE_RECORDER=1 the whisper capture records the fake microphone through the
# real recorder into <data>/whispers/<id>/mic.wav, the live words are scripted (one word every 150 ms) and the capture
# stops by itself after the script, as after two seconds of silence; the final pass returns the scripted sentence and
# the parse finds one reminder for tomorrow 10:00 and one task.
WHISPER_SAID = {
    "ru": "Напомни завтра в десять позвонить Ирине насчёт истории заявки и ещё надо отправить Олегу регламент",
    "en": "Remind me tomorrow at ten to call Irina about the request history and also send Oleg the policy",
}
WHISPER_ITEMS = {
    "ru": [("remind", "Позвонить Ирине насчёт истории заявки", "завтра в десять позвонить Ирине насчёт истории заявки"),
           ("task", "Отправить Олегу регламент", "отправить Олегу регламент")],
    "en": [("remind", "Call Irina about the request history", "tomorrow at ten call Irina about the request history"),
           ("task", "Send Oleg the policy", "send Oleg the policy")],
}
NOTIFIED = []


class FakeWhisperWords:
    def __init__(self, capture, words):
        self.capture, self._stop = capture, threading.Event()
        threading.Thread(target=self._run, args=(words,), daemon=True).start()

    def _run(self, words):
        for w in words:
            if self._stop.wait(0.15):
                return
            self.capture.words.append_provisional_segments(self.capture.id, [{"text": w}])
        if not self._stop.wait(0.6):
            self.capture._auto("silence")

    def stop(self, join_timeout=2.0):
        self._stop.set()


def fake_whisper_capture(mic, opts):
    from core import whisper as whisper_mod

    class Capture(whisper_mod.Capture):
        def start(self):
            super().start()
            self.live = FakeWhisperWords(self, WHISPER_SAID[app_module._whisper.get("lang") or "ru"].split())
            return self
    return Capture(mic)


def fake_whisper_complete(prefs, api_key):
    def complete(system, user, schema):
        lang = "ru" if "interface language: Russian" in user else "en"
        now = re.search(r"^now: (\d{4}-\d{2}-\d{2})", user, flags=re.M).group(1)
        import datetime
        tomorrow = (datetime.date.fromisoformat(now) + datetime.timedelta(days=1)).isoformat()
        return {"items": [{"kind": kind, "title": title, "text": text,
                           "due": f"{tomorrow}T10:00" if kind == "remind" else None, "project_hint": None}
                          for kind, title, text in WHISPER_ITEMS[lang]]}
    return complete


app_module._whisper_complete = fake_whisper_complete
app_module.notify = lambda title, text: NOTIFIED.append({"title": title, "text": text}) or True
app_module.app.add_url_rule("/__fake/notified", "fake_notified", lambda: app_module.jsonify(NOTIFIED))
if os.getenv("FAKE_RECORDER"):
    app_module._new_whisper_capture = fake_whisper_capture
    app_module._whisper_final_text = lambda path, opts: WHISPER_SAID[app_module._whisper.get("lang") or "ru"]

# Pretend to be another machine for screenshots: FAKE_GPU="none" or a size in GB.
if os.getenv("FAKE_GPU"):
    fake = {} if os.environ["FAKE_GPU"] == "none" else {"name": "NVIDIA GeForce RTX 2060", "backend": "Vulkan0",
                                                        "memory": int(float(os.environ["FAKE_GPU"]) * 1024 ** 3)}
    app_module.local_llm.gpu_info = lambda refresh=False: fake

if app_module.local_llm.engine_asset() is None:                # a Linux box has no engine build; show the model cards anyway
    app_module.local_llm.engine_asset = lambda: {"name": "fake"}

# First run (5.0 C8, e2e/onboarding.mjs). Every suite starts from a fresh data dir, so the onboarding is marked done
# before serving, except with ONBOARDING=1. Permissions read "undetermined" until requested, then "granted"; nothing
# opens System Settings. A model download completes in 2 s, leaves empty files under the model's names and nothing is fetched. Discovery looks only in a temp folder:
# empty, or with ONBOARDING=1 two files (a call recording and a document), shown at /__fake/discover-root.
import tempfile  # noqa: E402

from core import permissions as permissions_mod  # noqa: E402
from core.setup_plan import StateFile  # noqa: E402

FAKE_PERMS = {w: "undetermined" for w in permissions_mod.WHICH}
permissions_mod.read = lambda state, **k: dict(FAKE_PERMS)
permissions_mod.request = lambda which, state, *a, **k: FAKE_PERMS.__setitem__(which, "granted")
app_module.app.view_functions["api_permissions_open_settings"] = lambda which: app_module.jsonify({"ok": True})


class FakeDownload:
    """The shape of asr_models.Downloader / local_llm.Installer status, finishing 2 s after start."""

    def __init__(self, idle=None, on_done=lambda model_id: None):
        self.state, self._idle, self._on_done = None, idle, on_done

    def status(self):
        return dict(self.state) if self.state else (dict(self._idle) if self._idle else None)

    def busy(self):
        return bool(self.state and self.state["status"] in ("downloading", "verifying"))

    def start(self, model_id):
        total = 100 * 1024 ** 2
        self.state = {"model": model_id, "status": "downloading", "done": 0, "total": total, "error": None}

        def run():
            for i in range(1, 11):
                time.sleep(0.2)
                if i == 10:
                    self._on_done(model_id)
                self.state = {**self.state, "done": total * i // 10, "status": "done" if i == 10 else "downloading"}
        threading.Thread(target=run, daemon=True).start()
        return self.status()

    def cancel(self):
        if self.busy():
            self.state = {**self.state, "status": "cancelled"}


GIGAAM = app_module.models_dir("gigaam")
app_module.asr_downloads = FakeDownload(on_done=lambda model_id: tests.conftest.install_models(model_id, root=GIGAAM))
app_module.local_llm.installer = FakeDownload(idle={"status": "idle"})

DISCOVER_ROOT = tempfile.mkdtemp(prefix="dictum-discover-")
os.environ["DICTUM_DISCOVER_ROOTS"] = DISCOVER_ROOT
if os.getenv("ONBOARDING"):
    import wave
    with wave.open(os.path.join(DISCOVER_ROOT, "Звонок с дилером.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000)
    with open(os.path.join(DISCOVER_ROOT, "Регламент обработки заявок.md"), "w", encoding="utf-8") as f:
        f.write("# Регламент обработки заявок\n\nОтвет дилеру даётся не позднее двух часов.\n")
else:
    StateFile().set("onboarding:v5", True)
app_module.app.add_url_rule("/__fake/discover-root", "fake_discover_root", lambda: app_module.jsonify({"root": DISCOVER_ROOT}))


def fake_reset_onboarding():
    """The next language's run of onboarding.mjs starts over: a fresh install's state and permissions."""
    FAKE_PERMS.update({w: "undetermined" for w in permissions_mod.WHICH})
    state = StateFile()
    state.set("onboarding:v5", False)
    state.set("onboarding:v5:step", 1)
    return app_module.jsonify({"ok": True})


app_module.app.add_url_rule("/__fake/reset-onboarding", "fake_reset_onboarding", fake_reset_onboarding, methods=["POST"])

# Site screenshots (e2e/site_shots.mjs): POST /__fake/site switches the recaps to realistic English ones.
SITE = {"on": False}
SITE_RECAPS = [
    ("balcony",
     "## Key points\n- The launch moves to **14 March**: the venue confirmed the date [Priya, 00:21]\n"
     "- Catering stays at 60 people, the balcony is for drinks only [Tom, 01:12]\n"
     "- The speaker wants her talk filmed; Tom knows a crew [Priya, 01:29]\n\n"
     "## Open questions\n- Who signs off the printed programme?\n\n"
     "## Risks\n- The estimate from the film crew is not in yet [Tom, 01:46]"),
    ("printer",
     "## Key points\n- The printer needs the final files **ten days** before the event [Lena, 00:21]\n"
     "- Matte paper, 120 copies; a second run takes three days [Lena, 00:38]\n\n"
     "## Open questions\n- Does the programme need a version in Spanish?"),
]


def site_recap(system, user, on_delta):
    text = next((r for key, r in SITE_RECAPS if key in user), SITE_RECAPS[0][1])
    for i in range(0, len(text), 60):
        on_delta(text[i:i + 60])
    usage_mod.record("llm_local", len(system + user) // 4, len(text) // 4)
    return text


def fake_site():
    SITE["on"] = bool((app_module.request.get_json(silent=True) or {}).get("on", True))
    llm = app_module.local_llm
    llm.total_ram_bytes = lambda: 24 * 1024 ** 3
    llm.machine_info = lambda: {"os": "darwin", "ram": 24 * 1024 ** 3, "chip": "Apple M4 Pro"}
    llm.gpu_info = lambda refresh=False: {"name": "Apple Silicon", "memory": 18 * 1024 ** 3, "backend": "unified"}
    tests.conftest.install_models("v4_rnnt", root=GIGAAM)
    return app_module.jsonify(SITE)


app_module.app.add_url_rule("/__fake/site", "fake_site", fake_site, methods=["POST"])


# What the robot on the screen is told (6.2, e2e/overlay.mjs plays the part of the macOS panel).
app_module.app.add_url_rule("/__fake/overlay", "fake_overlay", lambda: app_module.jsonify(app_module.overlay_state()))
app_module.app.add_url_rule("/__fake/overlay/forget", "fake_overlay_forget",
                            lambda: app_module.jsonify(app_module.overlay_forget()), methods=["POST"])


if __name__ == "__main__":
    app_module.start_background()               # the reminder check, as the launcher starts it
    app_module.app.run(host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 5098, threaded=True)
