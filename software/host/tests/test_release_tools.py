"""Tests of tools/release.py (the version check and the text of a release, issue #430) and of the
checks of tools/wheel_smoke.py that need no installation."""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

from flopshot import __version__

TOOLS = Path(__file__).resolve().parents[1] / "tools"
CHANGELOG = """# Changelog

## [Unreleased]

- Next.

## [0.2.0] - not released yet

- Soon.

## [0.1.0] - 2026-12-31

### Added

- First, see [the README](README.md) and [the link](../docs/controller-link.md) and [web](https://example.com).

## [0.0.9] - 2026-12-01

- Old.

[0.1.0]: https://example.com
"""


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"flopshot_tool_{name}", TOOLS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release = load("release")
smoke = load("wheel_smoke")


@pytest.mark.parametrize("version", ["0.1.0", "1.20.3"])
def test_the_tag_of_the_version_makes_a_release(version: str) -> None:
    release.check(version, f"app-v{version}")


@pytest.mark.parametrize(
    ("version", "tag"),
    [
        ("0.1.0.dev0", "app-v0.1.0.dev0"),
        ("0.1.0.dev0", "app-v0.1.0"),
        ("0.1.0", "app-v0.1.1"),
        ("0.1.0rc1", "app-v0.1.0rc1"),
        ("0.1.0", "firmware-v0.1.0"),
        ("0.1", "app-v0.1"),
        ("0.01.0", "app-v0.01.0"),
        ("0.1.0\n", "app-v0.1.0\n"),
    ],
)
def test_other_versions_and_tags_are_refused(version: str, tag: str) -> None:
    with pytest.raises(release.ReleaseError):
        release.check(version, tag)


def test_a_dry_run_without_a_tag_accepts_a_development_version() -> None:
    release.check("0.1.0.dev0", None)


def test_the_version_comes_from_one_line() -> None:
    assert release.app_version('"""x"""\n\n__version__ = "0.1.0"\n') == "0.1.0"
    for text in ("", '__version__ = "1"\n__version__ = "2"\n'):
        with pytest.raises(release.ReleaseError):
            release.app_version(text)
    assert release.app_version(release.VERSION_FILE.read_text(encoding="utf-8")) == __version__


def test_the_part_of_the_changelog(tmp_path: Path) -> None:
    path = tmp_path / "CHANGELOG.md"
    path.write_text(CHANGELOG, encoding="utf-8")
    part = release.changes("0.1.0", path, True)
    assert part.startswith("### Added") and part.endswith("(https://example.com).")
    assert release.changes("0.0.9", path, True) == "- Old."
    assert release.changes("0.3.0.dev0", path, True) == "- Next."
    for version in ("0.3.0", "0.2.0"):  # no part, and a part without a date
        with pytest.raises(release.ReleaseError):
            release.changes(version, path, False)


def test_no_changelog_is_an_error_only_if_it_is_required(tmp_path: Path) -> None:
    assert release.changes("0.1.0", tmp_path / "no.md", False) == ""
    with pytest.raises(release.ReleaseError):
        release.changes("0.1.0", tmp_path / "no.md", True)


def test_the_text_of_the_release() -> None:
    part = release.changelog_part(CHANGELOG, "0.1.0")
    text = release.release_text("0.1.0", "c" * 40, "https://github.com/o/r", part)
    blob = f"https://github.com/o/r/blob/{'c' * 40}"
    assert f"[the README]({blob}/software/host/README.md)" in text
    assert f"[the link]({blob}/software/docs/controller-link.md)" in text
    assert "[web](https://example.com)" in text
    assert "--require-hashes -r flopshot-0.1.0-requirements.txt" in text
    assert "--no-deps flopshot-0.1.0-py3-none-any.whl" in text
    assert "{" not in text


def test_the_work_folder_is_empty_and_out_of_the_checkout(tmp_path: Path) -> None:
    assert smoke.prepare_work(tmp_path / "new").is_dir()
    (tmp_path / "file").write_text("x", encoding="utf-8")
    for folder in (tmp_path, smoke.CHECKOUT / "software" / "smoke-work"):
        with pytest.raises(smoke.SmokeError):
            smoke.prepare_work(folder)
    assert not (smoke.CHECKOUT / "software" / "smoke-work").exists()


def test_the_session_must_have_a_record(tmp_path: Path) -> None:
    with pytest.raises(smoke.SmokeError):
        smoke.check_session(tmp_path)
    session = tmp_path / "session"
    (session / "records" / "0001_shot").mkdir(parents=True)
    (session / "session.json").write_text("{}", encoding="utf-8")
    with pytest.raises(smoke.SmokeError):
        smoke.check_session(tmp_path)
    shot = session / "records" / "0001_shot" / "shot.json"
    shot.write_text(json.dumps({"app": {"commit": "abc"}}), encoding="utf-8")
    assert smoke.check_session(tmp_path) == (1, ["abc"])


def test_the_commit_of_the_wheel_and_of_the_records(tmp_path: Path) -> None:
    good, other = "a" * 40, "b" * 40
    smoke.check_commit(tmp_path, [None], good, False)  # a notice
    with pytest.raises(smoke.SmokeError):
        smoke.check_commit(tmp_path, [good], good, True)  # no file in the wheel
    (tmp_path / smoke.COMMIT_FILE).write_text(good + "\n", encoding="utf-8")
    smoke.check_commit(tmp_path, [good, good], good, True)
    for commits in ([None], [good, other]):
        with pytest.raises(smoke.SmokeError):
            smoke.check_commit(tmp_path, commits, good, True)


def test_a_missing_wheel_is_an_error(tmp_path: Path) -> None:
    args = argparse.Namespace(wheel=tmp_path / "a.whl", requirements=tmp_path / "r.txt")
    with pytest.raises(smoke.SmokeError):
        smoke.smoke(args)
