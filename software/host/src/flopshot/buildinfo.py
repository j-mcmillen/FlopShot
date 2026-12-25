"""The git commit of the code that runs (no Qt; shot record format, the field ``app.commit``).

``git_commit()`` gives the full commit of 40 hexadecimal characters, with ``-dirty`` at the end
when tracked files of the work tree have changes that are not in the commit. The sources:

1. the file ``_build_commit.txt`` in the package. The build writes it into the wheel; it is not
   in git;
2. git, when the package is in a git work tree (an editable installation from a clone);
3. none of them: None. A record without a commit is better than a record with a wrong commit.

The function never raises an exception. It finds the value one time for each process: a change of
the work tree while the app runs does not change the value.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

BUILD_COMMIT_FILE = "_build_commit.txt"
DIRTY = "-dirty"
GIT_TIMEOUT_S = 5.0
"""The time limit of all the git commands of one search together."""

_COMMIT = re.compile(r"[0-9a-f]{40}(-dirty)?")
# These variables (git sets them for a hook) make git use a different repository.
_GIT_VARIABLES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX")

_lock = threading.Lock()
_known = False
_commit: str | None = None


def git_commit() -> str | None:
    """The commit of this code, or None when it is not known. The first call finds it."""
    global _known, _commit
    with _lock:
        if not _known:
            _commit = find_commit(Path(__file__).resolve().parent)
            _known = True
        return _commit


def find_commit(package: Path, timeout: float = GIT_TIMEOUT_S) -> str | None:
    """The commit of the code in the folder ``package``, without the cache."""
    try:
        return commit_from_file(package / BUILD_COMMIT_FILE) or commit_from_git(package, timeout)
    except Exception:  # the app must record the shots also when this fails
        log.warning("the git commit of the app is not known", exc_info=True)
        return None


def commit_from_file(path: Path) -> str | None:
    """The commit in the file of the build, or None (no file, or not the text of a commit)."""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as e:
        log.warning("cannot read %s: %s", path.name, e)
        return None
    if not _COMMIT.fullmatch(text):
        log.warning("%s does not contain a git commit", path.name)
        return None
    return text


def commit_from_git(package: Path, timeout: float = GIT_TIMEOUT_S) -> str | None:
    """The commit of the work tree that contains ``package``, or None.

    Git must track the package. If not, the package is only installed in a folder of a
    repository (for example in ``.venv``), and the commit of that repository is not its commit.
    """
    deadline = time.monotonic() + timeout
    try:
        if _git(package, deadline, "ls-files", "--error-unmatch", "__init__.py") is None:
            return None
        head = _git(package, deadline, "rev-parse", "HEAD")
        changes = _git(package, deadline, "status", "--porcelain", "--untracked-files=no")
    except (OSError, subprocess.SubprocessError, UnicodeError) as e:
        log.warning("git does not give the commit of the app: %s", type(e).__name__)
        return None
    if head is None or changes is None:
        return None
    commit = head.strip() + (DIRTY if changes.strip() else "")
    return commit if _COMMIT.fullmatch(commit) else None


def _git(folder: Path, deadline: float, *args: str) -> str | None:
    """The output of one git command in ``folder``, or None when git reports an error."""
    env = {k: v for k, v in os.environ.items() if k.upper() not in _GIT_VARIABLES}
    env["GIT_OPTIONAL_LOCKS"] = "0"  # ``git status`` does not write the index
    result = subprocess.run(
        # No file system monitor: git would start a process that stays.
        ["git", "-c", "core.fsmonitor=false", *args],
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=max(0.0, deadline - time.monotonic()),
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    return result.stdout if result.returncode == 0 else None
