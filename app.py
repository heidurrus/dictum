import datetime
import difflib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import warnings

# Suppress pyannote's torchcodec warning — we pass waveform dicts so it's never used
warnings.filterwarnings("ignore", message=".*torchcodec.*")

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")   # an operation the Apple GPU lacks runs on the CPU

import torch
import gigaam
from gigaam.preprocess import load_audio, SAMPLE_RATE
from core import asr_models, longform
from flask import Flask, request, jsonify, send_file, send_from_directory

from core.ffmpeg import ensure_ffmpeg_on_path
from core import audio_devices, live as live_mod, macos_audio, mcp_connect, settings
from core.summarize import SummaryError
from core import notes as meeting_notes, summarize as summarize_mod
from core import whisper as whisper_mod
from core import hotkeys as hotkeys_mod, overlay as overlay_mod
from core import discover, permissions, skills
from core import local_llm, paths as paths_mod, usage as usage_mod
from core.llm import for_project, language_rule, model_name
from core.jobs import JobCancelled, JobStore, SerialQueue
from core.paths import make_job_log, models_dir, recordings_dir, use_app_model_cache
from core.macos_permissions import microphone_access
from core.realtime import realtime
from core.recorder import (SAMPLE_RATE as REC_SAMPLE_RATE, DualChannelRecorder, mix_wavs, wav_level, wav_peak)
from core.security import install_local_only_guard
from core.setup_plan import StateFile
from core.store import Store, StoreError
from core.emails import EMAIL_EXTENSIONS, parse_email_file
from core.transcripts import (MAX_BYTES as MAX_TRANSCRIPT_BYTES, TranscriptError,
                              is_transcript_file, parse_transcript)

settings.load_env()
use_app_model_cache()

hf_token = os.getenv("HF_TOKEN")
if hf_token:
    os.environ["HF_TOKEN"] = hf_token


app = Flask(__name__, static_folder="static")
install_local_only_guard(app)
local_llm.cleanup_stale()          # a model server left over from a crash would hold gigabytes of memory

CUDA_AVAILABLE = torch.cuda.is_available()
GPU_NAME = torch.cuda.get_device_name(0) if CUDA_AVAILABLE else None
MPS_AVAILABLE = torch.backends.mps.is_available() if hasattr(torch.backends, "mps") else False

# System ffmpeg if present, else the one setup installs (imageio-ffmpeg), exposed on
# PATH because the speech package's load_audio calls a bare "ffmpeg"
FFMPEG_EXE = ensure_ffmpeg_on_path()
FFMPEG_AVAILABLE = FFMPEG_EXE is not None

_models = {}
_model_lock = threading.Lock()

_diarization_pipeline = None
_diarization_lock = threading.Lock()

jobs = JobStore()
job_log = make_job_log()                 # tracebacks of failed jobs: <app data>/logs/jobs.log
paths_mod.install_app_log()              # warnings and errors of every module: <app data>/logs/dictum.log
library = Store()  # projects, sources, transcripts, summaries (spec increment 1)
library.reset_stale_processing()      # jobs do not survive a restart; let those sources be transcribed again
library.recover_interrupted_recordings()   # a recording cut off by a quit or crash: its WAVs stay, offer Расшифровать


def _usage_sink(kind, tokens_in, tokens_out, seconds, project_id, bytes_out=None):
    """Settings → stats (5.0 C9): every model call, embedding batch and transcription, against the current project."""
    if project_id is None:
        try:
            project_id = library.current_project()["id"]
        except Exception:
            project_id = None
    library.add_usage(kind, tokens_in, tokens_out, seconds, project_id, bytes_out=bytes_out)


usage_mod.set_sink(_usage_sink)
transcription_queue = SerialQueue()  # one transcription at a time (spec D-12)

_recorder = None
_recorder_lock = threading.Lock()
_active_tap = None  # macOS system-audio tap while recording
# The meeting being recorded and the helpers around it: live transcript (5.0 C4.1) and
# the silence watch (C4.3); the start request's transcription options and UI language (auto-stop uses them), and
# why the last recording stopped when it was not the Stop button.
_session = {"source_id": None, "live": None, "silence": None, "opts": None, "lang": "ru",
            "stopped": None, "finishing": False}
IS_DESKTOP = False

# Formats that need ffmpeg conversion to WAV before the speech model can read them
NEEDS_CONVERSION = {".webm", ".ogg", ".opus", ".mp4", ".m4a", ".weba"}
# Everything ffmpeg and the speech model can read that people actually upload; anything else gets a
# clear message instead of an ffmpeg error (the desktop file picker allows all files).
AUDIO_VIDEO_EXTENSIONS = {".wav", ".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac", ".wma", ".webm",
                          ".weba", ".mp4", ".m4v", ".mov", ".mkv", ".avi", ".aiff", ".aif", ".amr", ".3gp"}


def convert_to_wav(input_path):
    if not FFMPEG_AVAILABLE:
        raise RuntimeError("ffmpeg is missing. Restart the app to let setup reinstall it.")
    wav_path = input_path + ".wav"
    subprocess.run(
        [FFMPEG_EXE, "-y", "-i", input_path, "-ar", "16000", "-ac", "1", wav_path],
        check=True,
        capture_output=True,
    )
    return wav_path


def get_model(name, device):
    """The speech model on a device ("cpu" | "mps" | "cuda"), loaded once. After the Apple GPU failed, the CPU."""
    if device == "mps" and longform.gpu_failed:
        device = "cpu"
    # On CUDA the encoder runs in half precision, so that copy is kept apart from the 32-bit one.
    key = (name, device == "cuda")
    with _model_lock:
        if key not in _models:
            _models[key] = gigaam.load_model(name, device=device, download_root=models_dir("gigaam"))
        return _models[key].to(device)


def _install_diarization(log):
    """Speaker separation's package is large and optional: it is installed the first time someone asks for it."""
    import importlib
    import importlib.util
    if importlib.util.find_spec("pyannote") is not None and importlib.util.find_spec("pyannote.audio") is not None:
        return
    from core.setup_plan import DIARIZATION_SPEC, PipInstaller, dist_version
    # The torch the speech model already runs on stays: a newer one swapped in under the running app breaks its next import.
    held = [f"{name}=={version}" for name in ("torch", "torchaudio") if (version := dist_version(name))]
    PipInstaller().install([DIARIZATION_SPEC, *held], log)
    importlib.invalidate_caches()


def get_diarization_pipeline(device):
    global _diarization_pipeline
    with _diarization_lock:
        if _diarization_pipeline is None:
            if not hf_token:
                raise RuntimeError("Add a Hugging Face token in Settings to tell speakers apart.")
            _install_diarization(job_log.info)
            from pyannote.audio import Pipeline
            _diarization_pipeline = Pipeline.from_pretrained(
                "pyannote/speaker-diarization-3.1",
                token=hf_token,
            )
        return _diarization_pipeline.to(torch.device(device))


def set_progress(job_id, pct, msg):
    jobs.set_progress(job_id, pct, msg)


def transcribe_with_diarization(job_id, model, audio_path, device):
    set_progress(job_id, 15, "Loading diarization pipeline…")
    pipeline = get_diarization_pipeline(device)

    set_progress(job_id, 25, "Loading audio…")
    audio = load_audio(audio_path)  # (time,) at 16kHz

    # Pass as waveform dict — pyannote uses it directly, bypassing file I/O and
    # the torchcodec dependency which is broken on Windows without full-shared FFmpeg DLLs.
    waveform_dict = {
        "waveform": audio.unsqueeze(0).float().cpu(),  # (1, time)
        "sample_rate": SAMPLE_RATE,
    }

    set_progress(job_id, 30, "Running speaker diarization…")
    diarization_output = pipeline(waveform_dict)
    # pyannote 4.x returns DiarizeOutput; exclusive variant has no overlapping turns
    annotation = diarization_output.exclusive_speaker_diarization

    chunks, boundaries, speakers = [], [], []
    for segment, _, speaker in annotation.itertracks(yield_label=True):
        start_sample = int(segment.start * SAMPLE_RATE)
        end_sample = int(segment.end * SAMPLE_RATE)
        chunk = audio[start_sample:end_sample]
        if chunk.shape[0] < 400:  # skip chunks shorter than ~25ms
            continue
        for start, piece in longform.split_long(chunk):      # a long monologue is more than the model takes at once
            chunks.append(piece)
            boundaries.append((segment.start + start, segment.start + start + len(piece) / SAMPLE_RATE))
            speakers.append(speaker)

    if not chunks:
        return []

    set_progress(job_id, 55, f"Transcribing {len(chunks)} segments…")
    texts = longform.transcribe_chunks(model, chunks, progress=lambda done, n: set_progress(
        job_id, 55 + int(40 * done / max(n, 1)), f"Transcribing segments… {done}/{n}"))
    return [{"speaker": speakers[i], "start": round(boundaries[i][0], 3), "end": round(boundaries[i][1], 3), "text": text}
            for i, text in enumerate(texts)]


def transcribe_file(model, audio_path, job_id=None):
    """[{start, end, text}] of a recording of any length."""
    def progress(done, total):
        if job_id:
            set_progress(job_id, 20 + int(75 * done / max(total, 1)), f"Transcribing segments… {done}/{total}")
    return longform.transcribe_file(model, audio_path, asr_models.vad_path(models_dir("gigaam")), progress=progress)


def _wait_for_speech_model(job_id, model_name, poll=1.0):
    """The model must be on disk: a download in progress (first run, Settings → Модели) holds the queue, and a model that
    is missing is fetched first, with its progress shown."""
    if not _asr_installed(model_name) and not asr_downloads.busy():
        asr_downloads.start(model_name)
    while asr_downloads.busy():
        set_progress(job_id, 0, "Waiting for the speech model download…")
        time.sleep(poll)
    if not _asr_installed(model_name):
        raise RuntimeError((asr_downloads.status() or {}).get("error") or "The speech model is not downloaded.")


def run_job(job_id, audio_path, model_name, diarize, device, source_id, channels=None):
    """Queue and run one transcription of a saved source; the result is stored in the library."""
    def on_wait(ahead):
        set_progress(job_id, 0, f"Queued — waiting for {ahead} job(s) to finish…")

    def work():
        _wait_for_speech_model(job_id, model_name)
        if channels:
            return _transcribe_channels(job_id, *channels, model_name, diarize, device)
        return _transcribe(job_id, audio_path, model_name, diarize, device)

    result, error = None, None
    try:
        result = transcription_queue.run(job_id, work, on_wait=on_wait)
    except JobCancelled:
        if jobs.stopping(job_id):       # Cancel pressed; otherwise a newer request for the source owns it now
            library.stop_processing(source_id)
        jobs.cancel(job_id)
        return
    except Exception as e:
        error = e
        job_log.exception("Transcription job %s failed", job_id)
    try:
        if error is not None:
            library.fail_source(source_id, error)
        else:
            library.save_transcript(source_id, result, asr_model=model_name)
            result = {**result, "source_id": source_id}
    except Exception as e:  # never lose the job result because saving failed
        error = error or e
    # Report completion only after cleanup and saving, so "done" means it's all in place.
    if error is not None:
        jobs.fail(job_id, error)
    else:
        jobs.finish(job_id, result)
    _overlay_news.update(mode="error" if error is not None else "done", source_id=source_id)


# Recordings keep the microphone (the user, label "BA" in the data) and system audio (everyone else)
# apart, so the user never needs diarization (spec D-11, FR-SRC-01 AC6).
BA_LABEL, OTHER_LABEL = "BA", "OTHER"


def _channel_segments(job_id, path, model_name, diarize, device, label):
    segments = _transcribe(job_id, path, model_name, diarize, device)["segments"]
    return [{**s, "speaker": s.get("speaker") if diarize and s.get("speaker") else label}
            for s in segments if s["text"].strip()]


ECHO_SLACK = 1.0          # seconds: the two channels' line times differ a little
ECHO_RATIO = 0.8


def _words(text):
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def _covered(a, b):
    """Every word of line a is in line b: the same text, or a (three words or more) inside a longer b."""
    a, b = _words(a["text"]), _words(b["text"])
    if not a or not b:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() > ECHO_RATIO or (len(a.split()) >= 3 and a in b)


def _overlap(a, b):
    if a["start"] is None or b["start"] is None:
        return False
    return a["start"] <= (b["end"] or b["start"]) + ECHO_SLACK and b["start"] <= (a["end"] or a["start"]) + ECHO_SLACK


def drop_echo(mine, theirs, level):
    """Both channels without the copies of one speech: the other side coming out of the speakers into the microphone,
    or the user's own voice coming back in the call's audio. Of two lines said at the same time with the same words, the
    one in the channel where it is quieter goes, when the louder one has all its words. level(line, mic) -> dBFS."""
    gone = set()
    for m in mine:
        for o in theirs:
            if id(o) in gone or not _overlap(m, o):
                continue
            mic_louder = level(m, True) >= level(o, False)
            quiet, loud = (o, m) if mic_louder else (m, o)
            if _covered(quiet, loud):
                gone.add(id(quiet))
                if quiet is m:
                    break
    return [s for s in mine if id(s) not in gone], [s for s in theirs if id(s) not in gone]


def _transcribe_channels(job_id, mic_path, sys_path, model_name, diarize, device):
    """Transcribe each recorded channel on its own and merge them in time order.

    Mic segments are the user; system-audio segments are diarized when asked (the
    remote participants), otherwise labelled OTHER. A silent channel is skipped. A line both channels heard
    stays once, in the channel it is louder in (drop_echo).
    """
    mine, theirs = [], []
    if mic_path and os.path.exists(mic_path) and wav_peak(mic_path) > 0:
        set_progress(job_id, 1, "Transcribing your microphone…")
        mine = _channel_segments(job_id, mic_path, model_name, False, device, BA_LABEL)
    if sys_path and os.path.exists(sys_path) and wav_peak(sys_path) > 0:
        set_progress(job_id, 50, "Transcribing the other side of the call…")
        theirs = _channel_segments(job_id, sys_path, model_name, diarize, device, OTHER_LABEL)
    if mine and theirs:
        mine, theirs = drop_echo(mine, theirs, lambda s, mic: wav_level(mic_path if mic else sys_path, s["start"], s["end"] or s["start"]))
    segments = mine + theirs
    segments.sort(key=lambda s: (s["start"] is None, s["start"] or 0.0))
    return {"text": _as_text(segments), "segments": segments, "diarized": True, "channels": True}


def _as_text(segments):
    return "\n".join((f"[{s['speaker']}] " if s.get("speaker") else "")
                     + f"[{gigaam.format_time(s['start'] or 0)} - {gigaam.format_time(s['end'] or 0)}] {s['text']}"
                     for s in segments)


def _transcribe(job_id, audio_path, model_name, diarize, device):
    """One audio file → {text, segments, diarized}."""
    set_progress(job_id, 5, f"Loading model on {device.upper()}…")
    model = get_model(model_name, device)
    if diarize:
        set_progress(job_id, 10, "Starting diarization…")
        segments = transcribe_with_diarization(job_id, model, audio_path, device)
    else:
        set_progress(job_id, 10, "Transcribing…")
        segments = transcribe_file(model, audio_path, job_id)
    return {"text": _as_text(segments), "segments": segments, "diarized": bool(diarize)}


@app.route("/")
def index():
    """The app's page (frontend/, built into static/app)."""
    return send_from_directory(os.path.join(app.static_folder, "app"), "index.html")


asr_downloads = asr_models.Downloader(models_dir("gigaam"))


@app.route("/api/asr/models")
def api_asr_models():
    return jsonify({"models": asr_models.list_models(models_dir("gigaam"), asr_downloads), "download": asr_downloads.status(),
                    "langs": _asr_langs()})


def _asr_langs():
    """Meeting language → the speech model it is transcribed with."""
    return {lang: settings.asr_model_for(lang) for lang in asr_models.FOR_LANG}


@app.route("/api/asr/models/<model_id>/download", methods=["POST"])
def api_asr_download(model_id):
    try:
        asr_downloads.start(model_id)
    except asr_models.AsrModelError as e:
        return jsonify({"error": str(e)}), 400
    return api_asr_models()


@app.route("/api/asr/download/cancel", methods=["POST"])
def api_asr_cancel():
    asr_downloads.cancel()
    return api_asr_models()


@app.route("/api/asr/models/<model_id>", methods=["DELETE"])
def api_asr_delete(model_id):
    try:
        asr_models.delete_model(model_id, models_dir("gigaam"))
    except asr_models.AsrModelError as e:
        return jsonify({"error": str(e)}), 400
    with _model_lock:
        for key in [k for k in _models if k[0] == model_id]:
            del _models[key]              # a later transcription reloads from disk (or downloads)
    return api_asr_models()


@app.route("/device-info")
def device_info():
    return jsonify({"cuda": CUDA_AVAILABLE, "gpu_name": GPU_NAME, "mps": MPS_AVAILABLE, "desktop": IS_DESKTOP})


def _refresh_mics_if_idle():
    """Re-read the audio devices (5.0.5: AirPods, an iPhone microphone or Teams change the list while Dictum runs, and
    a stale index opens a device macOS no longer has) unless a meeting or a whisper is recording: a refresh would cut
    their streams."""
    with _recorder_lock:
        busy = (_recorder is not None and _recorder.recording) or _whisper_listening()
    if not busy:
        audio_devices.refresh()


@app.route("/audio-devices")
def api_audio_devices():
    try:
        import soundcard as sc
        _refresh_mics_if_idle()
        inputs = [{"index": i, "name": name} for i, name in audio_devices.inputs()]
        # Add system audio (loopback) option
        try:
            spk = sc.default_speaker()
            inputs.insert(0, {"index": "loopback", "name": f"System audio ({spk.name})"})
        except Exception:
            pass
        return jsonify(inputs)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


MIC_NO_AUDIO = ("the microphone delivers no audio. Check that it's connected and, on macOS, allowed in "
                "System Settings → Privacy & Security → Microphone")
SYS_SILENT = ("system audio was silent the whole time. If the call's audio was playing, allow "
              "Dictum in System Settings → Privacy & Security → Screen & System Audio Recording")


def _mic_source(device_index):
    def source(stop):
        import sounddevice as sd
        with sd.InputStream(device=device_index, samplerate=REC_SAMPLE_RATE, channels=1, dtype="int16") as s:
            while not stop.is_set():
                chunk, _ = s.read(1024)
                yield chunk[:, 0].copy()
    # Never block the recorder; fail with a reason if the mic stays silent (e.g. no permission).
    return realtime(source, REC_SAMPLE_RATE, no_audio_error=MIC_NO_AUDIO)


def system_audio_support():
    """(supported, reason) for desktop-mode system-audio capture, without opening anything."""
    if sys.platform == "darwin":
        return macos_audio.support()
    return True, None


def _system_source():
    """A recorder source for system audio, or a string saying why it's unavailable.

    macOS: Core Audio process tap (spec FR-PLAT-02), opened here, before the mic
    stream starts, because it makes PortAudio re-scan devices. Windows/Linux:
    soundcard loopback (WASAPI / PulseAudio).
    """
    if sys.platform == "darwin":
        ok, reason = macos_audio.support()
        if not ok:
            return reason
        try:
            tap = macos_audio.SystemAudioTap().open()
        except Exception as e:
            return f"system audio unavailable: {e}"
        _remember_permission("system_audio")
        # The tap delivers nothing while nothing plays: fill that with silence so the
        # system channel stays in step with the mic, and Stop never waits on it.
        wrapped = realtime(tap, REC_SAMPLE_RATE, fill_silence=True)
        wrapped.close = tap.close
        return wrapped

    def source(stop):
        import numpy as np
        import soundcard as sc
        spk = sc.default_speaker()
        lb = sc.get_microphone(id=str(spk.name), include_loopback=True)
        with lb.recorder(samplerate=REC_SAMPLE_RATE, channels=1, blocksize=1024) as rec:
            while not stop.is_set():
                chunk = rec.record(numframes=1024)[:, 0]
                yield (np.clip(chunk, -1.0, 1.0) * 32767).astype("int16")
    return realtime(source, REC_SAMPLE_RATE, fill_silence=True)


def _close_active_tap():
    global _active_tap
    if _active_tap is not None:
        try:
            _active_tap.close()
        finally:
            _active_tap = None


def _asr_installed(model_name):
    return model_name in asr_models.BY_ID and asr_models.installed(model_name, models_dir("gigaam"))


def _start_live(source, folder, opts, recorder):
    """The live transcriber for this recording, or None when live mode is off from the start (setting off,
    no speech model installed). It only ever reads the channel files; see core/live.py."""
    if not settings.load_settings().get("live_transcription", True):
        return None
    if not opts or not _asr_installed(opts["model_name"]):
        return None
    asr = lambda: live_mod.SpeechAsr(get_model, opts["model_name"], opts["device"])  # noqa: E731  loaded in its thread
    return live_mod.LiveTranscriber(source["id"], folder, asr, store=library, pauses=recorder.pauses,
                                    labels={"mic": BA_LABEL, "sys": OTHER_LABEL}).start()


def _start_silence_watch(source, folder, recorder):
    """Auto-stop after `silence_stop_minutes` without speech (5.0 C4.3); None when the setting is 0."""
    minutes = int(settings.load_settings().get("silence_stop_minutes", 10) or 0)
    if minutes <= 0:
        return None
    return live_mod.SilenceWatch(folder, minutes, lambda m: _auto_stop(source["id"], m), pauses=recorder.pauses).start()


AUTO_STOP_TEXT = {"ru": "Запись остановлена: тишина {n} {unit}", "en": "Recording stopped after {n} minutes of silence"}


def _minutes_ru(n):
    if n % 10 == 1 and n % 100 != 11:
        return "минута"
    return "минуты" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "минут"


def _auto_stop(source_id, minutes):
    """The silence watch's call: stop exactly as the Stop button does (finalise, start the transcription with the
    options the recording started with), then tell the user with a system notification."""
    with _recorder_lock:
        if _session["source_id"] != source_id:
            return None
        opts, lang = _session.get("opts"), _session.get("lang") or "ru"
    try:
        out, code = _finish_recording(opts, expect_source=source_id)
    except Exception:
        job_log.exception("Auto-stop failed for %s", source_id)
        return None
    if code != 200:
        return None
    _session["stopped"] = {"reason": "silence", "source_id": source_id, "job_id": out["job_id"], "minutes": minutes}
    text = AUTO_STOP_TEXT.get(lang, AUTO_STOP_TEXT["en"]).format(n=minutes, unit=_minutes_ru(minutes))
    try:
        notify("Dictum", text)
    except Exception:
        job_log.exception("Auto-stop notification failed")
    return out


def _live_state(source_id=None):
    lt = _session["live"]
    if lt is None or (source_id and _session["source_id"] != source_id):
        return "off"
    return lt.state


@app.route("/desktop-record/start", methods=["POST"])
def desktop_record_start():
    """Start recording mic + system audio as separate channels (desktop app mode). The meeting exists from the
    first second: its source row (status "recording") is created now and the channels are written into its folder."""
    global _recorder, _active_tap
    data = request.get_json(silent=True) or {}
    mic_index = data.get("mic_device")  # sounddevice index or None for default
    if _recorder is not None and _recorder.recording:
        return jsonify({"error": "A recording is already in progress"}), 409
    if _whisper_listening():
        return jsonify({"error": WHISPER_BUSY, "busy": "whisper"}), 409
    opts = None
    if data.get("model") or data.get("asr_lang"):
        opts, error = _transcription_options(data)
        if error:
            return jsonify({"error": error}), 400

    # macOS: ask for the microphone first (shows the system prompt once), outside the
    # lock because the user may take a while to answer.
    mic_ok, mic_reason = microphone_access()
    _refresh_mics_if_idle()
    mic_index = audio_devices.resolve_input_by_name(mic_index, data.get("mic_name"))
    mic = _mic_source(mic_index) if mic_ok else mic_reason

    with _recorder_lock:
        if _recorder is not None and _recorder.recording:
            return jsonify({"error": "A recording is already in progress"}), 409
        if _whisper_listening():
            return jsonify({"error": WHISPER_BUSY, "busy": "whisper"}), 409
        title = (data.get("title") or "").strip()            # localised by the UI
        source = library.create_source(library.current_project()["id"], "recording",
                                       title or "Recording " + time.strftime("%d.%m.%Y %H:%M"), status="recording")
        folder = library.source_dir(source)
        sys_source = _system_source()
        _active_tap = sys_source if hasattr(sys_source, "close") else None
        _recorder = DualChannelRecorder(recordings_dir(), {"mic": mic, "sys": sys_source})
        recording_id = _recorder.start(folder=folder)
        lang = data.get("lang") if data.get("lang") in AUTO_STOP_TEXT else "ru"
        _session.update(source_id=source["id"], live=None, silence=None, opts=opts, lang=lang,
                        stopped=None)
        overlay_forget()
        try:
            _session["live"] = _start_live(source, folder, opts, _recorder)
        except Exception:               # live mode is a convenience: the recording runs without it
            job_log.exception("Live transcript could not start")
        try:
            _session["silence"] = _start_silence_watch(source, folder, _recorder)
        except Exception:               # so is the auto-stop
            job_log.exception("Silence watch could not start")
    return jsonify({"ok": True, "recording_id": recording_id, "source_id": source["id"], "live": _live_state()})


@app.route("/desktop-record/status")
def desktop_record_status():
    """Live recorder state, including per-channel errors (spec gap #23)."""
    with _recorder_lock:
        if _recorder is None:
            return jsonify({"recording": False, "channels": {}, "source_id": None, "paused": False, "pauses": [],
                            "live": "off", "stopped": None})
        st = _recorder.status()
        return jsonify({**st, "source_id": _session["source_id"] if st["recording"] else None,
                        "live": _live_state() if st["recording"] else "off",
                        "stopped": None if st["recording"] else _session.get("stopped")})


def _pause_or_resume(action):
    with _recorder_lock:
        if _recorder is None or not _recorder.recording:
            return jsonify({"error": "No recording in progress"}), 409
        getattr(_recorder, action)()
        st = _recorder.status()
    return jsonify({"ok": True, "paused": st["paused"], "pauses": st["pauses"]})


@app.route("/desktop-record/pause", methods=["POST"])
def desktop_record_pause():
    """The recorder keeps writing silence while paused, so the timeline stays continuous."""
    return _pause_or_resume("pause")


@app.route("/desktop-record/resume", methods=["POST"])
def desktop_record_resume():
    return _pause_or_resume("resume")


@app.route("/desktop-record/keep", methods=["POST"])
def desktop_record_keep():
    """"Не останавливать" (6.1): this recording no longer stops on silence. The setting stays as it is for the next one."""
    with _recorder_lock:
        if _recorder is None or not _recorder.recording:
            return jsonify({"error": "Nothing is being recorded."}), 409
        watch, _session["silence"] = _session.get("silence"), None
    if watch is not None:
        watch.stop()
    return jsonify({"ok": True})


def _finish_recording(opts, title=None, expect_source=None):
    """_stop_and_save, and the overlay knows that it is still busy while the files are being finalised."""
    _session["finishing"] = True
    try:
        return _stop_and_save(opts, title, expect_source)
    finally:
        _session["finishing"] = False


def _stop_and_save(opts, title=None, expect_source=None):
    """The Stop path, shared by the Stop button and the auto-stop on silence: stop the recorder and the live
    helpers, finalise the meeting's source (mic.wav / sys.wav stay where they were written, a mixed WAV is made
    for playback) and, given transcription options, start the full transcription, which replaces the live
    pass's provisional lines once it lands (they stay on the page until then, and stay as the rough version if the
    full pass fails). Returns (body, status)."""
    with _recorder_lock:
        if _recorder is None or not _recorder.recording:
            return {"error": "No recording in progress"}, 409
        if expect_source is not None and _session["source_id"] != expect_source:
            return {"error": "Another recording is in progress"}, 409
        result = _recorder.stop()
        _close_active_tap()
        source_id = _session["source_id"]
        helpers = [_session.get(k) for k in ("live", "silence")]
        _session.update(source_id=None, live=None, silence=None)
    for helper in helpers:
        if helper is not None:
            helper.stop()                   # no provisional line is added after this

    if result.get("sys") and "sys" not in result["errors"] and wav_peak(result["sys"]) == 0:
        result["errors"]["sys"] = SYS_SILENT
    captured = [result[c] for c in ("sys", "mic") if result.get(c)]
    if not captured:
        details = "; ".join(f"{c}: {e}" for c, e in result["errors"].items())
        message = "No audio captured" + (f" ({details})" if details else "")
        if source_id:
            library.fail_source(source_id, message)
        return {"error": message, "errors": result["errors"], "source_id": source_id}, 400

    playback_path = captured[0] if len(captured) == 1 else mix_wavs(
        captured, os.path.join(result["folder"], "mixed.wav"))

    changes = dict(status="recorded", audio_file=os.path.basename(playback_path))
    title = (title or "").strip()                  # older clients name the recording at stop
    if title:
        changes["title"] = title
    source = library.update_source(source_id, **changes)

    job_id = None
    if opts:
        library.update_source(source_id, status="processing", asr_model=opts["model_name"], error=None)
        job_id = _start_transcription(source, playback_path, opts)

    return {"result": result, "source_id": source_id, "job_id": job_id, "playback_path": playback_path}, 200


@app.route("/desktop-record/stop", methods=["POST"])
def desktop_record_stop():
    """Stop recording and finalise the meeting's source: mic.wav / sys.wav stay where they were written, a mixed
    WAV is made for playback. With transcription options in the body the full transcription starts on it; when it
    lands it replaces the live pass's provisional lines in the same write."""
    data = request.get_json(silent=True) or {}
    opts = None
    if data.get("model"):
        opts, error = _transcription_options(data)
        if error:
            return jsonify({"error": error}), 400
    out, code = _finish_recording(opts, data.get("title"))
    if code != 200:
        return jsonify(out), code
    result, source_id, job_id, playback_path = out["result"], out["source_id"], out["job_id"], out["playback_path"]

    response = send_file(playback_path, mimetype="audio/wav", as_attachment=False,
                         download_name="recording.wav")
    response.headers["X-Recording-Id"] = result["recording_id"]
    response.headers["X-Source-Id"] = source_id
    response.headers["X-Recording-Errors"] = json.dumps(result["errors"])
    if job_id:
        response.headers["X-Job-Id"] = job_id
    return response


# ── Шепнуть: the personal voice inbox (5.0 C7) ───────────────────────────────
# One recorder at a time: a whisper is refused while a meeting records, and a meeting while a whisper does. The
# capture (core/whisper.py) records the microphone only, through the meeting recorder, into <data>/whispers/<id>/.
_whisper = {"capture": None, "opts": None, "lang": "ru"}
_whisper_finish_lock = threading.Lock()
_reminders = None
WHISPER_BUSY = "A whisper is being recorded: finish it first."
MEETING_BUSY = "A meeting is being recorded: a whisper can start once it stops."
WHISPER_AUDIO = re.compile(r"^[\w-]+/mic\.wav$")


def _whisper_listening():
    cap = _whisper.get("capture")
    return cap is not None and cap.recording


def _whisper_live_asr(opts):
    """The live words' speech model (the meeting's live pass, loaded in its own thread), or None when live mode is
    off or the model is not installed: then the words appear after the stop."""
    if not settings.load_settings().get("live_transcription", True):
        return None
    if not opts or not _asr_installed(opts["model_name"]):
        return None
    return lambda: live_mod.SpeechAsr(get_model, opts["model_name"], opts["device"])


def _new_whisper_capture(mic, opts):
    """The capture for one whisper; the e2e fake server replaces this."""
    return whisper_mod.Capture(mic, live_asr=_whisper_live_asr(opts))


def _whisper_final_text(path, opts):
    """The final speech-recognition pass on the whisper's mic.wav. The e2e fake replaces this."""
    opts = opts or {"model_name": settings.asr_model_for("ru"), "device": "cpu"}
    if not _asr_installed(opts["model_name"]):
        raise RuntimeError("Download the speech model in Settings first.")
    model = get_model(opts["model_name"], opts["device"])
    return " ".join(s["text"] for s in transcribe_file(model, path))


def _whisper_complete(prefs, api_key):
    """The model call of the parse; the e2e fake server replaces this."""
    from core.llm import complete_json
    return lambda system, user, schema: complete_json(system, user, schema, prefs, api_key)


def _whisper_context():
    projects = library.list_projects()
    current = library.current_project()
    return projects, current


def _parse_whisper(transcript, lang):
    """(items, error, needs_setup): the configured provider (a "Только локально" current project stays local); with no
    provider ready, the transcript as one note and the setup error."""
    projects, current = _whisper_context()
    now = datetime.datetime.now()
    prefs, api_key, problem = _ai_prefs(current)
    if problem:
        body, _code = problem
        return whisper_mod.fallback_items(transcript, now, projects), body.get_json()["error"], True
    try:
        items = whisper_mod.parse(transcript, _whisper_complete(prefs, api_key), now, lang, projects,
                                  skillset=_skillset(current["id"]))
        return items, None, False
    except Exception as e:                # the words are kept whatever the model does
        job_log.exception("Whisper parse failed")
        return whisper_mod.fallback_items(transcript, now, projects), str(e), False


@app.route("/api/whispers/record/start", methods=["POST"])
def api_whisper_start():
    """Start listening: the microphone only, the same device choice as meetings; no consent sheet (it is the user's own
    voice), the same microphone permission."""
    data = request.get_json(silent=True) or {}
    with _recorder_lock:
        if _recorder is not None and _recorder.recording:
            return jsonify({"error": MEETING_BUSY, "busy": "meeting"}), 409
        if _whisper_listening():
            return jsonify({"error": "Already listening.", "busy": "whisper"}), 409
    opts = None
    if data.get("model"):
        opts, error = _transcription_options(data)
        if error:
            return jsonify({"error": error}), 400
    mic_ok, mic_reason = microphone_access()
    if not mic_ok:
        return jsonify({"error": mic_reason or MIC_NO_AUDIO, "permission": "microphone"}), 403
    with _recorder_lock:
        if _recorder is not None and _recorder.recording:
            return jsonify({"error": MEETING_BUSY, "busy": "meeting"}), 409
        if _whisper_listening():
            return jsonify({"error": "Already listening.", "busy": "whisper"}), 409
        _whisper.update(opts=opts, lang=request.args.get("lang") or data.get("lang") or "ru")
        audio_devices.refresh()                 # nothing records (checked above, under the lock)
        mic_index = audio_devices.resolve_input_by_name(data.get("mic_device"), data.get("mic_name"))
        capture = _new_whisper_capture(_mic_source(mic_index), opts)
        capture.start()
        _whisper["capture"] = capture
    return jsonify({"ok": True, "id": capture.id, "live": capture.live is not None, "max_seconds": capture.max_seconds})


@app.route("/api/whispers/live")
def api_whisper_live():
    """{recording, text (the provisional words so far), elapsed, stopped_by}."""
    cap = _whisper.get("capture")
    if cap is None:
        return jsonify({"recording": False, "text": "", "elapsed": 0, "stopped_by": None, "id": None})
    return jsonify(cap.status())


@app.route("/api/whispers/record/stop", methods=["POST"])
def api_whisper_stop():
    """Stop (or pick up a whisper that stopped itself), run the final speech pass and the parse. Nothing is saved:
    → {transcript, items, duration, audio_file}. A second call returns the same answer."""
    cap = _whisper.get("capture")
    if cap is None:
        return jsonify({"error": "Not listening."}), 409
    with _whisper_finish_lock:
        if cap.finished is not None:
            return jsonify(cap.finished)
        result = cap.stop("button")
        mic = result.get("mic")
        if not mic:
            error = (result.get("errors") or {}).get("mic") or MIC_NO_AUDIO
            return jsonify({"error": error, "duration": 0}), 400
        lang = _whisper.get("lang") or "ru"
        try:
            transcript = _whisper_final_text(mic, _whisper.get("opts")) or ""
            asr_error = None
        except Exception as e:            # the live words, if any, still say what was said
            job_log.exception("Whisper speech recognition failed")
            transcript, asr_error = "", str(e)
        transcript = " ".join((transcript or cap.words.text).split())
        if not transcript:
            body = {"transcript": "", "items": [], "duration": cap.duration(), "audio_file": cap.audio_file,
                    "error": asr_error, "empty": asr_error is None}
            cap.finished = body
            return jsonify(body)
        items, error, needs_setup = _parse_whisper(transcript, lang)
        body = {"transcript": transcript, "items": items, "duration": cap.duration(), "audio_file": cap.audio_file,
                "stopped_by": cap.stopped_by, "error": error, "needs_setup": needs_setup,
                "asr_model": (_whisper.get("opts") or {}).get("model_name")}
        cap.finished = body
    return jsonify(body)


def _whisper_payload(w, names=None):
    names = names if names is not None else {p["id"]: p["name"] for p in library.list_projects(include_archived=True)}
    return {**w, "project_name": names.get(w["project_id"])}


def _due_value(d):
    """due_at as epoch seconds from a body: `due_at` (a number or null) or `due` (ISO-8601, local unless an offset)."""
    if "due_at" in d:
        return d["due_at"] if d["due_at"] in (None, "") else float(d["due_at"])
    due = whisper_mod.parse_iso(d.get("due"), datetime.datetime.now())
    return due.timestamp() if due else None


@app.route("/api/whispers", methods=["POST"])
def api_whispers_save():
    """Save the items of one utterance: one row per item, all with the same transcript and audio."""
    d = request.get_json(silent=True) or {}
    audio = d.get("audio_file") or None
    if audio is not None and not WHISPER_AUDIO.match(str(audio)):
        return jsonify({"error": "unknown audio file"}), 400
    try:
        items = [{**i, "due_at": _due_value(i)} for i in d.get("items") or [] if isinstance(i, dict)]
        rows = library.add_whispers(items, d.get("transcript"), audio)
        _whisper_handled(audio)
    except (StoreError, ValueError, TypeError) as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"items": [_whisper_payload(w) for w in rows], "open": library.open_whispers()})


def _whisper_handled(audio=None):
    """The last whisper was saved or turned down: the overlay stops showing it."""
    cap = _whisper.get("capture")
    if cap is not None and not cap.recording and (audio is None or cap.audio_file == audio):
        _whisper["handled"] = cap.id


@app.route("/api/whispers/record/dismiss", methods=["POST"])
def api_whisper_dismiss():
    """What was heard is not wanted. Nothing was saved; the audio stays."""
    _whisper_handled()
    return jsonify({"ok": True})


@app.route("/api/whispers")
def api_whispers_list():
    """The inbox, whatever project is current: ?filter=all|open|task|note|remind|idea&q=."""
    try:
        rows = library.list_whispers(request.args.get("filter") or "all", request.args.get("q"))
    except StoreError as e:
        return jsonify({"error": str(e)}), 400
    names = {p["id"]: p["name"] for p in library.list_projects(include_archived=True)}
    return jsonify({"items": [_whisper_payload(w, names) for w in rows], "open": library.open_whispers()})


@app.route("/api/whispers/<whisper_id>", methods=["PATCH"])
def api_whisper_update(whisper_id):
    d = request.get_json(silent=True) or {}
    changes = {k: d[k] for k in ("kind", "title", "text", "done", "project_id") if k in d}
    try:
        if "due_at" in d or "due" in d:
            changes["due_at"] = _due_value(d)
        w = library.update_whisper(whisper_id, **changes)
    except StoreError as e:
        return jsonify({"error": str(e)}), 404 if "not found" in str(e) else 400
    except (ValueError, TypeError) as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({**_whisper_payload(w), "open": library.open_whispers()})


@app.route("/api/whispers/<whisper_id>", methods=["DELETE"])
def api_whisper_delete(whisper_id):
    """Soft: the row and its audio stay; POST …/restore undoes it."""
    return _store_call(lambda: {**library.delete_whisper(whisper_id), "open": library.open_whispers()})


@app.route("/api/whispers/<whisper_id>/restore", methods=["POST"])
def api_whisper_restore(whisper_id):
    return _store_call(lambda: {**_whisper_payload(library.delete_whisper(whisper_id, restore=True)),
                                "open": library.open_whispers()})


def _busy_state():
    """For the menu-bar item (core/hotkeys.py): is a meeting or a whisper being recorded."""
    rec = _recorder
    return {"recording": bool(rec is not None and rec.recording), "whisper": _whisper_listening()}


hotkeys_mod.set_state_source(_busy_state)

# ── Диктум on the screen (6.2, core/overlay.py) ──
_overlay_news = {"mode": None, "source_id": None}      # the last transcription that ended, until it was opened or dismissed
OVERLAY_QUIET_AFTER = 120       # seconds of silence before he dozes off, as on the meeting page (Meeting.svelte HINT_AFTER)
OVERLAY_MIC_DEAD_AFTER = 60


def overlay_forget():
    _overlay_news.update(mode=None, source_id=None)


def overlay_state():
    """What the robot shows, the most pressing thing first: the recording, a whisper, a running job, the last result.
    Read several times a second on the overlay's thread, so it takes no recorder lock."""
    rec = _recorder
    if rec is not None and rec.recording:
        levels = rec.levels()
        mic, other = levels.get("mic") or {}, levels.get("sys") or {}
        out = {"mode": "pause" if rec.paused else "rec", "elapsed": int(rec.status()["elapsed"]), "source_id": _session["source_id"]}
        if rec.paused:
            return out
        watch = _session.get("silence")
        if watch is not None and watch.silent >= OVERLAY_QUIET_AFTER and watch.limit > watch.silent:
            return {**out, "mode": "quiet", "left": int(watch.limit - watch.silent)}
        return {**out, "mic": round(mic.get("level") or 0, 2), "sys": round(other.get("level") or 0, 2),
                "mic_error": bool(mic.get("error")), "mic_quiet": not mic.get("error") and mic.get("silent", 0) >= OVERLAY_MIC_DEAD_AFTER}
    cap = _whisper.get("capture")
    if cap is not None and cap.id != _whisper.get("handled"):
        if cap.recording:
            return {"mode": "whisper", "text": cap.words.text}
        if cap.finished is None and cap.result is not None and cap.result.get("mic"):
            return {"mode": "parse"}
        items = (cap.finished or {}).get("items")
        if items:
            return {"mode": "caught", "items": [{k: i.get(k) for k in ("kind", "title", "text", "due_at")} for i in items]}
    if _session.get("finishing"):
        return {"mode": "work", "progress": 0}
    job = next((j for j in jobs.active() if j.get("kind") in ("transcribe", "summarize") and not j.get("stop")), None)
    if job is not None:
        return {"mode": "work", "progress": job.get("progress") or 0, "job": job["id"], "what": job["kind"]}
    if _overlay_news["mode"]:
        return dict(_overlay_news)
    return {"mode": "idle"}


overlay_mod.set_state_source(overlay_state)


@app.route("/api/ui-lang", methods=["POST"])
def api_ui_lang():
    """The page's language, sent on boot and on switch: the menu-bar titles follow it."""
    lang = (request.get_json(silent=True) or {}).get("lang")
    try:
        hotkeys_mod.set_ui_lang(lang)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True, "lang": lang})


@app.route("/api/hotkeys/status")
def api_hotkeys_status():
    """Whether the global hot keys are registered: "ok", "taken" (by the system or another app), "window" (⌘ plus one
    key stays a window-level key), "invalid", or "off" (not macOS, browser mode)."""
    return jsonify(hotkeys_mod.status())


def start_background():
    """Started with the app (launcher), not on import: the reminder check every 30 s (spec C7, A6: only while the
    app runs)."""
    global _reminders
    if _reminders is None:
        _reminders = whisper_mod.ReminderScheduler(library, lambda title, text: notify(title, text)).start()
    return _reminders


def app_version():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "VERSION"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


@app.route("/health")
def health():
    """Environment checks for the UI (spec FR-SET-01)."""
    return jsonify({
        "ffmpeg": FFMPEG_AVAILABLE,
        "gpu": {"cuda": CUDA_AVAILABLE, "gpu_name": GPU_NAME, "mps": MPS_AVAILABLE},
        "hf_token": bool(hf_token),
        "platform": sys.platform,
        "system_audio_capture": system_audio_support()[0],
        "version": app_version(),
    })


def _skillset(project_id):
    """Skills in effect for this project: its own choices, else the global ones, else built-in."""
    return skills.resolve(library.project_skills(project_id) if project_id else None)


def _ai_prefs(project):
    """Settings for an AI call in this project, or an error response telling the user what to set up."""
    # "Local only" project: nothing may go to a cloud model (spec FR-PRJ-05, D-02).
    prefs = for_project(settings.load_settings(), project)
    api_key = settings.secret("ANTHROPIC_API_KEY")
    problem = None
    if prefs["llm_provider"] == "claude" and not api_key:
        problem = "Add your Anthropic API key in Settings, or download the local model."
    elif prefs["llm_provider"] == "local" and not local_llm.ready():
        problem = ("This project is “Local only”: download the local model in Settings → AI first."
                   if project and project["local_only"] else "Download the local model in Settings → AI first.")
    if problem:
        return prefs, api_key, (jsonify({"error": problem, "needs_setup": True}), 400)
    return prefs, api_key, None


def _settings_payload():
    prefs = settings.load_settings()
    return {
        "hf_token_set": bool(hf_token),
        "anthropic_key_set": bool(settings.secret("ANTHROPIC_API_KEY")),
        "llm_provider": prefs["llm_provider"],
        "claude_model": prefs["claude_model"],
        "local_model": prefs["local_model"],
        "hotkeys": prefs["hotkeys"],
        "live_transcription": prefs["live_transcription"],
        "silence_stop_minutes": prefs["silence_stop_minutes"],
        "menubar": prefs["menubar"],
        "overlay": prefs["overlay"],
        "consent_reminder": prefs["consent_reminder"],
        "recap_style": prefs["recap_style"],
        "notes_style": prefs["notes_style"],
        "asr_langs": _asr_langs(),
        "claude_models": [{"id": m, "label": label} for m, label in settings.CLAUDE_MODELS],
    }


@app.route("/settings", methods=["GET"])
def get_settings():
    return jsonify(_settings_payload())


@app.route("/settings", methods=["POST"])
def save_settings():
    """Update only the fields present: hf_token, anthropic_api_key, llm_provider, claude_model and the rest."""
    global hf_token, _diarization_pipeline
    data = request.get_json(silent=True) or {}
    prefs = {k: data[k] for k in ("llm_provider", "claude_model", "local_model", "hotkeys",
                                 "live_transcription",
                                 "silence_stop_minutes", "menubar", "overlay", "consent_reminder", "recap_style",
                                 "notes_style") if k in data}
    try:
        if prefs:
            settings.save_settings(prefs)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    if "hf_token" in data:
        settings.set_secret("HF_TOKEN", data.get("hf_token"))
        hf_token = settings.secret("HF_TOKEN")
        # Reset pipeline so it reloads with the new token next time
        with _diarization_lock:
            _diarization_pipeline = None
    if "anthropic_api_key" in data:
        settings.set_secret("ANTHROPIC_API_KEY", data.get("anthropic_api_key"))

    return jsonify({"ok": True, **_settings_payload()})


STATS_PERIODS = {"7d": 7 * 86400, "30d": 30 * 86400, "all": None}


@app.route("/api/stats")
def api_stats():
    """Settings → Модели, the stats row (5.0 C9): what this computer processed in the period (7d | 30d | all)."""
    period = request.args.get("period") or "7d"
    if period not in STATS_PERIODS:
        return jsonify({"error": f"period must be one of {sorted(STATS_PERIODS)}"}), 400
    span = STATS_PERIODS[period]
    return jsonify({"period": period, **library.usage_stats(time.time() - span if span else None)})


@app.route("/api/today")
def api_today():
    """The side bar (6.1): what Dictum sent to the cloud today, how often AI apps read it over MCP, open whispers."""
    start = datetime.datetime.combine(datetime.date.today(), datetime.time()).timestamp()
    st = library.usage_stats(start)
    return jsonify({"bytes_cloud": st["bytes_cloud"], "cloud_calls": st["cloud_calls"],
                    "mcp_calls": mcp_connect.calls_today(), "whispers_open": library.open_whispers()})


def _old_model_files():
    """Model files of earlier versions that nothing uses any more: the GigaAM v1–v3 models and the Library's index model."""
    return asr_models.old_files(models_dir("gigaam")) + local_llm.old_files()


@app.route("/api/storage/old-models", methods=["DELETE"])
def api_delete_old_models():
    """Settings → Хранилище → "Удалить старые модели": only the files listed above, by their exact names."""
    for path in _old_model_files():
        os.remove(path)
    return api_storage()


@app.route("/api/storage")
def api_storage():
    """Settings → Хранилище: the data folder, what it holds and its size on disk. Paths are built with os.path, so
    they carry the platform's separator (backslashes on Windows); the UI shows them as they are."""
    path = paths_mod.app_data_dir()
    return jsonify({"path": path, "logs": os.path.join(path, "logs", "jobs.log"), "counts": library.storage_counts(), "bytes": paths_mod.tree_bytes(path),
                    "old_models": sum(os.path.getsize(p) for p in _old_model_files()),
                    "default": os.path.realpath(path) == os.path.realpath(paths_mod.default_data_dir()),
                    "movable": not paths_mod._override(), "moved_to": _data_move.get("moved_to")})


_data_move = {"job": None, "moved_to": None}


def _data_move_busy():
    """Why the data folder cannot move right now, or None: something is writing into it."""
    rec = _recorder
    if (rec is not None and rec.recording) or _whisper_listening():
        return "recording"
    if asr_downloads.busy() or (local_llm.installer.status() or {}).get("status") in ("downloading", "verifying"):
        return "downloading"
    if _data_move["job"] and (jobs.get(_data_move["job"]) or {}).get("status") == "processing":
        return "moving"
    return None


def _run_data_move(job_id, current, target):
    try:
        library.checkpoint()
        new = paths_mod.move_data_dir(target, current=current)
    except paths_mod.DataDirError as e:
        jobs.fail(job_id, e)
    except OSError as e:
        job_log.exception("Data folder move failed")
        jobs.fail(job_id, f"The data folder could not be moved: {e}")
    else:
        _data_move["moved_to"] = new
        jobs.finish(job_id, {"path": new, "restart": True})


@app.route("/api/data-dir/move", methods=["POST"])
def api_data_dir_move():
    """Settings → Хранилище → "Сменить папку…" (5.0 C9): move the data folder as a job, then ask for a restart.
    Refused (409 / 400 with a `code`) while a recording, a download or another move runs, when the folder is set by
    DICTUM_DATA_DIR, or when the target is the same folder, inside it, not empty or not writable."""
    target = (request.get_json(silent=True) or {}).get("path")
    if paths_mod._override():
        return jsonify({"error": "The data folder is set by DICTUM_DATA_DIR.", "code": "override"}), 400
    busy = _data_move_busy()
    if busy:
        return jsonify({"error": f"The data folder cannot move while {busy} is in progress.", "code": busy}), 409
    current = paths_mod.app_data_dir()
    try:
        target = paths_mod.check_move_target(current, target)
    except paths_mod.DataDirError as e:
        return jsonify({"error": str(e), "code": e.code}), 400
    job_id = jobs.create("data_move", target)
    _data_move["job"] = job_id
    jobs.set_progress(job_id, 0, "Moving the data folder…")
    threading.Thread(target=_run_data_move, args=(job_id, current, target), daemon=True).start()
    return jsonify({"job_id": job_id, "path": target})


@app.route("/api/local-llm")
def api_local_llm():
    return jsonify(local_llm.status())


@app.route("/api/local-llm/download", methods=["POST"])
def api_local_llm_download():
    model_id = (request.get_json(silent=True) or {}).get("model") or local_llm.recommended_model_id()
    try:
        local_llm.installer.start(model_id)
    except local_llm.LocalModelError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(local_llm.status())


@app.route("/api/local-llm/cancel", methods=["POST"])
def api_local_llm_cancel():
    local_llm.installer.cancel()
    return jsonify({"ok": True})


@app.route("/api/local-llm/models/<model_id>", methods=["DELETE"])
def api_local_llm_delete(model_id):
    try:
        local_llm.delete_model(model_id)
    except local_llm.LocalModelError as e:
        return jsonify({"error": str(e)}), 404
    return jsonify(local_llm.status())


def _request_project():
    """Project named in the request (form or JSON), else the current one."""
    data = request.get_json(silent=True) if request.is_json else None
    pid = (data or {}).get("project_id") or request.form.get("project_id")
    return library.get_project(pid) if pid else library.current_project()


def _transcription_options(values):
    """Validate model / device / flags from a form or JSON body; returns (options, error)."""
    # The UI sends the model of the meeting's language; a client that sends only the language gets the mapped model.
    model_name = values.get("model") or settings.asr_model_for(values.get("asr_lang"))
    if model_name not in asr_models.BY_ID:
        return None, f"Unknown model: {model_name}"
    device = values.get("device", "cpu")
    if device == "cuda" and not CUDA_AVAILABLE:
        return None, "GPU requested but CUDA is not available. Install PyTorch with CUDA support — see README."
    if device == "mps" and not MPS_AVAILABLE:
        return None, "MPS requested but Apple Silicon GPU is not available."
    return dict(model_name=model_name, diarize=str(values.get("diarize", "false")).lower() == "true",
                device=device), None


def _recorded_channels(source):
    """(mic.wav, sys.wav) when a desktop recording kept both channels, else None."""
    if source.get("kind") != "recording":
        return None
    folder = library.source_dir(source)
    mic, sys_ = os.path.join(folder, "mic.wav"), os.path.join(folder, "sys.wav")
    return (mic, sys_) if os.path.exists(mic) and os.path.exists(sys_) else None


_transcribing = {}        # source_id → job_id of the transcription queued or running for it


def _transcription_in_progress(source_id):
    """The running job for this source, or None. A job still waiting in the queue is dropped,
    so pressing Transcribe again with other settings does not line up behind the old request."""
    old = _transcribing.get(source_id)
    if old is None or (jobs.get(old) or {}).get("status") != "processing":
        return None
    if transcription_queue.cancel(old):
        return None
    return old


def _start_transcription(source, audio_path, opts):
    job_id = jobs.create("transcribe", source["title"])
    _transcribing[source["id"]] = job_id
    threading.Thread(target=run_job, daemon=True, args=(
        job_id, audio_path, opts["model_name"], opts["diarize"], opts["device"], source["id"],
        _recorded_channels(source))).start()
    return job_id


@app.route("/transcribe", methods=["POST"])
def transcribe():
    """Upload audio/video to transcribe, or a transcript to import. Always saved as a source."""
    if "audio" not in request.files:
        return jsonify({"error": "No audio file provided"}), 400
    try:
        project = _request_project()
    except StoreError as e:
        return jsonify({"error": str(e)}), 400

    upload = request.files["audio"]
    filename = os.path.basename(upload.filename or "upload")
    if _is_text_file(filename):
        try:
            source, result = _import_text(project, filename, upload.read(MAX_TRANSCRIPT_BYTES + 1))
        except _ImportFailed as e:
            return jsonify({"error": str(e)}), e.status
        job_id = jobs.create("import", source["title"])
        jobs.finish(job_id, {**result, "source_id": source["id"]})
        return jsonify({"job_id": job_id, "source_id": source["id"]})

    opts, error = _transcription_options(request.form)
    if error:
        return jsonify({"error": error}), 400
    kind = "recording" if request.form.get("kind") == "recording" else "audio"
    try:
        source, job_id = _import_audio(project, filename, upload.save, opts, kind)
    except _ImportFailed as e:
        return jsonify({"error": str(e), **({"source_id": e.source_id} if e.source_id else {})}), e.status
    return jsonify({"job_id": job_id, "source_id": source["id"]})


class _ImportFailed(Exception):
    def __init__(self, message, status=400, source_id=None):
        super().__init__(message)
        self.status, self.source_id = status, source_id


def _is_email(filename):
    return os.path.splitext(filename)[1].lower() in EMAIL_EXTENSIONS


def _is_text_file(filename):
    return _is_email(filename) or is_transcript_file(filename)


def _import_text(project, filename, data):
    """A ready-made transcript (Teams/Zoom .vtt, .srt, .docx, .pdf, .txt…), an email (.eml/.msg) or a document → a source
    that is ready at once, without speech recognition (spec FR-SRC-03 AC2): (source, result)."""
    title = os.path.splitext(filename)[0] or filename
    try:
        result = parse_email_file(filename, data) if _is_email(filename) else parse_transcript(filename, data)
    except TranscriptError as e:
        raise _ImportFailed(f"Could not read this file: {e}")
    if _is_email(filename):
        kind, title = "email", result.get("title") or title
    else:
        # Speakers or timestamps make it a transcript; plain prose is a document.
        timed = any(s.get("speaker") or s.get("start") is not None for s in result.get("segments", []))
        kind = "transcript" if timed else "document"
    source = library.create_source(project["id"], kind, title, original_filename=filename)
    with open(os.path.join(library.source_dir(source), filename), "wb") as f:
        f.write(data)
    library.save_transcript(source["id"], result)
    return source, result


def _import_audio(project, filename, save, opts, kind="audio"):
    """An audio or video file → a meeting with its transcription queued: (source, job_id). `save(path)` writes the
    file's bytes there (a dropped file's upload, or a copy of a file found on disk)."""
    suffix = os.path.splitext(filename)[1].lower() or ".wav"
    if suffix not in AUDIO_VIDEO_EXTENSIONS:
        raise _ImportFailed(f"{filename}: unsupported file type. Use audio or video "
                            "(WAV, MP3, M4A, WebM, MP4…) or a transcript (.vtt, .srt, .docx, .pdf, .txt).")
    title = os.path.splitext(filename)[0] or filename
    source = library.create_source(project["id"], kind, title, original_filename=filename,
                                   asr_model=opts["model_name"])
    original = os.path.join(library.source_dir(source), "original" + suffix)
    save(original)
    if suffix in NEEDS_CONVERSION:
        try:
            converted = convert_to_wav(original)
            audio_path = os.path.join(library.source_dir(source), "audio.wav")
            os.replace(converted, audio_path)
        except Exception as e:
            library.fail_source(source["id"], e)
            raise _ImportFailed(str(e), 500, source["id"])
    else:
        audio_path = original
    library.update_source(source["id"], audit=False, audio_file=os.path.basename(audio_path))
    return source, _start_transcription(source, audio_path, opts)


@app.route("/job/<job_id>")
def job_status(job_id):
    job = jobs.get(job_id)
    if job is None:
        return jsonify({"error": "Job not found"}), 404
    return jsonify(job)


def _download_entry(job_id, kind_label, st, cancel_url):
    done, total = st.get("done") or 0, st.get("total") or 0
    return {"id": job_id, "kind": "download", "label": f"{kind_label} · {done / 1024 ** 3:.1f} / {total / 1024 ** 3:.1f} GB",
            "progress": int(100 * done / total) if total else None, "message": st.get("status"),
            "cancellable": True, "cancel_url": cancel_url, "started_at": None, "done": done, "total": total}


CANCELLABLE = ("transcribe", "summarize")


@app.route("/api/jobs/<job_id>/cancel", methods=["POST"])
def api_cancel_job(job_id):
    """Stop a transcription or a recap. Audio and the text there was before stay."""
    job = jobs.get(job_id)
    if job is None:
        return jsonify({"error": "Job not found"}), 404
    if job.get("kind") not in CANCELLABLE or not jobs.request_stop(job_id):
        return jsonify({"error": "This job can't be cancelled."}), 409
    transcription_queue.cancel(job_id)          # still waiting for its turn: it leaves the queue now
    return jsonify({"ok": True})


@app.route("/api/jobs")
def api_jobs():
    """What the machine is doing now, for the status chip: running or queued jobs, downloads, the recorder."""
    out = []
    for job in jobs.active():
        pct = job.get("progress")
        out.append({"id": job["id"], "kind": job.get("kind"), "label": job.get("label") or "",
                    "progress": pct if pct else None, "message": job.get("progress_msg") or "",
                    "cancellable": job.get("kind") in CANCELLABLE and not job.get("stop"),
                    "cancel_url": f"/api/jobs/{job['id']}/cancel", "started_at": job.get("started_at")})
    st = local_llm.installer.status()
    if st.get("status") in ("downloading", "verifying"):
        model = local_llm.MODELS_BY_ID.get(st.get("model"))
        out.append(_download_entry("local-llm", model.label if model else st.get("model"), st, "/api/local-llm/cancel"))
    st = asr_downloads.status()
    if st and st.get("status") in ("downloading", "verifying"):
        out.append(_download_entry("asr", "GigaAM " + st["model"], st, "/api/asr/download/cancel"))
    with _recorder_lock:
        rec = _recorder.status() if _recorder is not None else None
    return jsonify({"jobs": out, "recording": rec if rec and rec.get("recording") else None})


# ── AI apps: the local MCP server (core/mcp_server.py runs as their own process) ──

def _mcp_call(fn):
    try:
        return jsonify(fn())
    except mcp_connect.ConnectError as e:
        return jsonify({"error": str(e), "code": e.code}), 400
    except OSError as e:
        return jsonify({"error": str(e), "code": "unwritable"}), 500


@app.route("/api/mcp")
def api_mcp():
    return _mcp_call(lambda: {**mcp_connect.status(), "hidden_projects": sum(p["local_only"] for p in library.list_projects())})


@app.route("/api/mcp/<app_id>/<any(connect, disconnect):action>", methods=["POST"])
def api_mcp_app(app_id, action):
    """Settings → MCP → Подключить / Отключить: one entry in that app's own config."""
    return _mcp_call(lambda: getattr(mcp_connect, action)(app_id))


# ── First run (5.0 C8): onboarding state, permissions, discovery ─────────────

ONBOARDING_KEY = "onboarding:v5"
ONBOARDING_STEPS = 6
READY_NOTIFICATION = {"ru": "Dictum готов", "en": "Dictum is ready"}


def _setup_state():
    return StateFile()               # <app data>/setup-state.json, read fresh every time


def _remember_permission(which):
    """A tap or a notification just worked: from now on that permission reads as granted."""
    try:
        _setup_state().set(permissions.STATE_KEY.format(which), permissions.GRANTED)
    except OSError:
        pass


@app.route("/api/onboarding")
def api_onboarding():
    state = _setup_state()
    return jsonify({"done": bool(state.get(ONBOARDING_KEY)), "step": state.get(ONBOARDING_KEY + ":step") or 1})


@app.route("/api/onboarding", methods=["POST"])
def api_onboarding_save():
    """{done: true} after the last step or Пропустить; {step} on every step, so a restart resumes there."""
    data = request.get_json(silent=True) or {}
    state = _setup_state()
    if "step" in data:
        step = data["step"]
        if not isinstance(step, int) or isinstance(step, bool) or not 1 <= step <= ONBOARDING_STEPS:
            return jsonify({"error": f"step must be 1…{ONBOARDING_STEPS}"}), 400
        state.set(ONBOARDING_KEY + ":step", step)
    if "done" in data:
        state.set(ONBOARDING_KEY, bool(data["done"]))
    return api_onboarding()


def _system_tap_dry_run():
    """About a second of the system-audio tap, dropped as it arrives; refused while something records, because
    opening a tap makes PortAudio re-scan its devices."""
    with _recorder_lock:
        if _recorder is not None and (_recorder.status() or {}).get("recording"):
            raise OSError("a recording is running")
    return macos_audio.dry_run(1.0)


@app.route("/api/permissions")
def api_permissions():
    return jsonify(permissions.read(_setup_state()))


@app.route("/api/permissions/request/<which>", methods=["POST"])
def api_permissions_request(which):
    if which not in permissions.WHICH:
        return jsonify({"error": "unknown permission"}), 404
    lang = request.args.get("lang") if request.args.get("lang") in READY_NOTIFICATION else "ru"
    hint = permissions.request(which, _setup_state(), mic_access=lambda: microphone_access(),
                               tap_dry_run=_system_tap_dry_run,
                               send_notification=lambda: notify("Dictum", READY_NOTIFICATION[lang]))
    out = permissions.read(_setup_state())
    if hint:
        out["hint"] = hint     # for this permission only, e.g. "no_audio" when the tap stayed silent
    return jsonify(out)


@app.route("/api/permissions/open-settings/<which>", methods=["POST"])
def api_permissions_open_settings(which):
    url = permissions.settings_url(which)
    if not url:
        return jsonify({"error": "no settings pane for this permission here"}), 404
    try:
        if sys.platform == "win32":
            os.startfile(url)  # noqa: S606 — a fixed ms-settings: address
        else:
            subprocess.Popen(["open", url])
    except OSError as e:
        return jsonify({"error": str(e)}), 500
    return jsonify({"ok": True, "url": url})


@app.route("/api/discover")
def api_discover():
    """Candidate files for the first run's recordings step; ?folder= lists a folder typed there instead."""
    folder = (request.args.get("folder") or "").strip()
    if folder:
        folder = os.path.expanduser(folder)
        if not os.path.isdir(folder):
            return jsonify({"error": "folder not found"}), 400
    roots = [folder] if folder else discover.default_roots()
    found = discover.candidates(roots, AUDIO_VIDEO_EXTENSIONS, library.imported_files())
    return jsonify({"candidates": found, "roots": roots})


@app.route("/api/discover/import", methods=["POST"])
def api_discover_import():
    """{paths, project_id, options?}: audio and video become meetings (transcription queued as for a dropped file),
    transcripts, documents and emails become sources with their text. The files are copied; the originals stay put."""
    data = request.get_json(silent=True) or {}
    try:
        project = library.get_project(data["project_id"]) if data.get("project_id") else library.current_project()
    except StoreError as e:
        return jsonify({"error": str(e)}), 404
    opts, error = _transcription_options(data.get("options") or {})
    if error:
        return jsonify({"error": error}), 400
    meetings, failed = [], []
    for path in data.get("paths") or []:
        name = os.path.basename(str(path))
        try:
            if not os.path.isfile(path):
                raise _ImportFailed("file not found")
            size = os.path.getsize(path)
            if size > discover.MAX_SIZE:
                raise _ImportFailed("the file is larger than 2 GB")
            kind = discover.kind_of(name, AUDIO_VIDEO_EXTENSIONS)
            if kind == "audio":
                source, job_id = _import_audio(project, name, lambda dest, src=path: shutil.copyfile(src, dest), opts)
                meetings.append({"source_id": source["id"], "job_id": job_id})
            elif kind == "document":
                with open(path, "rb") as f:
                    source, _ = _import_text(project, name, f.read(MAX_TRANSCRIPT_BYTES + 1))
                meetings.append({"source_id": source["id"], "job_id": None})
            else:
                raise _ImportFailed("unsupported file type")
        except (_ImportFailed, StoreError, OSError) as e:
            failed.append(f"{name}: {e}")
    return jsonify({"meetings": meetings, "failed": failed})


# ── Library API (projects, sources) ──────────────────────────────────────────

def _store_call(fn, *args, **kwargs):
    try:
        return jsonify(fn(*args, **kwargs)), 200
    except StoreError as e:
        status = 404 if "not found" in str(e) else 400
        return jsonify({"error": str(e)}), status


@app.route("/api/projects", methods=["GET"])
def api_projects():
    include_archived = request.args.get("archived") == "1"
    current = library.current_project()
    return jsonify({"projects": library.list_projects(include_archived), "current_project_id": current["id"]})


@app.route("/api/projects", methods=["POST"])
def api_create_project():
    data = request.get_json(silent=True) or {}
    return _store_call(library.create_project, data.get("name"), bool(data.get("local_only")))


@app.route("/api/projects/<project_id>", methods=["PATCH"])
def api_update_project(project_id):
    data = request.get_json(silent=True) or {}
    return _store_call(library.update_project, project_id,
                       **{k: data[k] for k in ("name", "local_only", "archived", "language", "asr_lang") if k in data})


@app.route("/api/projects/<project_id>/current", methods=["POST"])
def api_switch_project(project_id):
    return _store_call(library.set_current_project, project_id)


@app.route("/api/projects/<project_id>/sources", methods=["GET"])
def api_sources(project_id):
    try:
        library.get_project(project_id)
    except StoreError as e:
        return jsonify({"error": str(e)}), 404
    sort = request.args.get("sort") or "new"
    if sort not in library.SOURCE_SORTS:
        return jsonify({"error": f"unknown sort {sort}"}), 400
    return jsonify({"sources": library.list_sources(project_id, q=request.args.get("q"), sort=sort)})


# ── project files ─────────────────────────────────────────────────────────────


@app.route("/api/projects/<project_id>/export.zip")
def api_export_project(project_id):
    """The whole project in one file, to hand over or back up (PM-31)."""
    try:
        data = library.export_project(project_id)
    except StoreError as e:
        return jsonify({"error": str(e)}), 404
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.json", json.dumps(data, ensure_ascii=False))
        for src in data["tables"]["sources"]:
            folder = library.source_dir(src)
            for name in (os.listdir(folder) if os.path.isdir(folder) else []):
                path = os.path.join(folder, name)
                if os.path.isfile(path):
                    z.write(path, f"sources/{src['id']}/{name}")
    library.audit_event("project", project_id, "export_project")
    name = "".join(ch for ch in data["tables"]["projects"][0]["name"] if ch not in '\\/:*?"<>|').strip() or "project"
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"{name}.rwproject.zip", mimetype="application/zip")


@app.route("/api/projects/import", methods=["POST"])
def api_import_project():
    upload = request.files.get("file")
    if not upload:
        return jsonify({"error": "attach a .rwproject.zip file"}), 400
    import zipfile
    try:
        z = zipfile.ZipFile(io.BytesIO(upload.read()))
        data = json.loads(z.read("project.json"))
        project = library.import_project(data)
    except (zipfile.BadZipFile, KeyError, ValueError):
        return jsonify({"error": "this is not a Dictum project file"}), 400
    except StoreError as e:
        return jsonify({"error": str(e)}), 400
    for src in data["tables"].get("sources") or []:
        folder = library.source_dir(library.get_source(src["id"]))
        os.makedirs(folder, exist_ok=True)
        prefix = f"sources/{src['id']}/"
        for name in z.namelist():
            if name.startswith(prefix) and "/" not in name[len(prefix):] and ".." not in name:
                with open(os.path.join(folder, name[len(prefix):]), "wb") as f:
                    f.write(z.read(name))
    return jsonify(project)


def notify(title, text):
    """A system notification; True when it was shown. macOS only for now."""
    title, text = str(title or "Dictum")[:120], str(text or "")[:240]
    if sys.platform == "darwin":
        script = f'display notification {json.dumps(text)} with title {json.dumps(title)}'
        try:
            done = subprocess.run(["osascript", "-e", script], timeout=5, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            return False
        if done.returncode == 0:
            _remember_permission("notifications")
        return True
    return False


@app.route("/api/notify", methods=["POST"])
def api_notify():
    """A system notification when a long job finishes and the window is not in front (PM-30)."""
    d = request.get_json(silent=True) or {}
    return jsonify({"shown": notify(d.get("title"), d.get("text"))})


@app.route("/api/ai/check", methods=["POST"])
def api_ai_check():
    """Setup checklist "Проверить": is the AI for this project ready to answer? (PM-26)"""
    pid = (request.get_json(silent=True) or {}).get("project_id")
    project = library.get_project(pid) if pid else library.current_project()
    prefs, api_key, problem = _ai_prefs(project)
    if problem:
        body, code = problem
        return jsonify({"ok": False, **body.get_json()}), 200
    try:
        from core.llm import complete_json
        complete_json("Reply with ok=true.", "ping", {"type": "object", "properties": {"ok": {"type": "boolean"}},
                                                      "required": ["ok"], "additionalProperties": False},
                      prefs, api_key)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 200
    return jsonify({"ok": True, "provider": prefs["llm_provider"], "model": model_name(prefs)})


@app.route("/api/sources/<source_id>", methods=["GET"])
def api_source(source_id):
    try:
        source = library.get_source(source_id)
    except StoreError as e:
        return jsonify({"error": str(e)}), 404
    segments, speaker_names = library.transcript(source_id)
    notes_text, recap_style = library.notes(source_id)
    summaries = library.summaries(source_id)
    current = recap_style or "brief"
    return jsonify({**source, "segments": segments, "speaker_names": speaker_names,
                    "text": library.transcript_text(source_id) if segments else "",
                    "notes": notes_text, "recap_style": recap_style,
                    "summaries": {k: {f: v[f] for f in ("text", "model", "created_at", "through_idx")}
                                  for k, v in summaries.items()},
                    # legacy: the summary of the current style, else the newest of any style
                    "summary": summaries.get(current) or library.latest_summary(source_id),
                    "audio_url": f"/api/sources/{source_id}/audio" if source.get("audio_file") else None,
                    "audio_files": _audio_files(source),
                    "folder": library.source_dir(source)})               # "Показать папку" when its audio is gone


@app.route("/api/sources/<source_id>/live")
def api_source_live(source_id):
    """The transcript as it grows while the meeting is recorded (5.0 C4.1): the lines after `after`; the silence
    counter and, once the recording stopped by itself, why (C4.3)."""
    try:
        library.get_source(source_id)
        after = int(request.args.get("after", -1))
    except StoreError as e:
        return jsonify({"error": str(e)}), 404
    except ValueError:
        return jsonify({"error": "after must be a number"}), 400
    segments, _ = library.transcript(source_id)
    with _recorder_lock:
        st = _recorder.status() if _recorder is not None else None
        mine = bool(st and st["recording"] and _session["source_id"] == source_id)
        live = _live_state(source_id) if mine else "off"
        watch = _session.get("silence") if mine else None
        stopped = _session.get("stopped")
    paused = bool(mine and st["paused"])
    stopped = stopped if stopped and stopped["source_id"] == source_id and not mine else None
    return jsonify({"segments": [s for s in segments if s["idx"] > after], "recording": mine, "paused": paused,
                    "elapsed": st["elapsed"] if mine else 0, "live": live,
                    "listening": mine and not paused and live != "off",
                    "silence": int(watch.silent) if watch else 0, "silence_stop": watch.limit if watch else 0,
                    "stopped": stopped and {"reason": stopped["reason"], "minutes": stopped["minutes"],
                                            "job_id": stopped["job_id"]}})


# ── meeting notes and recap styles (5.0 C3) ──────────────────────────────────
@app.route("/api/sources/<source_id>/notes", methods=["PUT"])
def api_save_notes(source_id):
    text = (request.get_json(silent=True) or {}).get("text")
    if not isinstance(text, str):
        return jsonify({"error": "text must be a string"}), 400
    return _store_call(meeting_notes.save_notes, library, source_id, text)


def _recap_generate(prefs, api_key):
    """The model call of a recap; the e2e fake server replaces this."""
    return lambda system, user, on_delta: summarize_mod.generate(system, user, prefs, api_key, on_delta)


def _run_recap(job_id, source_id, style, incremental, prefs, api_key, project):
    try:
        row = meeting_notes.recap(library, source_id, style, incremental, _recap_generate(prefs, api_key),
                                  _skillset(project["id"]), prefs["llm_provider"], model_name(prefs),
                                  language_rule(project), on_delta=lambda piece: jobs.append_partial(job_id, piece),
                                  concise=prefs.get("notes_style") == "concise")
    except JobCancelled:
        jobs.cancel(job_id)
    except (SummaryError, ValueError, StoreError) as e:
        jobs.fail(job_id, e)
    except Exception as e:  # unexpected: keep the message, don't crash the worker
        jobs.fail(job_id, f"Recap failed: {e}")
    else:
        jobs.finish(job_id, {"summary": row["text"], "style": style, "model": row["model"], "provider": row["provider"],
                             "through_idx": row["through_idx"], "incremental": row["incremental"],
                             "unchanged": row["unchanged"], "source_id": source_id})


@app.route("/api/sources/<source_id>/recap", methods=["POST"])
def api_recap(source_id):
    """Write or update the recap of one style (brief | bullets | actions) as a job."""
    data = request.get_json(silent=True) or {}
    style, incremental = data.get("style") or "brief", bool(data.get("incremental"))
    if style not in meeting_notes.RECAP_STYLES:
        return jsonify({"error": f"unknown recap style {style}"}), 400
    try:
        source = library.get_source(source_id)
    except StoreError as e:
        return jsonify({"error": str(e)}), 404
    if library.last_segment_idx(source_id) is None:
        return jsonify({"error": "There is no transcript text to summarise."}), 400
    project = library.get_project(source["project_id"])
    prefs, api_key, problem = _ai_prefs(project)
    if problem:
        return problem
    job_id = jobs.create("summarize", source["title"])
    jobs.set_progress(job_id, 0, "Updating the recap…" if incremental else "Writing the recap…")
    threading.Thread(target=_run_recap, args=(job_id, source_id, style, incremental, prefs, api_key, project),
                     daemon=True).start()
    return jsonify({"job_id": job_id, "job": job_id})


@app.route("/api/sources/<source_id>/segments/<int:idx>", methods=["PATCH"])
def api_edit_segment(source_id, idx):
    """Correct a recognition error (PM-25)."""
    return _store_call(library.edit_segment, source_id, idx, (request.get_json(silent=True) or {}).get("text"))


@app.route("/api/consent", methods=["POST"])
def api_consent():
    """The user confirmed the participants know the call is recorded (FR-SRC-02, PM-05)."""
    d = request.get_json(silent=True) or {}
    pid = d.get("project_id") or library.current_project()["id"]
    library.audit_event("project", pid, "recording_consent", after={"note": (d.get("note") or "")[:200]})
    return jsonify({"ok": True})


@app.route("/api/sources/<source_id>", methods=["PATCH"])
def api_update_source(source_id):
    data = request.get_json(silent=True) or {}
    if set(data) - {"title", "recap_style"}:
        return jsonify({"error": "only the title and the recap style can be changed here"}), 400
    if "recap_style" in data:                       # the style chosen on the meeting page (5.0 C3)
        style = data.pop("recap_style")
        try:
            library.get_source(source_id)
            library.set_recap_style(source_id, style)
        except StoreError as e:
            return jsonify({"error": str(e)}), 404 if "not found" in str(e) else 400
        if not data:
            return jsonify({**library.get_source(source_id), "recap_style": style})
    return _store_call(library.update_source, source_id, **data)


@app.route("/api/sources/<source_id>", methods=["DELETE"])
def api_delete_source(source_id):
    return _store_call(lambda: (library.delete_source(source_id), {"ok": True})[1])


@app.route("/api/sources/<source_id>/restore", methods=["POST"])
def api_restore_source(source_id):
    return _store_call(lambda: (library.restore_source(source_id), {"ok": True})[1])


@app.route("/api/projects/<project_id>/search")
def api_search(project_id):
    try:
        library.get_project(project_id)
        limit = int(request.args.get("limit", 30))
    except StoreError as e:
        return jsonify({"error": str(e)}), 404
    except ValueError:
        return jsonify({"error": "limit must be a number"}), 400
    return jsonify({"hits": library.search(project_id, request.args.get("q"), limit)})


@app.route("/api/sources/<source_id>/speakers/<path:label>", methods=["PUT"])
def api_rename_speaker(source_id, label):
    data = request.get_json(silent=True) or {}
    return _store_call(lambda: (library.rename_speaker(source_id, label, data.get("name")),
                                {"ok": True, "speaker_names": library.transcript(source_id)[1]})[1])


AUDIO_FILES = (("mixed", "mixed.wav"), ("mic", "mic.wav"), ("sys", "sys.wav"))


def _audio_files(source):
    """What the user can save from a source: the recording's channels, or the file they imported."""
    folder = library.source_dir(source)
    out = []
    if source.get("kind") == "recording":
        for which, name in AUDIO_FILES:
            path = os.path.join(folder, name)
            if os.path.exists(path):
                out.append({"id": which, "name": name, "size": os.path.getsize(path)})
    originals = [n for n in os.listdir(folder) if n.startswith("original.")] if os.path.isdir(folder) else []
    for name in originals:
        out.append({"id": "original", "name": name, "size": os.path.getsize(os.path.join(folder, name)),
                    "filename": source.get("original_filename") or name})
    if not out and source.get("audio_file") and os.path.exists(os.path.join(folder, source["audio_file"])):
        out.append({"id": "audio", "name": source["audio_file"],
                    "size": os.path.getsize(os.path.join(folder, source["audio_file"]))})
    return out


@app.route("/api/sources/<source_id>/audio/files")
def api_source_audio_files(source_id):
    try:
        source = library.get_source(source_id)
    except StoreError as e:
        return jsonify({"error": str(e)}), 404
    return jsonify({"files": _audio_files(source)})


@app.route("/api/sources/<source_id>/audio/download/<which>")
def api_source_audio_download(source_id, which):
    """The audio as a file to save (the player streams from /audio instead)."""
    try:
        source = library.get_source(source_id)
    except StoreError as e:
        return jsonify({"error": str(e)}), 404
    entry = next((f for f in _audio_files(source) if f["id"] == which), None)
    if not entry:
        return jsonify({"error": "no such audio file"}), 404
    ext = os.path.splitext(entry["name"])[1]
    # The page names the file (title + channel in the user's language); the browser follows the header, not the link.
    asked = re.sub(r'[\\/:*?"<>|]+', " ", os.path.basename(request.args.get("name") or "")).strip()
    name = asked if asked.lower().endswith(ext.lower()) else (
        entry.get("filename") or (re.sub(r'[\\/:*?"<>|]+', " ", source["title"]).strip() or "audio") + ext)
    return send_file(os.path.join(library.source_dir(source), entry["name"]), as_attachment=True,
                     download_name=name, conditional=True)


@app.route("/api/sources/<source_id>/audio")
def api_source_audio(source_id):
    try:
        source = library.get_source(source_id)
    except StoreError as e:
        return jsonify({"error": str(e)}), 404
    if not source.get("audio_file"):
        return jsonify({"error": "this source has no audio"}), 404
    # conditional=True answers Range requests, so the player can seek.
    return send_file(os.path.join(library.source_dir(source), source["audio_file"]), conditional=True)


@app.route("/api/sources/<source_id>/transcribe", methods=["POST"])
def api_transcribe_source(source_id):
    """(Re)transcribe a saved source's audio, e.g. a recording after Stop."""
    try:
        source = library.get_source(source_id)
    except StoreError as e:
        return jsonify({"error": str(e)}), 404
    if not source.get("audio_file"):
        return jsonify({"error": "this source has no audio to transcribe"}), 400
    opts, error = _transcription_options(request.get_json(silent=True) or {})
    if error:
        return jsonify({"error": error}), 400
    if _transcription_in_progress(source_id):
        return jsonify({"error": "This source is being transcribed right now. Let it finish or "
                                 "cancel it, then transcribe again."}), 409
    library.update_source(source_id, status="processing", asr_model=opts["model_name"], error=None)
    job_id = _start_transcription(source, os.path.join(library.source_dir(source), source["audio_file"]), opts)
    return jsonify({"job_id": job_id, "source_id": source_id})


# ── skills (FR-SET-04): editable, shareable instructions per AI stage ─────────


# What the app adds to each stage's skill, shown read-only in the editor.
SKILL_CONTRACTS = {"whisper": whisper_mod.CONTRACT,
                   **{stage: meeting_notes.FULL_CONTRACT for stage in meeting_notes.STAGE.values()}}


def _skill_call(fn, *args, **kwargs):
    try:
        out = fn(*args, **kwargs)
    except skills.SkillError as e:
        return jsonify({"error": str(e)}), 404 if "not found" in str(e) else 400
    if isinstance(out, skills.Skill):
        return jsonify(_skill_payload(out))
    return jsonify(out if out is not None else {"ok": True})


def _lang():
    """The interface language a request asks for (skill titles and descriptions are in both)."""
    lang = request.args.get("lang") or (request.get_json(silent=True) or {}).get("lang") if request else None
    return lang if lang in ("ru", "en") else "ru"


def _skill_payload(skill):
    body = skill.full(_lang())
    body["contract"] = SKILL_CONTRACTS.get(skill.stage, "")
    body["history"] = [] if skill.builtin or skill.error else skills.history(skill.name)
    return body


@app.route("/api/skills")
def api_skills():
    project_id = request.args.get("project_id") or library.current_project()["id"]
    overrides = library.project_skills(project_id)
    effective = skills.resolve(overrides)
    chosen = skills.global_choices()
    return jsonify({
        "stages": [{"id": st, "default": skills.DEFAULTS[st], "global": chosen.get(st) or skills.DEFAULTS[st],
                    "project": overrides.get(st), "effective": effective[st].name if effective[st] else None}
                   for st in skills.STAGES],
        "skills": [s.summary(_lang()) for s in skills.all_skills()],
        "project_id": project_id,
    })


@app.route("/api/skills/<name>")
def api_skill(name):
    return _skill_call(skills.get, name)


@app.route("/api/skills", methods=["POST"])
def api_skill_create():
    data = request.get_json(silent=True) or {}
    return _skill_call(skills.create, data.get("from") or "", title=data.get("title"))


@app.route("/api/skills/<name>", methods=["PUT"])
def api_skill_save(name):
    data = request.get_json(silent=True) or {}
    return _skill_call(skills.save, name, title=data.get("title"), description=data.get("description"),
                       instructions=data.get("instructions"), settings=data.get("meta"), lang=data.get("lang"))


@app.route("/api/skills/<name>", methods=["DELETE"])
def api_skill_delete(name):
    library.audit_event("skill", name, "delete")
    return _skill_call(skills.delete, name)


@app.route("/api/skills/<name>/undelete", methods=["POST"])
def api_skill_undelete(name):
    return _skill_call(skills.undelete, name)


@app.route("/api/skills/<name>/history/<entry>")
def api_skill_history_entry(name, entry):
    return _skill_call(lambda: {"text": skills.history_text(name, entry)})


@app.route("/api/skills/<name>/history/<entry>/restore", methods=["POST"])
def api_skill_restore(name, entry):
    return _skill_call(skills.restore, name, entry)


@app.route("/api/skills/<name>/export.zip")
def api_skill_export(name):
    try:
        data = skills.export_zip(name)
    except skills.SkillError as e:
        return jsonify({"error": str(e)}), 404
    return send_file(io.BytesIO(data), as_attachment=True, download_name=f"{name}.zip", mimetype="application/zip")


@app.route("/api/skills/import", methods=["POST"])
def api_skill_import():
    f = request.files.get("file")
    if f is None:
        return jsonify({"error": "choose a .zip or SKILL.md file"}), 400
    result = _skill_call(skills.import_file, f.filename or "skill.zip", f.read(skills.MAX_IMPORT_BYTES + 1))
    return result


@app.route("/api/skills/<name>/open", methods=["POST"])
def api_skill_open(name):
    """Open your own skill's folder, for editing it outside the app."""
    try:
        skill = skills.get(name)
        if skill.builtin:
            raise skills.SkillError("built-in skills can't be changed: make a copy first")
    except skills.SkillError as e:
        return jsonify({"error": str(e)}), 400
    if sys.platform == "darwin":
        subprocess.Popen(["open", skill.path])
    elif sys.platform == "win32":
        os.startfile(skill.path)  # noqa: S606 — opening the user's own folder
    else:
        subprocess.Popen(["xdg-open", skill.path])
    return jsonify({"ok": True, "path": skill.path})


@app.route("/api/skills/active", methods=["PUT"])
def api_skill_active():
    """Choose the skill for a stage: globally, or for one project (skill null = follow the global choice)."""
    data = request.get_json(silent=True) or {}
    stage, name, project_id = data.get("stage"), data.get("skill"), data.get("project_id")
    try:
        if name:
            skill = skills.get(name)
            if skill.stage != stage or skill.error:
                raise skills.SkillError(f"'{name}' is not a working {stage} skill")
        if project_id:
            library.set_project_skill(project_id, stage, name)
        else:
            if not name:
                raise skills.SkillError("choose a skill")
            skills.set_global(stage, name)
            library.audit_event("skill", name, "use_globally", after={"stage": stage})
    except (skills.SkillError, StoreError) as e:
        return jsonify({"error": str(e)}), 400
    return api_skills()


if __name__ == "__main__":
    # Dev entry point; the installed app starts through launcher.py.
    import launcher
    sys.exit(launcher.main(app_module=sys.modules[__name__]))
