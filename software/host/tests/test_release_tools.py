"""Tests of tools/release.py (the version check and the text of a release, issue #430) and of the
checks of tools/wheel_smoke.py that need no installation."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import time
import zipfile
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from flopshot import __version__, native
from flopshot.cameras import capture_lib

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


@pytest.mark.parametrize(
    ("date", "good"),
    [("2028-02-29", True), ("2027-02-29", False), ("2027-13-45", False), ("2027-1-5", False)],
)
def test_the_date_of_a_release_is_a_date_of_the_calendar(
    tmp_path: Path, date: str, good: bool
) -> None:
    path = tmp_path / "CHANGELOG.md"
    path.write_text(CHANGELOG.replace("2026-12-31", date), encoding="utf-8")
    if good:
        assert release.changes("0.1.0", path, True).startswith("### Added")
    else:
        with pytest.raises(release.ReleaseError):
            release.changes("0.1.0", path, True)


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
    assert "--no-deps flopshot-0.1.0-py3-none-win_amd64.whl" in text
    assert "`flopshot-0.1.0-py3-none-any.whl`" in text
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


def test_the_kernels_that_the_installed_app_uses() -> None:
    assert native.FILE_NAME in smoke.LIBRARY_FILES
    compiled = f"Python\n{smoke.KERNELS_LINE}compiled library {native.FILE_NAME}, AVX2\n"
    # An installed app has no crate, thus it does not look in the store of the user.
    installed = native.load(Path("no-library"), Path("no-crate"))
    numpy = f"{smoke.KERNELS_LINE}{installed.text}"
    smoke.check_kernels(compiled, "compiled")
    smoke.check_kernels(numpy, "numpy")
    for text, expected in ((compiled, "numpy"), (numpy, "compiled"), ("Python", "numpy")):
        with pytest.raises(smoke.SmokeError):
            smoke.check_kernels(text, expected)


def test_the_reader_that_the_installed_app_has() -> None:
    assert capture_lib.FILE_NAME in smoke.LIBRARY_FILES
    library = SimpleNamespace(flopshot_capture_sources=lambda *_: 0)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(capture_lib.sys, "platform", "win32")
        patch.delenv(capture_lib.VARIABLE, raising=False)
        # An installed app has no crate.
        none = capture_lib.load(Path("no-library"), Path("no-crate")).text
        patch.setattr(capture_lib, "_load_library", lambda path: library)
        compiled = capture_lib.load(Path(__file__), Path("no-crate")).text
    smoke.check_reader(f"Python\n{smoke.READER_LINE}{compiled}\n", "compiled")
    smoke.check_reader(f"{smoke.READER_LINE}{none}", "none")
    for text, expected in ((compiled, "none"), (none, "compiled")):
        with pytest.raises(smoke.SmokeError):
            smoke.check_reader(smoke.READER_LINE + text, expected)
    with pytest.raises(smoke.SmokeError):
        smoke.check_reader("Python", "none")


#: Runs before the comparison of the kernels: an object in the place of the library. The kernel of
#: the lens gives the result of NumPy with the change ``CHANGE``.
FAKE_KERNELS = """
import numpy as np
from flopshot import native
from flopshot.analysis import geometry
from flopshot.analysis.calibration import CameraModel
native.load = lambda: native.Status(object(), "a fake library")
def undistort(dist, xd, yd, iterations):
    if native._STATE.status.library is None:
        return None
    model = CameraModel(1.0, 1.0, 0.0, 0.0, dist, 1, 1)
    watched, native.undistort = native.undistort, lambda *args: None
    x, y = geometry.undistort(model, xd, yd)
    native.undistort = watched
    CHANGE
    return x, y
native.undistort = undistort
native.shade_pixels = lambda *args: None
native.dim_minimise = native.dim_circle = lambda *args: None
"""


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ("y[7] = np.nextafter(y[7], 1.0)", "undistort does not give the bits of NumPy"),
        ("return None", "uses NumPy and not the compiled kernel undistort"),
        # The lens is correct: then the light, which has no kernel here, is the fault.
        ("pass", "uses NumPy and not the compiled kernel shade_pixels"),
    ],
)
def test_the_comparison_of_the_kernels_finds_a_fault(
    tmp_path: Path, change: str, error: str
) -> None:
    """``test_native.py`` has the tests with the library."""
    code = FAKE_KERNELS.replace("CHANGE", change) + smoke.COMPARE_KERNELS
    with pytest.raises(smoke.SmokeError, match=error):
        smoke.run([sys.executable, "-c", code], cwd=tmp_path, env=dict(os.environ), limit_s=120)


def test_the_comparison_of_the_kernels_needs_the_library(tmp_path: Path) -> None:
    env = {**os.environ, native.VARIABLE: "0"}
    command = [sys.executable, "-c", smoke.COMPARE_KERNELS]
    with pytest.raises(smoke.SmokeError, match="has no compiled kernels: NumPy"):
        smoke.run(command, cwd=tmp_path, env=env, limit_s=120)


def test_a_missing_wheel_is_an_error(tmp_path: Path) -> None:
    args = argparse.Namespace(wheel=tmp_path / "a.whl", requirements=tmp_path / "r.txt")
    with pytest.raises(smoke.SmokeError):
        smoke.smoke(args)


SOURCE = TOOLS.parent / "src" / "flopshot"
#: Files that no other step of the check needs: data files, and modules that a function imports.
NOT_LOADED = (
    ("synth/sets/manifest.json",),
    ("analysis/patterns/dot-pattern-a1.json", "synth/objects/dot-pattern-a1.json"),
    ("calibration/capture.py",),
    ("vlm/claude_api.py",),
)


def _wheel(path: Path, files: set[str]) -> Path:
    """A file with the names of a wheel (the comparison reads only the names)."""
    with zipfile.ZipFile(path, "w") as archive:
        for name in sorted(files):
            archive.writestr(name, "")
        archive.writestr("flopshot-0.1.0.dist-info/RECORD", "")
    return path


def test_the_wheel_has_the_files_that_git_tracks(tmp_path: Path) -> None:
    files = smoke.tracked_files(SOURCE)
    assert "flopshot/__init__.py" in files
    commit = {f"flopshot/{smoke.COMMIT_FILE}"}
    library = {f"flopshot/{smoke.LIBRARY_FILES[0]}"}
    for good in (files, files | commit, files | commit | library):
        assert smoke.check_files(_wheel(tmp_path / "good.whl", good), SOURCE) == len(files)
    for names in NOT_LOADED:
        gone = {f"flopshot/{name}" for name in names}
        assert gone <= files
        with pytest.raises(smoke.SmokeError, match="not in the wheel") as caught:
            smoke.check_files(_wheel(tmp_path / "missing.whl", (files | commit) - gone), SOURCE)
        assert all(name in str(caught.value) for name in gone)
    with pytest.raises(smoke.SmokeError, match="does not track: flopshot/notes.txt$"):
        smoke.check_files(_wheel(tmp_path / "extra.whl", files | {"flopshot/notes.txt"}), SOURCE)


def test_a_source_folder_without_git_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "flopshot").mkdir()
    with pytest.raises(smoke.SmokeError, match="git gives no files"):
        smoke.tracked_files(tmp_path / "flopshot")


def _import_all(folder: Path) -> str:
    env = {**os.environ, "PYTHONPATH": str(folder), "QT_QPA_PLATFORM": "offscreen"}
    command = [sys.executable, "-c", smoke.IMPORT_ALL]
    return smoke.run(command, cwd=folder, env=env, limit_s=120)


def test_the_check_imports_each_module(tmp_path: Path) -> None:
    """With a small package in place of the app. The app itself: the workflow of the wheel."""
    files = {
        "__init__.py": "",
        "__main__.py": "if __name__ == '__main__':\n    raise SystemExit(3)\n",
        "cameras/__init__.py": "def prepare_environment():\n    pass\n",
        "vlm/__init__.py": "",
        "vlm/api.py": "def call():\n    import a_package_that_is_not_there\n",
        "no_init/module.py": "",
    }
    for name, text in files.items():
        path = tmp_path / "flopshot" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert "import  6 of 6 modules" in _import_all(tmp_path)
    (tmp_path / "flopshot" / "first.py").write_text("import flopshot.gone\n", encoding="utf-8")
    (tmp_path / "flopshot" / "no_init" / "second.py").write_text("exit(0)\n", encoding="utf-8")
    with pytest.raises(smoke.SmokeError) as caught:
        _import_all(tmp_path)
    text = str(caught.value)
    assert "flopshot.first fails: ModuleNotFoundError: No module named 'flopshot.gone'" in text
    assert "flopshot.no_init.second fails: SystemExit" in text
    assert "import  6 of 8 modules" in text


def test_the_time_limit_stops_the_child_that_holds_the_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(smoke, "STOP_LIMIT_S", 30)
    alive = tmp_path / "alive"
    child = (
        "import time\nfor _ in range(1200):\n"
        f"    open({str(alive)!r}, 'a').write('x')\n    time.sleep(0.1)\n"
    )
    code = (
        "import subprocess, sys\nprint('before', flush=True)\n"
        f"subprocess.run([sys.executable, '-c', {child!r}])\n"
    )
    start = time.monotonic()
    with pytest.raises(smoke.SmokeError, match="no end after 4 s(.|\n)*before"):
        smoke.run([sys.executable, "-c", code], cwd=tmp_path, env=dict(os.environ), limit_s=4)
    assert time.monotonic() - start < 30  # the output ended because the child ended
    size = alive.stat().st_size
    time.sleep(0.5)
    assert alive.stat().st_size == size
