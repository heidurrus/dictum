import io
import zipfile

import pytest

from core import skills
from core.skills import SkillError
from core.store import Store


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DICTUM_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture()
def store(tmp_path):
    return Store(root=str(tmp_path / "lib"), user="ba")


# ── the built-in set ─────────────────────────────────────────────────────────

def test_every_builtin_skill_loads_and_every_stage_has_a_default():
    loaded = skills.all_skills()
    assert all(s.error is None for s in loaded), [(s.name, s.error) for s in loaded if s.error]
    resolved = skills.resolve()
    assert {st: s.name for st, s in resolved.items()} == skills.DEFAULTS


def test_compose_adds_contract_and_house_rules():
    base = skills.resolve()
    house = skills.create("house-rules", title="Наши правила")
    skills.save(house.name, instructions="Всегда пиши «Заказчик», а не «клиент».")
    skills.set_global("global", house.name)
    text = skills.compose(skills.resolve(), "recap_brief", "CONTRACT-X")
    assert text.startswith(base["recap_brief"].instructions[:40])
    assert "## Format (set by the app, always follow)\nCONTRACT-X" in text
    assert text.endswith("Всегда пиши «Заказчик», а не «клиент».")


# ── editing your own ─────────────────────────────────────────────────────────

def test_copy_edit_history_restore():
    s = skills.create("recap-actions", title="Только дела")
    assert not s.builtin and s.name == "recap-actions-copy" and s.title == "Только дела"
    skills.save(s.name, instructions="Только дела со сроками.")
    skills.save(s.name, instructions="Только дела со сроками и ролями.", description="строже")
    now = skills.get(s.name)
    assert now.instructions == "Только дела со сроками и ролями." and now.version == 3
    hist = skills.history(s.name)
    assert len(hist) == 2
    first = hist[-1]["id"]
    assert "You list the outcomes of a meeting" in skills.history_text(s.name, first)
    skills.restore(s.name, first)
    assert skills.get(s.name).instructions.startswith("You list the outcomes of a meeting")
    assert len(skills.history(s.name)) == 3                       # restoring keeps the replaced version too


def test_builtin_skills_are_read_only():
    with pytest.raises(SkillError, match="copy"):
        skills.save("recap-brief", instructions="x")
    with pytest.raises(SkillError, match="copy"):
        skills.delete("recap-brief")


def test_empty_instructions_are_refused():
    s = skills.create("recap-brief")
    with pytest.raises(SkillError, match="empty"):
        skills.save(s.name, instructions="   ")
    assert skills.get(s.name).instructions == s.instructions, "a failed save changes nothing"


def test_delete_and_undelete():
    s = skills.create("whisper")
    skills.delete(s.name)
    assert s.name not in {x.name for x in skills.all_skills()}
    skills.undelete(s.name)
    assert skills.get(s.name).stage == "whisper"


def test_broken_skill_is_listed_with_its_error_and_others_still_work():
    import os
    bad = os.path.join(skills.custom_dir(), "broken-one")
    os.makedirs(bad)
    with open(os.path.join(bad, "SKILL.md"), "w", encoding="utf-8") as f:
        f.write("no header here")
    listed = {s.name: s for s in skills.all_skills()}
    assert "header" in listed["broken-one"].error and listed["recap-brief"].error is None


def test_a_broken_or_missing_choice_falls_back_to_the_default():
    assert skills.resolve({"recap_brief": "does-not-exist"})["recap_brief"].name == "recap-brief"
    assert skills.resolve({"recap_actions": "recap-brief"})["recap_actions"].name == "recap-actions"   # wrong stage


# ── sharing ──────────────────────────────────────────────────────────────────

def test_export_import_roundtrip_renames_on_clash():
    s = skills.create("recap-bullets", title="Наши правила")
    skills.save(s.name, instructions="По темам, не больше пяти.")
    data = skills.export_zip(s.name)
    imported = skills.import_file("share.zip", data)
    assert imported.name == f"{s.name}-2" and imported.instructions == "По темам, не больше пяти."
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert f"{s.name}/SKILL.md" in names and not any(".history" in n for n in names)


def test_import_single_skill_md_and_reject_bad_archives():
    md = b"---\nname: my-summary\ntitle: My summary\nstage: recap_brief\n---\nSummarise in three bullets.\n"
    assert skills.import_file("SKILL.md", md).instructions == "Summarise in three bullets."
    evil = io.BytesIO()
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("x/SKILL.md", md.decode())
        z.writestr("x/../../escape.md", "boom")
    with pytest.raises(SkillError, match="unsafe"):
        skills.import_file("evil.zip", evil.getvalue())
    with pytest.raises(SkillError, match="SKILL.md"):
        skills.import_file("empty.zip", _zip({"readme.txt": "hi"}))
    with pytest.raises(SkillError):
        skills.import_file("x.zip", b"not a zip")


def test_import_skips_scripts():
    md = "---\nname: with-script\ntitle: T\nstage: whisper\n---\nSort it.\n"
    s = skills.import_file("s.zip", _zip({"with-script/SKILL.md": md, "with-script/run.sh": "rm -rf /"}))
    import os
    assert not os.path.exists(os.path.join(s.path, "run.sh"))


def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


# ── the files of 5.x ─────────────────────────────────────────────────────────

def test_custom_skills_for_removed_steps_are_hidden_not_deleted():
    import os
    old = os.path.join(skills.custom_dir(), "my-frd")
    os.makedirs(old)
    with open(os.path.join(old, "SKILL.md"), "w", encoding="utf-8") as f:
        f.write("---\nname: my-frd\ntitle: Мой FRD\nstage: frd\n---\nПиши как юрист.\n")
    assert "my-frd" not in {s.name for s in skills.all_skills()}
    assert os.path.exists(os.path.join(old, "SKILL.md"))


# ── API ──────────────────────────────────────────────────────────────────────

@pytest.fixture()
def lib(app_module, monkeypatch, tmp_path):
    s = Store(root=str(tmp_path / "lib"), user="ba")
    monkeypatch.setattr(app_module, "library", s)
    return s


def test_api_copy_save_choose_and_project_override(client, lib):
    pid = lib.current_project()["id"]
    stage = lambda body: next(s for s in body["stages"] if s["id"] == "recap_brief")      # noqa: E731
    assert stage(client.get("/api/skills").get_json()) == {"id": "recap_brief", "default": "recap-brief", "global": "recap-brief",
                                                           "project": None, "effective": "recap-brief"}
    one = client.get("/api/skills/recap-brief").get_json()
    assert one["builtin"] and "Markdown" in one["contract"]

    copy = client.post("/api/skills", json={"from": "recap-brief", "title": "Моё резюме"}).get_json()
    r = client.put(f"/api/skills/{copy['name']}", json={"instructions": "Пиши как юрист."})
    assert r.status_code == 200 and r.get_json()["version"] == copy["version"] + 1 and len(r.get_json()["history"]) == 1
    assert client.put("/api/skills/recap-brief", json={"instructions": "x"}).status_code == 400

    r = client.put("/api/skills/active", json={"stage": "recap_brief", "skill": copy["name"], "project_id": pid}).get_json()
    assert (stage(r)["global"], stage(r)["project"], stage(r)["effective"]) == ("recap-brief", copy["name"], copy["name"])
    assert client.put("/api/skills/active", json={"stage": "whisper", "skill": "recap-brief"}).status_code == 400
    r = client.put("/api/skills/active", json={"stage": "recap_brief", "skill": None, "project_id": pid}).get_json()
    assert stage(r)["effective"] == "recap-brief"


def test_api_export_and_import(client, lib):
    data = client.get("/api/skills/whisper/export.zip").data
    assert "whisper/SKILL.md" in zipfile.ZipFile(io.BytesIO(data)).namelist()
    imported = client.post("/api/skills/import", data={"file": (io.BytesIO(data), "whisper.zip")},
                           content_type="multipart/form-data").get_json()
    assert imported["name"] == "whisper-2" and imported["stage"] == "whisper"
    assert client.post("/api/skills/import", data={}, content_type="multipart/form-data").status_code == 400
