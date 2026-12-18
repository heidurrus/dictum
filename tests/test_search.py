"""Keyword search: one FTS5 index over meeting lines and notes, and word forms (core/search.py)."""
import io
import sqlite3

import pytest

from core import search
from core.search import SNIPPET_CLOSE, SNIPPET_OPEN
from core.store import Store


@pytest.fixture()
def lib(app_module, monkeypatch, tmp_path):
    store = Store(root=str(tmp_path / "lib"), user="ba")
    monkeypatch.setattr(app_module, "library", store)
    return store


@pytest.fixture()
def pid(lib):
    return lib.ensure_default_project()["id"]


def meeting(lib, pid, title, *lines):
    sid = lib.create_source(pid, "transcript", title)["id"]
    lib.save_transcript(sid, {"text": " ".join(lines),
                              "segments": [{"speaker": "SPEAKER_00", "start": float(i), "end": i + 1.0, "text": t}
                                           for i, t in enumerate(lines)]})
    return sid


def hits(client, pid, q):
    return client.get(f"/api/projects/{pid}/search", query_string={"q": q}).get_json()["hits"]


def test_search_spans_a_meeting_line_and_a_note(client, lib, pid):
    sid = meeting(lib, pid, "Звонок с дилером", "Добрый день", "Заявки дилеров приходят по почте")
    lib.update_notes(sid, lambda _: "- спросить про заявки на гарантию")
    got = hits(client, pid, "заявк")
    by = {h["entity"]: h for h in got}
    assert set(by) == {"segment", "note"}
    seg = by["segment"]
    assert seg["source_id"] == sid and seg["idx"] == 1 and seg["start"] == 1.0 and seg["title"] == "Звонок с дилером"
    assert SNIPPET_OPEN + "Заявки" + SNIPPET_CLOSE in seg["snippet"]
    assert by["note"]["id"] == sid and by["note"]["source_id"] == sid
    # every word must match, each as a prefix; case and script do not matter
    assert {h["entity"] for h in hits(client, pid, "ДИЛЕР почт")} == {"segment"}
    assert hits(client, pid, "нет-такого") == []
    assert hits(client, pid, "   ") == []
    assert len(hits(client, pid, '"заявки* (')) == 2                  # FTS syntax in the query is just words
    assert hits(client, pid, "заявки OR почта") == []                  # "or" is a word to find, not an operator


def test_deleted_sources_drop_out_and_come_back(client, lib, pid):
    sid = meeting(lib, pid, "Встреча", "Экспорт в Excel")
    lib.delete_source(sid)
    assert hits(client, pid, "excel") == []
    lib.restore_source(sid)
    assert len(hits(client, pid, "excel")) == 1


def test_edits_and_retranscription_reindex(client, lib, pid):
    sid = meeting(lib, pid, "Встреча", "Старое слово")
    lib.edit_segment(sid, 0, "Новое слово")
    assert hits(client, pid, "старое") == [] and len(hits(client, pid, "новое")) == 1
    lib.save_transcript(sid, {"segments": [{"text": "Совсем другое"}]})
    assert hits(client, pid, "новое") == [] and len(hits(client, pid, "другое")) == 1


def test_projects_do_not_see_each_other(client, lib, pid):
    other = lib.create_project("Другой")
    meeting(lib, other["id"], "Чужая", "Секретный проект")
    assert hits(client, pid, "секретный") == []
    assert len(hits(client, other["id"], "секретный")) == 1
    assert client.get("/api/projects/nope/search?q=x").status_code == 404


def test_migration_backfills_an_older_database(tmp_path):
    lib = Store(root=str(tmp_path / "lib"), user="ba")
    pid = lib.ensure_default_project()["id"]
    sid = meeting(lib, pid, "Встреча", "Ранняя запись про склад")
    lib.update_notes(sid, lambda _: "заметка про склад")
    with sqlite3.connect(lib.db_path) as c:              # a v9 database from before the index
        c.execute("DROP TABLE search")
    again = Store(root=str(tmp_path / "lib"), user="ba")
    assert sorted(h["entity"] for h in again.search(pid, "склад")) == ["note", "segment"]
    Store(root=str(tmp_path / "lib"), user="ba")         # idempotent: a second start does not index twice
    assert len(again.search(pid, "склад")) == 2


def test_search_limit(client, lib, pid):
    meeting(lib, pid, "Много", *[f"строка про отчёт {i}" for i in range(40)])
    assert len(hits(client, pid, "отчёт")) == 30
    assert len(client.get(f"/api/projects/{pid}/search?q=отчёт&limit=5").get_json()["hits"]) == 5
    assert client.get(f"/api/projects/{pid}/search?q=x&limit=abc").status_code == 400


def test_upload_of_a_text_source_is_searchable(client, lib, pid):
    client.post("/transcribe", data={"audio": (io.BytesIO("Письмо про интеграцию с 1С".encode()), "Письмо.txt"),
                                     "project_id": pid}, content_type="multipart/form-data")
    assert [h["entity"] for h in hits(client, pid, "интеграц")] == ["segment"]


@pytest.mark.parametrize("query, text, found", [
    ("заявка", "Пришло сорок заявок", True),
    ("заявок", "Одна заявка", True),
    ("лимитами", "Кто согласует лимиты?", True),
    ("meeting", "We had two meetings", True),
    ("дилер", "ДИЛЕРОВ стало больше", True),
    ("банк лимит", "Лимиты согласует банк", True),
    ("банк склад", "Лимиты согласует банк", False),              # every word has to be there
    ("отчет", "Готов отчёт", True),
])
def test_word_forms(query, text, found):
    assert search.contains(text, search.stems(query)) is found


def test_forms_are_found_through_the_index_too(client, lib, pid):
    meeting(lib, pid, "Встреча", "Заявок приходит сорок в день", "Про склад не говорили")
    assert len(hits(client, pid, "заявка")) == 1 and len(hits(client, pid, "заявками")) == 1


def test_yo_and_ye_are_the_same_letter(client, lib, pid):
    meeting(lib, pid, "Встреча", "Отчёт готов", "Прислал отчет")
    assert len(hits(client, pid, "отчет")) == len(hits(client, pid, "отчёты")) == 2
