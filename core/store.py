"""Local project store: SQLite database + one folder per source (spec increment 1).

Spec refs: FR-PRJ-01…05 (projects, "Local only"), FR-SRC-07 (sources list),
FR-TR-01/05 (stored transcript, speaker names), NFR-DATA-03 (persistence),
NFR-MAINT-02 (team-ready: UUID keys, created/updated by/at on every row, the
audit log doubles as a change feed), NFR-AUD-02 (audit log of changes).

Stdlib only. One connection per call keeps it safe across Flask's threads;
WAL mode lets readers and a writer work at the same time.
"""
import getpass
import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager

from core import search
from core.paths import app_data_dir

SCHEMA_VERSION = 10
RECAP_STYLES = ("brief", "bullets", "actions")
USAGE_KINDS = ("llm_local", "llm_cloud", "asr")
MEETING_SOURCE_KINDS = ("recording", "audio", "transcript")   # what Встречи and the stats count as a meeting
# "material" and "note" are rows of the Library, removed in 6.0: they stay in old databases and are never listed.
SOURCE_KINDS = {"recording", "audio", "transcript", "document", "email", "material", "note"}
WHISPER_KINDS = ("task", "note", "remind", "idea")
WHISPER_FILTERS = ("all", "open", "task", "note", "remind", "idea")
SOURCE_STATUSES = {"recording", "recorded", "processing", "ready", "failed"}

# Tables of features removed in 6.0 (requirements, documents, the backlog, Jira, the Library, Ask). Nothing reads or
# writes them any more and a new database does not have them; in an older database they stay as they are, so no data is
# lost, and a project's export file still carries their rows (_EXPORT_TABLES).
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, local_only INTEGER NOT NULL DEFAULT 0,
  archived INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, created_by TEXT NOT NULL, updated_at REAL NOT NULL, updated_by TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
  kind TEXT NOT NULL, title TEXT NOT NULL, original_filename TEXT,
  status TEXT NOT NULL, error TEXT, duration REAL, speakers INTEGER, asr_model TEXT,
  diarized INTEGER NOT NULL DEFAULT 0, import_format TEXT, audio_file TEXT, text TEXT, words_json TEXT,
  meta_json TEXT, deleted_at REAL, notes TEXT, recap_style TEXT,
  created_at REAL NOT NULL, created_by TEXT NOT NULL, updated_at REAL NOT NULL, updated_by TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS sources_by_project ON sources(project_id, deleted_at, created_at);
CREATE TABLE IF NOT EXISTS segments (
  source_id TEXT NOT NULL REFERENCES sources(id), idx INTEGER NOT NULL,
  speaker TEXT, start REAL, "end" REAL, text TEXT NOT NULL, PRIMARY KEY (source_id, idx));
CREATE TABLE IF NOT EXISTS speakers (
  source_id TEXT NOT NULL REFERENCES sources(id), label TEXT NOT NULL, name TEXT NOT NULL,
  updated_at REAL NOT NULL, updated_by TEXT NOT NULL, PRIMARY KEY (source_id, label));
CREATE TABLE IF NOT EXISTS summaries (
  id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id),
  provider TEXT NOT NULL, model TEXT NOT NULL, text TEXT NOT NULL,
  created_at REAL NOT NULL, created_by TEXT NOT NULL, style TEXT NOT NULL DEFAULT 'brief', through_idx INTEGER);
CREATE INDEX IF NOT EXISTS summaries_by_source ON summaries(source_id, created_at);
CREATE TABLE IF NOT EXISTS audit_log (
  id TEXT PRIMARY KEY, entity TEXT NOT NULL, entity_id TEXT NOT NULL, action TEXT NOT NULL,
  before_json TEXT, after_json TEXT, at REAL NOT NULL, by TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS audit_by_entity ON audit_log(entity, entity_id, at);
CREATE TABLE IF NOT EXISTS project_skills (
  project_id TEXT NOT NULL REFERENCES projects(id), stage TEXT NOT NULL, skill TEXT NOT NULL,
  updated_at REAL NOT NULL, updated_by TEXT NOT NULL, PRIMARY KEY (project_id, stage));
-- Шепнуть (5.0 C7): the personal voice inbox. Not project-scoped: project_id is a soft link (a tag) with no foreign
-- key, so an item survives its project. Never exported with a project.
CREATE TABLE IF NOT EXISTS whispers (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL, title TEXT NOT NULL, transcript TEXT NOT NULL,
  audio_file TEXT, due_at REAL, done_at REAL, project_id TEXT, notified_at REAL, deleted_at REAL,
  created_at REAL NOT NULL, updated_at REAL NOT NULL, atom_id TEXT);
CREATE INDEX IF NOT EXISTS whispers_by_time ON whispers(created_at);
-- Settings → stats (5.0 C9): one row per model call, embedding batch or transcription; never exported with a project.
CREATE TABLE IF NOT EXISTS usage (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL,
  tokens_in INTEGER, tokens_out INTEGER, seconds REAL, project_id TEXT, bytes_out INTEGER);
CREATE INDEX IF NOT EXISTS usage_by_time ON usage(at);
"""

PROJECT_FIELDS = ("id", "name", "local_only", "archived", "language",
                  "asr_lang", "created_at", "created_by", "updated_at", "updated_by")
ASR_LANGS = ("ru", "multi")      # a project's meeting language: the Russian speech model or the multilingual one (5.0.5)
OUTPUT_LANGUAGES = ("auto", "ru", "en")
SOURCE_FIELDS = ("id", "project_id", "kind", "title", "original_filename", "status", "error", "duration",
                 "speakers", "asr_model", "diarized", "import_format", "audio_file", "meta_json", "deleted_at",
                 "created_at", "created_by", "updated_at", "updated_by")


# Project export format ids: 4.9+ writes the first; files exported by 4.x still import.
PROJECT_FORMATS = ("dictum-project", "requirements-workbench-project")

class StoreError(ValueError):
    """A request the store refuses (unknown id, duplicate name, …)."""


def current_user():
    try:
        return getpass.getuser()
    except Exception:
        return "local"


class Store:
    def __init__(self, root=None, user=None, clock=time.time):
        self.root = root or os.path.join(app_data_dir(), "library")
        os.makedirs(self.root, exist_ok=True)
        self.db_path = os.path.join(self.root, "workbench.db")
        self.user = user or current_user()
        self._clock = clock
        self._write_lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)
            self._migrate(c)
            c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))

    @staticmethod
    def _migrate(c):
        """Bring databases created by older versions up to the current schema."""
        for table, cols in (("sources", ("meta_json TEXT",                     # v2: email / document metadata
                                         "notes TEXT", "recap_style TEXT")),   # v9 (5.0 C3): notes and recap styles
                            # v7: the language the AI writes in; v9 (5.0.5): the language meetings are spoken in.
                            ("projects", ("language TEXT NOT NULL DEFAULT 'auto'", "asr_lang TEXT NOT NULL DEFAULT 'ru'")),
                            # v8: corrected lines keep their first wording; v9 (5.0 C4.1): lines from the live pass
                            # while recording, replaced when the full pass lands.
                            ("segments", ("original_text TEXT", "provisional INTEGER NOT NULL DEFAULT 0")),
                            ("summaries", ("style TEXT NOT NULL DEFAULT 'brief'", "through_idx INTEGER")),
                            # 6.1: what a cloud call sent, for the side bar's "sent today" counter.
                            ("usage", ("bytes_out INTEGER",))):
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for col in cols:
                if col.split()[0] not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
        # v9 (5.0 C5): keyword search over meeting lines and notes. Created here rather than in SCHEMA so a database
        # that predates it is filled once from what it already holds.
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'search'").fetchone():
            c.execute("CREATE VIRTUAL TABLE search USING fts5(entity, entity_id, project_id UNINDEXED, text, "
                      "tokenize='unicode61 remove_diacritics 2')")
            Store._fts_backfill(c)

    # ── plumbing ─────────────────────────────────────────────────────────────
    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def _write(self):
        with self._write_lock, self._conn() as c:
            yield c

    def _audit(self, c, entity, entity_id, action, before=None, after=None):
        c.execute("INSERT INTO audit_log VALUES (?,?,?,?,?,?,?,?)",
                  (str(uuid.uuid4()), entity, entity_id, action,
                   json.dumps(before, ensure_ascii=False) if before is not None else None,
                   json.dumps(after, ensure_ascii=False) if after is not None else None,
                   self._clock(), self.user))

    def _stamp(self):
        now = self._clock()
        return now, self.user

    @staticmethod
    def _row(row, fields):
        if row is None:
            return None
        d = {f: row[f] for f in fields}
        if "meta_json" in d:
            raw = d.pop("meta_json")
            d["meta"] = json.loads(raw) if raw else None
        for flag in ("local_only", "archived", "diarized"):
            if flag in d and d[flag] is not None:
                d[flag] = bool(d[flag])
        return d

    # ── projects ─────────────────────────────────────────────────────────────
    def list_projects(self, include_archived=False):
        q = "SELECT * FROM projects" + ("" if include_archived else " WHERE archived = 0") + " ORDER BY created_at"
        with self._conn() as c:
            return [self._row(r, PROJECT_FIELDS) for r in c.execute(q)]

    def get_project(self, project_id):
        with self._conn() as c:
            p = self._row(c.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone(), PROJECT_FIELDS)
        if p is None:
            raise StoreError("project not found")
        return p

    def _check_name(self, c, name, exclude_id=None):
        name = (name or "").strip()
        if not name:
            raise StoreError("project name must not be empty")
        if len(name) > 100:
            raise StoreError("project name is too long (max 100 characters)")
        # Compare in Python: SQLite's lower() only folds ASCII, so Cyrillic names would slip through.
        folded = name.casefold()
        clash = any(r["name"].casefold() == folded
                    for r in c.execute("SELECT id, name FROM projects WHERE id != ?", (exclude_id or "",)))
        if clash:
            raise StoreError(f"a project called “{name}” already exists")
        return name

    def create_project(self, name, local_only=False):
        with self._write() as c:
            name = self._check_name(c, name)
            now, by = self._stamp()
            pid = str(uuid.uuid4())
            c.execute("INSERT INTO projects (id, name, local_only, archived, created_at, created_by, updated_at, "
                      "updated_by) VALUES (?,?,?,?,?,?,?,?)",
                      (pid, name, int(local_only), 0, now, by, now, by))
            project = self._row(c.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone(), PROJECT_FIELDS)
            self._audit(c, "project", pid, "create", after=project)
        return project

    def update_project(self, project_id, **changes):
        allowed = {"name", "local_only", "archived", "language", "asr_lang"}
        unknown = set(changes) - allowed
        if unknown:
            raise StoreError(f"cannot change {sorted(unknown)}")
        if "language" in changes and changes["language"] not in OUTPUT_LANGUAGES:
            raise StoreError(f"language must be one of {OUTPUT_LANGUAGES}")
        if "asr_lang" in changes and changes["asr_lang"] not in ASR_LANGS:
            raise StoreError(f"asr_lang must be one of {list(ASR_LANGS)}")
        with self._write() as c:
            before = self._row(c.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone(), PROJECT_FIELDS)
            if before is None:
                raise StoreError("project not found")
            if "name" in changes:
                changes["name"] = self._check_name(c, changes["name"], exclude_id=project_id)
            for flag in ("local_only", "archived"):
                if flag in changes:
                    changes[flag] = int(bool(changes[flag]))
            if changes:
                now, by = self._stamp()
                sets = ", ".join(f"{k} = ?" for k in changes)
                c.execute(f"UPDATE projects SET {sets}, updated_at = ?, updated_by = ? WHERE id = ?",
                          (*changes.values(), now, by, project_id))
            after = self._row(c.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone(), PROJECT_FIELDS)
            if after != before:
                self._audit(c, "project", project_id, "update", before, after)
        return after

    def ensure_default_project(self, name="Мой проект"):
        projects = self.list_projects()
        return projects[0] if projects else self.create_project(name)

    def current_project(self):
        """The project the app shows; falls back to the first active one (created if none)."""
        with self._conn() as c:
            row = c.execute("SELECT value FROM meta WHERE key = 'current_project'").fetchone()
        if row:
            try:
                p = self.get_project(row["value"])
                if not p["archived"]:
                    return p
            except StoreError:
                pass
        return self.ensure_default_project()

    def set_current_project(self, project_id):
        p = self.get_project(project_id)
        if p["archived"]:
            raise StoreError("that project is archived; restore it first")
        with self._write() as c:
            c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('current_project', ?)", (project_id,))
        return p

    # ── sources ──────────────────────────────────────────────────────────────
    def source_dir(self, source):
        return os.path.join(self.root, "projects", source["project_id"], "sources", source["id"])

    def create_source(self, project_id, kind, title, original_filename=None, status="processing", **fields):
        if kind not in SOURCE_KINDS:
            raise StoreError(f"unknown source kind {kind}")
        self.get_project(project_id)
        with self._write() as c:
            now, by = self._stamp()
            sid = str(uuid.uuid4())
            c.execute("""INSERT INTO sources (id, project_id, kind, title, original_filename, status, asr_model,
                         import_format, created_at, created_by, updated_at, updated_by)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (sid, project_id, kind, (title or "Untitled").strip()[:200], original_filename, status,
                       fields.get("asr_model"), fields.get("import_format"), now, by, now, by))
            source = self._row(c.execute("SELECT * FROM sources WHERE id = ?", (sid,)).fetchone(), SOURCE_FIELDS)
            self._audit(c, "source", sid, "create", after=source)
        os.makedirs(self.source_dir(source), exist_ok=True)
        return source

    def get_source(self, source_id, include_deleted=False):
        with self._conn() as c:
            row = c.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        s = self._row(row, SOURCE_FIELDS)
        if s is None or (s["deleted_at"] and not include_deleted):
            raise StoreError("source not found")
        return s

    # Timed transcripts (Teams/Zoom exports) are imports of a call; other text sources are text.
    TIMED_IMPORT_FORMATS = ("vtt", "srt")
    SOURCE_SORTS = {"new": "s.created_at DESC", "old": "s.created_at ASC", "az": "s.created_at DESC"}   # az: sorted below

    @classmethod
    def source_tag(cls, kind, import_format):
        """The list tag key: recording | import | text (the UI translates it)."""
        if kind == "recording":
            return "recording"
        if kind == "audio" or (kind == "transcript" and (import_format or "").lower() in cls.TIMED_IMPORT_FORMATS):
            return "import"
        return "text"

    def imported_files(self):
        """{(original filename, size)} of every file imported into any project (5.0 C8 discovery skips them).
        For audio the size is that of the kept original."""
        with self._conn() as c:
            rows = c.execute("SELECT id, project_id, original_filename FROM sources "
                             "WHERE original_filename IS NOT NULL AND deleted_at IS NULL").fetchall()
        out = set()
        for r in rows:
            path = os.path.join(self.source_dir(r), "original" + os.path.splitext(r["original_filename"])[1].lower())
            if not os.path.exists(path):
                path = os.path.join(self.source_dir(r), r["original_filename"])
            size = os.path.getsize(path) if os.path.exists(path) else None
            if size is not None:
                out.add((r["original_filename"], size))
        return out

    def list_sources(self, project_id, q=None, sort="new"):
        """The project's sources, newest first by default. `q` matches the title, the notes and the text,
        whatever form its words are in (core/search.py). Each row carries `people` and `tags`."""
        order = self.SOURCE_SORTS.get(sort or "new")
        if order is None:
            raise StoreError(f"unknown sort {sort}")
        terms = search.stems(q)
        where, args = "s.project_id = ? AND s.deleted_at IS NULL AND s.kind NOT IN ('material', 'note')", [project_id]
        if terms:
            where += " AND has_words(s.title || ' ' || COALESCE(s.notes, '') || ' ' || COALESCE(s.text, ''))"
        with self._conn() as c:
            c.create_function("has_words", 1, lambda text: int(search.contains(text, terms)), deterministic=True)
            rows = c.execute(f"""SELECT s.*, (SELECT COUNT(*) FROM summaries m WHERE m.source_id = s.id) AS summary_count
                                FROM sources s WHERE {where} ORDER BY {order}""", args).fetchall()
            if sort == "az":      # SQLite's NOCASE folds ASCII only; Cyrillic titles sort here
                rows.sort(key=lambda r: (r["title"] or "").casefold())
            ids = [r["id"] for r in rows]
            renamed, labels = {}, {}
            if ids:
                marks = ",".join("?" * len(ids))
                for r in c.execute(f"SELECT source_id, label, name FROM speakers WHERE source_id IN ({marks}) "
                                   "ORDER BY updated_at", ids):
                    renamed.setdefault(r["source_id"], {})[r["label"]] = r["name"]
                for r in c.execute(f"""SELECT source_id, speaker FROM segments WHERE source_id IN ({marks})
                                       AND speaker IS NOT NULL AND speaker != ''
                                       GROUP BY source_id, speaker ORDER BY source_id, MIN(idx)""", ids):
                    labels.setdefault(r["source_id"], []).append(r["speaker"])
        out = []
        for r in rows:
            s = self._row(r, SOURCE_FIELDS)
            s["has_summary"] = r["summary_count"] > 0
            names = renamed.get(s["id"], {})
            order_labels = labels.get(s["id"], [])
            # Renamed speakers first (in the order they speak), then the others by their label.
            people = [names[l] for l in order_labels if l in names]
            people += [n for l, n in names.items() if l not in order_labels]
            people += [l for l in order_labels if l not in names]
            s["people"] = ", ".join(people[:4])
            s["tags"] = self.source_tag(s["kind"], s.get("import_format"))
            out.append(s)
        return out

    def update_source(self, source_id, audit=True, **changes):
        allowed = {"title", "status", "error", "duration", "speakers", "asr_model", "diarized",
                   "import_format", "audio_file", "text", "words_json", "meta_json"}
        unknown = set(changes) - allowed
        if unknown:
            raise StoreError(f"cannot change {sorted(unknown)}")
        if "status" in changes and changes["status"] not in SOURCE_STATUSES:
            raise StoreError(f"unknown status {changes['status']}")
        if "title" in changes:
            changes["title"] = (changes["title"] or "").strip()[:200]
            if not changes["title"]:
                raise StoreError("title must not be empty")
        with self._write() as c:
            before = self._row(c.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone(), SOURCE_FIELDS)
            if before is None:
                raise StoreError("source not found")
            now, by = self._stamp()
            if "diarized" in changes:
                changes["diarized"] = int(bool(changes["diarized"]))
            sets = ", ".join(f"{k} = ?" for k in changes)
            c.execute(f"UPDATE sources SET {sets}, updated_at = ?, updated_by = ? WHERE id = ?",
                      (*changes.values(), now, by, source_id))
            after = self._row(c.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone(), SOURCE_FIELDS)
            if audit:
                self._audit(c, "source", source_id, "update", before, after)
        return after

    def delete_source(self, source_id):
        """Soft delete: hidden everywhere, files kept, recoverable with restore_source()."""
        with self._write() as c:
            before = self._row(c.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone(), SOURCE_FIELDS)
            if before is None or before["deleted_at"]:
                raise StoreError("source not found")
            now, by = self._stamp()
            c.execute("UPDATE sources SET deleted_at = ?, updated_at = ?, updated_by = ? WHERE id = ?",
                      (now, now, by, source_id))
            self._audit(c, "source", source_id, "delete", before)

    def restore_source(self, source_id):
        with self._write() as c:
            now, by = self._stamp()
            n = c.execute("UPDATE sources SET deleted_at = NULL, updated_at = ?, updated_by = ? "
                          "WHERE id = ? AND deleted_at IS NOT NULL", (now, by, source_id)).rowcount
            if not n:
                raise StoreError("nothing to restore")
            self._audit(c, "source", source_id, "restore")

    def save_transcript(self, source_id, result, asr_model=None):
        """Store a transcription or import result (the shape produced by app._transcribe
        and core.transcripts) and mark the source ready. It replaces every line of the source, the live pass's
        provisional ones included, in one transaction: a reader sees the live lines or the final ones, never neither."""
        segments = result.get("segments") or []
        if not segments and result.get("text"):
            segments = [{"text": result["text"]}]
        ends = [s["end"] for s in segments if s.get("end") is not None]
        speakers = {s.get("speaker") for s in segments if s.get("speaker")}
        with self._write() as c:
            c.execute("DELETE FROM segments WHERE source_id = ?", (source_id,))        # provisional lines too
            c.executemany('INSERT INTO segments (source_id, idx, speaker, start, "end", text) VALUES (?,?,?,?,?,?)',
                          [(source_id, i, s.get("speaker"), s.get("start"), s.get("end"), s.get("text", ""))
                           for i, s in enumerate(segments)])
            self._fts_segments(c, source_id)
        changes = dict(status="ready", error=None, text=result.get("text", ""),
                       diarized=bool(result.get("diarized")), speakers=len(speakers) or None,
                       words_json=json.dumps(result["words"], ensure_ascii=False) if result.get("words") else None)
        if ends:
            changes["duration"] = max(ends)
        if asr_model:
            changes["asr_model"] = asr_model
        if result.get("imported"):
            changes["import_format"] = result["imported"].get("format")
        if result.get("email"):
            changes["meta_json"] = json.dumps({"email": result["email"]}, ensure_ascii=False)
        return self.update_source(source_id, **changes)

    def edit_segment(self, source_id, idx, text):
        """Correct a recognition error (PM-25). The first original is kept; the source text is rebuilt."""
        text = (text or "").strip()
        if not text:
            raise StoreError("the text must not be empty")
        with self._write() as c:
            row = c.execute("SELECT * FROM segments WHERE source_id = ? AND idx = ?", (source_id, idx)).fetchone()
            if row is None:
                raise StoreError("segment not found")
            if row["text"] == text:
                return {"ok": True}
            original = row["original_text"] if row["original_text"] is not None else row["text"]
            c.execute("UPDATE segments SET text = ?, original_text = ? WHERE source_id = ? AND idx = ?",
                      (text, None if text == original else original, source_id, idx))
            full = " ".join(r["text"] for r in c.execute("SELECT text FROM segments WHERE source_id = ? ORDER BY idx",
                                                         (source_id,)))
            now, by = self._stamp()
            c.execute("UPDATE sources SET text = ?, updated_at = ?, updated_by = ? WHERE id = ?", (full, now, by, source_id))
            self._audit(c, "source", source_id, "edit_segment", {"idx": idx, "text": row["text"]}, {"idx": idx, "text": text})
            self._fts_segments(c, source_id)
        return {"ok": True}

    def reset_stale_processing(self):
        """A source still marked "processing" when the app starts was cut off mid-job (quit, crash):
        no job survives a restart. Put it back where one can transcribe it again."""
        with self._write() as c:
            rows = c.execute("SELECT id, audio_file FROM sources WHERE status = 'processing' AND deleted_at IS NULL").fetchall()
            now, by = self._stamp()
            for r in rows:
                status, error = ("recorded", None) if r["audio_file"] else ("failed", "Interrupted before it finished")
                c.execute("UPDATE sources SET status = ?, error = ?, updated_at = ?, updated_by = ? WHERE id = ?",
                          (status, error, now, by, r["id"]))
                self._audit(c, "source", r["id"], "interrupted", after={"status": status})
        return len(rows)

    def stop_processing(self, source_id):
        """The user cancelled the transcription: back to the text there was, or to a recording without one."""
        status = "ready" if self.last_segment_idx(source_id) is not None else "recorded"
        return self.update_source(source_id, status=status, error=None)

    def recover_interrupted_recordings(self):
        """A source still "recording" when the app starts lost its recorder (quit, crash). Its mic.wav / sys.wav
        are on disk and untouched: offer it as an untranscribed recording, so one can press Расшифровать.
        Only reads the folder; never opens, moves or rewrites an audio file."""
        with self._write() as c:
            rows = c.execute("SELECT * FROM sources WHERE status = 'recording' AND deleted_at IS NULL").fetchall()
            now, by = self._stamp()
            for r in rows:
                folder = self.source_dir(r)
                have = [n for n in ("mixed.wav", "sys.wav", "mic.wav")
                        if os.path.exists(os.path.join(folder, n)) and os.path.getsize(os.path.join(folder, n)) > 44]
                if have:
                    status, error, audio = "recorded", None, have[0]
                else:
                    status, error, audio = "failed", "Interrupted before any audio was captured", r["audio_file"]
                c.execute("UPDATE sources SET status = ?, error = ?, audio_file = ?, updated_at = ?, updated_by = ? "
                          "WHERE id = ?", (status, error, audio, now, by, r["id"]))
                self._audit(c, "source", r["id"], "interrupted", after={"status": status, "audio_file": audio})
        return len(rows)

    # ── live transcript (5.0 C4.1) ───────────────────────────────────────────
    def append_provisional_segments(self, source_id, segments):
        """Append live-pass lines ({speaker, start, end, text}) after the existing ones; returns them with idx."""
        out = []
        with self._write() as c:
            r = c.execute("SELECT MAX(idx) AS m FROM segments WHERE source_id = ?", (source_id,)).fetchone()
            nxt = (r["m"] + 1) if r["m"] is not None else 0
            for s in segments:
                c.execute('INSERT INTO segments (source_id, idx, speaker, start, "end", text, provisional) '
                          'VALUES (?,?,?,?,?,?,1)', (source_id, nxt, s.get("speaker"), s.get("start"), s.get("end"),
                                                     s.get("text", "")))
                out.append({**s, "idx": nxt, "provisional": True})
                nxt += 1
        return out

    def fail_source(self, source_id, error):
        return self.update_source(source_id, status="failed", error=str(error)[:1000])

    def transcript(self, source_id, final=False):
        """Segments with display names applied, plus the speaker map. The live pass's provisional lines are included
        (they are shown while recording, while the full pass runs and, if it failed, as the rough version) unless
        `final`: whatever reads the meeting's content (recap, search, MCP) asks for the final lines only."""
        with self._conn() as c:
            names = {r["label"]: r["name"] for r in c.execute(
                "SELECT label, name FROM speakers WHERE source_id = ?", (source_id,))}
            segs = [dict(idx=r["idx"], speaker=r["speaker"], start=r["start"], end=r["end"], text=r["text"],
                         corrected=r["original_text"] is not None, provisional=bool(r["provisional"]))
                    for r in c.execute('SELECT idx, speaker, start, "end", text, original_text, provisional FROM segments '
                                       'WHERE source_id = ?' + (' AND provisional = 0' if final else '') +
                                       ' ORDER BY idx', (source_id,))]
        for s in segs:
            s["speaker_name"] = names.get(s["speaker"], s["speaker"])
        return segs, names

    def rename_speaker(self, source_id, label, name):
        name = (name or "").strip()[:80]
        self.get_source(source_id)
        with self._write() as c:
            exists = c.execute("SELECT 1 FROM segments WHERE source_id = ? AND speaker = ? LIMIT 1",
                               (source_id, label)).fetchone()
            if not exists:
                raise StoreError(f"no speaker {label!r} in this source")
            old = c.execute("SELECT name FROM speakers WHERE source_id = ? AND label = ?", (source_id, label)).fetchone()
            now, by = self._stamp()
            if name and name != label:
                c.execute("INSERT OR REPLACE INTO speakers VALUES (?,?,?,?,?)", (source_id, label, name, now, by))
            else:
                c.execute("DELETE FROM speakers WHERE source_id = ? AND label = ?", (source_id, label))
            self._audit(c, "speaker", f"{source_id}:{label}", "rename",
                        {"name": old["name"] if old else label}, {"name": name or label})

    def transcript_text(self, source_id, after_idx=None):
        """Plain text for summaries, with renamed speakers and timestamps (only the lines after `after_idx` if given).
        The final lines only: the live pass's provisional lines are never summarised."""
        from core.transcripts import format_time
        segs, _ = self.transcript(source_id, final=True)
        lines = []
        for s in segs:
            if after_idx is not None and s["idx"] <= after_idx:
                continue
            prefix = f"[{s['speaker_name']}] " if s.get("speaker_name") else ""
            if s.get("start") is not None:
                end = f" - {format_time(s['end'])}" if s.get("end") is not None else ""
                prefix += f"[{format_time(s['start'])}{end}] "
            lines.append(prefix + s["text"])
        return "\n".join(lines)

    # ── summaries ────────────────────────────────────────────────────────────
    def add_summary(self, source_id, provider, model, text, style="brief", through_idx=None):
        """Store the recap of one style; it replaces that style's earlier row (one row per style)."""
        if style not in RECAP_STYLES:
            raise StoreError(f"unknown recap style {style}")
        self.get_source(source_id)
        with self._write() as c:
            now, by = self._stamp()
            mid = str(uuid.uuid4())
            old = [r["id"] for r in c.execute("SELECT id FROM summaries WHERE source_id = ? AND style = ?", (source_id, style))]
            c.execute("DELETE FROM summaries WHERE source_id = ? AND style = ?", (source_id, style))
            c.execute("""INSERT INTO summaries (id, source_id, provider, model, text, created_at, created_by, style, through_idx)
                         VALUES (?,?,?,?,?,?,?,?,?)""", (mid, source_id, provider, model, text, now, by, style, through_idx))
            self._audit(c, "summary", mid, "create", after={"source_id": source_id, "provider": provider, "model": model,
                                                            "style": style, "through_idx": through_idx, "replaces": old})
        return {"id": mid, "source_id": source_id, "provider": provider, "model": model, "text": text,
                "created_at": now, "created_by": by, "style": style, "through_idx": through_idx}

    def latest_summary(self, source_id, style=None):
        q, args = "SELECT * FROM summaries WHERE source_id = ?", [source_id]
        if style:
            q += " AND style = ?"
            args.append(style)
        with self._conn() as c:
            r = c.execute(q + " ORDER BY created_at DESC LIMIT 1", args).fetchone()
        return dict(r) if r else None

    def summaries(self, source_id):
        """{style: summary row}: the newest row of each style."""
        out = {}
        with self._conn() as c:
            for r in c.execute("SELECT * FROM summaries WHERE source_id = ? ORDER BY created_at", (source_id,)):
                out[r["style"]] = dict(r)
        return out

    def last_segment_idx(self, source_id):
        with self._conn() as c:
            r = c.execute("SELECT MAX(idx) AS m FROM segments WHERE source_id = ? AND provisional = 0",
                          (source_id,)).fetchone()
        return r["m"]

    # ── meeting notes (5.0 C3) ───────────────────────────────────────────────
    def notes(self, source_id):
        """(notes, recap_style) of a source."""
        with self._conn() as c:
            r = c.execute("SELECT notes, recap_style, deleted_at FROM sources WHERE id = ?", (source_id,)).fetchone()
        if r is None or r["deleted_at"]:
            raise StoreError("source not found")
        return r["notes"] or "", r["recap_style"]

    NOTES_MAX = 200_000
    NOTES_COALESCE = 60          # seconds: autosaves within this window update one audit entry

    def update_notes(self, source_id, change, action="notes"):
        """Set the notes to change(old_text) in one transaction; returns {saved_at, text}.
        Autosaves ("notes") by the same person within a minute share one audit entry, so typing does not
        flood the log; every append ("notes_append") is its own entry."""
        with self._write() as c:
            r = c.execute("SELECT notes, deleted_at FROM sources WHERE id = ?", (source_id,)).fetchone()
            if r is None or r["deleted_at"]:
                raise StoreError("source not found")
            before = r["notes"] or ""
            text = change(before)
            if not isinstance(text, str):
                raise StoreError("notes must be text")
            if len(text) > self.NOTES_MAX:
                raise StoreError("the notes are too long")
            now, by = self._stamp()
            c.execute("UPDATE sources SET notes = ?, updated_at = ?, updated_by = ? WHERE id = ?", (text, now, by, source_id))
            self._fts_note(c, source_id)
            last = c.execute("SELECT id, action, at, by, before_json FROM audit_log WHERE entity = 'source' AND entity_id = ? "
                             "ORDER BY at DESC LIMIT 1", (source_id,)).fetchone()
            if (action == "notes" and last and last["action"] == "notes" and last["by"] == by
                    and now - last["at"] <= self.NOTES_COALESCE):
                c.execute("UPDATE audit_log SET after_json = ?, at = ? WHERE id = ?",
                          (json.dumps({"notes": text}, ensure_ascii=False), now, last["id"]))
            elif text != before:
                self._audit(c, "source", source_id, action, {"notes": before}, {"notes": text})
        return {"saved_at": now, "text": text}

    def set_recap_style(self, source_id, style):
        if style not in RECAP_STYLES:
            raise StoreError(f"unknown recap style {style}")
        with self._write() as c:
            c.execute("UPDATE sources SET recap_style = ? WHERE id = ?", (style, source_id))

    # ── audit ────────────────────────────────────────────────────────────────
    def audit(self, entity=None, entity_id=None, limit=200):
        q, args = "SELECT * FROM audit_log", []
        conds = []
        if entity:
            conds.append("entity = ?")
            args.append(entity)
        if entity_id:
            conds.append("entity_id = ?")
            args.append(entity_id)
        if conds:
            q += " WHERE " + " AND ".join(conds)
        q += " ORDER BY at DESC LIMIT ?"
        args.append(limit)
        with self._conn() as c:
            rows = c.execute(q, args).fetchall()
        return [dict(r, before=json.loads(r["before_json"]) if r["before_json"] else None,
                     after=json.loads(r["after_json"]) if r["after_json"] else None) for r in rows]

    # ── keyword search (5.0 C5) ───────────────────────────────────────────────
    # One FTS5 table over meeting lines ("segment", id "<source>:<idx>") and meeting notes ("note", the source id). Rows
    # are written where the text is saved; deleted meetings stay in the index and are dropped when a search reads them.
    # A database from 5.x also holds "material" and "atom" rows of removed features: the search skips them.
    @staticmethod
    def _fts_drop(c, entity, entity_id=None, prefix=None):
        if prefix is not None:
            c.execute("DELETE FROM search WHERE entity = ? AND entity_id LIKE ?", (entity, prefix.replace("%", "") + "%"))
        else:
            c.execute("DELETE FROM search WHERE entity = ? AND entity_id = ?", (entity, entity_id))

    @staticmethod
    def _fts_add(c, entity, entity_id, project_id, text):
        if text and text.strip():
            c.execute("INSERT INTO search (entity, entity_id, project_id, text) VALUES (?,?,?,?)",
                      (entity, entity_id, project_id, text))

    @classmethod
    def _fts_segments(cls, c, source_id):
        """A meeting's lines (the final ones: the live pass's provisional lines are replaced when the full pass lands)."""
        s = c.execute("SELECT project_id, kind FROM sources WHERE id = ?", (source_id,)).fetchone()
        cls._fts_drop(c, "segment", prefix=source_id + ":")
        if s is None or s["kind"] in ("material", "note"):
            return
        for r in c.execute("SELECT idx, text FROM segments WHERE source_id = ? AND provisional = 0", (source_id,)).fetchall():
            cls._fts_add(c, "segment", f"{source_id}:{r['idx']}", s["project_id"], r["text"])

    @classmethod
    def _fts_note(cls, c, source_id):
        s = c.execute("SELECT project_id, notes FROM sources WHERE id = ?", (source_id,)).fetchone()
        cls._fts_drop(c, "note", source_id)
        if s is not None:
            cls._fts_add(c, "note", source_id, s["project_id"], s["notes"])


    @staticmethod
    def _fts_backfill(c, project_id=None):
        """Index what the database already holds (the v9 migration; an imported project)."""
        only, args = ("AND s.project_id = ?", [project_id]) if project_id else ("", [])
        c.execute(f"""INSERT INTO search (entity, entity_id, project_id, text)
                      SELECT 'segment', g.source_id || ':' || g.idx, s.project_id, g.text FROM segments g
                      JOIN sources s ON s.id = g.source_id WHERE s.kind NOT IN ('material', 'note') AND g.provisional = 0
                      AND trim(g.text) != '' {only}""", args)
        c.execute(f"""INSERT INTO search (entity, entity_id, project_id, text) SELECT 'note', s.id, s.project_id, s.notes
                      FROM sources s WHERE s.notes IS NOT NULL AND trim(s.notes) != '' {only}""", args)

    def search(self, project_id, q, limit=30):
        """Hits, best first: {entity: segment | note, id, title, snippet, source_id, kind}; a segment also has idx, start
        and speaker. The snippet marks the matched words with search.SNIPPET_OPEN / SNIPPET_CLOSE."""
        match = search.fts_query(q)
        if not match:
            return []
        limit = max(1, min(int(limit or 30), 200))
        out = []
        with self._conn() as c:
            rows = c.execute("SELECT entity, entity_id, snippet(search, 3, ?, ?, '…', 16) AS snip FROM search "
                             "WHERE search MATCH ? AND project_id = ? AND entity IN ('segment', 'note') "
                             "ORDER BY bm25(search) LIMIT ?",
                             (search.SNIPPET_OPEN, search.SNIPPET_CLOSE, match, project_id, limit * 4)).fetchall()
            for r in rows:
                sid, _, idx = r["entity_id"].partition(":")
                s = c.execute("SELECT title, kind, deleted_at FROM sources WHERE id = ?", (sid,)).fetchone()
                if s is None or s["deleted_at"]:
                    continue
                hit = {"entity": r["entity"], "id": r["entity_id"], "snippet": r["snip"], "title": s["title"],
                       "source_id": sid, "kind": s["kind"]}
                if r["entity"] == "segment":
                    g = c.execute("SELECT start, speaker FROM segments WHERE source_id = ? AND idx = ?",
                                  (sid, int(idx))).fetchone()
                    if g is None:
                        continue
                    hit.update(idx=int(idx), start=g["start"], speaker=g["speaker"])
                out.append(hit)
                if len(out) >= limit:
                    break
        return out

    # ── project export / import (PM-31) ───────────────────────────────────────
    _EXPORT_TABLES = (  # table, how rows belong to the project
        ("projects", "id = ?"), ("sources", "project_id = ?"),
        ("segments", "source_id IN (SELECT id FROM sources WHERE project_id = ?)"),
        ("speakers", "source_id IN (SELECT id FROM sources WHERE project_id = ?)"),
        ("summaries", "source_id IN (SELECT id FROM sources WHERE project_id = ?)"),
        ("atoms", "project_id = ?"), ("evidence", "atom_id IN (SELECT id FROM atoms WHERE project_id = ?)"),
        ("conflicts", "project_id = ?"), ("documents", "project_id = ?"),
        ("doc_versions", "document_id IN (SELECT id FROM documents WHERE project_id = ?)"),
        ("requirement_ids", "project_id = ?"),
        ("free_blocks", "document_id IN (SELECT id FROM documents WHERE project_id = ?)"),
        ("quality_dismissals", "document_id IN (SELECT id FROM documents WHERE project_id = ?)"),
        ("project_skills", "project_id = ?"), ("backlog_items", "project_id = ?"), ("action_items", "project_id = ?"),
        ("materials", "source_id IN (SELECT id FROM sources WHERE project_id = ?)"), ("labels", "project_id = ?"),
        ("material_labels", "label_id IN (SELECT id FROM labels WHERE project_id = ?)"),
        ("ask_history", "project_id = ?"),
    )

    @staticmethod
    def _tables(c):
        return {r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

    def export_project(self, project_id):
        """Every row of the project (and its audit trail) as plain data; audio files are added by the caller."""
        self.get_project(project_id)
        out = {"format": "dictum-project", "schema": SCHEMA_VERSION, "tables": {}}
        with self._conn() as c:
            have = self._tables(c)
            for table, where in self._EXPORT_TABLES:
                if table not in have:             # a removed feature's table: only databases from 5.x have it
                    continue
                # vectors (labels.centroid) are not JSON
                out["tables"][table] = [{k: (None if isinstance(v, bytes) else v) for k, v in dict(r).items()}
                                        for r in c.execute(f"SELECT * FROM {table} WHERE {where}", (project_id,))]
        out["audit"] = [dict(r) for r in self._audit_rows_for(project_id)]
        return out

    def _audit_rows_for(self, project_id):
        ids = {project_id}
        with self._conn() as c:
            have = self._tables(c)
            for table in ("sources", "atoms", "conflicts", "documents", "backlog_items", "action_items"):
                if table not in have:
                    continue
                ids |= {r[0] for r in c.execute(f"SELECT id FROM {table} WHERE project_id = ?", (project_id,))}
            marks = ",".join("?" * len(ids))
            return c.execute(f"SELECT * FROM audit_log WHERE entity_id IN ({marks}) ORDER BY at", list(ids)).fetchall()

    def import_project(self, data):
        """Load an exported project. Refused if a project with the same id already exists here."""
        if not isinstance(data, dict) or data.get("format") not in PROJECT_FORMATS:
            raise StoreError("this is not a Dictum project file")
        tables = data.get("tables") or {}
        [project] = tables.get("projects") or [None]
        if not project:
            raise StoreError("the file has no project")
        with self._write() as c:
            if c.execute("SELECT 1 FROM projects WHERE id = ?", (project["id"],)).fetchone():
                raise StoreError("this project is already in your library")
            name = project["name"]
            n = 2
            while c.execute("SELECT 1 FROM projects WHERE lower(name) = lower(?)", (name,)).fetchone():
                name = f"{project['name']} ({n})"
                n += 1
            project = {**project, "name": name, "archived": 0}
            tables = {**tables, "projects": [project]}
            for table, _where in self._EXPORT_TABLES:
                cols = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}   # empty: no such table here
                for row in tables.get(table) or []:
                    row = {k: v for k, v in row.items() if k in cols}
                    if row:
                        c.execute(f"INSERT OR IGNORE INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                                  list(row.values()))
            for r in data.get("audit") or []:
                c.execute("INSERT OR IGNORE INTO audit_log (id, entity, entity_id, action, before_json, after_json, at, by) "
                          "VALUES (?,?,?,?,?,?,?,?)", (r["id"], r["entity"], r["entity_id"], r["action"], r.get("before_json"),
                                                       r.get("after_json"), r["at"], r["by"]))
            self._fts_backfill(c, project["id"])
            self._audit(c, "project", project["id"], "import", after={"name": name})
        return self.get_project(project["id"])

    def audit_event(self, entity, entity_id, action, before=None, after=None):
        with self._write() as c:
            self._audit(c, entity, entity_id, action, before, after)

    # skills chosen for one project, overriding the global choice (FR-SET-04, D-13)
    def project_skills(self, project_id):
        with self._conn() as c:
            return {r["stage"]: r["skill"] for r in c.execute(
                "SELECT stage, skill FROM project_skills WHERE project_id = ?", (project_id,))}

    def set_project_skill(self, project_id, stage, skill):
        """skill None removes the override (the project follows the global choice again)."""
        self.get_project(project_id)
        before = self.project_skills(project_id).get(stage)
        with self._write() as c:
            if skill:
                now, by = self._stamp()
                c.execute("INSERT OR REPLACE INTO project_skills VALUES (?,?,?,?,?)", (project_id, stage, skill, now, by))
            else:
                c.execute("DELETE FROM project_skills WHERE project_id = ? AND stage = ?", (project_id, stage))
            self._audit(c, "project", project_id, "skill", {"stage": stage, "skill": before}, {"stage": stage, "skill": skill})

    # ── Шепнуть: the personal inbox (5.0 C7) ─────────────────────────────────
    WHISPER_FIELDS = ("id", "kind", "text", "title", "transcript", "audio_file", "due_at", "done_at", "project_id",
                      "notified_at", "deleted_at", "created_at", "updated_at")

    def _whisper_row(self, r):
        if r is None:
            return None
        w = {f: r[f] for f in self.WHISPER_FIELDS}
        w["done"] = w["done_at"] is not None
        return w

    @staticmethod
    def _whisper_item(item):
        kind = item.get("kind") or "note"
        if kind not in WHISPER_KINDS:
            raise StoreError(f"unknown whisper kind {kind}")
        text = (item.get("text") or "").strip()
        title = (item.get("title") or "").strip() or text
        if not title:
            raise StoreError("a whisper needs some text")
        due = item.get("due_at")
        return kind, (text or title)[:4000], title[:300], float(due) if due not in (None, "") else None

    def add_whispers(self, items, transcript, audio_file=None):
        """One row per parsed item, all with the same transcript and audio. Returns the rows."""
        transcript = (transcript or "").strip()
        rows = [self._whisper_item(i) + (i.get("project_id") or None,) for i in items or []]
        if not rows:
            raise StoreError("nothing to save")
        ids = []
        with self._write() as c:
            now = self._clock()
            for n, (kind, text, title, due, project_id) in enumerate(rows):
                wid = str(uuid.uuid4())
                # the first item said is listed first among the newest (rows are shown newest first)
                c.execute("INSERT INTO whispers (id, kind, text, title, transcript, audio_file, due_at, project_id, "
                          "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (wid, kind, text, title, transcript or text, audio_file, due, project_id,
                           now - n * 1e-3, now))
                ids.append(wid)
        return [self.get_whisper(i) for i in ids]

    def get_whisper(self, whisper_id, include_deleted=False):
        with self._conn() as c:
            w = self._whisper_row(c.execute("SELECT * FROM whispers WHERE id = ?", (whisper_id,)).fetchone())
        if w is None or (w["deleted_at"] and not include_deleted):
            raise StoreError("whisper not found")
        return w

    def list_whispers(self, filter="all", q=None):
        """The inbox, newest first, whatever project is current. `filter`: all | open (tasks and reminders not done)
        | task | note | remind | idea; `q` matches the title, text and transcript, whatever form its words are in."""
        filter = filter or "all"
        if filter not in WHISPER_FILTERS:
            raise StoreError(f"unknown filter {filter}")
        where, args = ["deleted_at IS NULL"], []
        if filter == "open":
            where.append("kind IN ('task', 'remind') AND done_at IS NULL")
        elif filter != "all":
            where.append("kind = ?")
            args.append(filter)
        terms = search.stems(q)
        if terms:
            where.append("has_words(title || ' ' || text || ' ' || transcript)")
        with self._conn() as c:
            c.create_function("has_words", 1, lambda text: int(search.contains(text, terms)), deterministic=True)
            rows = c.execute(f"SELECT * FROM whispers WHERE {' AND '.join(where)} ORDER BY created_at DESC", args)
            return [self._whisper_row(r) for r in rows.fetchall()]

    def open_whispers(self):
        """How many tasks and reminders are not done yet."""
        with self._conn() as c:
            return c.execute("SELECT COUNT(*) FROM whispers WHERE deleted_at IS NULL AND kind IN ('task', 'remind') "
                             "AND done_at IS NULL").fetchone()[0]

    def update_whisper(self, whisper_id, **changes):
        """kind, title, text, due_at, done (bool), project_id. A new due time can fire again (notified_at clears)."""
        unknown = set(changes) - {"kind", "title", "text", "due_at", "done", "project_id"}
        if unknown:
            raise StoreError(f"can't change {', '.join(sorted(unknown))}")
        w = self.get_whisper(whisper_id)
        cols = {}
        if "kind" in changes:
            if changes["kind"] not in WHISPER_KINDS:
                raise StoreError(f"unknown whisper kind {changes['kind']}")
            cols["kind"] = changes["kind"]
        for key, limit in (("title", 300), ("text", 4000)):
            if key in changes:
                value = (changes[key] or "").strip()
                if not value:
                    raise StoreError(f"the {key} must not be empty")
                cols[key] = value[:limit]
        if "due_at" in changes:
            due = changes["due_at"]
            cols["due_at"] = float(due) if due not in (None, "") else None
            if cols["due_at"] != w["due_at"]:
                cols["notified_at"] = None
        if "done" in changes:
            cols["done_at"] = (w["done_at"] or self._clock()) if changes["done"] else None
        if "project_id" in changes:
            cols["project_id"] = changes["project_id"] or None
        if cols:
            cols["updated_at"] = self._clock()
            with self._write() as c:
                c.execute(f"UPDATE whispers SET {', '.join(k + ' = ?' for k in cols)} WHERE id = ?",
                          [*cols.values(), whisper_id])
        return self.get_whisper(whisper_id)

    def delete_whisper(self, whisper_id, restore=False):
        """Soft: the row (and its audio file, always) stays; restore=True undoes it."""
        self.get_whisper(whisper_id, include_deleted=True)
        with self._write() as c:
            now = self._clock()
            c.execute("UPDATE whispers SET deleted_at = ?, updated_at = ? WHERE id = ?",
                      (None if restore else now, now, whisper_id))
        return self.get_whisper(whisper_id, include_deleted=True)

    def due_whispers(self, now):
        """Tasks and reminders whose time has come that were neither done nor announced yet."""
        with self._conn() as c:
            rows = c.execute("SELECT * FROM whispers WHERE due_at IS NOT NULL AND due_at <= ? AND done_at IS NULL "
                             "AND notified_at IS NULL AND deleted_at IS NULL AND kind IN ('remind', 'task') "
                             "ORDER BY due_at", (now,)).fetchall()
            return [self._whisper_row(r) for r in rows]

    def mark_whisper_notified(self, whisper_id, at=None):
        with self._write() as c:
            c.execute("UPDATE whispers SET notified_at = ? WHERE id = ?", (at or self._clock(), whisper_id))


    # ── files ────────────────────────────────────────────────────────────────

    # ── usage and storage (5.0 C9) ───────────────────────────────────────────
    def add_usage(self, kind, tokens_in=None, tokens_out=None, seconds=None, project_id=None, at=None, bytes_out=None):
        if kind not in USAGE_KINDS:
            raise StoreError(f"unknown usage kind {kind}")
        with self._write() as c:
            c.execute("INSERT INTO usage (at, kind, tokens_in, tokens_out, seconds, project_id, bytes_out) VALUES (?,?,?,?,?,?,?)",
                      (self._clock() if at is None else at, kind, tokens_in, tokens_out, seconds, project_id, bytes_out))

    def usage_stats(self, since=None):
        """Totals since a time (None: everything) → {tokens_local, tokens_cloud, cloud_calls, bytes_cloud, meetings,
        seconds_transcribed}. Unknown token counts (null) count as 0."""
        since = since or 0
        with self._conn() as c:
            rows = {r["kind"]: r for r in c.execute(
                "SELECT kind, COUNT(*) AS n, SUM(COALESCE(tokens_in, 0) + COALESCE(tokens_out, 0)) AS tokens, "
                "SUM(COALESCE(tokens_in, 0)) AS tin, SUM(COALESCE(seconds, 0)) AS secs, "
                "SUM(COALESCE(bytes_out, 0)) AS sent FROM usage WHERE at >= ? "
                "GROUP BY kind", (since,))}
            meetings = c.execute(
                f"SELECT COUNT(*) FROM sources WHERE deleted_at IS NULL AND created_at >= ? AND kind IN "
                f"({','.join('?' * len(MEETING_SOURCE_KINDS))})", (since, *MEETING_SOURCE_KINDS)).fetchone()[0]
        get = lambda kind, col: (rows[kind][col] or 0) if kind in rows else 0  # noqa: E731
        return {"tokens_local": int(get("llm_local", "tokens")), "tokens_cloud": int(get("llm_cloud", "tokens")),
                "cloud_calls": int(get("llm_cloud", "n")), "bytes_cloud": int(get("llm_cloud", "sent")), "meetings": int(meetings),
                "seconds_transcribed": round(float(get("asr", "secs")), 1)}

    def storage_counts(self):
        """For Settings → Хранилище: {projects, meetings, whispers} (deleted rows left out)."""
        with self._conn() as c:
            one = lambda sql, *a: c.execute(sql, a).fetchone()[0]  # noqa: E731
            return {"projects": one("SELECT COUNT(*) FROM projects"),
                    "meetings": one(f"SELECT COUNT(*) FROM sources WHERE deleted_at IS NULL AND kind IN "
                                    f"({','.join('?' * len(MEETING_SOURCE_KINDS))})", *MEETING_SOURCE_KINDS),
                    "whispers": one("SELECT COUNT(*) FROM whispers WHERE deleted_at IS NULL")}

    def checkpoint(self):
        """Fold the write-ahead log into the database file, before the data folder is moved."""
        with self._conn() as c:
            c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
