"""Correcting a line, moving a project to another computer in one file, and the interface language of the skills."""
import io

import pytest

from core.store import Store, StoreError
from tests.test_library_api import import_vtt


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DICTUM_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture()
def lib(app_module, monkeypatch, tmp_path):
    s = Store(root=str(tmp_path / "lib"), user="ba")
    monkeypatch.setattr(app_module, "library", s)
    return s


def test_correcting_a_segment_keeps_the_original(client, lib):
    sid = import_vtt(client)["source_id"]
    before = client.get(f"/api/sources/{sid}").get_json()["segments"][0]
    assert client.patch(f"/api/sources/{sid}/segments/0", json={"text": "Доброе утро"}).status_code == 200
    seg = client.get(f"/api/sources/{sid}").get_json()["segments"][0]
    assert seg["corrected"] and seg["text"] == "Доброе утро"
    [entry] = [e for e in lib.audit("source", sid) if e["action"] == "edit_segment"]
    assert before["text"] in str(entry["before"])
    with pytest.raises(StoreError):
        lib.edit_segment(sid, 0, "  ")


def test_a_project_moves_to_another_library_in_one_file(client, lib, app_module, tmp_path, monkeypatch):
    pid = lib.current_project()["id"]
    sid = import_vtt(client)["source_id"]
    lib.update_notes(sid, lambda _: "- перезвонить")
    with open(f"{lib.source_dir(lib.get_source(sid))}/mic.wav", "wb") as f:
        f.write(b"RIFF-audio")
    data = client.get(f"/api/projects/{pid}/export.zip").data
    upload = lambda: client.post("/api/projects/import", data={"file": (io.BytesIO(data), "p.zip")},  # noqa: E731
                                 content_type="multipart/form-data")
    assert upload().status_code == 400, "already in the library"
    other = Store(root=str(tmp_path / "other"), user="ba")
    monkeypatch.setattr(app_module, "library", other)
    assert upload().status_code == 200
    moved = client.get(f"/api/sources/{sid}").get_json()
    assert moved["notes"] == "- перезвонить" and moved["segments"][0]["text"] == "Добрый день"
    with open(f"{other.source_dir(other.get_source(sid))}/mic.wav", "rb") as f:
        assert f.read() == b"RIFF-audio"


def test_skills_come_in_the_interface_language(client, lib):
    title = lambda lang: next(s["title"] for s in client.get(f"/api/skills?lang={lang}").get_json()["skills"]  # noqa: E731
                              if s["name"] == "recap-brief")
    assert title("ru") == "Резюме встречи: кратко" and title("en") == "Meeting recap: brief"
