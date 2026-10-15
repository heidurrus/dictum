"""Материалы rethought (5.0.10): Заметки is every note of the project (pasted text, each meeting's notes as the
meeting's own row shown as its notes, and one Шёпоты row for the project's whispers); a meeting's material text is its
recap and its notes, the transcript only when both are empty; a notes save schedules a debounced index pass; the
first read of a project's library this run schedules one when anything is unindexed; Спросить cites a hit on the
notes at the meeting's Заметки; the library never deletes a meeting, its notes or the whispers."""
import time

import pytest

from core import ask, index, materials
from core.store import MEETING_TEXT_CHARS, Store
from tests import fake_embed


@pytest.fixture()
def lib(app_module, monkeypatch, tmp_path):
    store = Store(root=str(tmp_path / "lib"), user="ba")
    monkeypatch.setattr(app_module, "library", store)
    monkeypatch.setattr(app_module, "schedule_index", lambda project_id, force_material=None: None)
    monkeypatch.setattr(app_module, "_backfill_indexed", set())
    return store


@pytest.fixture()
def pid(lib):
    return lib.ensure_default_project()["id"]


@pytest.fixture()
def indexed(monkeypatch):
    fake_embed.install(monkeypatch, index)


def meeting(lib, pid, lines, title="Созвон с дилером"):
    s = lib.create_source(pid, "transcript", title)
    lib.save_transcript(s["id"], {"text": " ".join(lines),
                                  "segments": [{"start": 10.0 * i, "end": 10.0 * i + 5, "speaker": "A", "text": t}
                                               for i, t in enumerate(lines)]})
    return s


def whisper(lib, pid, title, text=None):
    [w] = lib.add_whispers([{"kind": "note", "title": title, "text": text or title, "project_id": pid}], title)
    return w


def set_notes(lib, sid, text):
    return lib.update_notes(sid, lambda _old: text)


# ── Заметки ──────────────────────────────────────────────────────────────────

def test_notes_lists_pasted_text_meeting_notes_and_the_whispers_row(lib, pid):
    pasted = materials.import_text(lib, lib.get_project(pid), "Регламент ответа дилеру.", "Регламент")
    quiet = meeting(lib, pid, ["Привет"], title="Без заметок")
    s = meeting(lib, pid, ["Заявки дилеров"])
    assert [m["id"] for m in lib.list_materials(pid, kind="note")] == [pasted["id"]]
    set_notes(lib, s["id"], "Спросить про SLA дилеров.\n\nПроверить VIN.")
    w = whisper(lib, pid, "Позвонить дилеру")
    rows = lib.list_materials(pid, kind="note")
    by = {m["id"]: m for m in rows}
    assert quiet["id"] not in by and len(rows) == 3
    # the meeting's notes: the meeting's own row (no second id), shown as its notes, dated by the save, previewed
    mn = by[s["id"]]
    assert mn["material_kind"] == "meeting" and mn["shown_as"] == "notes" and mn["has_notes"] is True
    assert mn["notes_preview"].startswith("Спросить про SLA") and mn["notes_at"]
    # the whispers: one row, the hidden source, with the count and the latest
    [ws] = [m for m in rows if m["shown_as"] == "whispers"]
    assert ws["material_kind"] == "note" and ws["kind"] == "note" and ws["ext"] == "whispers"
    assert ws["whisper_count"] == 1 and ws["whispers_latest"] == ["Позвонить дилеру"] and ws["whispers_at"] == w["created_at"]
    assert by[pasted["id"]]["shown_as"] == "note"
    # the newest written first: the whisper, then the notes, then the pasted text
    assert [m["id"] for m in rows] == [ws["id"], s["id"], pasted["id"]]
    # Все материалы lists the meeting once, as a meeting, with its pencil mark; Встречи as its recap
    every = lib.list_materials(pid)
    assert [m["id"] for m in every].count(s["id"]) == 1
    [row] = [m for m in every if m["id"] == s["id"]]
    assert row["shown_as"] == "recap" and row["has_notes"] is True
    assert {m["id"]: m["shown_as"] for m in lib.list_materials(pid, kind="meeting")} == {s["id"]: "recap", quiet["id"]: "recap"}
    # the list search finds a meeting by its notes
    assert [m["id"] for m in lib.list_materials(pid, q="vin")] == [s["id"]]


def test_the_whispers_row_follows_the_whispers_and_is_back_filled(lib, pid, tmp_path):
    other = lib.create_project("Другой")["id"]
    assert lib.list_materials(pid, kind="note") == []                # no whispers, no hidden source: no row
    whisper(lib, None, "Без проекта")                                 # untagged: no project gets a row
    assert lib.list_materials(pid, kind="note") == [] and lib.list_materials(other, kind="note") == []
    a = whisper(lib, pid, "Первый")
    whisper(lib, pid, "Второй")
    [ws] = lib.list_materials(pid, kind="note")
    assert ws["whisper_count"] == 2 and ws["whispers_latest"] == ["Второй", "Первый"]
    assert lib.get_material(ws["id"])["text"].split("\n") == ["Второй", "Первый"]
    assert lib.whisper_source(pid)["id"] == ws["id"]                 # one hidden source, the one questions quote
    lib.delete_whisper(a["id"])
    assert lib.list_materials(pid, kind="note")[0]["whisper_count"] == 1
    lib.delete_whisper(a["id"], restore=True)
    lib.update_whisper(a["id"], project_id=other)                     # moved: the other project gets its row
    assert lib.list_materials(other, kind="note")[0]["whisper_count"] == 1
    assert lib.list_materials(pid, kind="note")[0]["whisper_count"] == 1
    # back-fill: a database whose project has whispers but no row gets the row (and the source) on open
    import sqlite3
    db = sqlite3.connect(lib.db_path)
    db.execute("DELETE FROM materials WHERE source_id IN (SELECT id FROM sources WHERE kind = 'note')")
    db.execute("DELETE FROM sources WHERE kind = 'note'")
    db.commit()
    db.close()
    assert lib.list_materials(pid, kind="note") == []
    again = Store(root=lib.root, user="ba")
    [ws] = again.list_materials(pid, kind="note")
    assert ws["shown_as"] == "whispers" and ws["whisper_count"] == 1
    assert len([m for m in again.list_materials(pid) if m["shown_as"] == "whispers"]) == 1
    Store(root=lib.root, user="ba")                                   # idempotent
    assert len(again.list_materials(pid, kind="note")) == 1


# ── a meeting's text: recap, then notes, then the transcript ─────────────────

def test_a_meetings_text_is_recap_then_notes_else_the_transcript(lib, pid):
    s = meeting(lib, pid, ["Слово " * 50])
    m = lib.get_material(s["id"])
    assert m["text_from"] == "transcript" and m["text"].startswith("Слово")
    set_notes(lib, s["id"], "Заметка: проверить VIN.")
    m = lib.get_material(s["id"])
    assert m["text_from"] == "notes" and m["text"] == "Заметка: проверить VIN."
    lib.add_summary(s["id"], "claude", "x", "Резюме: срок ответа два часа.")
    m = lib.get_material(s["id"])
    assert m["text_from"] == "recap_notes" and m["text"] == "Резюме: срок ответа два часа.\n\nЗаметка: проверить VIN."
    assert m["parts"] == [("recap", "Резюме: срок ответа два часа."), ("notes", "Заметка: проверить VIN.")]
    assert m["recap_preview"].startswith("Резюме") and m["notes_preview"].startswith("Заметка")
    set_notes(lib, s["id"], "")
    assert lib.get_material(s["id"])["text_from"] == "recap"
    # the cap: the recap first, the notes take what is left
    set_notes(lib, s["id"], "н" * MEETING_TEXT_CHARS)
    m = lib.get_material(s["id"])
    assert len(m["text"]) == MEETING_TEXT_CHARS + 2 and m["text"].startswith("Резюме")       # + the blank line
    assert sum(len(t) for _p, t in m["parts"]) == MEETING_TEXT_CHARS


def test_index_chunks_recap_and_notes_apart_and_follows_the_notes(lib, pid, monkeypatch):
    seen = []
    fake_embed.install(monkeypatch, index, seen)
    s = meeting(lib, pid, ["Дилер спросил про заявки"])
    lib.add_summary(s["id"], "claude", "x", "Итог: заявки за два часа.")
    set_notes(lib, s["id"], "Уточнить VIN у дилера.")
    index.index_project(lib, pid)
    assert [c["text"] for c in lib.material_chunks(s["id"])] == ["Итог: заявки за два часа.", "Уточнить VIN у дилера."]
    seen.clear()
    set_notes(lib, s["id"], "Уточнить VIN у дилера. Позвонить в среду.")
    assert index.index_project(lib, pid)["materials"] == 1
    assert seen == [["Уточнить VIN у дилера. Позвонить в среду."]]          # only the changed chunk is embedded


# ── the index triggers ───────────────────────────────────────────────────────

def test_a_notes_save_schedules_one_debounced_index_pass(client, app_module, lib, pid, monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "schedule_index", lambda project_id, force_material=None: calls.append(project_id))
    monkeypatch.setattr(app_module, "NOTES_INDEX_DELAY", 0.3)
    s = meeting(lib, pid, ["Привет"])
    for text in ("а", "аб", "абв"):
        assert client.put(f"/api/sources/{s['id']}/notes", json={"text": text}).status_code == 200
        time.sleep(0.05)
    assert client.post(f"/api/sources/{s['id']}/notes/append", json={"line": "где"}).status_code == 200
    assert calls == []                                                 # still typing: nothing yet
    time.sleep(0.8)
    assert calls == [pid]                                              # once, after the last save
    # a source that is not in the library (still recording) schedules nothing
    rec = lib.create_source(pid, "recording", "Запись", status="recording")
    assert client.put(f"/api/sources/{rec['id']}/notes", json={"text": "живые заметки"}).status_code == 200
    time.sleep(0.6)
    assert calls == [pid]


def test_the_first_read_of_the_library_schedules_a_pass_once_per_run(client, app_module, lib, pid, monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "schedule_index", lambda project_id, force_material=None: calls.append(project_id) or "job-1")
    assert client.get(f"/api/projects/{pid}/materials").get_json()["index_job"] is None    # nothing to index
    assert calls == []
    monkeypatch.setattr(app_module, "_backfill_indexed", set())
    meeting(lib, pid, ["Привет"])                                                          # back-filled, unindexed
    assert lib.unindexed_materials(pid) == 1
    assert client.get(f"/api/projects/{pid}/materials").get_json()["index_job"] == "job-1"
    assert client.get(f"/api/projects/{pid}/materials").get_json()["index_job"] is None    # at most once per run
    assert calls == [pid]


def test_the_graph_says_how_many_materials_are_indexed(client, lib, pid, indexed):
    s = meeting(lib, pid, ["Дилер спросил про заявки"])
    g = client.get(f"/api/projects/{pid}/materials/graph").get_json()
    assert g["available"] is True and g["indexed"] == 0 and [n["id"] for n in g["nodes"]] == [s["id"]]
    index.index_project(lib, pid)
    assert client.get(f"/api/projects/{pid}/materials/graph").get_json()["indexed"] == 1


# ── Спросить ─────────────────────────────────────────────────────────────────

Q = "Когда уточнить VIN у дилера?"


def _notes_project(lib, pid):
    s = meeting(lib, pid, ["Обсудили погоду и отпуск."], title="Планёрка")
    lib.add_summary(s["id"], "claude", "x", "Итог: обсудили отпуск.")
    set_notes(lib, s["id"], "Уточнить VIN у дилера до среды.")
    index.index_project(lib, pid)
    return s


def test_ask_cites_a_notes_hit_on_the_meetings_notes(lib, pid, indexed):
    s = _notes_project(lib, pid)
    found = ask.retrieve(lib, pid, Q, context_only=True, materials_only=True)
    [src] = [x for x in found["sources"] if x["entity_id"] == s["id"]]
    assert src["entity"] == "segment" and src["locator"] == ask.NOTES and "VIN" in src["text"]
    assert "part" not in src and "kind" not in src
    _text, cites = ask.parse_citations(f"До среды [Источник {src['n']}].", found["sources"])
    assert cites[0]["locator"] == "notes" and cites[0]["entity_id"] == s["id"]
    ev = ask._evidence(lib, src)
    assert ev["source_id"] == s["id"] and ev["segment_idx"] is None and "VIN" in ev["quote"]
    # one source for the meeting, also with the transcript windows in play
    found = ask.retrieve(lib, pid, Q, context_only=True)
    assert len([x for x in found["sources"] if x["entity_id"] == s["id"]]) == 1


def test_ask_without_the_index_finds_the_notes_by_keyword(lib, pid, indexed, monkeypatch):
    s = _notes_project(lib, pid)
    monkeypatch.setattr(index, "available", lambda: False)
    found = ask.retrieve(lib, pid, Q, context_only=True)
    [src] = [x for x in found["sources"] if x["entity_id"] == s["id"]]
    assert src["locator"] == "notes" and "VIN" in src["text"] and found["indexed"] is False
    lib.update_material(s["id"], in_context=False)                    # out of context: not even by keyword
    assert s["id"] not in {x["entity_id"] for x in ask.retrieve(lib, pid, Q, context_only=True)["sources"]}


# ── what the library refuses ─────────────────────────────────────────────────

def test_the_library_never_deletes_a_meeting_its_notes_or_the_whispers(client, lib, pid):
    s = meeting(lib, pid, ["Привет"])
    set_notes(lib, s["id"], "Мои заметки")
    whisper(lib, pid, "Шёпот")
    [ws] = [m for m in lib.list_materials(pid, kind="note") if m["shown_as"] == "whispers"]
    r = client.delete(f"/api/materials/{s['id']}")
    assert r.status_code == 400 and "Meetings" in r.get_json()["error"]
    r = client.delete(f"/api/materials/{ws['id']}")
    assert r.status_code == 400 and "Whisper" in r.get_json()["error"]
    assert lib.notes(s["id"])[0] == "Мои заметки" and lib.get_source(ws["id"])["deleted_at"] is None
    assert lib.list_whispers()[0]["title"] == "Шёпот"
    rows = client.get(f"/api/projects/{pid}/materials?kind=note").get_json()["materials"]
    assert {(m["id"], m["shown_as"]) for m in rows} == {(s["id"], "notes"), (ws["id"], "whispers")}
    # a meeting's notes stay out of the meetings list and the stats as before
    assert [x["id"] for x in lib.list_sources(pid)] == [s["id"]]
    assert lib.storage_counts()["materials"] == 0
