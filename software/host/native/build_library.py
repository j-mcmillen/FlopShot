"""Build the two compiled libraries of the app (README, sections "The compiled
kernels" and "The compiled reader of the stream cameras").

    uv run python native/build_library.py                  build the libraries
    uv run python native/build_library.py --only capture   build only one of them
    uv run python native/build_library.py --share          only put the libraries of this checkout
                                                           into the store (without cargo)

- ``kernels``: the compiled kernels of the shot analysis (the crate of this folder);
- ``capture``: the reader of the stream cameras (the crate ``capture``), only on Windows.

The build needs Rust (``cargo``, https://rustup.rs). It puts the libraries in ``src/flopshot``,
where ``flopshot.native`` and ``flopshot.cameras.capture_lib`` look for them. Git ignores them and
the folders ``target``. Stop the app first: Windows does not replace a library that a program uses.
The app runs without each of them, thus a fault of one build does not stop the other. The exit code
is 1 if one of them is not there at the end.

The crate of the kernels has no dependency. The crate ``capture`` needs the package ``windows`` and
its parts: cargo downloads them at the first build (``Cargo.lock`` has their hashes).

The command also puts copies into the store of the user (``flopshot.native_store``): the other
checkouts of this user with the same sources, for example git worktrees, use them without a build.
``FLOPSHOT_NATIVE_STORE=off`` stops this.

The build hook of the wheel (``hatch_build.py``) uses ``LIBRARIES`` and ``build`` of this file with
a temporary folder, and not the store. A library contains the hashes of its sources
(``flopshot.native_sources``): the app does not use a library from other sources. Standard library
only.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

CRATE = Path(__file__).resolve().parent
PACKAGE = CRATE.parent / "src" / "flopshot"
#: The file that cargo makes, and its name in the package (``FILE_NAME`` of ``flopshot.native``).
CARGO_NAME, FILE_NAME = {
    "win32": ("flopshot_native.dll", "_flopshot_native.dll"),
    "darwin": ("libflopshot_native.dylib", "_flopshot_native.dylib"),
}.get(sys.platform, ("libflopshot_native.so", "_flopshot_native.elf"))
BUILD_LIMIT_S = 600
#: The function of the app: the build and the load use the same one. The build environment of the
#: wheel cannot import ``flopshot``.
_SOURCES = runpy.run_path(str(PACKAGE / "native_sources.py"))


class Library(NamedTuple):
    """One of the libraries."""

    key: str
    title: str
    crate: Path
    cargo_name: str
    file_name: str
    #: The environment variable that gives the hash of the sources to the compiler.
    variable: str
    #: The start of the names of its functions.
    prefix: str
    #: True: the crate has no dependency, and the build must not use the network.
    offline: bool


KERNELS = Library(
    *("kernels", "the compiled kernels", CRATE, CARGO_NAME, FILE_NAME),
    *(_SOURCES["VARIABLE"], "flopshot_native", True),
)
#: The names and the variable are also in ``flopshot.cameras.capture_lib`` and in its ``lib.rs``.
CAPTURE = Library(
    *("capture", "the reader of the stream cameras", CRATE / "capture"),
    *("flopshot_capture.dll", "_flopshot_capture.dll"),
    *("FLOPSHOT_CAPTURE_SOURCES", "flopshot_capture", False),
)
#: The libraries of this system.
LIBRARIES = (KERNELS, CAPTURE) if sys.platform == "win32" else (KERNELS,)


class BuildError(Exception):
    """The library is not built. The text tells why."""


def build(crate: Path, target: Path, what: Library = KERNELS) -> Path:
    """Build the crate. cargo writes only to the folder ``target``. Returns the library."""
    cargo = shutil.which("cargo")
    if cargo is None:
        raise BuildError("the program cargo is not there (Rust is not installed)")
    # A different target system of the user puts the library in a different folder.
    env = {k: v for k, v in os.environ.items() if k.upper() != "CARGO_BUILD_TARGET"}
    # cargo compiles the crate again if only this value changes.
    env[what.variable] = _SOURCES["built_text"](crate) or ""
    command = [cargo, "build", "--release", "--locked", "--target-dir", str(target)]
    if what.offline:
        command.append("--offline")
    try:
        done = subprocess.run(
            command,
            cwd=crate,  # cargo reads .cargo/config.toml of the current folder
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=BUILD_LIMIT_S,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise BuildError(f"cargo does not run: {exc}") from exc
    if done.returncode != 0:
        raise BuildError(f"cargo gives the exit code {done.returncode}:\n{done.stdout.strip()}")
    library = target / "release" / what.cargo_name
    if not library.is_file():
        raise BuildError(f"cargo made no file {library.name}")
    return library


def _examine(library: Path, what: Library = KERNELS) -> int:
    """The version of the interface of a library from the sources of this checkout."""
    try:
        loaded = ctypes.CDLL(str(library))
        abi = int(getattr(loaded, f"{what.prefix}_abi")())
        tell = getattr(loaded, f"{what.prefix}_sources")
    except (OSError, AttributeError) as exc:
        raise BuildError(f"the library {library.name} does not load: {exc}") from exc
    tell.argtypes, tell.restype = [ctypes.c_void_p, ctypes.c_size_t], ctypes.c_int64
    text = ctypes.create_string_buffer(256)
    length = max(0, tell(ctypes.addressof(text), len(text)))
    if text.raw[:length].decode("ascii", "replace") != _SOURCES["built_text"](what.crate):
        raise BuildError(f"the library {library.name} is not from the sources of this checkout")
    return abi


def share(library: Path, abi: int, what: Library = KERNELS) -> bool:
    """Put a copy into the store of the user, and tell it. False: it is not possible."""
    store = runpy.run_path(str(PACKAGE / "native_store.py"))
    text = _SOURCES["built_text"](what.crate)
    try:
        # The first is of the same sources, if it is there.
        others = [p for p in store["find"](what.file_name, text, abi) if p.is_file()]
        target = store["share"](library, what.file_name, text, abi)
    except OSError as exc:
        print(f"WARNING the store of the user has no copy: {exc}", file=sys.stderr)
        return False
    if target is None:
        print(f"no copy in the store of the user ({store['VARIABLE']} is off, or no home folder)")
        return False
    print("the store of the user has a copy: checkouts with the same sources use it")
    if others and target not in others:
        print(
            "NOTE    the NumPy code of the kernels changed and the Rust sources did not: do the "
            "command: uv run pytest tests/test_native.py"
        )
    return True


def _install(library: Path, what: Library) -> None:
    """Put the library into the folder of the package."""
    new = PACKAGE / f"{what.file_name}.new"
    shutil.copyfile(library, new)
    try:
        os.replace(new, PACKAGE / what.file_name)
    except OSError as exc:
        new.unlink(missing_ok=True)
        try:
            # A program uses it, but it is from the same sources.
            _examine(PACKAGE / what.file_name, what)
            return
        except BuildError:
            pass
        raise BuildError(f"the old library stays: does a program use it? ({exc})") from exc


def _make(what: Library) -> None:
    library = build(what.crate, what.crate / "target", what)
    abi = _examine(library, what)
    # First the store: it gets the library also if a program uses the one of the package.
    share(library, abi, what)
    _install(library, what)
    size = (PACKAGE / what.file_name).stat().st_size
    print(f"{what.title}: src/flopshot/{what.file_name}, {size} bytes")


def _share_own(what: Library) -> None:
    library = PACKAGE / what.file_name
    if not library.is_file():
        raise BuildError(f"src/flopshot has no {what.file_name}: build it without --share")
    if not share(library, _examine(library, what), what):
        raise BuildError("the store of the user did not get the library")


def main(args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the compiled libraries of the app.")
    parser.add_argument(
        "--share",
        action="store_true",
        help="build nothing: put the libraries of this checkout into the store of the user",
    )
    parser.add_argument(
        "--only", choices=[each.key for each in LIBRARIES], help="only this library (default: all)"
    )
    options = parser.parse_args(args)
    failed = []
    for what in LIBRARIES:
        if options.only not in (None, what.key):
            continue
        try:
            (_share_own if options.share else _make)(what)
        except BuildError as exc:
            failed.append(what.title)
            print(f"ERROR   {what.title}: {exc}", file=sys.stderr)
    if failed:
        print(f"ERROR   not done: {' and '.join(failed)}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
