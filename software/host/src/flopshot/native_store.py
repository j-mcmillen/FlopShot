"""The store of the compiled kernels of this user (issue #582).

Git ignores the library in the folder of the package, thus a new git worktree has none.
``native/build_library.py`` also puts a copy into this store, and ``flopshot.native`` in a checkout
uses it if it was built from the same sources (``native_sources.built_text``). An installed wheel
does not use the store.

The store is a cache folder of the user (``folder``). It has one folder for each version:
``<system>-abi<version of the interface>-<Rust sources>-<NumPy code>``. The last two are the start
of the hashes; the complete hashes are in the library, and ``flopshot.native`` examines them.

- A new file gets its name when it is complete. More than one build at the same time is possible.
- Windows does not replace a library that a program uses. Then the file in the store stays: its
  name tells that it is from the same sources.
- ``share`` keeps the ``KEEP`` versions that were used last, and each version that was used in the
  last day.
- The library is code that the app runs. On Linux and macOS, the store is not used if a
  different user owns it or can write to it. On Windows, the cache folder has that protection.

Standard library only: the build has no other package.
"""

from __future__ import annotations

import contextlib
import filecmp
import os
import shutil
import stat
import sys
import sysconfig
import tempfile
import time
from pathlib import Path

#: The folder of the store, or ``off``: no store.
VARIABLE = "FLOPSHOT_NATIVE_STORE"
#: The number of versions that stay.
KEEP = 8
#: A version that was used in this time stays (seconds).
RECENT_S = 24 * 3600.0
#: The time of the last use is written again after this time (seconds).
_NOTE_S = 3600.0
#: The start of the name of a file that is not complete.
_NEW = ".new-"
#: The characters of a hash in the name of a folder.
_SHORT = 16


def folder() -> Path | None:
    """The folder of the store, which possibly does not exist. None: no store."""
    given = os.environ.get(VARIABLE, "").strip()
    if given:
        return None if given.lower() == "off" else Path(given).absolute()
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "FlopShot" / "native"
    base = os.environ.get("XDG_CACHE_HOME")
    try:
        return (Path(base) if base else Path.home() / ".cache") / "flopshot" / "native"
    except RuntimeError:  # the user has no home folder
        return None


def _names(text: str, abi: int) -> tuple[str, str]:
    """The name of the folder of a version, and its start without the hash of the NumPy code."""
    sources, _, reference = text.partition("-")
    start = f"{sysconfig.get_platform()}-abi{abi}-{sources[:_SHORT]}-"
    return start + reference[:_SHORT], start


def _is_private(path: Path) -> bool:
    """True if only this user can change the file or the folder (POSIX)."""
    if os.name != "posix":
        return True
    found = path.stat()
    return found.st_uid == os.geteuid() and not found.st_mode & (stat.S_IWGRP | stat.S_IWOTH)


def _last_use(library: Path) -> float:
    try:
        return library.stat().st_mtime
    except OSError:
        return 0.0


def find(file_name: str, text: str, abi: int) -> list[Path]:
    """The libraries of the store for a checkout with ``text`` (``native_sources.built_text``):
    first the one of the same sources, then those of the same Rust sources with other NumPy code
    (the last used first)."""
    store = folder()
    name, start = _names(text, abi)
    try:
        if store is None or not _is_private(store):
            return []
        folders = [f for f in store.iterdir() if f.name.startswith(start)]
        found = [
            f / file_name
            for f in folders
            if (f / file_name).is_file() and _is_private(f) and _is_private(f / file_name)
        ]
    except OSError:
        return []
    return sorted(found, key=lambda p: (p.parent.name != name, -_last_use(p)))


def note_use(library: Path) -> None:
    """Keep the time of the use for ``share``, which removes old versions."""
    if time.time() - _last_use(library) > _NOTE_S:
        with contextlib.suppress(OSError):
            os.utime(library)


def share(library: Path, file_name: str, text: str, abi: int) -> Path | None:
    """Put a copy of ``library`` into the store, and remove old versions. Returns the file in the
    store, or None: there is no store. ``OSError``: it is not possible."""
    store = folder()
    if store is None:
        return None
    store.parent.mkdir(parents=True, exist_ok=True)
    store.mkdir(mode=0o700, exist_ok=True)
    place = store / _names(text, abi)[0]
    place.mkdir(mode=0o700, exist_ok=True)
    for each in (store, place):
        if not _is_private(each):
            raise PermissionError("a different user can write to the folder of the store")
    target = place / file_name
    if _is_same(library, target):
        note_use(target)
    else:
        _put(library, target, store)
    _remove_old(store, file_name, target)
    return target


def _is_same(library: Path, target: Path) -> bool:
    try:
        return _is_private(target) and filecmp.cmp(library, target, shallow=False)
    except OSError:  # not there, or (Windows) a different build writes it now
        return False


def _put(library: Path, target: Path, store: Path) -> None:
    handle, name = tempfile.mkstemp(prefix=_NEW, dir=store)  # only this user can read and write it
    os.close(handle)
    new = Path(name)
    try:
        shutil.copyfile(library, new)
        try:
            os.replace(new, target)
        except PermissionError:
            # Windows: a program uses the file, or a different build writes it now.
            if not target.is_file():
                raise
    finally:
        new.unlink(missing_ok=True)


def _remove_old(store: Path, file_name: str, new: Path) -> None:
    """Remove the versions that nobody used for a long time. Never an error."""
    limit = time.time() - RECENT_S
    with contextlib.suppress(OSError):
        for rest in store.glob(_NEW + "*"):  # from a build that stopped
            if _last_use(rest) < limit:
                rest.unlink(missing_ok=True)
        # Only the folders of this module: the user can give a folder with other files.
        libraries = [f / file_name for f in store.glob("*-abi*-*-*") if (f / file_name).is_file()]
        for old in sorted(libraries, key=_last_use, reverse=True)[KEEP:]:
            if old == new or _last_use(old) >= limit:
                continue
            with contextlib.suppress(OSError):  # Windows: a program uses it, thus it stays
                old.unlink()
                old.parent.rmdir()
