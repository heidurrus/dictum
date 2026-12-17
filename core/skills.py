"""Skills: editable, shareable instructions for every AI stage (spec FR-SET-04, D-13).

A skill is a folder with a SKILL.md: YAML frontmatter (name, title, description,
stage, and stage-specific settings) followed by the instructions in Markdown —
the same shape as Anthropic's Agent Skills. Built-in skills ship with the app
and are read-only; the user's own live in the app data folder, where they can be
edited in the app or in any editor, versioned, exported and imported as .zip.

The skill says *what* to write and *how*. The app adds a short fixed "contract"
(output shape and safety rules like "quote verbatim", "never invent facts"), so
no edit can break the pipeline. "House rules" (stage `global`) are appended to
every stage.
"""
import io
import json
import os
import re
import shutil
import time
import zipfile
from dataclasses import dataclass, field

import yaml

from core.paths import app_data_dir

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STAGES = ["global", "recap_brief", "recap_bullets", "recap_actions", "whisper"]
DEFAULTS = {"global": "house-rules", "recap_brief": "recap-brief", "recap_bullets": "recap-bullets",
            "recap_actions": "recap-actions", "whisper": "whisper"}
# Steps removed in 6.0: skills the user made for them stay in their folder and are not listed.
REMOVED_STAGES = {"summary", "extract", "dedup", "frd", "quality", "fix", "export", "decompose", "invest", "ask"}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
ALLOWED_FILES = {".md", ".txt", ".yaml", ".yml", ".json", ".csv"}
MAX_IMPORT_BYTES = 20 * 1024 * 1024
MAX_IMPORT_FILES = 60


class SkillError(ValueError):
    """A user-facing problem with a skill."""


@dataclass
class Skill:
    name: str
    title: str
    description: str
    stage: str
    instructions: str
    meta: dict = field(default_factory=dict)
    builtin: bool = False
    path: str = ""
    error: str = None
    version: int = 1

    def title_in(self, lang):
        """The title in the interface language: skills carry {ru, en} titles (a plain string is one language)."""
        return title_text(self.meta.get("title"), lang) or self.title

    def description_in(self, lang):
        return title_text(self.meta.get("description"), lang) if self.meta.get("description") else self.description

    def summary(self, lang="ru"):
        return {"name": self.name, "title": self.title_in(lang), "description": self.description_in(lang),
                "stage": self.stage, "builtin": self.builtin, "error": self.error, "version": self.version,
                "bilingual": isinstance(self.meta.get("title"), dict),
                "short": title_text(self.meta.get("short"), lang) if self.meta.get("short") else None}

    def full(self, lang="ru"):
        return {**self.summary(lang), "instructions": self.instructions, "meta": self.settings(),
                "path": None if self.builtin else self.path}

    def settings(self):
        """Stage-specific settings (everything in the frontmatter except the identity fields)."""
        return {k: v for k, v in self.meta.items() if k not in ("name", "title", "description", "stage", "version")}


# ── folders ──────────────────────────────────────────────────────────────────

def builtin_dir():
    return os.path.join(ROOT, "skills")


def custom_dir():
    path = os.path.join(app_data_dir(), "skills")
    os.makedirs(path, exist_ok=True)
    return path


def _trash_dir():
    path = os.path.join(app_data_dir(), "skills-trash")
    os.makedirs(path, exist_ok=True)
    return path


# ── parsing and validation ───────────────────────────────────────────────────

def parse(text):
    """SKILL.md → (frontmatter dict, instructions)."""
    text = text.lstrip("﻿")
    m = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)(.*)$", text, flags=re.S)
    if not m:
        raise SkillError("SKILL.md must start with a header between two '---' lines")
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        raise SkillError(f"the header is not valid YAML: {e}")
    if not isinstance(meta, dict):
        raise SkillError("the header must be a set of 'key: value' lines")
    return meta, m.group(2).strip()


def dump(meta, instructions):
    header = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False, width=110).strip()
    return f"---\n{header}\n---\n{instructions.strip()}\n"


def title_text(title, lang):
    """A title is a string or {ru: …, en: …}."""
    if isinstance(title, dict):
        return str(title.get(lang) or next(iter(title.values()), ""))
    return str(title or "")


def validate(meta, instructions):
    """Raise SkillError with every problem found, in one message."""
    errors = []
    name, stage = meta.get("name"), meta.get("stage")
    if not isinstance(name, str) or not NAME_RE.match(name):
        errors.append("name: 2–63 characters, lowercase latin letters, digits and '-'")
    if stage not in STAGES:
        errors.append(f"stage: one of {', '.join(STAGES)}")
    if not title_text(meta.get("title"), "ru").strip() and not title_text(meta.get("title"), "en").strip():
        errors.append("title: must not be empty")
    if stage != "global" and not instructions.strip():
        errors.append("the instructions must not be empty")
    if errors:
        raise SkillError("; ".join(errors))


def _load(folder, builtin):
    path = os.path.join(folder, "SKILL.md")
    fallback = os.path.basename(folder)
    try:
        with open(path, encoding="utf-8") as f:
            meta, body = parse(f.read())
        validate(meta, body)
        if meta["name"] != fallback:
            raise SkillError(f"name '{meta['name']}' must match the folder name '{fallback}'")
        return Skill(meta["name"], title_text(meta["title"], "ru"), title_text(meta.get("description") or "", "ru"), meta["stage"], body,
                     meta, builtin, folder, None, int(meta.get("version") or 1))
    except (OSError, SkillError, ValueError, TypeError) as e:
        return Skill(fallback, fallback, "", "", "", {}, builtin, folder, str(e))


def _is_removed(skill):
    if not skill.error:
        return False
    try:
        with open(os.path.join(skill.path, "SKILL.md"), encoding="utf-8") as f:
            return parse(f.read())[0].get("stage") in REMOVED_STAGES
    except (OSError, SkillError, ValueError):
        return False


def all_skills():
    """Built-in first, then the user's own; broken ones are listed with their error (FR-SET-04 AC3)."""
    out = []
    for base, builtin in ((builtin_dir(), True), (custom_dir(), False)):
        if not os.path.isdir(base):
            continue
        for entry in sorted(os.listdir(base)):
            folder = os.path.join(base, entry)
            if os.path.isdir(folder) and os.path.isfile(os.path.join(folder, "SKILL.md")):
                skill = _load(folder, builtin)
                if not _is_removed(skill):
                    out.append(skill)
    return out


def get(name):
    for s in all_skills():                 # built-ins come first, so they win a name clash
        if s.name == name:
            return s
    raise SkillError(f"skill '{name}' not found")


def _custom(name):
    s = get(name)
    if s.builtin:
        raise SkillError("built-in skills can't be changed: make a copy first")
    return s


# ── the user's own skills ────────────────────────────────────────────────────

def _unique_name(base):
    base = re.sub(r"[^a-z0-9-]+", "-", base.lower()).strip("-")[:50] or "skill"
    if len(base) < 2:
        base = f"skill-{base}"
    taken = {s.name for s in all_skills()}
    name, n = base, 2
    while name in taken:
        name, n = f"{base}-{n}", n + 1
    return name


def _write(folder, meta, instructions):
    tmp = os.path.join(folder, "SKILL.md.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(dump(meta, instructions))
    os.replace(tmp, os.path.join(folder, "SKILL.md"))


def create(from_name, title=None, name=None):
    """A new skill of your own, copied from any skill (built-in or yours)."""
    src = get(from_name)
    if src.error:
        raise SkillError(f"'{from_name}' has an error and can't be copied: {src.error}")
    new = _unique_name(name or f"{src.name}-copy")
    folder = os.path.join(custom_dir(), new)
    shutil.copytree(src.path, folder, ignore=shutil.ignore_patterns(".history", "*.tmp"))
    meta = dict(src.meta)
    if title:
        new_title = title.strip()
    elif isinstance(src.meta.get("title"), dict):
        new_title = {"ru": f"{src.title_in('ru')} (копия)", "en": f"{src.title_in('en')} (copy)"}
    else:
        new_title = f"{src.title} (копия)"
    meta.update(name=new, title=new_title, version=1)
    meta.pop("short", None)                 # a copy is known by its own title, not the original's short name
    _write(folder, meta, src.instructions)
    return get(new)


def _snapshot(skill):
    hist = os.path.join(skill.path, ".history")
    os.makedirs(hist, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
    src = os.path.join(skill.path, "SKILL.md")
    if os.path.isfile(src):
        shutil.copy2(src, os.path.join(hist, f"{stamp}.md"))


def _set_text(meta, key, value, lang):
    """A two-language field changes only in the language being edited; a plain one stays plain."""
    value = value.strip()
    cur = meta.get(key)
    if isinstance(cur, dict) and lang:
        meta[key] = {**cur, lang: value}
    else:
        meta[key] = value


def save(name, title=None, description=None, instructions=None, settings=None, lang=None):
    """Update your own skill; the previous version goes to its history."""
    skill = _custom(name)
    meta = dict(skill.meta) if not skill.error else {"name": name}
    if title is not None:
        _set_text(meta, "title", title, lang)
    if description is not None:
        _set_text(meta, "description", description, lang)
    for key, value in (settings or {}).items():
        if key in ("name", "stage", "version"):
            continue
        meta[key] = value
    meta["version"] = int(meta.get("version") or 1) + 1
    body = skill.instructions if instructions is None else instructions
    validate(meta, body)
    _snapshot(skill)
    _write(skill.path, meta, body)
    return get(name)


def history(name):
    skill = _custom(name)
    hist = os.path.join(skill.path, ".history")
    if not os.path.isdir(hist):
        return []
    out = []
    for fn in sorted(os.listdir(hist), reverse=True):
        stamp, _, ext = fn.rpartition(".")
        if ext == "md":
            out.append({"id": fn, "at": time.mktime(time.strptime(stamp[:15], "%Y%m%d-%H%M%S"))})
    return out


def history_text(name, entry):
    skill = _custom(name)
    path = _history_path(skill, entry)
    with open(path, encoding="utf-8") as f:
        return f.read()


def _history_path(skill, entry):
    if not re.match(r"^[0-9-]+\.md$", entry or ""):
        raise SkillError("version not found")
    path = os.path.join(skill.path, ".history", entry)
    if not os.path.isfile(path):
        raise SkillError("version not found")
    return path


def restore(name, entry):
    """Bring back an earlier version (the current one is kept in history too)."""
    skill = _custom(name)
    path = _history_path(skill, entry)
    with open(path, encoding="utf-8") as f:
        meta, body = parse(f.read())
    meta["name"] = name
    validate(meta, body)
    _snapshot(skill)
    meta["version"] = int(skill.version) + 1
    _write(skill.path, meta, body)
    return get(name)


def delete(name):
    """Move your skill to a trash folder (recoverable with undelete)."""
    skill = _custom(name)
    dest = os.path.join(_trash_dir(), name)
    shutil.rmtree(dest, ignore_errors=True)
    shutil.move(skill.path, dest)


def undelete(name):
    src = os.path.join(_trash_dir(), name)
    if not os.path.isdir(src):
        raise SkillError("nothing to restore")
    if any(s.name == name for s in all_skills()):
        raise SkillError(f"a skill named '{name}' exists again")
    shutil.move(src, os.path.join(custom_dir(), name))
    return get(name)


# ── sharing ──────────────────────────────────────────────────────────────────

def export_zip(name):
    skill = get(name)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, dirs, files in os.walk(skill.path):
            dirs[:] = [d for d in dirs if d != ".history" and not d.startswith(".")]
            for fn in files:
                if fn.endswith(".tmp") or fn.startswith("."):
                    continue
                full = os.path.join(folder, fn)
                z.write(full, os.path.join(skill.name, os.path.relpath(full, skill.path)))
    return buf.getvalue()


def import_file(filename, data):
    """Import a skill from a .zip (a folder with SKILL.md) or a single SKILL.md file."""
    if len(data) > MAX_IMPORT_BYTES:
        raise SkillError("the file is too large for a skill (20 MB at most)")
    if filename.lower().endswith(".md"):
        files = {"SKILL.md": data}
    else:
        files = _read_zip(data)
    try:
        meta, body = parse(files["SKILL.md"].decode("utf-8"))
    except UnicodeDecodeError:
        raise SkillError("SKILL.md must be UTF-8 text")
    if meta.get("stage") not in STAGES:
        raise SkillError(f"stage: one of {', '.join(STAGES)}")
    name = _unique_name(str(meta.get("name") or os.path.splitext(filename)[0]))
    meta["name"] = name
    staging = os.path.join(custom_dir(), f".import-{name}")
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    try:
        for rel, content in files.items():
            dest = os.path.join(staging, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(content)
        validate(meta, body)
        _write(staging, meta, body)
        os.replace(staging, os.path.join(custom_dir(), name))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return get(name)


def _read_zip(data):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise SkillError("not a .zip file")
    entries = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")
               and not os.path.basename(i.filename).startswith(".")]
    if len(entries) > MAX_IMPORT_FILES:
        raise SkillError("too many files in the archive for a skill")
    if sum(i.file_size for i in entries) > MAX_IMPORT_BYTES:
        raise SkillError("the archive is too large for a skill (20 MB at most)")
    skill_md = [i.filename for i in entries if os.path.basename(i.filename) == "SKILL.md"]
    if not skill_md:
        raise SkillError("the archive has no SKILL.md")
    root = min(skill_md, key=lambda p: p.count("/")).rpartition("/")[0]
    files = {}
    for info in entries:
        name = info.filename
        if root:
            if not name.startswith(root + "/"):
                continue
            name = name[len(root) + 1:]
        parts = name.split("/")
        if name.startswith("/") or ".." in parts or ":" in name or "\\" in name:
            raise SkillError("the archive contains unsafe paths")
        if os.path.splitext(name)[1].lower() not in ALLOWED_FILES:
            continue                                           # skip scripts, binaries, anything unexpected
        files[name] = z.read(info)
    return files


# ── which skill is active ────────────────────────────────────────────────────

def _choices_file():
    return os.path.join(app_data_dir(), "skills.json")


def global_choices():
    try:
        with open(_choices_file(), encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if k in STAGES and isinstance(v, str)}
    except (OSError, ValueError):
        return {}


def set_global(stage, name):
    if stage not in STAGES:
        raise SkillError("unknown stage")
    skill = get(name)
    if skill.stage != stage or skill.error:
        raise SkillError(f"'{name}' is not a working {stage} skill")
    data = global_choices()
    data[stage] = name
    tmp = _choices_file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, _choices_file())


def resolve(project_overrides=None):
    """{stage: Skill} in effect: project override → global choice → built-in default.
    A missing or broken choice falls back to the default, so work never stops."""
    by_name = {}
    for s in all_skills():
        if not s.error:
            by_name.setdefault(s.name, s)
    chosen = {**global_choices(), **(project_overrides or {})}
    out = {}
    for stage in STAGES:
        skill = by_name.get(chosen.get(stage))
        if skill is None or skill.stage != stage:
            skill = by_name.get(DEFAULTS[stage])
        out[stage] = skill
    return out


# ── prompts ──────────────────────────────────────────────────────────────────

def instructions(skill, language=None):
    text = skill.instructions if skill else ""
    return text.replace("{language}", language) if language else text


def compose(skillset, stage, contract="", language=None):
    """System prompt = the stage's skill + the app's contract + house rules."""
    parts = [instructions(skillset.get(stage), language).strip()]
    if contract.strip():
        parts.append("## Format (set by the app, always follow)\n" + contract.strip())
    house = instructions(skillset.get("global"), language).strip()
    if house:
        parts.append("## House rules (apply to everything)\n" + house)
    return "\n\n".join(p for p in parts if p)
