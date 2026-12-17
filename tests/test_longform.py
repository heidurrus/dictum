"""Long recordings: batches, the Apple GPU giving up, and joining the voice detector's pieces with their texts. Torch and
the model are stand-ins here."""
import contextlib
import sys
import types

import pytest

from core import longform


class FakeModel:
    """Answers with the length of each piece; `broken` makes the named device fail the way MPS does."""

    def __init__(self, device="cpu", broken=()):
        self._device = types.SimpleNamespace(type=device)
        self.broken, self.batches = broken, []

    def to(self, device):
        self._device = types.SimpleNamespace(type=device)


@pytest.fixture()
def engine(monkeypatch):
    monkeypatch.setattr(sys.modules["torch"], "inference_mode", contextlib.nullcontext, raising=False)
    monkeypatch.setattr(longform, "gpu_failed", False)
    released = []
    monkeypatch.setattr(longform, "release_device_memory", lambda device: released.append(getattr(device, "type", device)))

    def run(model, chunks):
        if model._device.type in model.broken:
            raise NotImplementedError("The operator is not implemented for the MPS device")
        model.batches.append(len(chunks))
        return [f"{len(c)}" for c in chunks]
    monkeypatch.setattr(longform, "_run_batch", run)
    return released


def test_texts_come_back_in_the_order_of_the_pieces(engine):
    model, seen = FakeModel(), []
    out = longform.transcribe_chunks(model, [[0] * n for n in (5, 50, 20)], batch_size=2, progress=lambda d, n: seen.append((d, n)))
    assert out == ["5", "50", "20"] and model.batches == [2, 1] and seen == [(2, 3), (3, 3)]


def test_the_apple_gpu_giving_up_moves_the_work_to_the_cpu(engine):
    model = FakeModel("mps", broken=("mps",))
    assert longform.transcribe_chunks(model, [[0] * 3, [0] * 4], batch_size=1) == ["3", "4"]
    assert model._device.type == "cpu" and longform.gpu_failed is True and "mps" in engine


def test_a_failure_on_the_cpu_is_a_failure(engine):
    with pytest.raises(NotImplementedError):
        longform.transcribe_chunks(FakeModel("cpu", broken=("cpu",)), [[0] * 3])
    assert longform.gpu_failed is False


def test_a_file_becomes_timed_lines_without_the_empty_ones(engine, monkeypatch):
    seen = {}

    def segment_audio_file(path, sr, device=None, vad_model_path=None):
        seen.update(path=path, device=device, vad=vad_model_path)
        return [[0] * 3, [0] * 4, [0] * 5], [(0.12345, 2.0), (2.5, 4.0), (9.0, 10.0)]
    monkeypatch.setitem(sys.modules, "gigaam.vad_utils", types.SimpleNamespace(segment_audio_file=segment_audio_file))
    monkeypatch.setattr(longform, "_run_batch", lambda model, chunks: [{3: " Привет. ", 4: "  ", 5: "Пока."}[len(c)] for c in chunks])
    assert longform.transcribe_file(FakeModel(), "call.wav", "/models/vad.ckpt") == [
        {"start": 0.123, "end": 2.0, "text": "Привет."}, {"start": 9.0, "end": 10.0, "text": "Пока."}]
    assert seen == {"path": "call.wav", "device": "cpu", "vad": "/models/vad.ckpt"}


def test_a_silent_file_is_an_empty_transcript(engine, monkeypatch):
    monkeypatch.setitem(sys.modules, "gigaam.vad_utils", types.SimpleNamespace(segment_audio_file=lambda *a, **k: ([], [])))
    assert longform.transcribe_file(FakeModel(), "silence.wav", "vad.ckpt") == []


def test_failed_jobs_leave_a_traceback_in_the_log(tmp_path, monkeypatch):
    import logging
    from core import paths
    monkeypatch.setenv("DICTUM_DATA_DIR", str(tmp_path))
    shared = logging.getLogger("workbench.jobs")
    for h in list(shared.handlers):          # the app module may already have attached its own file
        shared.removeHandler(h); h.close()
    log = paths.make_job_log()
    try:
        raise RuntimeError("Inference tensors cannot be saved for backward")
    except RuntimeError:
        log.exception("Transcription job %s failed", "j1")
    for h in log.handlers:
        h.flush()
    text = (tmp_path / "logs" / "jobs.log").read_text(encoding="utf-8")
    assert "job j1 failed" in text and "RuntimeError: Inference tensors" in text and "Traceback" in text
    for h in list(log.handlers):            # leave no handler on the shared logger for other tests
        log.removeHandler(h); h.close()


def test_chunks_are_batched_by_length_and_results_come_back_in_order():
    chunks = [[0] * 5, [0] * 50, [0] * 20, [0] * 40, [0] * 10]
    batches = longform.batches_by_length(chunks, 2)
    assert batches == [[1, 3], [2, 4], [0]], "longest first, so padding inside a batch is small"
    assert sorted(i for b in batches for i in b) == [0, 1, 2, 3, 4]
