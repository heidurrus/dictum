"""A library of Dictum 5.0.10 opened by this version: what is still shown works, what was removed stays in the file."""
import json
import os
import sqlite3

import pytest

from core.store import SCHEMA_VERSION, Store

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "library_5_0_10.sql")


def rows(db):
    with sqlite3.connect(db) as c:
        names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'search%' "
                                         "AND name NOT LIKE 'sqlite%'")]
        return {t: c.execute(f"SELECT * FROM {t}").fetchall() for t in names}


@pytest.fixture()
def old(tmp_path):
    """→ (path of the database, its rows before the new version opened it)"""
    os.makedirs(tmp_path / "lib")
    db = str(tmp_path / "lib" / "workbench.db")
    with sqlite3.connect(db) as c, open(FIXTURE, encoding="utf-8") as f:
        c.executescript(f.read())
    return db, rows(db)


def test_nothing_is_lost(old, tmp_path):
    db, before = old
    Store(root=str(tmp_path / "lib"), user="ba")
    after = rows(db)
    assert before.pop("meta") != after.pop("meta")                # only the schema number moves on
    assert before["atoms"] and before["materials"]                # the fixture does hold what 6.0 removed
    assert {t: after[t] for t in before} == before
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0] == str(SCHEMA_VERSION)


def test_the_meetings_notes_recaps_and_whispers_are_there(old, tmp_path):
    lib = Store(root=str(tmp_path / "lib"), user="ba")
    pid = lib.current_project()["id"]
    [meeting] = lib.list_sources(pid)                             # the material is not a meeting
    assert meeting["title"] == "Звонок с дилером"
    assert lib.notes(meeting["id"])[0] == "- уточнить про склад"
    assert "сорок заявок" in lib.summaries(meeting["id"])["brief"]["text"]
    assert [w["title"] for w in lib.list_whispers()] == ["Позвонить Ирине"]
    assert {h["entity"] for h in lib.search(pid, "заявка")} == {"segment"}
    assert lib.search(pid, "склад")[0]["entity"] == "note"


def test_an_old_project_file_opens_in_a_new_library(old, tmp_path):
    lib = Store(root=str(tmp_path / "lib"), user="ba")
    pid = lib.current_project()["id"]
    data = json.loads(json.dumps(lib.export_project(pid)))
    assert data["tables"]["atoms"], "a library that has the old rows exports them too"
    new = Store(root=str(tmp_path / "new"), user="ba")             # it never had those tables
    new.import_project(data)
    assert [s["title"] for s in new.list_sources(pid)] == ["Звонок с дилером"]
