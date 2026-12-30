"""The hashes of the sources of the compiled kernels (issues #572 and #582).

``native/build_library.py`` puts two hashes into the library (``built_text``), and
``flopshot.native`` compares them with the files of the checkout: the hash of the Rust sources, and
the hash of the NumPy code that has the same results (the reference). A library from other Rust
sources gives old results, and a library hides a change of only the NumPy code. The build and the
load use the functions of this file. Standard library only: the build has no other package.
"""

from __future__ import annotations

import ctypes
import hashlib
import re
from pathlib import Path

#: The folder of the crate in a checkout. An installed wheel does not have it.
CRATE = Path(__file__).resolve().parents[2] / "native"
#: The environment variable that gives the hash to the compiler (``option_env!`` in ``lib.rs``).
VARIABLE = "FLOPSHOT_NATIVE_SOURCES"
#: The NumPy code that the library replaces: the statements of the top level of each file (from the
#: folder of the package). ``test_native.py`` finds a function or a constant that is missing here.
REFERENCE = {
    "analysis/geometry.py": ("undistort",),
    "analysis/detect/shading.py": (
        "_shade_pixels",
        "shade_samples",
        "shade_samples_chunk",
        "SHADE_CHUNK",
        "_LIMB_SQ_MIN",
    ),
    # The sizes of two arrays of ``native/src/dimcircle.rs``.
    "analysis/detect/clublight.py": ("FIT_TOLERANCES_PX", "ARC_BINS"),
    "analysis/detect/dimfit.py": (
        "BLACK_DN",
        "LIGHT_POWER",
        "LIGHT_TILT_MAX",
        "HUBER_DN",
        "ITERATIONS",
        "TRIALS",
        "COST_RTOL",
        "STEP_PX",
        "PARAMETERS",
        "RADIUS_MIN_PX",
        "PARAMETER_MAX",
        "LANES",
        "COSINE_MIN",
        "_PARTS_BITS",
        "_COSINE_BITS",
        "_SERIES_TERMS",
        "_SHIFT",
        "_FIRST_PART",
        "_power_table",
        "_power_series",
        "_POWER_TABLE",
        "_POWER_SERIES",
        "power_of",
        "_lanes",
        "_total",
        "_lane_sum",
        "_solve",
        "_Ball",
        "_dot",
        "sphere_part",
        "_part",
        "_residuals",
        "_cost",
        "_derivatives",
        "minimise",
        "_TANGENTS",
        "_NEWTON_STEPS",
        "_STEP_END_PX",
        "edge_circle",
        "_near",
        "_robust_circle",
        "_distance",
        "_start_circle",
        "_circle_run",
        "_arc",
    ),
}


def sources_hash(crate: Path = CRATE) -> str | None:
    """The hash (64 hexadecimal characters) of the files that decide the results of the library:
    ``Cargo.toml``, ``.cargo/config.toml`` and the ``.rs`` files of ``src``. For a crate with a
    dependency also ``Cargo.lock``, which has the versions of the dependencies (each one has a line
    ``source``): this is the reader of the cameras (``native/capture``), not the kernels. None: the
    folder is not the crate.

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
    lock = crate / "Cargo.lock"
    if lock.is_file():
        text = lock.read_bytes().replace(b"\r\n", b"\n")
        if b"\nsource = " in text:
            texts[lock.name] = text
    digest = hashlib.sha256()
    for name in sorted(texts):
        digest.update(f"{name}\0{len(texts[name])}\0".encode())
        digest.update(texts[name])
    return digest.hexdigest()


#: The start of a statement of the top level. (Texts and not ``re.compile``: the key of the stored
#: detections has the constants of this module, and it does not know a compiled pattern.)
_START = r"(?m)^(?=[^\s#)\]}])(?!(?:else|elif|except|finally)\b)"
_DEFINITION = r"(?:async def|def|class) +(\w+)"


def _statements(text: str) -> list[tuple[str, str]]:
    """The statements of the top level: the text with the decorators, and the text without them. A
    statement goes to the next line that starts one; ``ast`` needs much more time at each start of
    the app."""
    out: list[tuple[str, str]] = []
    decorators = ""
    for part in re.split(_START, text)[1:]:
        if part.startswith("@"):
            decorators += part
            continue
        part = part.rstrip()
        while part.startswith("#", end := part.rfind("\n") + 1):  # a comment of the next statement
            part = part[:end].rstrip()
        out.append((decorators + part, part))
        decorators = ""
    return out


def statement(text: str, name: str) -> str:
    """The source text of ``name`` of the top level: a function with its decorators, or a constant.
    Empty: it is not there.

    Python uses the last definition of a name, and a definition can use the one before it. Thus
    the text has each statement of the top level that defines ``name`` or gives it a value, also
    in a block (``if``, ``try``) and by an import."""
    return _definitions(_statements(text), name)


def _definitions(statements: list[tuple[str, str]], name: str) -> str:
    elsewhere = re.compile(
        rf"^(?:.*[:;])?[ \t]*(?:(?:async def|def|class) +{name}\b"
        rf"|(?:from .*)?import\b(?: *\([^)]*|.*)\b{name}\b"
        rf"|{name} *:"
        rf"|[\w ,*()\[\]=]*\b{name}\b[\w ,*()\[\]]*(?:[-+*/%@&|^]|//|\*\*|<<|>>)?=(?!=))",
        re.MULTILINE,
    )
    found = []
    for complete, part in statements:
        if name not in part:
            continue
        definition = re.match(_DEFINITION, part)
        if definition is not None:
            defines = definition[1] == name
        else:
            defines = elsewhere.search(part) is not None
        if defines:
            found.append(complete)
    return "\n".join(found)


def reference_hash(package: Path) -> str | None:
    """The hash of the NumPy code of ``REFERENCE``. None: the package does not have the files."""
    digest = hashlib.sha256()
    for file, names in REFERENCE.items():
        try:
            text = (package / file).read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace")
        except OSError:
            return None
        statements = _statements(text)
        for name in names:
            code = _definitions(statements, name).encode()
            digest.update(f"{name}\0{len(code)}\0".encode())
            digest.update(code)
    return digest.hexdigest()


def built_text(crate: Path = CRATE) -> str | None:
    """The text that the build puts into the library: ``<sources_hash>-<reference_hash>``. The NumPy
    code is in the same project as the crate; without it the text has only the first hash. None:
    the folder is not the crate."""
    sources = sources_hash(crate)
    reference = reference_hash(crate.parent / "src" / "flopshot")
    return sources if sources is None or reference is None else f"{sources}-{reference}"


def text_in(library: ctypes.CDLL) -> str:
    """The text that the build put into a library. Empty: the library does not know it."""
    function = library.flopshot_native_sources
    function.argtypes, function.restype = [ctypes.c_void_p, ctypes.c_size_t], ctypes.c_int64
    text = ctypes.create_string_buffer(256)
    length = function(ctypes.addressof(text), len(text))
    return text.raw[: max(0, length)].decode("ascii", "replace")
