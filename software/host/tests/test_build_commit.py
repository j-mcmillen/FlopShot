"""The build hook ``hatch_build.py`` writes the git commit into the built package (#430), and puts
the compiled libraries into the wheel (#572, #603).

The tests build a very small project with the real ``pyproject.toml`` and the real hook, in a git
repository of their own. One test builds the wheel of the app itself."""

from __future__ import annotations

import ctypes
import os
import runpy
import shutil
import subprocess
import sysconfig
import tarfile
import zipfile
from pathlib import Path

import pytest

HOST = Path(__file__).resolve().parents[1]
IN_WHEEL = "flopshot/_build_commit.txt"
LIBRARIES = runpy.run_path(str(HOST / "native" / "build_library.py"))["LIBRARIES"]
SOURCES = runpy.run_path(str(HOST / "src" / "flopshot" / "native_sources.py"))
UV = os.environ.get("UV") or shutil.which("uv")

pytestmark = pytest.mark.skipif(
    UV is None or shutil.which("git") is None, reason="the build needs uv and git"
)


def _run(folder: Path, *args: str, **variables: str) -> subprocess.CompletedProcess[str]:
    drop = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "FLOPSHOT_BUILD_COMMIT")
    drop += ("FLOPSHOT_BUILD_NATIVE",)
    env = {k: v for k, v in os.environ.items() if k not in drop} | variables
    return subprocess.run(
        args, cwd=folder, env=env, capture_output=True, encoding="utf-8", errors="replace"
    )


def _git(folder: Path, *args: str) -> str:
    who = ("-c", "user.name=test", "-c", "user.email=test@invalid", "-c", "commit.gpgsign=false")
    done = _run(folder, "git", *who, *args)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _build(project: Path, out: Path, *options: str, **variables: str) -> str | None:
    """Builds, and gives the text of the commit file in the wheel, or None (no file)."""
    assert UV is not None
    done = _run(project, UV, "build", "--out-dir", str(out), *options, **variables)
    assert done.returncode == 0, done.stderr
    (wheel,) = out.glob("*.whl")
    with zipfile.ZipFile(wheel) as z:
        assert z.namelist().count(IN_WHEEL) <= 1
        return z.read(IN_WHEEL).decode() if IN_WHEEL in z.namelist() else None


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """The small project in its own repository, with one commit."""
    root = tmp_path / "project"
    package = root / "src" / "flopshot"
    package.mkdir(parents=True)
    for name in ("pyproject.toml", "hatch_build.py", "README.md"):
        shutil.copyfile(HOST / name, root / name)
    shutil.copyfile(HOST / "src" / "flopshot" / "__init__.py", package / "__init__.py")
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "first")
    return root


def test_the_sdist_and_its_wheel_have_the_commit(project: Path, tmp_path: Path) -> None:
    """``uv build`` makes the wheel from the sdist, which has no git. An old file in the source
    tree does not go into the package, and the build does not change the source tree."""
    old = project / "src" / IN_WHEEL
    old.write_text("0" * 40 + "\n", encoding="utf-8")
    head = _git(project, "rev-parse", "HEAD")
    out = tmp_path / "out"
    assert _build(project, out) == head + "\n"
    (sdist,) = out.glob("*.tar.gz")
    with tarfile.open(sdist) as t:
        (name,) = [n for n in t.getnames() if n.endswith("_build_commit.txt")]
        file = t.extractfile(name)
        assert file is not None and file.read().decode() == head + "\n"
    assert old.read_text(encoding="utf-8") == "0" * 40 + "\n"
    assert _git(project, "status", "--porcelain", "src") == f"?? src/{IN_WHEEL}"


def test_a_changed_tracked_file_gives_dirty(project: Path, tmp_path: Path) -> None:
    with (project / "README.md").open("a", encoding="utf-8") as f:
        f.write("changed\n")
    head = _git(project, "rev-parse", "HEAD")
    assert _build(project, tmp_path / "out", "--wheel") == head + "-dirty\n"


def test_the_environment_variable_wins(project: Path, tmp_path: Path) -> None:
    commit = "0123456789abcdef0123456789abcdef01234567"
    out = tmp_path / "out"
    assert _build(project, out, "--wheel", FLOPSHOT_BUILD_COMMIT=commit) == commit + "\n"
    assert UV is not None
    done = _run(project, UV, "build", "--wheel", FLOPSHOT_BUILD_COMMIT="main")
    assert done.returncode != 0
    assert "FLOPSHOT_BUILD_COMMIT is not a full git commit" in done.stderr


def test_a_project_that_git_does_not_track_has_no_commit(project: Path, tmp_path: Path) -> None:
    """A copy of the sources in another repository does not get the commit of that repository."""
    _git(project, "rm", "-q", "--cached", "hatch_build.py")
    _git(project, "commit", "-q", "-m", "second")
    assert _build(project, tmp_path / "out", "--wheel") is None


def test_an_editable_installation_gets_no_file(project: Path, tmp_path: Path) -> None:
    """The code of an editable installation changes later: a file would give an old commit."""
    assert UV is not None
    target = tmp_path / "site"
    done = _run(
        project, UV, "pip", "install", "--no-deps", "--target", str(target), "--editable", "."
    )
    assert done.returncode == 0, done.stderr
    assert list(target.glob("flopshot-*.dist-info"))
    assert not list(target.rglob("_build_commit.txt"))
    assert not list(project.rglob("_build_commit.txt"))


def test_the_wheel_of_the_app_has_the_commit(tmp_path: Path) -> None:
    head = _run(HOST, "git", "rev-parse", "HEAD")
    if head.returncode != 0:
        pytest.skip("the app is not in a git work tree")
    # Without the compiled libraries: the tests below build them.
    text = _build(HOST, tmp_path / "out", "--wheel", FLOPSHOT_BUILD_NATIVE="off")
    assert (
        text is not None and text.removesuffix("\n").removesuffix("-dirty") == head.stdout.strip()
    )


# ----------------------------------------------------------------------- the compiled libraries


def _add_crate(project: Path) -> None:
    ignore = shutil.ignore_patterns("target", "__pycache__")
    shutil.copytree(HOST / "native", project / "native", ignore=ignore)
    shutil.copy(HOST / "src" / "flopshot" / "native_sources.py", project / "src" / "flopshot")
    _git(project, "add", ".")
    _git(project, "commit", "-q", "-m", "the crate")


def _wheel(project: Path, out: Path, mode: str) -> tuple[str, list[str]]:
    """The tag of the wheel, and the names of the libraries in it."""
    _build(project, out, FLOPSHOT_BUILD_NATIVE=mode)  # the wheel comes from the sdist
    (wheel,) = out.glob("*.whl")
    with zipfile.ZipFile(wheel) as z:
        libraries = [n for n in z.namelist() if n.startswith("flopshot/_flopshot_")]
    return wheel.stem.split("-", 2)[2], libraries


@pytest.mark.skipif(shutil.which("cargo") is None, reason="the build of the libraries needs cargo")
def test_the_wheel_of_one_system_has_the_libraries(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = tmp_path / "store"
    monkeypatch.setenv("FLOPSHOT_NATIVE_STORE", str(store))
    _add_crate(project)
    old = [project / "src" / "flopshot" / each.file_name for each in LIBRARIES]
    for path in old:
        path.write_bytes(b"old")
    tag, libraries = _wheel(project, tmp_path / "out", "require")
    system = sysconfig.get_platform().replace("-", "_").replace(".", "_")
    assert tag == f"py3-none-{system}"
    assert sorted(libraries) == sorted(f"flopshot/{each.file_name}" for each in LIBRARIES)
    (wheel,) = (tmp_path / "out").glob("*.whl")
    with zipfile.ZipFile(wheel) as z:
        z.extractall(tmp_path, libraries)
    for each in LIBRARIES:
        built = ctypes.CDLL(str(tmp_path / "flopshot" / each.file_name))
        assert getattr(built, f"{each.prefix}_abi")() > 0
        # The wheel comes from the sdist: the library has the same hash as one from the checkout.
        text = ctypes.create_string_buffer(65)
        assert getattr(built, f"{each.prefix}_sources")(text, ctypes.c_size_t(64)) == 64
        assert text.value.decode() == SOURCES["sources_hash"](each.crate)
    # The build writes nothing to the store of the user and nothing to the source tree.
    assert not store.exists()
    assert all(path.read_bytes() == b"old" for path in old)
    status = _git(project, "status", "--porcelain", "src", "native").splitlines()
    assert sorted(status) == sorted(f"?? src/flopshot/{each.file_name}" for each in LIBRARIES)
    # No library, and not the old one.
    assert _wheel(project, tmp_path / "off", "off") == ("py3-none-any", [])


def test_a_wheel_without_the_libraries_is_for_each_system(project: Path, tmp_path: Path) -> None:
    """The build of each crate fails here, also without cargo. A fault does not hide the other."""
    _add_crate(project)
    for crate in (project / "native", project / "native" / "capture"):
        # Not ``lib.rs``: cargo would first compile the dependencies.
        (crate / "Cargo.toml").write_text("this is not TOML\n", encoding="utf-8")
    assert _wheel(project, tmp_path / "auto", "auto") == ("py3-none-any", [])
    assert UV is not None
    done = _run(project, UV, "build", "--wheel", FLOPSHOT_BUILD_NATIVE="require")
    assert done.returncode != 0 and "BuildError" in done.stderr
    assert all(f"does not have {each.title}" in done.stderr for each in LIBRARIES)
    done = _run(project, UV, "build", "--wheel", FLOPSHOT_BUILD_NATIVE="yes")
    assert done.returncode != 0 and "FLOPSHOT_BUILD_NATIVE is 'yes'" in done.stderr
