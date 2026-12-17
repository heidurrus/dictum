"""The text of a GitHub release: the version's section of CHANGELOG.md, then how to install it.

    python packaging/release_notes.py            # the version in VERSION
    python packaging/release_notes.py 5.0.10
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

INSTALL = """## Install

- **macOS 14.2 or later, Apple silicon:** `Dictum-{version}-macos-arm64.dmg`. Open it and drag Dictum to Applications. \
The app is not notarized, so macOS stops the first start: on macOS 15 and later choose **Open Anyway** in \
System Settings → Privacy & Security; on macOS 14 right-click the app and choose **Open**.
- **Windows 10/11 x64:** `Dictum-{version}-windows-x64.exe`. No admin rights are needed.

Updating: quit Dictum first, then install over the old version. Your meetings, recordings and settings stay where they are."""


def section(changelog, version):
    """The body under "## <version> (date)", without the heading."""
    found = re.search(rf"^## {re.escape(version)}(?: \([^)\n]*\))?[ \t]*\n(.*?)(?=^## |\Z)", changelog, re.M | re.S)
    text = found.group(1).strip() if found else ""
    if not text:
        raise SystemExit(f"CHANGELOG.md has no text for {version}")
    return text


def notes(version, changelog=None):
    if changelog is None:
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
            changelog = f.read()
    return f"{section(changelog, version)}\n\n{INSTALL.format(version=version)}\n"


def main():
    if len(sys.argv) > 1:
        version = sys.argv[1].removeprefix("v")
    else:
        with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as f:
            version = f.read().strip()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(notes(version))


if __name__ == "__main__":
    main()
