"""The local MCP server as an AI app meets it: a separate process on stdin/stdout, reading a library made by the app."""
import json
import os
import subprocess
import sys

import pytest

from core.store import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def meeting(lib, project, title, lines, notes=None, recap=None):
    sid = lib.create_source(project["id"], "recording", title)["id"]
    lib.save_transcript(sid, {"text": "\n".join(t for _, _, t in lines), "segments": [
        {"speaker": who, "start": float(at), "end": at + 5.0, "text": text} for who, at, text in lines]})
    if notes:
        lib.update_notes(sid, lambda _: notes)
    if recap:
        lib.add_summary(sid, "local", "m", recap)
    return sid


class Client:
    def __init__(self, root, raw=False):
        env = {**os.environ, "DICTUM_DATA_DIR": root}
        self.p = subprocess.Popen([sys.executable, os.path.join(ROOT, "boot.py"), "--mcp"], env=env, cwd=root,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.n = 0
        if not raw:
            self.hello = self.ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "tests"})
            self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def send(self, message):
        self.p.stdin.write((message if isinstance(message, str) else json.dumps(message, ensure_ascii=False)).encode() + b"\n")
        self.p.stdin.flush()

    def read(self):
        return json.loads(self.p.stdout.readline())

    def ask(self, method, **params):
        self.n += 1
        self.send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
        reply = self.read()
        assert reply["id"] == self.n
        return reply

    def call(self, tool, **args):
        """→ the tool's answer as data; a tool error as its text"""
        result = self.ask("tools/call", name=tool, arguments=args)["result"]
        text = result["content"][0]["text"]
        return text if result.get("isError") else json.loads(text)

    def close(self):
        self.p.stdin.close()
        assert self.p.wait(5) == 0
        self.p.stdout.close()
        self.p.stderr.close()


@pytest.fixture()
def library(tmp_path):
    root = str(tmp_path / "my data")
    lib = Store(root=os.path.join(root, "library"), user="ba")
    work, secret = lib.create_project("Работа"), lib.create_project("Секретный", local_only=True)
    ids = {"status": meeting(lib, work, "Статус", [("BA", 0, "Начнём с заявок."), ("OTHER", 65, "Кто согласует лимиты?"),
                                                   ("BA", 3700, "Уточню у банка.")],
                             notes="- проверить лимиты", recap="## Главное\n- Лимиты согласует банк"),
           "secret": meeting(lib, secret, "Тайная", [("BA", 0, "Тут тоже лимиты")], notes="лимиты тайно", recap="Лимиты")}
    lib.rename_speaker(ids["status"], "OTHER", "Амро")
    lib.add_whispers([{"kind": "remind", "title": "Позвонить Амро", "text": "позвонить Амро", "due_at": 1797600000.0},
                      {"kind": "idea", "title": "Снять видео", "text": "снять видео"},
                      {"kind": "note", "title": "Секретная мысль", "text": "секретная мысль", "project_id": secret["id"]}], "сказано")
    return root, lib, ids


@pytest.fixture()
def mcp(library):
    c = Client(library[0])
    yield c
    c.close()


def test_handshake_and_tools(mcp):
    hello = mcp.hello["result"]
    assert hello["protocolVersion"] == "2025-06-18" and hello["serverInfo"]["name"] == "dictum" and "tools" in hello["capabilities"]
    tools = {t["name"]: t for t in mcp.ask("tools/list")["result"]["tools"]}
    assert set(tools) == {"search", "list_meetings", "get_meeting", "get_transcript", "list_whispers", "list_projects"}
    assert all(t["annotations"]["readOnlyHint"] and t["inputSchema"]["type"] == "object" for t in tools.values())
    assert mcp.ask("ping")["result"] == {}


def test_find_then_read(mcp, library):
    sid = library[2]["status"]
    hits = mcp.call("search", query="заявка")["hits"]
    assert [(h["where"], h["meeting_id"], h["line"], h["speaker"], h["time"]) for h in hits] == [("transcript", sid, 0, "Me", "00:00")]
    assert hits[0]["after"] == "Кто согласует лимиты?"
    assert {h["where"] for h in mcp.call("search", query="лимит")["hits"]} == {"transcript", "notes", "recap (brief)"}
    got = mcp.call("get_meeting", meeting_id=sid)
    assert got["notes"] == "- проверить лимиты" and got["people"] == ["Me", "Амро"] and got["transcript"]["lines"] == 3
    part = mcp.call("get_transcript", meeting_id=sid, start="1:00", end="2:00")["transcript"]
    assert part == "[1] 01:05 Амро: Кто согласует лимиты?"
    assert mcp.call("get_transcript", meeting_id=sid)["transcript"].splitlines()[-1] == "[2] 1:01:40 Me: Уточню у банка."


def test_whispers(mcp):
    [open_one] = mcp.call("list_whispers", open_only=True)["whispers"]
    assert open_one["kind"] == "reminder" and open_one["title"] == "Позвонить Амро" and open_one["due"]
    assert [w["title"] for w in mcp.call("list_whispers", kind="idea")["whispers"]] == ["Снять видео"]


def test_a_local_only_project_is_nowhere(mcp, library):
    everything = json.dumps([
        mcp.call("list_projects"), mcp.call("list_meetings"), mcp.call("search", query="лимиты"), mcp.call("search", query="секретная"),
        mcp.call("list_whispers"), mcp.call("search", query="лимиты", project="Секретный"),
        mcp.call("list_meetings", project="Секретный"), mcp.call("get_meeting", meeting_id=library[2]["secret"]),
        mcp.call("get_transcript", meeting_id=library[2]["secret"])], ensure_ascii=False)
    assert "Тайная" not in everything and "тайно" not in everything and "Секретная мысль" not in everything
    assert "Projects: " in everything and "Projects: Секретный" not in everything
    assert "1 project(s) are marked" in mcp.call("list_projects")["note"]


def test_a_meeting_whose_transcription_failed_gives_its_live_transcript(library):
    root, lib, ids = library
    sid = lib.create_source(lib.create_project("Звонки")["id"], "recording", "Сорвалось")["id"]
    lib.append_provisional_segments(sid, [{"speaker": "BA", "start": 0.0, "end": 4.0, "text": "Обсудим тарифы"},
                                          {"speaker": "OTHER", "start": 5.0, "end": 9.0, "text": "Тарифы утвердили вчера"}])
    lib.fail_source(sid, "Config() got an unexpected keyword argument 'deprecated'")
    c = Client(root)
    got = c.call("get_meeting", meeting_id=sid)
    assert got["status"] == "failed" and got["transcript"] == {"lines": 2, "characters": 36, "live_only": True}
    part = c.call("get_transcript", meeting_id=sid)
    assert part["transcript"] == "[0] 00:00 Me: Обсудим тарифы\n[1] 00:05 Others: Тарифы утвердили вчера"
    assert "status: failed" in part["live_only"]
    hits = [h for h in c.call("search", query="утвердили тарифы")["hits"] if h["meeting_id"] == sid]
    assert [(h["line"], h["speaker"], h["before"]) for h in hits] == [(1, "Others", "Обсудим тарифы")]
    assert hits[0]["where"].startswith("live transcript")
    assert [m["id"] for m in c.call("list_meetings", query="тарифы")["meetings"]] == [sid]
    assert "live_only" not in c.call("get_transcript", meeting_id=ids["status"])
    c.close()


def test_a_long_transcript_comes_in_parts(library):
    root, lib, _ = library
    sid = meeting(lib, lib.create_project("Длинный"), "Длинная", [("BA", i * 10, f"строка {i} " + "слово " * 40) for i in range(400)])
    c, at, lines = Client(root), 0, []
    while at is not None:
        page = c.call("get_transcript", meeting_id=sid, from_line=at)
        lines += page["transcript"].splitlines()
        at = page.get("next_from_line")
    c.close()
    assert [int(ln[1:ln.index("]")]) for ln in lines] == list(range(400))


def test_problems_are_explained_and_do_not_stop_the_server(mcp):
    assert "word" in mcp.call("search", query=" ?! ")
    assert "2026-12-17" in mcp.call("list_meetings", since="вчера")
    assert "No such meeting" in mcp.call("get_meeting", meeting_id="nope")
    assert mcp.ask("tools/call", name="delete_everything", arguments={})["error"]["code"] == -32602
    assert mcp.ask("resources/nonsense")["error"]["code"] == -32601
    mcp.send("this is not json")
    assert mcp.read()["error"]["code"] == -32700
    assert mcp.call("list_meetings")["meetings"]


def test_it_changes_nothing_and_logs_no_content(library):
    root = library[0]
    db = os.path.join(root, "library", "workbench.db")
    with open(db, "rb") as f:
        before = f.read()
    c = Client(root)
    c.call("search", query="лимиты")
    c.close()
    with open(db, "rb") as f:
        assert f.read() == before
    with open(os.path.join(root, "logs", "mcp.log"), encoding="utf-8") as f:
        log = f.read()
    assert "\ttests" in log and "search" in log and "лимиты" not in log


def test_no_library_yet(tmp_path):
    c = Client(str(tmp_path))
    assert "open Dictum" in c.call("list_meetings")
    c.close()
    assert not (tmp_path / "library").exists()
