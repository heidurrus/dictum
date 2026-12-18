"""Connecting AI apps: one entry in the app's own config, nothing else touched, and the reasons when it can't be done."""
import json
import os
import sys

import pytest

from core import mcp_connect as mc

JSON_APPS = ["claude", "cursor", "vscode"]
needs_toml = pytest.mark.skipif(sys.version_info < (3, 11), reason="tomllib")


@pytest.fixture()
def apps(tmp_path, monkeypatch):
    """Every app's settings folder, empty; → the path of an app's config file"""
    monkeypatch.setenv("DICTUM_MCP_APPS_DIR", str(tmp_path / "apps"))
    monkeypatch.setenv("DICTUM_DATA_DIR", str(tmp_path / "data dir"))
    for app_id in mc.APPS:
        (tmp_path / "apps" / app_id).mkdir(parents=True)
    return lambda app_id: tmp_path / "apps" / app_id / mc.APPS[app_id].file


def state(app_id, status=None):
    return next(a for a in (status or mc.status())["apps"] if a["id"] == app_id)


@pytest.mark.parametrize("app_id", JSON_APPS)
def test_connect_keeps_everything_else_and_disconnect_takes_only_our_entry(apps, app_id):
    path = apps(app_id)
    mine = {"theme": "тёмная", "mcpServers": {"files": {"command": "npx", "args": ["files"]}}}
    path.write_text(json.dumps(mine, ensure_ascii=False), encoding="utf-8")
    assert not state(app_id)["connected"]
    assert state(app_id, mc.connect(app_id))["connected"]
    data = json.loads(path.read_text(encoding="utf-8"))
    entry = data["mcpServers"].pop("dictum")
    assert data == mine
    assert entry["args"][-1] == "--mcp" and entry["env"]["DICTUM_DATA_DIR"].endswith("data dir")
    assert {k: v for k, v in entry.items() if k not in ("command", "args", "env")} == mc.APPS[app_id].extra
    backup = path.with_name(path.name + ".before-dictum")
    mc.connect(app_id)                                              # again: the same one entry, the first backup stays
    assert json.loads(backup.read_text(encoding="utf-8")) == mine
    assert not state(app_id, mc.disconnect(app_id))["connected"]
    assert json.loads(path.read_text(encoding="utf-8")) == mine
    assert sorted(os.listdir(path.parent)) == [path.name, backup.name]


CODEX = '''# my settings
model = "gpt-5"

[mcp_servers.files]
command = "npx"      # keep me
args = [
  "files",
]

# projects I trust
[projects."/Users/me/код"]
trust_level = "trusted"
'''


@needs_toml
def test_codex_keeps_its_comments_and_order(apps):
    import tomllib
    path = apps("codex")
    path.write_text(CODEX, encoding="utf-8")
    assert state("codex", mc.connect("codex"))["connected"]
    text = path.read_text(encoding="utf-8")
    assert text.startswith(CODEX)
    entry = tomllib.loads(text)["mcp_servers"]["dictum"]
    assert entry["args"][-1] == "--mcp" and entry["env"]["DICTUM_DATA_DIR"].endswith("data dir")
    path.write_text(text + "\n# later\n[tui]\ntheme = \"dark\"\n", encoding="utf-8")       # our table is in the middle now
    mc.connect("codex")
    mc.disconnect("codex")
    left = path.read_text(encoding="utf-8")
    assert "dictum" not in left and left.startswith(CODEX) and left.endswith('# later\n[tui]\ntheme = "dark"\n')


@needs_toml
def test_codex_without_a_file_and_one_we_cannot_change_safely(apps):
    path = apps("codex")
    assert state("codex", mc.connect("codex"))["connected"]
    mc.disconnect("codex")
    assert path.read_text(encoding="utf-8").strip() == ""
    inline = 'mcp_servers = { dictum = { command = "old" } }\n'
    path.write_text(inline, encoding="utf-8")
    assert state("codex")["stale"]
    with pytest.raises(mc.ConnectError) as e:
        mc.connect("codex")
    assert e.value.code == "broken" and path.read_text(encoding="utf-8") == inline


@pytest.mark.parametrize("app_id, text", [(a, t) for a in JSON_APPS for t in ("{not json", "[]", '{"mcpServers": []}')]
                         + [pytest.param("codex", "model = ", marks=needs_toml)])
def test_a_broken_config_is_left_alone(apps, app_id, text):
    apps(app_id).write_text(text, encoding="utf-8")
    for call in (mc.connect, mc.disconnect):
        with pytest.raises(mc.ConnectError) as e:
            call(app_id)
        assert e.value.code == "broken"
    assert apps(app_id).read_text(encoding="utf-8") == text and state(app_id)["error"] == "broken"


def test_an_app_that_is_not_here(apps):
    apps("cursor").parent.rmdir()
    assert [a["id"] for a in mc.status()["apps"] if not a["installed"]] == ["cursor"]
    with pytest.raises(mc.ConnectError) as e:
        mc.connect("cursor")
    assert e.value.code == "not_found" and not apps("cursor").parent.exists()


def test_an_app_run_from_the_disk_image_is_asked_to_move_first(apps, monkeypatch):
    monkeypatch.setattr(mc, "command", lambda *a, **k: ["/Volumes/Dictum/Dictum.app/Contents/MacOS/Dictum", "--mcp"])
    with pytest.raises(mc.ConnectError) as e:
        mc.connect("cursor")
    assert e.value.code == "move_app" and not apps("cursor").exists()


def test_an_entry_of_another_copy_is_stale(apps):
    mc.connect("cursor")
    data = json.loads(apps("cursor").read_text(encoding="utf-8"))
    data["mcpServers"]["dictum"]["command"] = "/old/place/Dictum"
    apps("cursor").write_text(json.dumps(data), encoding="utf-8")
    assert state("cursor")["stale"] and not state("cursor")["connected"]
    assert state("cursor", mc.connect("cursor"))["connected"]


@pytest.mark.skipif(sys.platform == "win32", reason="links need rights on Windows")
def test_a_linked_config_stays_a_link(apps, tmp_path):
    real = tmp_path / "dotfiles.json"
    real.write_text("{}", encoding="utf-8")
    apps("cursor").symlink_to(real)
    mc.connect("cursor")
    assert apps("cursor").is_symlink() and "dictum" in real.read_text(encoding="utf-8")


def test_where_the_files_are(monkeypatch, tmp_path):
    for name in ("DICTUM_MCP_APPS_DIR", "COPILOT_HOME", "CODEX_HOME"):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    (home / "Library" / "Application Support" / "Code").mkdir(parents=True)
    monkeypatch.setattr(os.path, "expanduser", lambda p: p.replace("~", str(home)))
    where = {a: os.path.relpath(mc.config_dir(a, "darwin", {}), home) for a in mc.APPS}
    assert where == {"claude": os.path.join("Library", "Application Support", "Claude"), "cursor": ".cursor",
                     "vscode": ".copilot", "codex": ".codex"}
    assert mc.installed("vscode", "darwin", {}) and not mc.installed("cursor", "darwin", {})     # VS Code without .copilot yet


def test_the_command_follows_the_kind_of_installation(tmp_path):
    app = os.path.join("/Applications", "Dictum.app", "Contents", "Resources", "app")
    assert mc.command(app, "darwin") == [os.path.join("/Applications", "Dictum.app", "Contents", "MacOS", "Dictum"), "--mcp"]
    (tmp_path / "python").mkdir()
    (tmp_path / "python" / "python.exe").write_bytes(b"")
    win = str(tmp_path / "app")
    assert mc.command(win, "win32") == [str(tmp_path / "python" / "python.exe"), os.path.join(win, "boot.py"), "--mcp"]
    assert mc.command("/src/dictum", "linux", "python3") == ["python3", os.path.join("/src/dictum", "boot.py"), "--mcp"]


def test_routes(client, apps, app_module):
    assert len(client.get("/api/mcp").get_json()["apps"]) == 4
    assert state("cursor", client.post("/api/mcp/cursor/connect").get_json())["connected"]
    apps("cursor").write_text("{broken", encoding="utf-8")
    r = client.post("/api/mcp/cursor/disconnect")
    assert r.status_code == 400 and r.get_json()["code"] == "broken"
    assert client.post("/api/mcp/notepad/connect").get_json()["code"] == "unknown"
    assert client.post("/api/mcp/cursor/explode").status_code == 404
    lib = app_module.library
    before = client.get("/api/mcp").get_json()["hidden_projects"]
    lib.create_project("Секретный", local_only=True)
    assert client.get("/api/mcp").get_json()["hidden_projects"] == before + 1
