"""The side bar's counter (6.1): bytes Dictum sent to the cloud today and AI-app requests over MCP today."""
import datetime as dt
import json
import os
import time

from core import mcp_connect, usage


def test_request_bytes_is_the_utf8_json_size():
    params = {"model": "m", "messages": [{"role": "user", "content": "привет"}]}
    assert usage.request_bytes(params) == len(json.dumps(params, ensure_ascii=False).encode("utf-8"))
    assert usage.request_bytes({"x": object()}) > 0          # anything odd goes through str()


def test_calls_today_counts_only_today(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    today, yesterday = dt.date(2026, 12, 19), dt.date(2026, 12, 18)
    (logs / "mcp.log.1").write_text(f"{yesterday}T23:59:00+05:00\tClaude\tsearch\n{today}T00:01:00+05:00\tClaude\tsearch\n")
    (logs / "mcp.log").write_text(f"{today}T08:41:00+05:00\tCursor\tget_meeting\n{today}T09:00:00+05:00\tClaude\tsearch\n")
    assert mcp_connect.calls_today(str(tmp_path), today=today) == 3
    assert mcp_connect.calls_today(str(tmp_path / "none"), today=today) == 0


def test_today_route(client, lib, app_module, monkeypatch, tmp_path):
    lib.add_usage("llm_cloud", 100, 10, bytes_out=48000)
    lib.add_usage("llm_cloud", 50, 5, bytes_out=1000, at=time.time() - 3 * 86400)    # not today
    lib.add_usage("llm_local", 100, 10)
    monkeypatch.setattr(mcp_connect, "calls_today", lambda: 3)
    body = client.get("/api/today").get_json()
    assert body == {"bytes_cloud": 48000, "cloud_calls": 1, "mcp_calls": 3, "whispers_open": 0}


def test_usage_sink_keeps_the_bytes(lib, app_module):
    app_module._usage_sink("llm_cloud", 10, 2, None, None, 777)
    with lib._conn() as c:
        assert c.execute("SELECT bytes_out FROM usage").fetchone()[0] == 777


def test_old_usage_table_gets_the_column(tmp_path):
    import sqlite3
    from core.store import Store
    root = tmp_path / "lib"
    Store(root=str(root))
    db = next(p for p in root.rglob("*.db"))
    with sqlite3.connect(db) as c:          # a 6.0 table, without bytes_out
        c.execute("DROP TABLE usage")
        c.execute("CREATE TABLE usage (id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, tokens_in INTEGER, "
                  "tokens_out INTEGER, seconds REAL, project_id TEXT)")
    s = Store(root=str(root))
    s.add_usage("llm_cloud", 1, 1, bytes_out=5)
    assert s.usage_stats()["bytes_cloud"] == 5
    assert os.path.exists(db)
