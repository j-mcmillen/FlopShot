"""The git commit of the app (``flopshot.buildinfo``) and its way into the files of a session.

No test uses the state of the real work tree: each repository is a temporary one, and the tests
of the records put a known commit in the cache.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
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
    """Git in a temporary repository, without the variables of a git hook and without the
    configuration of the user and of the computer (for example a hook of ``core.hooksPath``)."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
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
    monkeypatch.setattr(buildinfo, "_search", None)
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


def test_git_does_not_write_in_the_repository(package: Path) -> None:
    """After a changed file time, a normal ``git status`` writes the index again."""
    os.utime(package / "__init__.py", (1_000_000_000, 1_000_000_000))
    index = package.parents[1] / ".git" / "index"
    before = (index.read_bytes(), index.stat().st_mtime_ns)
    assert buildinfo.find_commit(package) == git(package, "rev-parse", "HEAD")
    assert (index.read_bytes(), index.stat().st_mtime_ns) == before


# ------------------------------------------------------------ git with an error


def fake_git(
    folder: Path, monkeypatch: pytest.MonkeyPatch, status: str, before: str = "pass"
) -> None:
    """A git program that answers the first two commands and runs the code ``status`` for
    ``status``. ``before`` runs for each command. On POSIX it is the program ``git`` in ``PATH``;
    Windows does not start a script by its name, thus the test gives the command there."""
    code = f"""import os, subprocess, sys, time
{before}
if "rev-parse" in sys.argv:
    print("{COMMIT}")
if "status" in sys.argv:
    {status}
"""
    folder.mkdir()
    if os.name == "nt":
        (folder / "git.py").write_text(code, encoding="utf-8")
        monkeypatch.setattr(buildinfo, "_GIT", (sys.executable, str(folder / "git.py")))
    else:
        (folder / "git").write_text(f"#!{sys.executable}\n{code}", encoding="utf-8")
        (folder / "git").chmod(0o755)
        monkeypatch.setenv("PATH", str(folder), prepend=os.pathsep)


def test_the_fake_git_is_used(
    package: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_git(tmp_path / "bin", monkeypatch, "pass")
    assert buildinfo.find_commit(package, 60) == COMMIT


def test_a_blocked_git_with_a_child_process_does_not_block_the_app(
    package: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The child keeps the output open and lives longer than the limit. It must stop too."""
    alive = tmp_path / "alive"
    child = tmp_path / "child.py"
    child.write_text(
        "import sys, time\n"
        "for _ in range(1200):\n"
        "    with open(sys.argv[1], 'a') as f:\n"
        "        f.write('x')\n"
        "    time.sleep(0.05)\n",
        encoding="utf-8",
    )
    start_child = f"subprocess.run([sys.executable, {str(child)!r}, {str(alive)!r}])"
    fake_git(tmp_path / "bin", monkeypatch, start_child)
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    monkeypatch.setattr(buildinfo.tempfile, "tempdir", str(temporary))
    start = time.monotonic()
    found = buildinfo.search_commit(package, 5.0)
    assert time.monotonic() - start < 30  # the child lives for 60 s
    assert found.commit is None
    assert "time limit" in found.message and COMMIT in found.message
    assert alive.stat().st_size > 0
    time.sleep(0.5)
    size = alive.stat().st_size
    time.sleep(1.0)
    assert alive.stat().st_size == size
    assert list(temporary.iterdir()) == []


@pytest.mark.skipif(os.name == "nt", reason="the test above uses the real taskkill")
def test_the_windows_branch_returns_when_taskkill_is_blocked(
    package: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The branch for Windows on POSIX, with a ``taskkill`` that never ends. Only git stops."""
    fake_git(tmp_path / "bin", monkeypatch, "subprocess.run(['sleep', '60'])")
    (tmp_path / "bin" / "taskkill").write_text(
        f"#!/bin/sh\necho \"$@\" > '{tmp_path / 'arguments'}'\nexec sleep 60\n"
    )
    (tmp_path / "bin" / "taskkill").chmod(0o755)
    groups: list[int] = []
    real = subprocess.Popen

    def popen(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        process = real(*args, **kwargs)  # type: ignore[call-overload]
        groups.append(process.pid)
        return process

    monkeypatch.setattr(buildinfo, "_WINDOWS", True)
    monkeypatch.setattr(buildinfo.subprocess, "Popen", popen)
    start = time.monotonic()
    try:
        assert buildinfo.search_commit(package, 3.0).commit is None
        assert time.monotonic() - start < 30
    finally:
        os.killpg(groups[2], 9)  # the ``sleep`` of the third command, ``git status``
    if (tmp_path / "arguments").is_file():  # not on a computer that is too slow to start it
        text = (tmp_path / "arguments").read_text(encoding="utf-8")
        assert text.split() == ["/T", "/F", "/PID", str(groups[2])]


@pytest.mark.parametrize("error", [PermissionError("/home/alex/git"), RuntimeError("/home/alex")])
def test_a_git_that_does_not_start_gives_a_reason(
    package: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise error

    (package / "_build_commit.txt").write_text(OTHER, encoding="utf-8")
    monkeypatch.setattr(buildinfo.subprocess, "Popen", fail)
    found = buildinfo.search_commit(package)
    assert found.commit is None and found.level == logging.WARNING
    assert type(error).__name__ in found.message and "alex" not in found.message


def test_the_time_limit_is_for_all_the_commands_together(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [100.0]
    deadlines: list[float] = []

    def slow(folder: Path, deadline: float, *args: str) -> tuple[int, str, str]:
        deadlines.append(deadline)
        clock[0] += 2.0
        return 0, COMMIT + "\n", ""

    monkeypatch.setattr(buildinfo.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(buildinfo, "_git", slow)
    buildinfo.search_commit(package, 5.0)
    assert deadlines == [105.0] * 3


def test_a_failed_status_gives_none_and_the_message_has_the_head(
    package: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also with a file of the build: git tracks the package, so the file is possibly old."""
    (package / "_build_commit.txt").write_text(OTHER, encoding="utf-8")
    fake_git(tmp_path / "bin", monkeypatch, "sys.exit('fatal: /home/alex/repo: a fault')")
    found = buildinfo.search_commit(package, 60)
    assert found.commit is None and found.level == logging.WARNING
    assert "git status ended with the code 1" in found.message and COMMIT in found.message
    assert "alex" not in found.message


def test_a_repository_of_a_different_user_gives_none_and_the_reason(
    package: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (package / "_build_commit.txt").write_text(OTHER, encoding="utf-8")
    refuse = """sys.stderr.write("fatal: detected dubious ownership in '/home/alex'")
sys.exit(128)"""
    fake_git(tmp_path / "bin", monkeypatch, "pass", before=refuse)
    found = buildinfo.search_commit(package, 60)
    assert found.commit is None and found.level == logging.WARNING
    assert "code 128" in found.message and "safe.directory" in found.message
    assert "alex" not in found.message


def test_a_damaged_repository_gives_none_and_not_the_file(package: Path) -> None:
    (package / "_build_commit.txt").write_text(OTHER, encoding="utf-8")
    (package.parents[1] / ".git" / "HEAD").unlink()
    found = buildinfo.search_commit(package)
    assert found.commit is None and "code 128" in found.message


# ------------------------------------------------------------ the file of the build


def no_git_program(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(buildinfo, "_GIT", ("git-that-is-not-there",))


def test_git_comes_before_an_old_file_in_the_source_tree(package: Path) -> None:
    (package / "_build_commit.txt").write_text(OTHER, encoding="utf-8")
    assert buildinfo.find_commit(package) == git(package, "rev-parse", "HEAD")


@pytest.mark.parametrize("text", [OTHER, OTHER + "\n", OTHER + "-dirty\r\n"])
def test_a_wheel_out_of_a_repository_uses_the_file_and_starts_no_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    def fail(*args: object) -> None:
        raise AssertionError("git was started")

    monkeypatch.setattr(buildinfo, "_git", fail)
    (tmp_path / "_build_commit.txt").write_bytes(text.encode())
    assert buildinfo.search_commit(tmp_path) == buildinfo.Found(text.strip())


def test_a_wheel_in_a_folder_of_a_repository_uses_the_file(package: Path) -> None:
    installed = package.parents[1] / ".venv" / "pack"
    installed.mkdir(parents=True)
    (installed / "__init__.py").write_text("", encoding="utf-8")
    found = buildinfo.search_commit(installed)
    assert found.commit is None and "does not track" in found.message
    (installed / "_build_commit.txt").write_text(OTHER, encoding="utf-8")
    assert buildinfo.search_commit(installed) == buildinfo.Found(OTHER)


def test_without_a_git_program_the_file_is_used(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    no_git_program(monkeypatch)
    found = buildinfo.search_commit(package)
    assert found.commit is None and "no git program" in found.message
    (package / "_build_commit.txt").write_text(OTHER, encoding="utf-8")
    assert buildinfo.search_commit(package) == buildinfo.Found(OTHER)


@pytest.mark.parametrize("data", [b"", b"unknown\n", b"abc1234\n", b"\xff\xfe\x00", b"F" * 40])
def test_a_bad_file_of_the_build_is_not_used(tmp_path: Path, data: bytes) -> None:
    (tmp_path / "_build_commit.txt").write_bytes(data)
    found = buildinfo.search_commit(tmp_path)
    assert found.commit is None and found.level == logging.WARNING
    assert "_build_commit.txt" in found.message and str(tmp_path) not in found.message


def test_a_source_package_without_git_and_without_a_file_is_not_an_error(tmp_path: Path) -> None:
    found = buildinfo.search_commit(tmp_path)
    assert found.commit is None and found.level == logging.INFO


# ------------------------------------------------------------ the cache


@pytest.mark.parametrize("value", [COMMIT, None])
def test_the_commit_is_found_one_time_for_each_process(
    empty_cache: None, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    calls: list[Path] = []

    def find(package: Path) -> buildinfo.Found:
        calls.append(package)
        time.sleep(0.05)  # the other threads come while the first one searches
        return buildinfo.Found(value)

    monkeypatch.setattr(buildinfo, "search_commit", find)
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


def test_the_commit_is_the_commit_of_the_start(
    empty_cache: None, package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(buildinfo, "__file__", str(package / "__init__.py"))
    head = git(package, "rev-parse", "HEAD")
    buildinfo.start_commit_search()
    assert buildinfo._search is not None and buildinfo._search.done.wait(30)
    git(package, "commit", "-q", "--allow-empty", "-m", "second")
    (package / "__init__.py").write_text("x = 2222\n", encoding="utf-8")
    buildinfo.start_commit_search()
    assert buildinfo.git_commit() == head != git(package, "rev-parse", "HEAD")


def test_the_start_does_not_wait_and_the_first_call_waits_for_the_result(
    empty_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready = threading.Event()

    def find(package: Path) -> buildinfo.Found:
        ready.wait(30)
        return buildinfo.Found(COMMIT)

    monkeypatch.setattr(buildinfo, "search_commit", find)
    monkeypatch.setattr(buildinfo, "GIT_TIMEOUT_S", 30.0)
    buildinfo.start_commit_search()  # it returns, although the search cannot end
    threading.Timer(0.2, ready.set).start()
    assert buildinfo.git_commit() == COMMIT


def test_a_search_that_does_not_end_gives_none_for_the_whole_process(
    empty_cache: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    ready = threading.Event()

    def find(package: Path) -> buildinfo.Found:
        ready.wait(60)
        return buildinfo.Found(COMMIT)

    monkeypatch.setattr(buildinfo, "search_commit", find)
    monkeypatch.setattr(buildinfo, "GIT_TIMEOUT_S", 0.1)
    monkeypatch.setattr(buildinfo, "STOP_TIMEOUT_S", 0.1)
    assert buildinfo.git_commit() is None
    ready.set()
    assert buildinfo._search is not None and buildinfo._search.done.wait(30)
    assert buildinfo.git_commit() is None  # all the records of a process have the same value
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_the_reason_is_one_time_in_the_log(
    empty_cache: None,
    package: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    (package.parents[1] / ".git" / "HEAD").unlink()
    monkeypatch.setattr(buildinfo, "__file__", str(package / "__init__.py"))
    caplog.set_level(logging.DEBUG)
    assert [buildinfo.git_commit() for _ in range(3)] == [None] * 3
    (record,) = caplog.records
    assert record.levelname == "WARNING" and "code 128" in record.getMessage()
    assert str(package.parents[1]) not in caplog.text


@pytest.mark.parametrize("program", ["flopshot", "flopshot-record"])
def test_a_program_starts_the_search_after_it_read_its_options(
    monkeypatch: pytest.MonkeyPatch, program: str
) -> None:
    from flopshot import __main__ as window
    from flopshot.runner import cli

    class Started(Exception):
        pass

    def start() -> None:
        raise Started

    monkeypatch.setattr(buildinfo, "start_commit_search", start)
    main = window.main if program == "flopshot" else cli.main
    with pytest.raises(SystemExit):
        main(["--help"])
    with pytest.raises(Started):
        main(["--sim"])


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
