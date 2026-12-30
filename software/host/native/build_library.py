"""Build the compiled kernels of the shot analysis (README, section "The compiled kernels").

    uv run python native/build_library.py

The command needs Rust (``cargo``, https://rustup.rs). It builds the crate of this folder and puts
the library in ``src/flopshot``, where ``flopshot.native`` looks for it. Git ignores the library
and the folder ``native/target``. Stop the app first: Windows does not replace a library that a
program uses.

The build hook of the wheel (``hatch_build.py``) uses the function ``build`` of this file with a
temporary folder. The library contains the hash of its sources (``flopshot.native_sources``): the
app does not use a library from other sources. Standard library only.
"""

from __future__ import annotations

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
    env[_SOURCES["VARIABLE"]] = _SOURCES["sources_hash"](crate) or ""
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


def main() -> int:
    try:
        library = build(CRATE, CRATE / "target")
        new = PACKAGE / f"{FILE_NAME}.new"
        shutil.copyfile(library, new)
        try:
            os.replace(new, PACKAGE / FILE_NAME)
        except OSError as exc:
            new.unlink(missing_ok=True)
            raise BuildError(f"the old library stays: does a program use it? ({exc})") from exc
    except BuildError as exc:
        print(f"ERROR   {exc}", file=sys.stderr)
        return 1
    print(f"src/flopshot/{FILE_NAME}: {(PACKAGE / FILE_NAME).stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
