"""Build the compiled kernels of the shot analysis (README, section "The compiled kernels").

    uv run python native/build_library.py            build the library
    uv run python native/build_library.py --share    only put the library of this checkout into the
                                                     store (without cargo)

The build needs Rust (``cargo``, https://rustup.rs). It builds the crate of this folder and puts
the library in ``src/flopshot``, where ``flopshot.native`` looks for it. Git ignores the library
and the folder ``native/target``. Stop the app first: Windows does not replace a library that a
program uses.

The command also puts a copy into the store of the user (``flopshot.native_store``): the other
checkouts of this user with the same sources, for example git worktrees, use it without a build.
``FLOPSHOT_NATIVE_STORE=off`` stops this.

The build hook of the wheel (``hatch_build.py``) uses the function ``build`` of this file with a
temporary folder, and not the store. The library contains the hashes of its sources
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


class BuildError(Exception):
    """The library is not built. The text tells why."""


def build(crate: Path, target: Path) -> Path:
    """Build the crate. cargo writes only to the folder ``target``. Returns the library."""
    cargo = shutil.which("cargo")
    if cargo is None:
        raise BuildError("the program cargo is not there (Rust is not installed)")
    # A different target system of the user puts the library in a different folder.
    env = {k: v for k, v in os.environ.items() if k.upper() != "CARGO_BUILD_TARGET"}
    # cargo compiles the crate again if only this value changes.
    env[_SOURCES["VARIABLE"]] = _SOURCES["built_text"](crate) or ""
    command = [cargo, "build", "--release", "--locked", "--offline", "--target-dir", str(target)]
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
    library = target / "release" / CARGO_NAME
    if not library.is_file():
        raise BuildError(f"cargo made no file {library.name}")
    return library


def _examine(library: Path) -> int:
    """The version of the interface of a library from the sources of this checkout."""
    try:
        loaded = ctypes.CDLL(str(library))
        text, abi = _SOURCES["text_in"](loaded), int(loaded.flopshot_native_abi())
    except (OSError, AttributeError) as exc:
        raise BuildError(f"the library {library.name} does not load: {exc}") from exc
    if text != _SOURCES["built_text"](CRATE):
        raise BuildError(f"the library {library.name} is not from the sources of this checkout")
    return abi


def share(library: Path, abi: int) -> bool:
    """Put a copy into the store of the user, and tell it. False: it is not possible."""
    store = runpy.run_path(str(PACKAGE / "native_store.py"))
    text = _SOURCES["built_text"](CRATE)
    try:
        # The first is of the same sources, if it is there.
        others = [p for p in store["find"](FILE_NAME, text, abi) if p.is_file()]
        target = store["share"](library, FILE_NAME, text, abi)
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


def _install(library: Path) -> None:
    """Put the library into the folder of the package."""
    new = PACKAGE / f"{FILE_NAME}.new"
    shutil.copyfile(library, new)
    try:
        os.replace(new, PACKAGE / FILE_NAME)
    except OSError as exc:
        new.unlink(missing_ok=True)
        try:
            _examine(PACKAGE / FILE_NAME)  # a program uses it, but it is from the same sources
            return
        except BuildError:
            pass
        raise BuildError(f"the old library stays: does a program use it? ({exc})") from exc


def main(args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the compiled kernels of the analysis.")
    parser.add_argument(
        "--share",
        action="store_true",
        help="build nothing: put the library of this checkout into the store of the user",
    )
    options = parser.parse_args(args)
    try:
        if options.share:
            library = PACKAGE / FILE_NAME
            if not library.is_file():
                raise BuildError(f"src/flopshot has no {FILE_NAME}: build it without --share")
            return 0 if share(library, _examine(library)) else 1
        library = build(CRATE, CRATE / "target")
        abi = _examine(library)
        # First the store: it gets the library also if a program uses the one of the package.
        share(library, abi)
        _install(library)
    except BuildError as exc:
        print(f"ERROR   {exc}", file=sys.stderr)
        return 1
    print(f"src/flopshot/{FILE_NAME}: {(PACKAGE / FILE_NAME).stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
