"""GET /api/jobs: what the status chip shows (jobs, downloads, the recorder)."""
import os
import time

import pytest

from core.jobs import JobStore
from tests.test_recorder import wait_for


@pytest.fixture(autouse=True)
def quiet_machine(app_module, monkeypatch):
    monkeypatch.setattr(app_module, "jobs", JobStore())
    monkeypatch.setattr(app_module, "_recorder", None)
    monkeypatch.setattr(app_module.local_llm.installer, "state", {"status": "idle"})
    monkeypatch.setattr(app_module.asr_downloads, "status", lambda: None)


def test_nothing_running(client):
    assert client.get("/api/jobs").get_json() == {"jobs": [], "recording": None}


def test_running_job_with_progress(client, app_module):
    store = app_module.jobs
    job_id = store.create("transcribe", "Daily sync")
    store.set_progress(job_id, 42, "Transcribing segments… 4/10")
    done = store.create("summarize", "Old")
    store.finish(done, {"summary": "x"})
    body = client.get("/api/jobs").get_json()
    assert body["recording"] is None
    [job] = body["jobs"]
    assert job["id"] == job_id and job["kind"] == "transcribe" and job["label"] == "Daily sync"
    assert job["progress"] == 42 and job["message"].startswith("Transcribing")
    assert job["cancellable"] is True and job["started_at"] > 0


def test_job_without_progress_reports_null(client, app_module):
    app_module.jobs.create("data_move", "Interview")
    [job] = client.get("/api/jobs").get_json()["jobs"]
    assert job["progress"] is None and job["kind"] == "data_move" and job["cancellable"] is False


def test_download_in_progress(client, app_module, monkeypatch):
    model_id = app_module.local_llm.MODELS[0].id
    monkeypatch.setattr(app_module.local_llm.installer, "state",
                        {"status": "downloading", "model": model_id, "done": 1024 ** 3, "total": 4 * 1024 ** 3, "error": None})
    monkeypatch.setattr(app_module.asr_downloads, "status",
                        lambda: {"model": "v4_rnnt", "status": "downloading", "done": 0, "total": 100, "error": None})
    jobs = client.get("/api/jobs").get_json()["jobs"]
    llm, asr = jobs
    assert llm["kind"] == "download" and llm["progress"] == 25 and llm["cancellable"] is True
    assert "1.0 / 4.0 GB" in llm["label"] and llm["cancel_url"] == "/api/local-llm/cancel"
    assert asr["kind"] == "download" and asr["progress"] == 0 and asr["cancel_url"] == "/api/asr/download/cancel"


def test_recording_in_progress(client, app_module, monkeypatch):
    class FakeRecorder:
        def status(self):
            return {"recording": True, "recording_id": "r1", "elapsed": 724.0, "channels": {}}

    monkeypatch.setattr(app_module, "_recorder", FakeRecorder())
    body = client.get("/api/jobs").get_json()
    assert body["recording"]["elapsed"] == 724.0 and body["jobs"] == []


def test_a_running_transcription_can_be_cancelled(client, app_module, monkeypatch):
    """The job stops at its next progress report; the meeting keeps its audio and goes back to "recorded"."""
    import threading
    lib = app_module.library
    src = lib.create_source(lib.current_project()["id"], "recording", "Звонок", status="recorded")
    open(os.path.join(lib.source_dir(src), "mixed.wav"), "wb").write(b"RIFF")
    lib.update_source(src["id"], audio_file="mixed.wav")
    running = threading.Event()

    def slow(job_id, *a):
        running.set()
        for _ in range(500):
            app_module.set_progress(job_id, 10, "Transcribing…")
            time.sleep(0.01)
        pytest.fail("the job ignored the cancel")
    monkeypatch.setattr(app_module, "_transcribe", slow)
    job_id = client.post(f"/api/sources/{src['id']}/transcribe", json={}).get_json()["job_id"]
    assert running.wait(5)
    assert client.post(f"/api/jobs/{job_id}/cancel").status_code == 200
    assert wait_for(lambda: client.get(f"/job/{job_id}").get_json()["status"] == "cancelled")
    after = client.get(f"/api/sources/{src['id']}").get_json()
    assert after["status"] == "recorded" and not after["error"]
    assert os.path.exists(os.path.join(lib.source_dir(src), "mixed.wav"))
    assert client.post(f"/api/jobs/{job_id}/cancel").status_code == 409       # over already
    assert client.post("/api/jobs/nope/cancel").status_code == 404


def test_a_queued_transcription_can_be_cancelled(client, app_module, monkeypatch):
    import threading
    lib, gate, ran = app_module.library, threading.Event(), []
    pid = lib.current_project()["id"]
    monkeypatch.setattr(app_module, "_transcribe", lambda job_id, path, *a: (ran.append(path), gate.wait(5), {"segments": [], "text": ""})[2])
    ids = []
    for title in ("Первый", "Второй"):
        src = lib.create_source(pid, "recording", title, status="recorded")
        open(os.path.join(lib.source_dir(src), "mixed.wav"), "wb").write(b"RIFF")
        lib.update_source(src["id"], audio_file="mixed.wav")
        ids.append(client.post(f"/api/sources/{src['id']}/transcribe", json={}).get_json()["job_id"])
        assert wait_for(lambda: ran)
    assert client.post(f"/api/jobs/{ids[1]}/cancel").status_code == 200
    assert wait_for(lambda: client.get(f"/job/{ids[1]}").get_json()["status"] == "cancelled")
    gate.set()
    assert wait_for(lambda: client.get(f"/job/{ids[0]}").get_json()["status"] == "done")
    assert len(ran) == 1
