"""The hash of the Rust sources of the compiled kernels (issue #572).

``native/build_library.py`` puts the hash into the library, and ``flopshot.native`` compares it
with the files of the checkout: a library from other sources gives old results. The two use this
one function. Standard library only: the build has no other package.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

#: The folder of the crate in a checkout. An installed wheel does not have it.
CRATE = Path(__file__).resolve().parents[2] / "native"
#: The environment variable that gives the hash to the compiler (``option_env!`` in ``lib.rs``).
VARIABLE = "FLOPSHOT_NATIVE_SOURCES"


def sources_hash(crate: Path = CRATE) -> str | None:
    """The hash (64 hexadecimal characters) of the files that decide the results of the library:
    ``Cargo.toml``, ``.cargo/config.toml`` and the ``.rs`` files of ``src``. None: the folder is not
    the crate.

    The hash does not depend on the ends of the lines (git on Windows can write CRLF) or on the
    sequence in which the system gives the files."""
    if not (crate / "Cargo.toml").is_file() or not (crate / "src" / "lib.rs").is_file():
        return None
    files = [crate / "Cargo.toml", crate / ".cargo" / "config.toml", *crate.glob("src/**/*.rs")]
    texts = {
        path.relative_to(crate).as_posix(): path.read_bytes().replace(b"\r\n", b"\n")
        for path in files
        if path.is_file()
    }
    digest = hashlib.sha256()
    for name in sorted(texts):
        digest.update(f"{name}\0{len(texts[name])}\0".encode())
        digest.update(texts[name])
    return digest.hexdigest()
