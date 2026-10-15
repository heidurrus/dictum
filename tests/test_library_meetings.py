"""Meetings in Материалы (5.0.9): a meeting that reaches "ready" is also a material of kind "meeting" (made when the
transcript lands, back-filled on open), carrying its recap or else its transcript; it is indexed, labelled, in the
graph and "Похожие материалы"; Спросить merges its recap and transcript hits into one source and its in-context switch
governs both; it cannot be added, synced or deleted from the library, and deleting the meeting hides it."""
import io
import sqlite3

import pytest

from core import ask, index, materials
from core.store import MEETING_TEXT_CHARS, Store
from tests import fake_embed


@pytest.fixture()
def lib(app_module, monkeypatch, tmp_path):
    store = Store(root=str(tmp_path / "lib"), user="ba")
    monkeypatch.setattr(app_module, "library", store)
    monkeypatch.setattr(app_module, "schedule_index", lambda project_id, force_material=None: None)
    return store


@pytest.fixture()
def pid(lib):
    return lib.ensure_default_project()["id"]


@pytest.fixture()
def indexed(monkeypatch):
    fake_embed.install(monkeypatch, index)


def meeting(lib, pid, lines, title="Созвон с дилером", kind="transcript"):
    s = lib.create_source(pid, kind, title)
    lib.save_transcript(s["id"], {"text": " ".join(lines),
                                  "segments": [{"start": 10.0 * i, "end": 10.0 * i + 5, "speaker": "A", "text": t}
                                               for i, t in enumerate(lines)]})
    return s


def note(lib, pid, text, title):
    return materials.import_text(lib, lib.get_project(pid), text, title)


# ── the row ──────────────────────────────────────────────────────────────────

def test_a_meeting_becomes_a_material_when_it_is_ready(lib, pid):
    s = lib.create_source(pid, "recording", "Запись", status="recording")
    assert lib.list_materials(pid) == []                       # still recording: not in the library
    lib.save_transcript(s["id"], {"text": "Добрый день", "segments": [{"start": 0, "end": 1, "text": "Добрый день"}]})
    [m] = lib.list_materials(pid)
    assert m["id"] == s["id"] and m["material_kind"] == "meeting" and m["ext"] == "meeting"
    assert m["in_context"] is True and m["path"] is None and m["url"] is None and m["kind"] == "recording"
    assert lib.list_materials(pid, kind="meeting")[0]["id"] == s["id"] and lib.list_materials(pid, kind="note") == []
    # transcribed again: still one row, the BA's in-context choice kept
    lib.update_material(s["id"], in_context=False)
    lib.save_transcript(s["id"], {"text": "Снова", "segments": [{"text": "Снова"}]})
    [m] = lib.list_materials(pid)
    assert m["in_context"] is False
    # a failed transcription never becomes one; the whisper note source is the Шёпоты note row (5.0.10), not a meeting
    f = lib.create_source(pid, "audio", "Битый файл")
    lib.fail_source(f["id"], "boom")
    ws = lib.whisper_source(pid)["id"]
    lib.add_note_line(ws, "шепнул")
    assert [x["id"] for x in lib.list_materials(pid, kind="meeting")] == [s["id"]]
    assert [(x["id"], x["shown_as"]) for x in lib.list_materials(pid, kind="note")] == [(ws, "whispers")]
    # the meetings list and the stats count are untouched
    assert [x["id"] for x in lib.list_sources(pid)] == [f["id"], s["id"]]
    assert lib.storage_counts()["materials"] == 0


def test_an_imported_transcript_is_in_the_library_through_the_route(client, lib, pid):
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n<v SPEAKER_00>Нужна карточка клиента</v>\n".encode()
    sid = client.post("/transcribe", data={"audio": (io.BytesIO(vtt), "Встреча.vtt")},
                      content_type="multipart/form-data").get_json()["source_id"]
    rows = client.get(f"/api/projects/{pid}/materials?kind=meeting").get_json()["materials"]
    assert [r["id"] for r in rows] == [sid] and rows[0]["text_from"] == "transcript"
    body = client.get(f"/api/sources/{sid}").get_json()
    assert body["in_library"] is True and body["labels"] == []


def test_back_fill_on_open_inserts_only_missing_rows_and_never_touches_the_meeting(lib, pid, tmp_path):
    ready = meeting(lib, pid, ["Срок ответа два часа"])
    deleted = meeting(lib, pid, ["Удалённая встреча"], title="Удалённая")
    lib.delete_source(deleted["id"])
    lib.create_source(pid, "audio", "В очереди")               # processing: not a material
    with sqlite3.connect(lib.db_path) as c:                     # a database from before 5.0.9
        c.execute("DELETE FROM materials")
        before = c.execute("SELECT * FROM segments ORDER BY source_id, idx").fetchall()
        texts = c.execute("SELECT id, text, status FROM sources ORDER BY id").fetchall()
    again = Store(root=lib.root, user="ba")
    assert [m["id"] for m in again.list_materials(pid)] == [ready["id"]]
    again.update_material(ready["id"], in_context=False)
    Store(root=lib.root, user="ba")                             # idempotent: the BA's choice stays
    assert again.get_material(ready["id"])["in_context"] is False
    with sqlite3.connect(lib.db_path) as c:
        assert c.execute("SELECT * FROM segments ORDER BY source_id, idx").fetchall() == before
        assert c.execute("SELECT id, text, status FROM sources ORDER BY id").fetchall() == texts
        assert c.execute("SELECT COUNT(*) FROM materials WHERE material_kind = 'meeting'").fetchone()[0] == 1


def test_an_imported_project_from_before_gets_its_meetings(lib, pid):
    meeting(lib, pid, ["Строка"])
    data = lib.export_project(pid)
    data["tables"]["materials"] = []
    data["tables"]["projects"][0]["id"] = "p2"
    for t in ("sources", "segments"):
        for r in data["tables"][t]:
            r["project_id" if t == "sources" else "source_id"] = (
                "p2" if t == "sources" else r["source_id"] + "-2")
            if t == "sources":
                r["id"] += "-2"
    new = lib.import_project(data)
    assert [m["material_kind"] for m in lib.list_materials(new["id"])] == ["meeting"]


# ── the text it carries ──────────────────────────────────────────────────────

def test_the_text_is_the_newest_recap_else_the_transcript_capped(lib, pid):
    long = ["Слово " * 400] * 10                                 # 24 000 characters of transcript
    s = meeting(lib, pid, long)
    m = lib.get_material(s["id"])
    assert m["text_from"] == "transcript" and len(m["text"]) == MEETING_TEXT_CHARS == m["size"] == m["chars"]
    assert m["text"].startswith("Слово")
    lib.add_summary(s["id"], "claude", "x", "## Итоги\nДоговорились о сроке ответа.", style="bullets")
    m = lib.get_material(s["id"])
    assert m["text_from"] == "recap" and m["text"].startswith("## Итоги") and m["size"] == len(m["text"])
    lib.add_summary(s["id"], "claude", "x", "Кратко: срок ответа два часа.", style="brief")
    assert lib.get_material(s["id"])["text"] == "Кратко: срок ответа два часа."      # any style, the newest
    [row] = lib.list_materials(pid, q="два часа")                                     # the list search sees the recap
    assert row["id"] == s["id"] and row["text_from"] == "recap" and "text" not in row


def test_the_preview_is_the_recap(client, lib, pid):
    s = meeting(lib, pid, ["Привет"])
    lib.add_summary(s["id"], "claude", "x", "Резюме встречи")
    body = client.get(f"/api/materials/{s['id']}").get_json()
    assert body["preview"] == "Резюме встречи" and body["text_from"] == "recap" and body["has_file"] is False


# ── the index: chunks, labels, related, graph ────────────────────────────────

def test_index_embeds_the_recap_and_re_embeds_when_it_changes(lib, pid, monkeypatch):
    seen = []
    fake_embed.install(monkeypatch, index, seen)
    s = meeting(lib, pid, ["Дилер спросил про заявки"])
    lib.add_summary(s["id"], "claude", "x", "Договорились: заявки дилеров обрабатываются за два часа.")
    out = index.index_project(lib, pid)
    assert out["materials"] == 1 and out["meetings"] == 1
    assert [c["text"] for c in lib.material_chunks(s["id"])] == ["Договорились: заявки дилеров обрабатываются за два часа."]
    assert lib.embeddings("segment", s["id"])                   # the transcript windows stay for Ask
    seen.clear()
    assert index.index_project(lib, pid)["materials"] == 0 and seen == []
    lib.add_summary(s["id"], "claude", "x", "Новое резюме про заявки.", style="brief")
    assert index.index_project(lib, pid)["materials"] == 1
    assert seen == [["Новое резюме про заявки."]]


def test_a_meeting_has_related_materials_labels_and_a_graph_node(client, lib, pid, indexed):
    sla = note(lib, pid, "Заявки дилеров обрабатываются за два часа. Срок ответа дилеру фиксирован.", "SLA")
    other = note(lib, pid, "Отпуск сотрудников планируется весной.", "Отпуска")
    s = meeting(lib, pid, ["Привет"])
    lib.add_summary(s["id"], "claude", "x", "Заявки дилеров обрабатываются за два часа, срок ответа дилеру.")
    index.index_project(lib, pid)
    rel = client.get(f"/api/materials/{s['id']}/related").get_json()["related"]
    assert rel[0]["id"] == sla["id"] and other["id"] not in [r["id"] for r in rel[:1]]
    back = client.get(f"/api/materials/{sla['id']}/related").get_json()["related"]
    assert back[0]["id"] == s["id"] and back[0]["kind"] == "meeting" and back[0]["ext"] == "meeting"
    g = client.get(f"/api/projects/{pid}/materials/graph").get_json()
    node = next(n for n in g["nodes"] if n["id"] == s["id"])
    assert node["kind"] == "meeting" and node["ext"] == "meeting"
    assert any({e["a"], e["b"]} == {s["id"], sla["id"]} for e in g["edges"])
    # a label made on the meeting finds the close material, shows on the meeting page; removing it works
    r = client.post(f"/api/projects/{pid}/labels", json={"name": "SLA", "seed_material_id": s["id"]}).get_json()
    assert s["id"] in r["assigned"] and sla["id"] in r["assigned"]
    assert [l["name"] for l in client.get(f"/api/sources/{s['id']}").get_json()["labels"]] == ["SLA"]
    lid = r["label"]["id"]
    assert client.delete(f"/api/materials/{s['id']}/labels/{lid}").get_json()["labels"] == []
    assert client.post(f"/api/materials/{s['id']}/labels/{lid}").get_json()["labels"][0]["name"] == "SLA"
    # in-context PATCH and "Переиндексировать"
    assert client.patch(f"/api/materials/{s['id']}", json={"in_context": False}).get_json()["in_context"] is False
    assert client.post(f"/api/projects/{pid}/index", json={"material_id": s["id"]}).status_code == 200


def test_used_in_lists_the_atoms_quoting_the_meeting(client, lib, pid):
    s = meeting(lib, pid, ["Нужна карточка клиента"])
    [aid] = lib.add_atoms(pid, [{"type": "functional", "statement": "Карточка клиента",
                                 "evidence": [{"source_id": s["id"], "segment_idx": 0, "quote": "карточка клиента"}]}])
    used = client.get(f"/api/materials/{s['id']}/used-in").get_json()
    assert [a["id"] for a in used["atoms"]] == [aid]


# ── Спросить ─────────────────────────────────────────────────────────────────

Q = "Какой срок ответа дилеру по заявке?"


def _project(lib, pid):
    s = meeting(lib, pid, ["Срок ответа дилеру по заявке два часа, это важно", "Про отпуска поговорим потом"])
    lib.add_summary(s["id"], "claude", "x", "Итог: срок ответа дилеру по заявке — два часа.")
    sla = note(lib, pid, "Ответ дилеру по заявке даётся не позднее двух часов.", "SLA для дилеров")
    index.index_project(lib, pid)
    return s, sla


def test_ask_merges_recap_and_transcript_hits_into_one_meeting_source(lib, pid, indexed):
    s, sla = _project(lib, pid)
    found = ask.retrieve(lib, pid, Q, context_only=True)
    mine = [x for x in found["sources"] if x["entity_id"] == s["id"]]
    assert len(mine) == 1
    [src] = mine
    assert src["entity"] == "segment" and src["locator"] == 0 and src["start"] == 0.0
    assert "Итог: срок ответа" in src["text"] and "два часа, это важно" in src["text"]
    raw = ask._vector_hits(lib, pid, Q, True, False, 50)
    hits = [(score, h) for score, h in raw if h["entity_id"] == s["id"]]
    assert {h["entity"] for _s, h in hits} == {"material", "segment"}          # both came back ...
    assert src["score"] == round(max(score for score, _h in hits), 4)          # ... one source, the best score
    assert all("kind" not in x for x in found["sources"])
    assert any(x["entity_id"] == sla["id"] and x["entity"] == "material" for x in found["sources"])
    _text, cites = ask.parse_citations(f"Два часа [Источник {src['n']}].", found["sources"])
    assert cites == [{"n": src["n"], "entity": "segment", "entity_id": s["id"], "locator": 0, "title": s["title"],
                      "start": 0.0}]


def test_a_recap_only_hit_cites_the_meeting_without_a_line(lib, pid, indexed):
    s, _sla = _project(lib, pid)
    found = ask.retrieve(lib, pid, Q, context_only=True, materials_only=True)
    [src] = [x for x in found["sources"] if x["entity_id"] == s["id"]]
    assert src["entity"] == "segment" and src["locator"] is None and src["start"] is None
    ev = ask._evidence(lib, src)
    assert ev["source_id"] == s["id"] and ev["segment_idx"] is None and ev["quote"].startswith("Итог")


def test_the_context_switch_drops_a_meetings_windows_and_recap(lib, pid, indexed, monkeypatch):
    s, sla = _project(lib, pid)
    lib.update_material(s["id"], in_context=False)
    ids = {x["entity_id"] for x in ask.retrieve(lib, pid, Q, context_only=True)["sources"]}
    assert s["id"] not in ids and sla["id"] in ids
    assert s["id"] in {x["entity_id"] for x in ask.retrieve(lib, pid, Q, context_only=False)["sources"]}
    # the keyword fallback too
    monkeypatch.setattr(index, "available", lambda: False)
    assert s["id"] not in {x["entity_id"] for x in ask.retrieve(lib, pid, Q, context_only=True)["sources"]}
    assert s["id"] in {x["entity_id"] for x in ask.retrieve(lib, pid, Q, context_only=False)["sources"]}


# ── what the library refuses; deleting the meeting ───────────────────────────

def test_the_library_cannot_add_sync_or_delete_a_meeting(client, lib, pid):
    s = meeting(lib, pid, ["Привет"])
    r = client.post(f"/api/projects/{pid}/materials", json={"kind": "meeting", "text": "x"})
    assert r.status_code == 400 and "meeting" in r.get_json()["error"]
    with pytest.raises(materials.MaterialError):
        materials.resync(lib, lib.get_project(pid), s["id"])
    r = client.post(f"/api/materials/{s['id']}/resync")
    assert r.status_code == 400 and "meeting" in r.get_json()["error"].lower()
    r = client.delete(f"/api/materials/{s['id']}")
    assert r.status_code == 400 and "Meetings" in r.get_json()["error"]
    assert lib.get_source(s["id"])["deleted_at"] is None


def test_deleting_the_meeting_hides_it_from_the_library(client, lib, pid, indexed):
    s, sla = _project(lib, pid)
    assert client.delete(f"/api/sources/{s['id']}").status_code == 200
    assert [m["id"] for m in client.get(f"/api/projects/{pid}/materials").get_json()["materials"]] == [sla["id"]]
    assert client.get(f"/api/materials/{s['id']}").status_code == 404
    g = client.get(f"/api/projects/{pid}/materials/graph").get_json()
    assert s["id"] not in {n["id"] for n in g["nodes"]}
    assert s["id"] not in {x["entity_id"] for x in ask.retrieve(lib, pid, Q, context_only=False)["sources"]}
    # restored from Встречи, it is back with its row
    client.post(f"/api/sources/{s['id']}/restore")
    assert s["id"] in [m["id"] for m in lib.list_materials(pid)]
