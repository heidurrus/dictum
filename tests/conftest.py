"""Test setup: stub the heavy ML stack (torch and the speech package) so the Flask app imports
anywhere, including CI machines without a GPU or model weights."""
import os
import sys
import tempfile
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _install_stubs():
    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(is_available=lambda: False, get_device_name=lambda i: None)
    torch.backends = types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: False))
    torch.device = lambda name: name
    utils = types.ModuleType("torch.utils")
    data = types.ModuleType("torch.utils.data")
    data.DataLoader = object
    torch.utils = utils
    utils.data = data

    gigaam = types.ModuleType("gigaam")
    gigaam.load_model = lambda name: None
    gigaam.format_time = lambda seconds: f"{int(seconds // 60):02d}:{seconds % 60:05.2f}"
    preprocess = types.ModuleType("gigaam.preprocess")
    preprocess.load_audio = lambda path: None
    preprocess.SAMPLE_RATE = 16000
    gutils = types.ModuleType("gigaam.utils")
    gutils.AudioDataset = object

    sys.modules.update({
        "torch": torch, "torch.utils": utils, "torch.utils.data": data,
        "gigaam": gigaam, "gigaam.preprocess": preprocess, "gigaam.utils": gutils,
    })


_install_stubs()
os.environ["DICTUM_DATA_DIR"] = tempfile.mkdtemp(prefix="dictum-test-")


def install_models(*ids, root=None):
    """Empty files under the names of the speech models, so the app takes them for installed and downloads nothing."""
    from core import asr_models
    root = root or os.path.join(os.environ["DICTUM_DATA_DIR"], "models", "gigaam")
    os.makedirs(root, exist_ok=True)
    for model_id in ids or asr_models.BY_ID:
        for path in asr_models.files_of(model_id, root):
            open(path, "ab").close()


install_models()


@pytest.fixture()
def app_module():
    import app as app_module
    return app_module


@pytest.fixture()
def client(app_module):
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


@pytest.fixture()
def lib(app_module, monkeypatch, tmp_path):
    """A fresh library per test."""
    from core.store import Store
    store = Store(root=str(tmp_path / "lib"), user="ba")
    monkeypatch.setattr(app_module, "library", store)
    return store


@pytest.fixture()
def recording_app(app_module, monkeypatch):
    """The app with two tone generators for a microphone and the system audio."""
    from tests.test_recorder import tone_source
    monkeypatch.setattr(app_module, "microphone_access", lambda: (True, None))
    monkeypatch.setattr(app_module, "_mic_source", lambda idx: tone_source(1000))
    monkeypatch.setattr(app_module, "_system_source", lambda: tone_source(2000))
    monkeypatch.setattr(app_module, "_recorder", None)
    monkeypatch.setitem(app_module._session, "source_id", None)
    monkeypatch.setitem(app_module._session, "live", None)
    yield app_module
    with app_module._recorder_lock:
        rec = app_module._recorder
    if rec is not None and rec.recording:
        rec.stop()


def pytest_runtest_logreport(report):
    """On GitHub Actions, turn each failure into an annotation (readable without the raw log)."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or not report.failed:
        return
    path, line, _ = report.location
    text = str(report.longrepr).strip().splitlines()
    message = " | ".join(text[-6:])[:900].replace("%", "%25").replace("\r", "").replace("\n", " ")
    sys.__stdout__.write(f"\n::error file={path},line={(line or 0) + 1},title={report.nodeid.replace('::', ' · ')}::{message}\n")
    sys.__stdout__.flush()
