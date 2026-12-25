"""The git commit of the app (``flopshot.buildinfo``) and its way into the files of a session.

No test uses the state of the real work tree: each repository is a temporary one, and the tests
of the records put a known commit in the cache.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from flopshot import __version__, buildinfo
from flopshot.storage.model import AppInfo
from flopshot.storage.session import Session

COMMIT = "0123456789abcdef0123456789abcdef01234567"
OTHER = "f" * 40


def git(folder: Path, *args: str) -> str:
    """Git in a temporary repository, without the variables of a git hook."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    options = ["-c", "user.name=alex", "-c", "user.email=", "-c", "commit.gpgsign=false"]
    result = subprocess.run(
        ["git", *options, *args], cwd=folder, env=env, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """A package in a sub-folder of a clean git repository with one commit."""
    folder = tmp_path / "repo" / "src" / "pack"
    folder.mkdir(parents=True)
    (folder / "__init__.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "repo" / "other.txt").write_text("text\n", encoding="utf-8")
    git(tmp_path / "repo", "init", "-q")
    git(tmp_path / "repo", "add", ".")
    git(tmp_path / "repo", "commit", "-q", "-m", "first")
    return folder


@pytest.fixture
def empty_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(buildinfo, "_known", False)
    monkeypatch.setattr(buildinfo, "_commit", None)


@pytest.fixture
def known_commit(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(buildinfo, "_known", True)
    monkeypatch.setattr(buildinfo, "_commit", COMMIT)
    return COMMIT


# ------------------------------------------------------------ git


def test_a_clean_work_tree_gives_the_full_commit(package: Path) -> None:
    head = git(package, "rev-parse", "HEAD")
    assert len(head) == 40
    # An untracked file is not a change of the code of the commit.
    (package / "new.txt").write_text("new\n", encoding="utf-8")
    assert buildinfo.find_commit(package) == head


@pytest.mark.parametrize("name", ["src/pack/__init__.py", "other.txt"])
@pytest.mark.parametrize("staged", [False, True])
def test_a_changed_tracked_file_gives_dirty(package: Path, name: str, staged: bool) -> None:
    head = git(package, "rev-parse", "HEAD")
    repo = package.parents[1]
    (repo / name).write_text("a longer text than before\n", encoding="utf-8")
    if staged:
        git(repo, "add", name)
    assert buildinfo.find_commit(package) == head + "-dirty"


def test_the_git_variables_of_a_hook_have_no_effect(
    package: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "not-there"))
    assert buildinfo.find_commit(package) == git(package, "rev-parse", "HEAD")


def test_a_package_that_git_does_not_track_has_no_commit(package: Path) -> None:
    """A package installed in ``.venv`` of a repository: the commit is not its commit."""
    installed = package.parents[1] / ".venv" / "pack"
    installed.mkdir(parents=True)
    (installed / "__init__.py").write_text("", encoding="utf-8")
    assert buildinfo.find_commit(installed) is None


def test_a_folder_out_of_a_repository_has_no_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    (tmp_path / "__init__.py").write_text("", encoding="utf-8")
    assert buildinfo.find_commit(tmp_path) is None


def test_a_repository_without_a_commit_gives_none(tmp_path: Path) -> None:
    (tmp_path / "__init__.py").write_text("", encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    assert buildinfo.find_commit(tmp_path) is None


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("git"),
        PermissionError("git"),
        subprocess.TimeoutExpired("git", 5),
        RuntimeError("not expected"),
    ],
)
def test_no_git_or_a_blocked_git_gives_none(
    package: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(buildinfo.subprocess, "run", fail)
    assert buildinfo.find_commit(package) is None


def test_the_time_limit_is_for_all_the_commands_together(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [100.0]
    limits: list[float] = []

    def slow(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        limits.append(float(kwargs["timeout"]))  # type: ignore[arg-type]
        clock[0] += 2.0
        return subprocess.CompletedProcess(args, 0, COMMIT + "\n", "")

    monkeypatch.setattr(buildinfo.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(buildinfo.subprocess, "run", slow)
    buildinfo.commit_from_git(package, 5.0)
    assert limits == [5.0, 3.0, 1.0]


# ------------------------------------------------------------ the file of the build


@pytest.mark.parametrize("text", [OTHER, OTHER + "\n", OTHER + "-dirty\r\n"])
def test_the_file_of_the_build_comes_before_git(package: Path, text: str) -> None:
    (package / "_build_commit.txt").write_bytes(text.encode())
    assert buildinfo.find_commit(package) == text.strip()


@pytest.mark.parametrize("data", [b"", b"unknown\n", b"abc1234\n", b"\xff\xfe\x00", b"F" * 40])
def test_a_bad_file_of_the_build_is_not_used(package: Path, data: bytes) -> None:
    (package / "_build_commit.txt").write_bytes(data)
    assert buildinfo.commit_from_file(package / "_build_commit.txt") is None
    assert buildinfo.find_commit(package) == git(package, "rev-parse", "HEAD")


# ------------------------------------------------------------ the cache


@pytest.mark.parametrize("value", [COMMIT, None])
def test_the_commit_is_found_one_time_for_each_process(
    empty_cache: None, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    calls: list[Path] = []

    def find(package: Path) -> str | None:
        calls.append(package)
        time.sleep(0.05)  # the other threads come while the first one searches
        return value

    monkeypatch.setattr(buildinfo, "find_commit", find)
    results: list[str | None] = []
    threads = [
        threading.Thread(target=lambda: results.append(buildinfo.git_commit())) for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert results == [value] * 4
    assert buildinfo.git_commit() == value
    assert calls == [Path(buildinfo.__file__).resolve().parent]


# ------------------------------------------------------------ the files of a session


def test_app_info_uses_the_commit(known_commit: str) -> None:
    assert AppInfo.current() == AppInfo(__version__, known_commit)
    assert AppInfo.current(OTHER) == AppInfo(__version__, OTHER)


def test_a_new_session_has_the_commit(tmp_path: Path, known_commit: str) -> None:
    session = Session.create(tmp_path, "commit")
    session.close()
    data = json.loads((session.folder / "session.json").read_text(encoding="utf-8"))
    assert data["app"] == {"version": __version__, "commit": known_commit}


def test_the_records_of_the_app_have_the_commit(
    tmp_path: Path, known_commit: str, keys_of_a_missed_shot: Callable[[], object]
) -> None:
    """The complete app with the simulated controller: session.json, shot.json, missed.json."""
    from flopshot.runner import cli

    args = ["--sim", "--every", "0.4", "--seconds", "4", "--data-root", str(tmp_path)]
    assert cli.main(args, keys=keys_of_a_missed_shot()) == 0
    for name in ("session.json", "records/*/shot.json", "records/*/missed.json"):
        files = list(tmp_path.glob(f"*/{name}"))
        assert files, name
        for file in files:
            app = json.loads(file.read_text(encoding="utf-8"))["app"]
            assert app == {"version": __version__, "commit": known_commit}, file.name


@pytest.fixture
def keys_of_a_missed_shot() -> Callable[[], object]:
    class Keys:
        """The key ``m`` (a missed shot) after 1 s, then no key."""

        def __init__(self) -> None:
            self.at: float | None = time.monotonic() + 1.0

        def get(self, timeout: float) -> str | None:
            time.sleep(timeout)
            if self.at is not None and time.monotonic() >= self.at:
                self.at = None
                return "m"
            return None

    return Keys
