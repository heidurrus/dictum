"""Speech models: listing, verified downloads with progress, cancel, delete, and the files of earlier versions."""
import hashlib
import io
import time

import pytest

from core import asr_models
from core.asr_models import AsrModelError, Downloader, delete_model, list_models

WEIGHTS, VAD = b"w" * 3000, b"v" * 50


class FakeResponse(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


@pytest.fixture()
def server(monkeypatch):
    """The published files in memory, with the catalogue's checksums set to match them."""
    files = {"vad.ckpt": VAD}
    for model_id in asr_models.BY_ID:
        monkeypatch.setitem(asr_models.BY_ID[model_id], "md5", hashlib.md5(WEIGHTS).hexdigest())
        files[model_id + ".ckpt"] = WEIGHTS
        for head in ("raw", "e2e"):
            files[f"{model_id}_{head}_tokenizer.model"] = head.encode()
    monkeypatch.setattr(asr_models, "VAD_MD5", hashlib.md5(VAD).hexdigest())
    asked = []

    def open_(url, timeout=0):
        time.sleep(open_.delay)
        asked.append(url.rsplit("/", 1)[1])
        return FakeResponse(files[asked[-1]])
    open_.delay, open_.files, open_.asked = 0, files, asked
    return open_


def wait(d, timeout=5):
    t = time.time()
    while d.busy() and time.time() - t < timeout:
        time.sleep(0.02)
    return d.status()


def test_the_default_model_is_v4_and_multilingual_is_a_second_one():
    assert asr_models.FOR_LANG == {"ru": "v4_rnnt", "multi": "multilingual_v2_rnnt"}
    assert [m["id"] for m in asr_models.CATALOG if m.get("recommended")] == ["v4_rnnt"]


def test_download_brings_weights_both_tokenizers_and_the_voice_detector(tmp_path, server):
    d = Downloader(str(tmp_path), opener=server)
    d.start("v4_rnnt")
    st = wait(d)
    assert st["status"] == "done" and st["done"] == st["total"] == len(WEIGHTS)
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "v4_rnnt.ckpt", "v4_rnnt_e2e_tokenizer.model", "v4_rnnt_raw_tokenizer.model", "vad.ckpt"]
    v4, multi = list_models(str(tmp_path), d)
    assert v4["installed"] and v4["size_on_disk"] == len(WEIGHTS) and v4["label"] == "GigaAM v4"
    assert not multi["installed"] and multi["size_on_disk"] == 0


def test_a_second_model_reuses_the_voice_detector_and_outlives_the_first(tmp_path, server):
    d = Downloader(str(tmp_path), opener=server)
    for model_id in ("v4_rnnt", "multilingual_v2_rnnt"):
        d.start(model_id)
        assert wait(d)["status"] == "done"
    assert server.asked.count("vad.ckpt") == 1
    assert delete_model("v4_rnnt", str(tmp_path)) == 3
    assert [m["installed"] for m in list_models(str(tmp_path))] == [False, True]
    with pytest.raises(AsrModelError):
        delete_model("v3_ctc", str(tmp_path))


@pytest.mark.parametrize("name", ["v4_rnnt.ckpt", "vad.ckpt"])
def test_a_damaged_file_is_rejected_and_removed(tmp_path, server, name):
    server.files[name] = b"damaged"
    d = Downloader(str(tmp_path), opener=server)
    d.start("v4_rnnt")
    st = wait(d)
    assert st["status"] == "error" and "checksum" in st["error"]
    assert not (tmp_path / name).exists() and not list(tmp_path.glob("*.part"))
    assert not asr_models.installed("v4_rnnt", str(tmp_path))


def test_an_interrupted_download_goes_on_with_the_missing_files(tmp_path, server):
    tokenizer = server.files.pop("v4_rnnt_e2e_tokenizer.model")
    d = Downloader(str(tmp_path), opener=server)
    d.start("v4_rnnt")
    assert wait(d)["status"] == "error"
    server.files["v4_rnnt_e2e_tokenizer.model"] = tokenizer
    d.start("v4_rnnt")
    assert wait(d)["status"] == "done" and server.asked.count("v4_rnnt.ckpt") == 1


def test_cancel_stops_the_download_and_leaves_nothing(tmp_path, server):
    server.delay = 0.1
    d = Downloader(str(tmp_path), opener=server)
    d.start("v4_rnnt")
    with pytest.raises(AsrModelError):
        d.start("multilingual_v2_rnnt")                       # one at a time
    d.cancel()
    assert wait(d)["status"] == "cancelled"
    assert not list(tmp_path.iterdir())


def test_files_of_earlier_versions_are_found_and_nothing_else(tmp_path, server):
    Downloader(str(tmp_path), opener=server).fetch_all("v4_rnnt")
    for name in ("v3_e2e_rnnt.ckpt", "v3_e2e_rnnt_tokenizer.model", "multilingual_ctc.ckpt", "someone_elses.ckpt"):
        (tmp_path / name).write_bytes(b"old")
    old = asr_models.old_files(str(tmp_path))
    assert sorted(p.rsplit("/", 1)[-1].rsplit("\\", 1)[-1] for p in old) == [
        "multilingual_ctc.ckpt", "v3_e2e_rnnt.ckpt", "v3_e2e_rnnt_tokenizer.model"]
