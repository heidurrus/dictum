import os

import numpy as np
import pytest

from core.store import Store
from tests.test_recorder import StreamingWavWriter, wait_for


def write_wav(path, seconds, value=500):
    w = StreamingWavWriter(path)
    w.write(np.full(int(16000 * seconds), value, np.int16))
    w.close()


@pytest.fixture()
def lib(app_module, monkeypatch, tmp_path):
    store = Store(root=str(tmp_path / "lib"), user="ba")
    monkeypatch.setattr(app_module, "library", store)
    return store


def fake_transcribe(results):
    """_transcribe stub returning canned segments per file name, recording the calls."""
    calls = []

    def fake(job_id, path, model, diarize, device):
        calls.append((os.path.basename(path), diarize))
        return results[os.path.basename(path)]
    fake.calls = calls
    return fake


def test_mic_is_the_ba_remote_side_is_diarized_and_merged_in_time_order(app_module, monkeypatch, tmp_path):
    mic, sys_ = str(tmp_path / "mic.wav"), str(tmp_path / "sys.wav")
    write_wav(mic, 1)
    write_wav(sys_, 1)
    fake = fake_transcribe({
        "mic.wav": {"segments": [{"start": 0.5, "end": 3.0, "text": "Расскажите про карточку"},
                                 {"start": 9.0, "end": 11.0, "text": "Понял"}]},
        "sys.wav": {"diarized": True, "segments": [
            {"speaker": "SPEAKER_00", "start": 3.2, "end": 6.0, "text": "Оператор должен видеть историю"},
            {"speaker": "SPEAKER_01", "start": 6.1, "end": 8.8, "text": "До поднятия трубки"}]},
    })
    monkeypatch.setattr(app_module, "_transcribe", fake)
    r = app_module._transcribe_channels("job", mic, sys_, "v4_rnnt", True, "cpu")
    assert [(s["speaker"], s["text"]) for s in r["segments"]] == [
        ("BA", "Расскажите про карточку"), ("SPEAKER_00", "Оператор должен видеть историю"),
        ("SPEAKER_01", "До поднятия трубки"), ("BA", "Понял")]
    assert fake.calls == [("mic.wav", False), ("sys.wav", True)], "the BA channel is never diarized"
    assert r["diarized"] is True and r["text"].splitlines()[0].startswith("[BA] [00:00")


def test_without_speaker_separation_remote_side_is_other(app_module, monkeypatch, tmp_path):
    mic, sys_ = str(tmp_path / "mic.wav"), str(tmp_path / "sys.wav")
    write_wav(mic, 2)
    write_wav(sys_, 2)
    monkeypatch.setattr(app_module, "_transcribe", fake_transcribe({
        "mic.wav": {"segments": [{"start": 0.0, "end": 2.0, "text": "короткая фраза"}]},
        "sys.wav": {"segments": [{"start": 0.0, "end": 2.0, "text": "ответ собеседника"}]}}))
    r = app_module._transcribe_channels("job", mic, sys_, "v4_rnnt", False, "cpu")
    assert [(s["speaker"], s["start"], s["end"]) for s in r["segments"]] == [("BA", 0.0, 2.0), ("OTHER", 0.0, 2.0)]


def test_silent_channel_is_skipped(app_module, monkeypatch, tmp_path):
    mic, sys_ = str(tmp_path / "mic.wav"), str(tmp_path / "sys.wav")
    write_wav(mic, 1)
    write_wav(sys_, 1, value=0)                                     # nothing played
    fake = fake_transcribe({"mic.wav": {"segments": [{"start": 0.0, "end": 1.0, "text": "только я"}]}})
    monkeypatch.setattr(app_module, "_transcribe", fake)
    r = app_module._transcribe_channels("job", mic, sys_, "v4_rnnt", True, "cpu")
    assert [s["speaker"] for s in r["segments"]] == ["BA"] and fake.calls == [("mic.wav", False)]


def test_saved_recording_with_both_channels_uses_channel_mode(client, app_module, lib, monkeypatch):
    src = lib.create_source(lib.current_project()["id"], "recording", "Звонок", status="recorded")
    folder = lib.source_dir(src)
    write_wav(os.path.join(folder, "mic.wav"), 1)
    write_wav(os.path.join(folder, "sys.wav"), 1)
    write_wav(os.path.join(folder, "mixed.wav"), 1)
    lib.update_source(src["id"], audio_file="mixed.wav")
    monkeypatch.setattr(app_module, "_transcribe", fake_transcribe({
        "mic.wav": {"segments": [{"start": 0.0, "end": 1.0, "text": "вопрос"}]},
        "sys.wav": {"segments": [{"start": 0.0, "end": 1.0, "text": "ответ"}]}}))
    job = client.post(f"/api/sources/{src['id']}/transcribe", json={}).get_json()["job_id"]
    assert wait_for(lambda: client.get(f"/job/{job}").get_json()["status"] == "done")
    body = client.get(f"/api/sources/{src['id']}").get_json()
    assert [s["speaker"] for s in body["segments"]] == ["BA", "OTHER"]
    assert body["speakers"] == 2 and body["status"] == "ready"


def test_uploaded_audio_is_not_treated_as_channels(client, app_module, lib, monkeypatch):
    src = lib.create_source(lib.current_project()["id"], "audio", "file")
    assert app_module._recorded_channels(src) is None



def echo_case(app_module, monkeypatch, tmp_path, mic_value, sys_value):
    mic, sys_ = str(tmp_path / "mic.wav"), str(tmp_path / "sys.wav")
    write_wav(mic, 30, mic_value)
    write_wav(sys_, 30, sys_value)
    monkeypatch.setattr(app_module, "_transcribe", fake_transcribe({
        "mic.wav": {"segments": [{"start": 11.2, "end": 14.0, "text": "Давайте начнём с карточки клиента"},
                                 {"start": 20.0, "end": 22.0, "text": "Да, согласен"}]},
        "sys.wav": {"segments": [{"start": 11.0, "end": 14.1, "text": "Давайте начнём с карточки клиента."},
                                 {"start": 16.0, "end": 19.0, "text": "Оператор должен видеть историю звонков"}]},
    }))
    r = app_module._transcribe_channels("job", mic, sys_, "v4_rnnt", False, "cpu")
    return [(s["speaker"], s["text"]) for s in r["segments"]]


def test_the_users_voice_coming_back_in_the_call_audio_stays_the_users(app_module, monkeypatch, tmp_path):
    assert echo_case(app_module, monkeypatch, tmp_path, mic_value=4000, sys_value=800) == [
        ("BA", "Давайте начнём с карточки клиента"), ("OTHER", "Оператор должен видеть историю звонков"), ("BA", "Да, согласен")]


def test_the_microphone_hearing_the_speakers_keeps_the_other_sides_line(app_module, monkeypatch, tmp_path):
    assert echo_case(app_module, monkeypatch, tmp_path, mic_value=500, sys_value=6000) == [
        ("OTHER", "Давайте начнём с карточки клиента."), ("OTHER", "Оператор должен видеть историю звонков"), ("BA", "Да, согласен")]


def test_echo_only_drops_a_line_whose_words_the_louder_one_has(app_module):
    level = lambda s, mic: -10.0 if mic else -30.0                   # noqa: E731  the microphone is louder
    mine = [{"start": 16.5, "end": 18.0, "text": "историю звонков до поднятия"}]
    theirs = [{"start": 16.0, "end": 21.0, "text": "Оператор должен видеть историю звонков до поднятия трубки"}]
    assert app_module.drop_echo(mine, theirs, level) == (mine, theirs), "the longer line has more than the echo: both stay"
    mine_later = [{"start": 40.0, "end": 42.0, "text": "Оператор должен видеть историю звонков до поднятия трубки"}]
    assert app_module.drop_echo(mine_later, theirs, level) == (mine_later, theirs), "said at another time: not an echo"
