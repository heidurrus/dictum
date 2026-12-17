"""Connecting Claude Desktop: one entry in its config, nothing else touched, and the reasons when it can't be done."""
import json
import os

import pytest

from core import claude_connect as cc


@pytest.fixture()
def claude(tmp_path, monkeypatch):
    folder = tmp_path / "Claude"
    folder.mkdir()
    monkeypatch.setenv("DICTUM_CLAUDE_CONFIG_DIR", str(folder))
    monkeypatch.setenv("DICTUM_DATA_DIR", str(tmp_path / "data dir"))
    return folder / cc.CONFIG


def test_connect_keeps_everything_else_and_disconnect_takes_only_our_entry(claude):
    mine = {"theme": "dark", "mcpServers": {"files": {"command": "npx", "args": ["files"]}}}
    claude.write_text(json.dumps(mine, ensure_ascii=False), encoding="utf-8")
    assert cc.status()["connected"] is False
    st = cc.connect()
    assert st["connected"] and not st["stale"]
    data = json.loads(claude.read_text(encoding="utf-8"))
    assert data["theme"] == "dark" and data["mcpServers"]["files"] == mine["mcpServers"]["files"]
    entry = data["mcpServers"]["dictum"]
    assert entry["args"][-1] == "--mcp" and entry["env"]["DICTUM_DATA_DIR"].endswith("data dir")
    backup = claude.with_name(cc.CONFIG + ".before-dictum")
    assert json.loads(backup.read_text(encoding="utf-8")) == mine
    cc.connect()                                                    # again: the same one entry, the first backup stays
    assert json.loads(backup.read_text(encoding="utf-8")) == mine
    assert cc.disconnect()["connected"] is False
    assert json.loads(claude.read_text(encoding="utf-8")) == mine
    assert sorted(os.listdir(claude.parent)) == [cc.CONFIG, cc.CONFIG + ".before-dictum"]


def test_connect_without_a_config_file_makes_one(claude):
    cc.connect()
    assert list(json.loads(claude.read_text(encoding="utf-8"))["mcpServers"]) == ["dictum"]


@pytest.mark.parametrize("text", ["{not json", "[]", '{"mcpServers": []}'])
def test_a_broken_config_is_left_alone(claude, text):
    claude.write_text(text, encoding="utf-8")
    for call in (cc.connect, cc.disconnect):
        with pytest.raises(cc.ConnectError) as e:
            call()
        assert e.value.code == "broken"
    assert claude.read_text(encoding="utf-8") == text and cc.status()["error"] == "broken"


def test_no_claude_on_this_computer(claude):
    claude.parent.rmdir()
    assert cc.status()["claude"] is False
    with pytest.raises(cc.ConnectError) as e:
        cc.connect()
    assert e.value.code == "no_claude" and not claude.parent.exists()


def test_an_app_run_from_the_disk_image_is_asked_to_move_first(claude, monkeypatch):
    monkeypatch.setattr(cc, "command", lambda *a, **k: ["/Volumes/Dictum/Dictum.app/Contents/MacOS/Dictum", "--mcp"])
    with pytest.raises(cc.ConnectError) as e:
        cc.connect()
    assert e.value.code == "move_app" and not claude.exists()


def test_an_entry_of_another_copy_is_stale(claude):
    cc.connect()
    data = json.loads(claude.read_text(encoding="utf-8"))
    data["mcpServers"]["dictum"]["command"] = "/old/place/Dictum"
    claude.write_text(json.dumps(data), encoding="utf-8")
    st = cc.status()
    assert st["stale"] and not st["connected"]
    assert cc.connect()["connected"]


def test_the_command_follows_the_kind_of_installation(tmp_path):
    app = os.path.join("/Applications", "Dictum.app", "Contents", "Resources", "app")
    assert cc.command(app, "darwin") == [os.path.join("/Applications", "Dictum.app", "Contents", "MacOS", "Dictum"), "--mcp"]
    (tmp_path / "python").mkdir()
    (tmp_path / "python" / "python.exe").write_bytes(b"")
    win = str(tmp_path / "app")
    assert cc.command(win, "win32") == [str(tmp_path / "python" / "python.exe"), os.path.join(win, "boot.py"), "--mcp"]
    assert cc.command("/src/dictum", "linux", "python3") == ["python3", os.path.join("/src/dictum", "boot.py"), "--mcp"]


def test_routes(client, claude, app_module):
    assert client.get("/api/mcp").get_json()["connected"] is False
    assert client.post("/api/mcp/connect").get_json()["connected"] is True
    claude.write_text("{broken", encoding="utf-8")
    r = client.post("/api/mcp/disconnect")
    assert r.status_code == 400 and r.get_json()["code"] == "broken"
    lib = app_module.library
    before = client.get("/api/mcp").get_json()["hidden_projects"]
    lib.create_project("Секретный", local_only=True)
    assert client.get("/api/mcp").get_json()["hidden_projects"] == before + 1
