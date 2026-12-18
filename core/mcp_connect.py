"""Connecting AI apps to Dictum's local MCP server (6.0): one entry in the app's own config, and a snippet for any other.

Each app starts the local MCP servers listed in a file in the user's home folder. Connect adds one entry named "dictum" and
leaves everything else in the file as it was; the first time, the file is copied next to itself before it is changed.
A file that can't be read as JSON (or TOML, for Codex) is never touched. The apps read it when they start.
"""
import datetime as dt
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field

try:
    import tomllib
except ImportError:                 # Python 3.10 from source: Codex is then set up by hand
    tomllib = None

from core import paths

NAME = "dictum"
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@dataclass(frozen=True)
class App:
    id: str
    name: str
    file: str                                    # the config's file name
    extra: dict = field(default_factory=dict)    # what this app wants in an entry besides command, args and env


APPS = {a.id: a for a in (
    App("claude", "Claude Desktop", "claude_desktop_config.json"),
    App("cursor", "Cursor", "mcp.json", {"type": "stdio"}),
    # The file of VS Code's Copilot agent, shared with Copilot CLI; the profile's own mcp.json is deprecated.
    App("vscode", "VS Code (Copilot)", "mcp-config.json", {"type": "stdio", "tools": ["*"]}),
    # One file for the ChatGPT desktop app, Codex CLI and the Codex extension.
    App("codex", "ChatGPT / Codex", "config.toml"),
)}


class ConnectError(ValueError):
    """Why an app could not be connected; `code` lets the UI say it in the user's language."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def command(app_dir=APP_DIR, platform=None, python=None):
    """[program, args…] that starts the server from this very copy of Dictum."""
    platform = platform or sys.platform
    boot = os.path.join(app_dir, "boot.py")
    if platform == "darwin" and app_dir.endswith(os.path.join("Contents", "Resources", "app")):
        folder = os.path.join(os.path.dirname(os.path.dirname(app_dir)), "MacOS")
        return [os.path.join(folder, "Dictum"), "--mcp"]
    if platform == "win32":
        bundled = os.path.join(os.path.dirname(app_dir), "python", "python.exe")
        if os.path.exists(bundled):
            return [bundled, boot, "--mcp"]
    return [python or sys.executable, boot, "--mcp"]


def _roaming(platform, env, name):
    """The per-user settings folder of a desktop app."""
    if platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", name)
    if platform == "win32":
        return os.path.join(env.get("APPDATA") or "", name)
    return os.path.join(os.path.expanduser("~"), ".config", name)


def config_dir(app_id, platform=None, env=None):
    """The folder of the app's config file."""
    platform, env = platform or sys.platform, os.environ if env is None else env
    if env.get("DICTUM_MCP_APPS_DIR"):                               # tests
        return os.path.join(env["DICTUM_MCP_APPS_DIR"], app_id)
    home = os.path.expanduser("~")
    if app_id == "claude":
        # Installed from the Microsoft Store, Claude sees its own copy of the Roaming folder.
        store = os.path.join(env.get("LOCALAPPDATA") or "", "Packages", "Claude_pzs8sxrjxfjjc", "LocalCache", "Roaming", "Claude")
        return store if platform == "win32" and os.path.isdir(store) else _roaming(platform, env, "Claude")
    if app_id == "vscode":
        return env.get("COPILOT_HOME") or os.path.join(home, ".copilot")
    if app_id == "codex":
        return env.get("CODEX_HOME") or os.path.join(home, ".codex")
    return os.path.join(home, ".cursor")


def installed(app_id, platform=None, env=None):
    """The app has run on this computer: its settings folder is there."""
    platform, env = platform or sys.platform, os.environ if env is None else env
    if app_id == "vscode" and not env.get("DICTUM_MCP_APPS_DIR"):
        return os.path.isdir(_roaming(platform, env, "Code")) or os.path.isdir(config_dir(app_id, platform, env))
    return os.path.isdir(config_dir(app_id, platform, env))


def _path(app):
    return os.path.join(config_dir(app.id), app.file)


def _text(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def _broken(path):
    return ConnectError("broken", f"{path} can't be read; fix it or add the server by hand.")


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    backup = path + ".before-dictum"
    if os.path.exists(path) and not os.path.exists(backup):
        shutil.copy2(path, backup)
    path = os.path.realpath(path)                                    # a link from a dotfiles folder stays a link
    tmp = path + ".dictum-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    if os.path.exists(path):
        shutil.copymode(path, tmp)
    os.replace(tmp, path)


# ── JSON configs: {"mcpServers": {"dictum": entry}} ──────────────────────────

def _json(path):
    try:
        data = json.loads(_text(path) or "{}")
    except ValueError:
        raise _broken(path)
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise _broken(path)
    return data


def _json_set(path, entry):
    data = _json(path)
    servers = dict(data.get("mcpServers") or {})
    servers.pop(NAME, None)
    if entry:
        servers[NAME] = entry
    data["mcpServers"] = servers
    _write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


# ── Codex's config.toml: [mcp_servers.dictum] ────────────────────────────────

def _toml(text, path):
    if tomllib is None:
        raise ConnectError("broken", "Python 3.11 or later is needed to change config.toml; add the server by hand.")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise _broken(path)
    if not isinstance(data.get("mcp_servers", {}), dict):
        raise _broken(path)
    return data


def toml_block(entry):
    quote = lambda v: json.dumps(v, ensure_ascii=False)              # noqa: E731  a JSON string is a TOML basic string
    lines = [f"[mcp_servers.{NAME}]", f"command = {quote(entry['command'])}", "args = [" + ", ".join(map(quote, entry["args"])) + "]"]
    if entry.get("env"):
        lines += ["", f"[mcp_servers.{NAME}.env]", *(f"{k} = {quote(v)}" for k, v in entry["env"].items())]
    return "\n".join(lines) + "\n"


_OURS = re.compile(rf"^\s*\[\s*mcp_servers\s*\.\s*[\"']?{NAME}[\"']?\s*[.\]]")


def _toml_set(path, entry):
    """Only our tables change; comments and order stay. The result is read back, and anything unexpected is refused."""
    text = _text(path)
    before = _toml(text, path)
    kept, ours = [], False
    for line in text.splitlines():
        if re.match(r"^\s*\[", line):
            ours = bool(_OURS.match(line))
        if not ours or line.lstrip().startswith("#"):                # a comment there is the user's, for what follows
            kept.append(line)
    out = "\n".join(kept).rstrip("\n")
    out = (out + "\n" if out else "") + ("\n" * bool(out) + toml_block(entry) if entry else "")
    want = {**before, "mcp_servers": {k: v for k, v in before.get("mcp_servers", {}).items() if k != NAME}}
    if entry:
        want["mcp_servers"][NAME] = entry
    got = _toml(out, path)
    if {**got, "mcp_servers": got.get("mcp_servers", {})} != want:
        raise _broken(path)                                          # written in a way we can't change safely
    _write(path, out)


# ── what the routes use ──────────────────────────────────────────────────────

def _entry(app=None):
    program, *args = command()
    entry = {**(app.extra if app else {}), "command": program, "args": args}
    override = paths._override()
    if override:                        # a portable copy: the server must read the same data folder
        entry["env"] = {"DICTUM_DATA_DIR": os.path.abspath(override)}
    return entry


def _have(app):
    path = _path(app)
    if app.id == "codex":
        text = _text(path)
        return _toml(text, path).get("mcp_servers", {}).get(NAME) if text.strip() else None
    return (_json(path).get("mcpServers") or {}).get(NAME)


def app_status(app):
    """{id, name, installed, connected, stale (an entry for another copy of Dictum), error}"""
    out = {"id": app.id, "name": app.name, "installed": installed(app.id), "connected": False, "stale": False, "error": None}
    try:
        have = _have(app)
    except (ConnectError, OSError, UnicodeDecodeError) as e:
        return {**out, "error": getattr(e, "code", "unreadable")}
    return {**out, "connected": have == _entry(app), "stale": have is not None and have != _entry(app)}


def status():
    return {"apps": [app_status(a) for a in APPS.values()], "last_call": last_call(), "calls_today": calls_today(),
            "cli": f"claude mcp add --scope user {NAME} -- " + _quote(command()),
            "config": json.dumps({"mcpServers": {NAME: _entry()}}, ensure_ascii=False, indent=2)}


def _app(app_id):
    if app_id not in APPS:
        raise ConnectError("unknown", f"unknown app: {app_id}")
    return APPS[app_id]


def connect(app_id):
    app, program = _app(app_id), command()[0]
    if not installed(app.id):
        raise ConnectError("not_found", f"{app.name} was not found on this computer.")
    if "/AppTranslocation/" in program or program.startswith("/Volumes/"):
        raise ConnectError("move_app", "Move Dictum to the Applications folder and open it from there first.")
    (_toml_set if app.id == "codex" else _json_set)(_path(app), _entry(app))
    return status()


def disconnect(app_id):
    app = _app(app_id)
    if _have(app) is not None:
        (_toml_set if app.id == "codex" else _json_set)(_path(app), None)
    return status()


def _quote(parts):
    return subprocess.list2cmdline(parts) if sys.platform == "win32" else shlex.join(parts)


def calls_today(root=None, today=None):
    """How many requests the AI apps made today (local time), from core/mcp_server.py's log and its rotated copy."""
    day = (today or dt.date.today()).isoformat()
    n = 0
    for name in ("mcp.log.1", "mcp.log"):
        try:
            with open(os.path.join(root or paths.app_data_dir(), "logs", name), encoding="utf-8", errors="replace") as f:
                n += sum(1 for line in f if line.startswith(day))
        except OSError:
            pass
    return n


def last_call(root=None):
    """{at, client} of the latest request (core/mcp_server.py's log), or None."""
    try:
        with open(os.path.join(root or paths.app_data_dir(), "logs", "mcp.log"), "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 400))
            at, client, _tool = f.read().decode("utf-8", "replace").strip().splitlines()[-1].split("\t")
        return {"at": at, "client": client}
    except (OSError, ValueError, IndexError):
        return None
