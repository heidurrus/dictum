# Dictum

Dictum is a desktop app that records your meetings and your whispers and turns them into text on your own computer.
Record a call and watch the transcript appear; take notes next to it; get a recap. Say a task or an idea out loud and it
lands in your inbox with its due date. Then connect Claude, Cursor or another AI app over MCP, and it can search and read all of it. The interface is in
Russian and English, light and dark.

```
record / whisper / import → transcript on your machine → notes and recap → your AI app reads it over MCP
```

## Download

**[Download the latest release](https://github.com/heidurrus/dictum/releases/latest)**: macOS 14.2 or later on
Apple silicon (`Dictum-<version>-macos-arm64.dmg`), or Windows 10/11 x64 (`Dictum-<version>-windows-x64.exe`).
Release notes are in [`CHANGELOG.md`](CHANGELOG.md).

- **macOS:** open the `.dmg` and drag Dictum to Applications. Builds are not notarized, so macOS stops the
  first start: on macOS 15 and later choose **Open Anyway** in System Settings → Privacy & Security; on macOS 14
  right-click the app → **Open** → **Open**.
- **Windows:** run the installer. No admin rights are needed; Microsoft Edge WebView2 is installed if it is missing.

Nothing else needs to be installed first. The first run walks through six steps: welcome, permissions (microphone,
system audio and notifications on macOS; the microphone on Windows), models (preselected for your machine), the
downloads, files from Downloads, Documents and Desktop to import, and a short tour. Every step can be skipped and
replayed later from Help.

The website is **[getdictum.app](https://getdictum.app)**.

## What it does

| Section | What you get |
|---|---|
| **Meetings** | The home page: every recording, import and text of the project, searchable by title and transcript. Record a call (microphone and system audio on separate tracks) and watch the transcript appear as people speak; take Markdown notes that save themselves; get a recap in one of three styles (brief, point by point, actions) that updates with new lines; pause, resume, and auto-stop after minutes of silence. Import audio, video, Teams and Zoom transcripts, text and emails. |
| **Whisper** | Say a task, note, reminder or idea. It is transcribed locally, sorted (kind, due date, the project it belongs to) and lands in your inbox. Reminders arrive as system notifications. On macOS ⌥ Space starts it from any app. |
| **MCP** | A local MCP server. Settings → MCP connects Claude Desktop, Cursor, VS Code (Copilot) and ChatGPT / Codex with one button each; Claude Code and any other app get a line to copy. |
| **Skills** | The prompts behind recaps and whispers are editable: make a copy, change it, pick it for one project or for all. |

⌘K opens commands and search over every page and meeting; keys can be changed in Settings. A project can be saved to one
file, audio included, and opened on another computer.

## The MCP server

`Dictum --mcp` is a local [MCP](https://modelcontextprotocol.io) server over stdin/stdout, started by the AI app itself;
Dictum does not have to be open. It opens the database read-only and has six tools:

| Tool | What it returns |
|---|---|
| `search` | Transcript lines with the lines around them, notes, recaps and whispers; words in any form, Russian and English |
| `list_meetings`, `get_meeting`, `get_transcript` | Meetings by date, project or words; one meeting's notes and recaps; its transcript with names and times |
| `list_whispers` | Tasks, reminders, notes and ideas, open ones if asked |
| `list_projects` | Project names and how many meetings each has |

Projects marked **local only** are never shown, not even by name. `logs/mcp.log` in the data folder records when which app
called which tool, never what was asked or returned. From source, for Claude Code:

```bash
claude mcp add --scope user dictum -- "$PWD/.venv/bin/python" "$PWD/boot.py" --mcp
```

## Privacy

Everything runs on your computer by default: speech recognition and the built-in language model. The
models are downloaded on the first run and kept in the data folder; after that the app needs the internet only if you
choose Claude for recaps.

| Engine | What is sent |
|---|---|
| Speech recognition | Nothing. Audio never leaves the computer. |
| Built-in language model | Nothing. Meeting text is processed locally. |
| Claude for recaps (optional) | Meeting text and notes go to Anthropic, only with your own API key. |
| Apps over MCP (optional) | What the app finds for your question goes to that app, only after you connect it. |

A project marked **local only** makes no network calls for AI at all: no Claude, no silent cloud fallback,
and MCP apps cannot see it. Settings → Privacy says what goes where, per engine. Recordings are never deleted by
the app: not on stop, auto-stop, rename, crash or a move of the data folder.

## Models

Settings → Models shows each model as a card with its size, whether it is installed, and whether your machine can
run it. The registry is in [`core/asr_models.py`](core/asr_models.py) and [`core/local_llm.py`](core/local_llm.py).

| Kind | Model | Size | Needs |
|---|---|---|---|
| Speech | GigaAM v4: Russian and English, mixed speech too, with punctuation (default) | 490 MB | Apple silicon GPU, NVIDIA CUDA or CPU |
| | GigaAM Multilingual v2: 21 languages, Kazakh, Uzbek and Kyrgyz among them (optional) | 1.6 GB | |
| Language | Qwen 3.6 35B-A3B | 17.7 GB | 32 GB of RAM |
| | Qwen 3.8 27B | 16.5 GB | 32 GB of RAM |
| | Gemma 4 12B | 7.0 GB | 16 GB of RAM |
| | Qwen 3.5 9B | 5.7 GB | 16 GB of RAM |
| | Qwen 3.5 4B | 2.7 GB | 8 GB of RAM |
| | Claude (cloud) | none | your Anthropic API key |

The language models run through [llama.cpp](https://github.com/ggml-org/llama.cpp), which Dictum downloads and
manages. The first model that fits your memory and runs at full speed is recommended. Speaker separation is optional
and needs a free Hugging Face token and accepting the terms of the pyannote models.

## Requirements for the machine

- **Mac:** Apple silicon, macOS 14.2 or later (recording the other side of a call uses the system-audio capture
  that arrived in 14.2). 16 GB of RAM for the recommended local models; 8 GB runs the smallest one.
- **Windows:** Windows 10 or 11, x64. An NVIDIA GPU makes transcription much faster; without one, live
  transcription may fall back to transcribing after the recording stops, and the recording itself is never affected.
- **Disk:** a few GB for the runtime and the speech model, plus the language models you choose.

## Data folder

Your data lives in your user folder, not in the app, so updates keep it:

- macOS: `~/Library/Application Support/Dictum`
- Windows: `%LOCALAPPDATA%\Dictum`
- Anywhere else: set `DICTUM_DATA_DIR` to a folder before starting the app (tests and portable setups do this).

Settings → Storage shows the folder's size and can move it. A 4.x data folder is moved to `Dictum` on the first start,
so nothing downloads again.

## Development

Backend: Flask in `app.py` with modules in `core/`, SQLite through `core/store.py`. Frontend: Svelte 5 (runes) in
`frontend/src`, built into `static/app`, which is committed. Desktop: pywebview from `launcher.py`.

```bash
git clone https://github.com/heidurrus/dictum.git
cd dictum
python3 -m venv .venv && .venv/bin/python -m pip install -r requirements-dev.txt   # Python 3.10+
.venv/bin/python launcher.py          # desktop window; --browser opens it in the browser
.venv/bin/python -m pytest -q         # torch and the speech package are stubbed by tests/conftest.py
```

Frontend, from `frontend/` after `npm ci`:

| Command | What |
|---|---|
| `npm run dev` | Hot reload against a running app |
| `npm run build` | Build into `static/app` (commit the result) |
| `npm run check` | svelte-check (CI runs it with `--threshold warning`: 0 errors and 0 warnings) |
| `npm run i18n` | Every key in both languages, none left untranslated, missing or unused |
| `npm run tokens` | The built CSS uses only defined design tokens |

**End-to-end suites** drive Chrome through `playwright-core` against a stand-in server,
`frontend/e2e/fake_llm_server.py`, which stubs torch, speech recognition and the AI. Every suite gets a fresh
server and a fresh data folder:

```bash
frontend/e2e/run_all.sh .venv/bin/python                  # all of them
frontend/e2e/run_all.sh .venv/bin/python whisper settings # some of them
```

e2e scripts must live in `frontend/e2e/`, where `playwright-core` resolves.

**Installers:** `.venv/bin/python packaging/build.py --target macos-arm64` builds
`dist/Dictum-<version>-macos-arm64.dmg`; `--target windows-x64` (on Windows, with Inno Setup 6) builds
`dist/Dictum-<version>-windows-x64.exe`. CI runs the tests on every push and builds both installers on `master`; a
tag `vX.Y.Z` publishes them as a release, described by that version's section of `CHANGELOG.md`.

## Repository layout

| Path | What |
|---|---|
| `app.py` | Flask app and the HTTP API |
| `launcher.py`, `boot.py` | Desktop entry point (window, menu bar) and the first-run runtime setup |
| `core/` | Storage, recording and live transcription, speech models, local language models, recaps, Whisper, search, the MCP server, hot keys, permissions |
| `skills/` | Built-in skills: the prompts behind recaps and whispers |
| `frontend/src/` | The Svelte UI: `screens/`, `components/`, `lib/` (state, i18n, hot keys), `tokens-m.css` |
| `frontend/e2e/`, `frontend/scripts/` | End-to-end suites and the stand-in server; the i18n and tokens checks |
| `static/app/` | The built UI, committed |
| `tests/` | pytest suite |
| `packaging/`, `installer/` | `build.py`, the pinned runtime, the macOS launcher and icons; the Inno Setup script for Windows |
| `site/` | The website, getdictum.app |
| `docs/design/` | Design notes: tokens, icon, the 5.0 prototype and screenshots |
| `docs/specs/` | The 5.0 specification and plan, kept as history: 6.0 removed much of what they describe |
