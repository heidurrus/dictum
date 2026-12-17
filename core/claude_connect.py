"""Connecting Claude to Dictum's local MCP server (6.0): the entry in Claude Desktop's config, and the command for others.

Claude Desktop starts local MCP servers listed in claude_desktop_config.json. Connect adds one entry named "dictum" and
leaves everything else in the file as it was; the first time, the file is copied next to itself before it is changed.
A file that is not valid JSON is never touched. Claude reads it when it starts, so it has to be restarted.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys

from core import paths

NAME = "dictum"
CONFIG = "claude_desktop_config.json"
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ConnectError(ValueError):
    """Why Claude could not be connected; `code` lets the UI say it in the user's language."""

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


def config_dir(platform=None, env=None):
    platform, env = platform or sys.platform, os.environ if env is None else env
    override = env.get("DICTUM_CLAUDE_CONFIG_DIR")                   # tests
    if override:
        return override
    if platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Claude")
    if platform == "win32":
        # Installed from the Microsoft Store, Claude sees its own copy of the Roaming folder.
        store = os.path.join(env.get("LOCALAPPDATA") or "", "Packages", "Claude_pzs8sxrjxfjjc", "LocalCache", "Roaming", "Claude")
        return store if os.path.isdir(store) else os.path.join(env.get("APPDATA") or "", "Claude")
    return os.path.join(os.path.expanduser("~"), ".config", "Claude")


def _read(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    try:
        data = json.loads(text) if text.strip() else {}
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise ConnectError("broken", f"{path} is not valid JSON; fix it or delete it, then try again.")
    return data


def _write(path, data):
    backup = path + ".before-dictum"
    if os.path.exists(path) and not os.path.exists(backup):
        shutil.copy2(path, backup)
    tmp = path + ".dictum-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def _entry():
    program, *args = command()
    entry = {"command": program, "args": args}
    override = paths._override()
    if override:                        # a portable copy: the server must read the same data folder
        entry["env"] = {"DICTUM_DATA_DIR": os.path.abspath(override)}
    return entry


def _quote(parts):
    return subprocess.list2cmdline(parts) if sys.platform == "win32" else shlex.join(parts)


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


def status():
    """{claude: is Claude Desktop here, connected, stale (an entry for another copy of Dictum), cli, config, last_call}."""
    folder, entry = config_dir(), _entry()
    out = {"claude": os.path.isdir(folder), "connected": False, "stale": False, "error": None, "last_call": last_call(),
           "path": os.path.join(folder, CONFIG),
           "cli": "claude mcp add --scope user " + NAME + " -- " + _quote(command()),
           "config": json.dumps({"mcpServers": {NAME: entry}}, ensure_ascii=False, indent=2)}
    try:
        have = (_read(out["path"]).get("mcpServers") or {}).get(NAME)
    except (ConnectError, OSError) as e:
        return {**out, "error": getattr(e, "code", "unreadable")}
    return {**out, "connected": have == entry, "stale": have is not None and have != entry}


def connect():
    folder, entry = config_dir(), _entry()
    if not os.path.isdir(folder):
        raise ConnectError("no_claude", "Claude Desktop was not found on this computer.")
    if "/AppTranslocation/" in entry["command"] or entry["command"].startswith("/Volumes/"):
        raise ConnectError("move_app", "Move Dictum to the Applications folder and open it from there first.")
    path = os.path.join(folder, CONFIG)
    data = _read(path)
    data["mcpServers"] = {**(data.get("mcpServers") or {}), NAME: entry}
    _write(path, data)
    return status()


def disconnect():
    path = os.path.join(config_dir(), CONFIG)
    data = _read(path)
    servers = dict(data.get("mcpServers") or {})
    if servers.pop(NAME, None) is not None:
        data["mcpServers"] = servers
        _write(path, data)
    return status()
