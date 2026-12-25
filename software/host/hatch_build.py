"""Build hook of hatchling: writes the git commit of the build into the wheel and the sdist.

The file is ``flopshot/_build_commit.txt`` (one line: the commit of 40 hexadecimal characters,
with ``-dirty`` at the end if tracked files have changes that are not in the commit).
``flopshot.buildinfo`` reads it. The commit comes from the first of these that is known:

1. the environment variable ``FLOPSHOT_BUILD_COMMIT`` (a text that is not a commit stops the
   build);
2. in an unpacked sdist (it has the file ``PKG-INFO``): the file that the sdist contains. An
   sdist has no git: a repository around its folder is not its repository;
3. git, if it tracks this file.

If none of them is known, the package has no file. The hook writes only to a temporary folder,
never to the source tree. An editable installation (``uv sync``) gets no file: its code changes
after the installation, thus the app asks git each time it starts.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

VARIABLE = "FLOPSHOT_BUILD_COMMIT"
FILE_NAME = "_build_commit.txt"
COMMIT = re.compile(r"[0-9a-f]{40}(-dirty)?")
#: Git sets these variables for a hook of git. They make git use a different repository.
GIT_VARIABLES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX")


def _git(root: Path, *args: str) -> str | None:
    """The output of a git command, or None (no git, or git reports an error)."""
    env = {k: v for k, v in os.environ.items() if k.upper() not in GIT_VARIABLES}
    env["GIT_OPTIONAL_LOCKS"] = "0"  # ``git status`` does not write the index
    try:
        done = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", *args],
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def build_commit(root: Path) -> str | None:
    """The commit of the build of the project in ``root``, or None."""
    given = os.environ.get(VARIABLE, "").strip()
    if given:
        if not COMMIT.fullmatch(given):
            raise ValueError(f"{VARIABLE} is not a full git commit: {given!r}")
        return given
    if (root / "PKG-INFO").is_file():
        packed = root / "src" / "flopshot" / FILE_NAME
        text = packed.read_text(encoding="utf-8").strip() if packed.is_file() else ""
        return text if COMMIT.fullmatch(text) else None
    if _git(root, "ls-files", "--error-unmatch", Path(__file__).name) is None:
        return None
    head = _git(root, "rev-parse", "HEAD")
    changes = _git(root, "status", "--porcelain", "--untracked-files=no")
    if head is None or changes is None:
        return None
    return head + ("-dirty" if changes else "")


class CommitHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    _folder: str | None = None

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if version == "editable":
            return
        commit = build_commit(Path(self.root))
        if commit is None:
            self.app.display_warning("The git commit is not known: the package has no commit.")
            return
        self._folder = tempfile.mkdtemp(prefix="flopshot-build-")
        source = Path(self._folder) / FILE_NAME
        source.write_text(commit + "\n", encoding="utf-8", newline="\n")
        package = "src/flopshot" if self.target_name == "sdist" else "flopshot"
        build_data["force_include"][str(source)] = f"{package}/{FILE_NAME}"

    def finalize(self, version: str, build_data: dict[str, Any], artifact_path: str) -> None:
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = None
