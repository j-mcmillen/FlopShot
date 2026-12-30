"""Build hook of hatchling: writes the git commit of the build into the wheel and the sdist, and
puts the compiled libraries into the wheel.

**The commit.** The file is ``flopshot/_build_commit.txt`` (one line: the commit of 40 hexadecimal
characters, with ``-dirty`` at the end if tracked files have changes that are not in the commit).
``flopshot.buildinfo`` reads it. The commit comes from the first of these that is known:

1. the environment variable ``FLOPSHOT_BUILD_COMMIT`` (a text that is not a commit stops the
   build);
2. in an unpacked sdist (it has the file ``PKG-INFO``): the file that the sdist contains. An
   sdist has no git: a repository around its folder is not its repository;
3. git, if it tracks this file.

If none of them is known, the package has no file. An editable installation (``uv sync``) gets no
file: its code changes after the installation, thus the app asks git each time it starts.

**The compiled libraries**: the kernels of the analysis (issue #572; ``flopshot.native``), and in a
wheel for Windows the reader of the stream cameras (issue #603; ``flopshot.cameras.capture_lib``).
The environment variable ``FLOPSHOT_BUILD_NATIVE`` selects what the hook does for a wheel:

- ``auto`` (also without the variable): the hook builds the crates ``native`` and
  ``native/capture`` with cargo. Without cargo, or if a build fails, it shows a warning and makes
  the wheel without that library;
- ``require``: as ``auto``, but a wheel without one of the libraries is an error;
- ``off``: no library.

A wheel with a library is only for the system of the build: its tag is ``py3-none-<system>``, for
example ``py3-none-win_amd64``. A wheel without them is for each system (``py3-none-any``): the app
then uses its NumPy code, with the same results, and DirectShow for the cameras. The sdist contains
the sources of the crates, not the libraries. An editable installation gets no library from the
hook: ``native/build_library.py`` builds them (README, section "The compiled libraries").

The hook writes only to a temporary folder, never to the source tree.
"""

from __future__ import annotations

import os
import re
import runpy
import shutil
import subprocess
import sysconfig
import tempfile
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

VARIABLE = "FLOPSHOT_BUILD_COMMIT"
FILE_NAME = "_build_commit.txt"
NATIVE_VARIABLE = "FLOPSHOT_BUILD_NATIVE"
NATIVE_MODES = ("auto", "require", "off")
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


def native_mode() -> str:
    mode = os.environ.get(NATIVE_VARIABLE, "").strip().lower() or "auto"
    if mode not in NATIVE_MODES:
        raise ValueError(f"{NATIVE_VARIABLE} is {mode!r}, not one of {', '.join(NATIVE_MODES)}")
    return mode


class BuildHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    _folder: str | None = None

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if version == "editable":
            return
        try:
            self._add_commit(build_data)
            if self.target_name == "wheel":
                self._add_libraries(build_data)
        except BaseException:
            self._remove_folder()
            raise

    def _new_folder(self) -> Path:
        """The temporary folder of the build."""
        if self._folder is None:
            self._folder = tempfile.mkdtemp(prefix="flopshot-build-")
        return Path(self._folder)

    def _add_commit(self, build_data: dict[str, Any]) -> None:
        commit = build_commit(Path(self.root))
        if commit is None:
            self.app.display_warning("The git commit is not known: the package has no commit.")
            return
        source = self._new_folder() / FILE_NAME
        source.write_text(commit + "\n", encoding="utf-8", newline="\n")
        package = "src/flopshot" if self.target_name == "sdist" else "flopshot"
        build_data["force_include"][str(source)] = f"{package}/{FILE_NAME}"

    def _add_libraries(self, build_data: dict[str, Any]) -> None:
        mode = native_mode()
        if mode == "off":
            return
        builder = Path(self.root) / "native" / "build_library.py"
        if not builder.is_file():
            if mode == "require":
                raise FileNotFoundError(f"{NATIVE_VARIABLE} is require, but there is no {builder}")
            return
        tools = runpy.run_path(str(builder))  # writes no __pycache__ in the source tree
        failed = []
        for what in tools["LIBRARIES"]:
            try:
                library = tools["build"](what.crate, self._new_folder() / what.key, what)
            except tools["BuildError"] as exc:
                failed.append(f"The wheel does not have {what.title}: {exc}")
                continue
            build_data["force_include"][str(library)] = f"flopshot/{what.file_name}"
            build_data["pure_python"] = False
            system = re.sub(r"[^0-9A-Za-z]", "_", sysconfig.get_platform())
            build_data["tag"] = f"py3-none-{system}"
        if failed and mode == "require":
            raise tools["BuildError"]("\n".join(failed))  # each fault, not only the first
        for text in failed:
            self.app.display_warning(text)

    def _remove_folder(self) -> None:
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = None

    def finalize(self, version: str, build_data: dict[str, Any], artifact_path: str) -> None:
        self._remove_folder()
