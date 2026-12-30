"""The version check and the text of a release of the capture app (workflow host-release.yml).

    python tools/release.py check [--tag app-v0.1.0]
    python tools/release.py notes --version 0.1.0 --commit <commit> --output notes.md

``check`` reads the version from ``src/flopshot/__init__.py`` (the one source) and compares it
with the tag. A release version is ``X.Y.Z``. A development version (``X.Y.Z.devN``) is an error,
but not without ``--tag`` (the dry run of the workflow). The output is the line ``version=...``
for ``GITHUB_OUTPUT``.

``notes`` writes the text of the release: the part of ``CHANGELOG.md`` for the version (the
heading ``## [X.Y.Z] - YYYY-MM-DD``), the steps of the installation and the link to the
compatibility table. Standard library only. The script changes nothing on GitHub.
"""

from __future__ import annotations

import argparse
import datetime
import os
import posixpath
import re
import sys
from pathlib import Path

HOST = Path(__file__).resolve().parents[1]
CHECKOUT = HOST.parents[1]
VERSION_FILE = HOST / "src" / "flopshot" / "__init__.py"
CHANGELOG = HOST / "CHANGELOG.md"
COMPATIBILITY = "software/docs/compatibility.md"
TAG_PREFIX = "app-v"
_NUMBER = r"(?:0|[1-9][0-9]*)"
RELEASE = re.compile(rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}")

INSTALL = """\
## Install (Windows)

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ \
[THE SAFETY DOCUMENT]({blob}/docs/safety.md) BEFORE YOU OPERATE THE STROBE.**

1. Install [Python 3.13](https://www.python.org/downloads/) (64-bit).
2. Download the wheel for Windows (`{name}-py3-none-win_amd64.whl`) and the requirements file from \
the list "Assets" into one folder.
3. Open PowerShell in that folder and do these commands:

```powershell
py -3.13 -m venv flopshot-app
.\\flopshot-app\\Scripts\\python -m pip install --require-hashes -r {name}-requirements.txt
.\\flopshot-app\\Scripts\\python -m pip install --no-deps {name}-py3-none-win_amd64.whl
.\\flopshot-app\\Scripts\\flopshot --version
```

The wheel for Windows contains the compiled kernels of the analysis. For a computer with a \
different processor or system, use `{name}-py3-none-any.whl`: it gives the same results, and its \
analysis uses more processor time.

The requirements file has the exact versions and the hashes of the packages that the tests of \
this version used. The [README]({blob}/software/host/README.md) tells the same steps with `uv`, \
how to compare the files with `{name}-SHA256SUMS.txt`, and how to run the app.
"""


class ReleaseError(Exception):
    """The release is not possible."""


def notice(text: str) -> None:
    """A part that is left out. On GitHub it is shown on the page of the run."""
    prefix = "::notice::" if os.environ.get("GITHUB_ACTIONS") == "true" else "NOTICE  "
    print(f"{prefix}{text}", file=sys.stderr)


def app_version(text: str) -> str:
    """``__version__`` of the source of the package."""
    found = re.findall(r'^__version__ = "([^"]*)"', text, re.MULTILINE)
    if len(found) != 1:
        raise ReleaseError(f"{len(found)} lines with __version__ in {VERSION_FILE.name}, not 1")
    return found[0]


def check(version: str, tag: str | None) -> None:
    """An error if the tag cannot make a release of the version."""
    is_release = RELEASE.fullmatch(version) is not None
    if tag is None:
        if not is_release:
            notice(f"The version {version} is not a release version (dry run without a tag).")
        return
    if not is_release:
        raise ReleaseError(
            f"__version__ is {version}. A release needs the form X.Y.Z: set the version in its "
            "own pull request first."
        )
    if tag != TAG_PREFIX + version:
        raise ReleaseError(f"the tag {tag} does not agree with __version__ {version}")


def changelog_part(text: str, name: str) -> str | None:
    """The text below the heading ``## [name]``, to the next heading of the same level."""
    out: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            if out is not None:
                break
            if re.match(rf"## \[{re.escape(name)}\](?!\S)", line):
                out = []
        elif out is not None and not re.match(r"\[[^\]]+\]: ", line):  # not the link targets
            out.append(line)
    return None if out is None else "\n".join(out).strip()


def absolute_links(text: str, blob: str) -> str:
    """The links to files of the checkout (relative to ``CHANGELOG.md``) as links to GitHub."""

    def link(match: re.Match[str]) -> str:
        return f"]({blob}/{posixpath.normpath(posixpath.join('software/host', match[1]))})"

    return re.sub(r"\]\((?![a-z]+:|#|/)([^)\s]+)\)", link, text)


def changes(version: str, changelog: Path, required: bool) -> str:
    """The part of the changelog for the version, or "" with a notice.

    A release version must have a part with a text, and the date in its heading: without them it
    is an error. A development version uses the part "Unreleased"."""
    if not changelog.is_file():
        text = f"{changelog.name} is not there: the text of the release has no list of changes."
        if required:
            raise ReleaseError(text)
        notice(text)
        return ""
    text = changelog.read_text(encoding="utf-8")
    if RELEASE.fullmatch(version):
        heading = rf"^## \[{re.escape(version)}\] - ([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})\s*$"
        found = re.search(heading, text, re.MULTILINE)
        if not found:
            raise ReleaseError(f"{changelog.name} has no heading ## [{version}] - YYYY-MM-DD")
        try:
            datetime.date.fromisoformat(found[1])
        except ValueError as exc:
            raise ReleaseError(f"{changelog.name}: the date {found[1]} does not exist") from exc
        part = changelog_part(text, version)
        if not part:
            raise ReleaseError(f"{changelog.name} has no text below the heading ## [{version}]")
        return part
    part = changelog_part(text, "Unreleased")
    if not part:
        notice(f'{changelog.name} has no text in the part "Unreleased".')
    return part or ""


def release_text(version: str, commit: str, url: str, part: str) -> str:
    """The text of the release (Markdown)."""
    blob = f"{url}/blob/{commit}"
    parts = [f"The FlopShot capture app {version}, built by CI from commit {commit}."]
    if part:
        parts.append(f"## Changes\n\n{absolute_links(part, blob)}")
    parts.append(INSTALL.format(blob=blob, name=f"flopshot-{version}").rstrip())
    if (CHECKOUT / COMPATIBILITY).is_file():
        parts.append(
            "## Firmware\n\nThe [compatibility table]"
            f"({blob}/{COMPATIBILITY}) tells which firmware versions operate with this version."
        )
    else:
        notice(f"{COMPATIBILITY} is not there: the text of the release has no link to it.")
    return "\n\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Version check and text of a release of the app.")
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check", help="compare the version with the tag")
    c.add_argument("--tag", help="the tag of the release, for example app-v0.1.0")
    n = sub.add_parser("notes", help="write the text of the release")
    n.add_argument("--version", required=True)
    n.add_argument("--commit", required=True, help="the full commit of the build")
    n.add_argument("--url", default="https://github.com/j-mcmillen/flopshot", help="repository")
    n.add_argument("--changelog", type=Path, default=CHANGELOG)
    n.add_argument("--require-changelog", action="store_true", help="no changelog is an error")
    n.add_argument("--output", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        if args.command == "check":
            version = app_version(VERSION_FILE.read_text(encoding="utf-8"))
            check(version, args.tag or None)
            print(f"version={version}")
        else:
            part = changes(args.version, args.changelog, args.require_changelog)
            text = release_text(args.version, args.commit, args.url, part)
            args.output.write_text(text, encoding="utf-8", newline="\n")
    except ReleaseError as exc:
        github = os.environ.get("GITHUB_ACTIONS") == "true"
        print(f"{'::error::' if github else 'ERROR   '}{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
