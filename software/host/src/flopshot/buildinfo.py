"""The git commit of the code that runs (no Qt; shot record format, the field ``app.commit``).

``git_commit()`` gives the full commit of 40 hexadecimal characters, with ``-dirty`` at the end
when tracked files of the work tree have changes that are not in the commit. The sources:

1. git, when git tracks the package (an editable installation from a clone). A file of source 2
   in the source tree is then not used: it can be old. If git tracks the package, or if git
   cannot tell it, and git does not give the commit, the result is None and not source 2;
2. the file ``_build_commit.txt`` in the package, when git does not track the package (a wheel
   installation, also in a folder of a repository) or when there is no git program. The build
   writes the file into the wheel; it is not in git;
3. none of them: None. A record without a commit is better than a record with a wrong commit.

The value is found one time for each process: a change of the work tree while the app runs does
not change the value. A program that records shots calls ``start_commit_search()`` at its start.
The search then runs in a daemon thread, so that it does not delay the start, and the value is
the commit of the start. ``git_commit()`` waits for the search, but not longer than the time limit
(``GIT_TIMEOUT_S``, plus ``STOP_TIMEOUT_S`` to stop a blocked git).

The functions never raise an exception. The first ``git_commit()`` writes at most one message to
the log (not the search itself: at the start of a program, the log is possibly not ready). The
messages contain no path and no text of git, because these can contain the name of the user.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

BUILD_COMMIT_FILE = "_build_commit.txt"
DIRTY = "-dirty"
GIT_TIMEOUT_S = 5.0
"""The time limit of all the git commands of one search together."""
STOP_TIMEOUT_S = 1.0
"""The time limit to stop a git command that is too slow, after ``GIT_TIMEOUT_S``."""

_COMMIT = re.compile(r"[0-9a-f]{40}(-dirty)?")
_GIT = ("git",)
_WINDOWS = os.name == "nt"
# These variables (git sets them for a hook) make git use a different repository.
_GIT_VARIABLES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX")


@dataclass(frozen=True)
class Found:
    """The result of a search: the commit or None, and the message for the log ("": none)."""

    commit: str | None
    message: str = ""
    level: int = logging.WARNING


class _Search:
    """One search in a daemon thread."""

    def __init__(self, package: Path) -> None:
        self.end = time.monotonic() + GIT_TIMEOUT_S + STOP_TIMEOUT_S
        self.done = threading.Event()
        self.found: Found | None = None
        threading.Thread(target=self._run, args=(package,), name="git-commit", daemon=True).start()

    def _run(self, package: Path) -> None:
        self.found = search_commit(package)
        self.done.set()

    def wait(self) -> Found:
        self.done.wait(max(0.0, self.end - time.monotonic()))
        return self.found or Found(None, "the search did not end within the time limit")


_lock = threading.Lock()
_search: _Search | None = None
_known = False
_commit: str | None = None


def start_commit_search() -> None:
    """Start the search for the commit and return immediately. More calls have no effect."""
    global _search
    try:
        with _lock:
            if _search is None and not _known:
                _search = _Search(Path(__file__).resolve().parent)
    except Exception as e:  # the program must start also when this fails
        log.debug("the search for the git commit did not start: %s", type(e).__name__)


def git_commit() -> str | None:
    """The commit of this code, or None when it is not known. The first call waits for it."""
    global _known, _commit
    start_commit_search()
    with _lock:
        if not _known:
            found = Found(None, "the search did not start") if _search is None else _search.wait()
            _commit = found.commit
            _known = True
            if found.message:
                log.log(found.level, "The git commit of the app is not known: %s", found.message)
        return _commit


def find_commit(package: Path, timeout: float = GIT_TIMEOUT_S) -> str | None:
    """The commit of the code in the folder ``package``, without the cache and the message."""
    return search_commit(package, timeout).commit


def search_commit(package: Path, timeout: float = GIT_TIMEOUT_S) -> Found:
    """The commit of the code in the folder ``package``, or the reason why it is not known."""
    try:
        return _search_commit(package, timeout)
    except Exception as e:  # the app must record the shots also when this fails
        return Found(None, f"error {type(e).__name__}")


def _search_commit(package: Path, timeout: float) -> Found:
    # Without ``.git`` in a folder above it, git cannot track the package: git is not started.
    if not any(os.path.lexists(folder / ".git") for folder in (package, *package.parents)):
        found = _commit_from_file(package / BUILD_COMMIT_FILE)
        return found or Found(None, "no git repository and no commit file", logging.INFO)
    try:
        found = _commit_from_git(package, time.monotonic() + timeout)
        reason = "git does not track the package, and there is no commit file"
    except _NoGitError:
        found = None
        reason = "there is a git repository, but no git program and no commit file"
    return found or _commit_from_file(package / BUILD_COMMIT_FILE) or Found(None, reason)


def _commit_from_file(path: Path) -> Found | None:
    """The commit in the file of the build. None: there is no file."""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as e:
        return Found(None, f"cannot read {path.name} ({type(e).__name__})")
    if not _COMMIT.fullmatch(text):
        return Found(None, f"{path.name} does not contain a git commit")
    return Found(text)


def _commit_from_git(package: Path, deadline: float) -> Found | None:
    """The commit of the work tree that contains ``package``. None: git does not track it.

    An untracked package is only installed in a folder of a repository (for example in ``.venv``),
    and the commit of that repository is not its commit.
    """
    head = ""
    try:
        code, _, error = _git(package, deadline, "ls-files", "--error-unmatch", "__init__.py")
        if code == 1:  # only this code tells that git read the repository and has no such file
            return None
        if code != 0:
            return Found(None, _git_error("ls-files", code, error))
        code, output, error = _git(package, deadline, "rev-parse", "HEAD")
        if code != 0:
            return Found(None, _git_error("rev-parse", code, error))
        head = output.strip()
        if not _COMMIT.fullmatch(head):
            head = ""
            return Found(None, "git rev-parse did not give a commit of 40 characters")
        code, changes, error = _git(package, deadline, "status", "--porcelain", "-uno")
        if code == 0:
            return Found(head + (DIRTY if changes.strip() else ""))
        reason = _git_error("status", code, error)
    except subprocess.TimeoutExpired:
        reason = "git did not answer within the time limit"
    except OSError as e:
        reason = f"git does not run ({type(e).__name__})"
    if head:  # without the answer of ``status``, the commit alone would possibly be wrong
        reason += f". HEAD is {head}, but it is not known if tracked files have changes"
    return Found(None, reason)


def _git_error(command: str, code: int, error: str) -> str:
    """The reason of an error of git, without the text of git (it can contain a folder path)."""
    reason = f"git {command} ended with the code {code}"
    if "dubious ownership" in error:
        reason += " (a different user owns the repository: git safe.directory)"
    return reason


class _NoGitError(Exception):
    """There is no git program."""


def _git(folder: Path, deadline: float, *args: str) -> tuple[int, str, str]:
    """The return code, the output and the error text of one git command in ``folder``.

    The output goes to temporary files and not to pipes: a child process of git that keeps a pipe
    open would block the reader after the time limit. The files have no name that stays: the
    system removes them when the last process closes them.
    """
    env = {k: v for k, v in os.environ.items() if k.upper() not in _GIT_VARIABLES}
    env["GIT_OPTIONAL_LOCKS"] = "0"  # ``git status`` does not write the index
    env["LC_ALL"] = "C"  # the error text in English, for ``_git_error``
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as error:
        # No file system monitor: git would start a process that stays.
        command = [*_GIT, "-c", "core.fsmonitor=false", *args]
        try:
            process = subprocess.Popen(
                command,
                cwd=folder,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=error,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                start_new_session=True,  # POSIX: a process group, for ``_stop``
            )
        except FileNotFoundError as e:
            raise _NoGitError from e
        try:
            code = process.wait(max(0.0, deadline - time.monotonic()))
        except BaseException:
            _stop(process)
            raise
        output.seek(0)
        error.seek(0)
        texts = [file.read().decode("utf-8", "replace") for file in (output, error)]
        return code, texts[0], texts[1]


def _stop(process: subprocess.Popen[Any]) -> None:
    """Stop git and its child processes. It does not wait longer than ``STOP_TIMEOUT_S``."""
    end = time.monotonic() + STOP_TIMEOUT_S
    try:
        if _WINDOWS:
            # Before ``kill``: taskkill finds the children only while the parent is there.
            tree = subprocess.Popen(
                ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            try:
                tree.wait(STOP_TIMEOUT_S * 0.8)
            finally:
                tree.kill()  # no effect after its end
        else:
            os.killpg(process.pid, 9)
    except (OSError, subprocess.TimeoutExpired):
        pass  # ``kill`` below stops git itself
    try:
        process.kill()
        process.wait(max(0.0, end - time.monotonic()))
    except (OSError, subprocess.TimeoutExpired):
        pass
