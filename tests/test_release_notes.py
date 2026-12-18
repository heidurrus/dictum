"""The release text comes from CHANGELOG.md (packaging/release_notes.py)."""
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("release_notes", os.path.join(ROOT, "packaging", "release_notes.py"))
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)

LOG = "# Changelog\n\n## 5.0.10 (2026-10-15)\n\n- Ten.\n\n## 5.0.1 (2026-10-14)\n\n- One.\n- Two.\n"


def test_a_section_ends_at_the_next_version():
    assert release_notes.section(LOG, "5.0.10") == "- Ten."
    assert release_notes.section(LOG, "5.0.1") == "- One.\n- Two."


def test_a_version_without_text_stops_the_release():
    with pytest.raises(SystemExit):
        release_notes.section(LOG, "5.0")
    with pytest.raises(SystemExit):
        release_notes.section("## 6.0.0 (2026-12-17)\n\n## 5.0.10\n\n- Ten.\n", "6.0.0")


def test_the_current_version_has_notes_and_names_the_installers():
    with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as f:
        version = f.read().strip()
    text = release_notes.notes(version)
    assert f"Dictum-{version}-macos-arm64.dmg" in text and f"Dictum-{version}-windows-x64.exe" in text
    assert "## 5." not in text
