"""A cache on the disk for the rendered frames of the tests (issue #254; README, section "The
cache of the rendered frames").

Many tests render synthetic frames (``flopshot.synth``, a ray tracer) only to get a known image
with a known truth. A render is a pure function of the scene, the rig, the render settings, the
camera and the flashes. This module keeps the result of that function, the signal in electrons
(``Renderer.render_electrons``, float32, no noise), in a folder. The noise and the change to
8 bits (``expose``) are fast and run again each time, with the seed of the caller. Thus a frame
with the cache has the same bits as a frame without it, on the same computer.

How a test gets the cache: ``conftest.py`` has a fixture that calls ``active()`` for each test
module, but not for the tests of the renderer itself (``ALWAYS_RENDER``): those always render.
While ``active()`` runs, ``Renderer.render_electrons`` and ``RenderPool.submit`` look in the cache
first. A render in a different process (a command that a test starts) does not use the cache.

The key of a result is the SHA-256 of:

- the scene, the rig, the render settings, the camera and the flashes: all their fields, also the
  arrays and the fields of each object of the scene (``fingerprint``);
- the source files of the renderer (``source_hash``): the modules that run during a render
  (``PIXEL_MODULES``), the modules of the app that they import directly (not the file
  ``analysis/types.py``, see the next point), and the data files in their folders. The other
  files of ``src/flopshot/synth`` (studies, sets, commands) give only the parameters of a scene:
  a change of them does not change the state of the sources;
- the constants of ``flopshot.analysis.types`` whose names occur in the source of these modules:
  their names and values, not the hash of the file, because the file changes frequently for other
  reasons (issue #394, ``constants_in_key``);
- the versions of Python, NumPy and OpenCV and the type of the computer (the last bits of a
  render are not the same on Windows and Linux).

A change of one of these gives a different key. An object of a scene whose code is in a different
module of the app (``flopshot``) has no key, because the key does not see what that module uses:
its render runs without the cache. An object of a test file has the source of that file in its key,
but not the modules that the test file imports. The seed of the noise is not in the key: the cache
keeps the signal before the noise.

Where the cache is: the folder of the environment variable ``FLOPSHOT_TEST_RENDER_CACHE``, or
``<temp folder>/pytest-of-<user>/flopshot-render-cache``. The value ``off`` stops the cache. It
is never in the user data of the app. Each state of the renderer sources has its own folder;
``prune`` removes the folders of old states.

Rules that the tests of this module examine (``test_render_cache.py``): a write is atomic (a
temporary file, then a rename); a file that is damaged gives a new render; each call gives a
new array, so a test cannot change the input of another test.

With ``FLOPSHOT_TEST_RENDER_CACHE_VERIFY=1``, each result from the cache is also rendered again
and compared bit for bit (slow: for a check of the cache, not for normal runs).

Commands (run them in ``software/host``)::

    python tests/render_cache.py info     the folder, the number of files and their size
    python tests/render_cache.py clear    removes all files of the cache
    python tests/render_cache.py key      the key part of the renderer sources (for a workflow)
    python tests/render_cache.py remember          keeps the list of the files of the cache
    python tests/render_cache.py export <folder>   copies the files that are new since then

The workflows of GitHub use the last two (``.github/actions/render-cache``): a group of tests gives
only its new frames to the job that joins the frames of all the groups.

More than one process can use one folder at the same time (the workers of ``pytest-xdist``, or
two test runs): a file is complete when it gets its name, and there is no file that all the
processes write. ``counts`` gives the counts of one process, ``summary`` adds the counts of others.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import dataclasses
import enum
import functools
import getpass
import hashlib
import importlib
import importlib.metadata
import importlib.util
import json
import os
import platform
import re
import shutil
import sys
import tempfile
import threading
import time
import types
import uuid
import zlib
from collections.abc import Iterable, Iterator, Mapping
from concurrent.futures import Future, InvalidStateError
from pathlib import Path
from typing import Any

import numpy as np
import tiers

ENV_FOLDER = "FLOPSHOT_TEST_RENDER_CACHE"
ENV_VERIFY = "FLOPSHOT_TEST_RENDER_CACHE_VERIFY"
#: The format of a cache file. A change of the format changes each key.
FORMAT = 2
#: The tests of the renderer itself always render: the test modules with these prefixes.
ALWAYS_RENDER = ("test_synth_", "test_render_cache")
#: The modules that run during a render (the renderer, the camera model, the objects of a
#: scene). ``source_hash`` reads these files and each module of the app that one of them
#: imports directly (their constants), but not the file of ``CONSTANTS_MODULE``: of that module
#: the key has the values of the constants (``constants_in_key``). The other modules of the app,
#: also the other modules of ``src/flopshot/synth``, give only the parameters of a scene, and the
#: key has the parameters.
#: Two tests examine that the list is complete: one reads the imports of these modules, one
#: records the modules whose code runs during a render.
PIXEL_MODULES = (
    "flopshot.synth.render",
    "flopshot.synth.scene",
    "flopshot.synth.camera",
    "flopshot.synth.flash",
    "flopshot.synth.flight",
    "flopshot.synth.geometry",
    "flopshot.synth.projection",
    "flopshot.synth.constants",
    "flopshot.synth.shot",
    "flopshot.synth.parallel",
    "flopshot.synth.objects.background",
    "flopshot.synth.objects.club",
    "flopshot.synth.objects.common",
    "flopshot.synth.objects.fixture",
    "flopshot.synth.objects.frames",
    "flopshot.synth.objects.marked",
    "flopshot.synth.objects.player",
    "flopshot.synth.objects.shapes",
    "flopshot.synth.objects.target",
    "flopshot.synth.objects.watch",
)
#: This module of the app is in the key only with the values of the constants whose names occur
#: in the other modules of the key (``constants_in_key``).
CONSTANTS_MODULE = "flopshot.analysis.types"
#: The distribution of OpenCV in ``pyproject.toml``: its version is a part of the state of the
#: sources (some objects of a scene use OpenCV).
OPENCV_DISTRIBUTION = "opencv-python"
#: Module values of the pixel modules that change during a normal run: caches of the code, not
#: a part of a render. ``code_is_changed`` does not examine them.
RUN_TIME_STATE = frozenset(
    {
        "flopshot.synth.parallel._RENDERERS",
        "flopshot.calibration.board._BOARDS",
        "flopshot.calibration.board._PATTERNS",
    }
)
#: The number of folders of old renderer states that ``prune`` keeps (the newest).
KEEP_OLD_STATES = 2

#: ``prune`` gives this name to the folder of an old state before it removes the folder.
DYING = "removed-"
DYING_NAME = re.compile(DYING + "[0-9a-f]{20}-[0-9a-f]{32}")
DYING_OLD_S = 3600.0
#: A file of the cache root: the files that the cache had when ``remember`` made the list.
LIST_FILE = "files-before.json"
#: A file of earlier versions of this module (the mark of a write). ``clear`` removes it.
OLD_MARK = "written.txt"


# --------------------------------------------------------------------------- the sources


@functools.cache
def pixel_modules() -> frozenset[str]:
    """The modules of ``PIXEL_MODULES`` and the modules of the app that they import directly
    (found in the source files, with no import)."""
    known = tiers._modules()
    names = set(PIXEL_MODULES)
    for name in PIXEL_MODULES:
        names.update(
            d for d in tiers._imports(known[name], name, known) if d.startswith("flopshot")
        )
    return frozenset(names)


def data_files() -> list[Path]:
    """The files that are not Python files in the folders of ``PIXEL_MODULES`` (for example a dot
    pattern) and in their sub-folders: a module there can read them. A sub-folder with a Python
    file is a different package (the shot sets, the studies): its data is not a part of a
    render."""
    known = tiers._modules()
    folders = [known[name].parent for name in PIXEL_MODULES]
    seen: set[Path] = set()
    out = []
    while folders:
        folder = folders.pop()
        if folder in seen:
            continue
        seen.add(folder)
        for p in folder.iterdir():
            if p.name.startswith(".") or p.name == "__pycache__":
                continue
            if p.is_dir():
                if not any(p.glob("*.py")):
                    folders.append(p)
            elif p.suffix not in (".py", ".pyc"):
                out.append(p)
    return sorted(out)


class WholeFileNeeded(Exception):
    """The values of some constants are not sufficient for the key: the text tells why."""


def imported_constants(tree: ast.AST, name: str, is_package: bool = False) -> set[str]:
    """The names that the source of the module ``name`` imports from ``CONSTANTS_MODULE`` (at each
    place of the source). ``WholeFileNeeded``: the source can get the module itself or all its
    names. Then this search cannot tell what the source uses."""
    parent = CONSTANTS_MODULE.rpartition(".")[0]
    top = CONSTANTS_MODULE.partition(".")[0]
    known = tiers._modules()
    package = name if is_package else name.rpartition(".")[0]
    names: set[str] = set()
    for node in ast.walk(tree):
        whole = False
        if isinstance(node, ast.Import):
            # "import flopshot.x" gives the name "flopshot", and with it each loaded module.
            whole = any(
                a.name in (top, parent, CONSTANTS_MODULE)
                or (a.asname is None and a.name.partition(".")[0] == top)
                for a in node.names
            )
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = importlib.util.resolve_name("." * node.level + base, package)
            imported = {a.name for a in node.names}
            if base == CONSTANTS_MODULE:
                whole = "*" in imported
                names |= imported
            elif base == parent:
                # A different module of the package does not need the whole file: a constant that
                # comes through it is found by its name (``used_names``). Each other name can
                # come from the constants module.
                whole = any(
                    f"{base}.{n}" == CONSTANTS_MODULE or f"{base}.{n}" not in known
                    for n in imported
                )
            elif base == top:
                whole = bool(imported & {"*", parent.rpartition(".")[2]})
        elif isinstance(node, ast.Constant):
            whole = node.value in (parent, CONSTANTS_MODULE)  # an import by name at run time
        if whole:
            raise WholeFileNeeded(f"{name}, line {node.lineno}: not an import of named constants")
    return names


def used_names(tree: ast.AST) -> set[str]:
    """Each name that occurs in the source: a name of an import, a variable, an attribute, and a
    text (for example of ``getattr(module, "NAME")``). It does not tell where a name comes from."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.add(node.value)
    return names


def _is_constant(value: Any) -> bool:
    """True for a plain value whose fingerprint is the same in each process: a number, a text, None,
    or a tuple or frozenset of them. The type must be equal: not an enum, not a NumPy value."""
    if type(value) in (tuple, frozenset):
        return all(_is_constant(v) for v in value)
    return type(value) in (type(None), bool, int, float, complex, str, bytes)


def _is_data(name: str, value: Any) -> bool:
    """True for a name of ``CONSTANTS_MODULE`` that has data: a plain constant, or for example an
    array or a table. Not a class, a function, a module or a type of ``typing``: an equal name of
    them in a render module is usually a different object (``Flash``, ``Path``). Not a name that
    each module has (``__file__`` is different on each computer), and not ``TYPE_CHECKING``."""
    if name.startswith("__") or name == "TYPE_CHECKING":
        return False
    if isinstance(value, types.ModuleType) or callable(value):
        return False
    return type(value).__module__ not in ("typing", "types", "__future__")


def _run_constants_module() -> dict[str, Any]:
    """The names and the values of ``CONSTANTS_MODULE``, from a run of its source file in a new
    module. The normal import is not used: it loads all of ``flopshot.analysis``, and a test can
    have changed a value of the loaded module. The new module is in ``sys.modules`` only during the
    run (``dataclass`` looks for it there). What the file prints goes to the standard error: a
    workflow reads the standard output of the command ``key``."""
    path = tiers._modules()[CONSTANTS_MODULE]
    module = types.ModuleType(f"{CONSTANTS_MODULE}_for_the_key")
    module.__file__ = str(path)
    module.__package__ = CONSTANTS_MODULE.rpartition(".")[0]
    sys.modules[module.__name__] = module
    try:
        with contextlib.redirect_stdout(sys.stderr):
            exec(compile(path.read_bytes(), str(path), "exec"), vars(module))
    except Exception as exc:
        raise WholeFileNeeded(f"{path.name} does not run: {type(exc).__name__} {exc}") from exc
    finally:
        del sys.modules[module.__name__]
    return vars(module)


@functools.cache
def constants_in_key() -> tuple[dict[str, Any], str | None]:
    """The constants of ``CONSTANTS_MODULE`` whose names occur in the source of the other modules of
    the key, with their values, and None. If the values are not sufficient (a render module imports
    a class, a function or the module itself, or uses the name of an array ...), it gives no
    constant and the reason: then the whole file is in the key.

    The search is by name, not only by the imports from ``CONSTANTS_MODULE``: a constant can come
    through a module that is not in the key (``from flopshot.analysis.geometry import NAME``). A
    different object with an equal name only adds a value to the key. A constant that a render
    module starts to use is in the key with no change here. Not found: a constant that a module
    out of the key gives under a different name or uses itself (README, "When the cache is not
    used")."""
    known = tiers._modules()
    imported: set[str] = set()
    used: set[str] = set()
    try:
        for user in sorted(pixel_modules() - {CONSTANTS_MODULE}):
            path = known[user]
            tree = ast.parse(path.read_text(encoding="utf-8"))
            imported |= imported_constants(tree, user, path.name == "__init__.py")
            used |= used_names(tree)
        values = _run_constants_module()
        names = imported | {n for n in used & values.keys() if _is_data(n, values[n])}
        for name in sorted(names):
            if name not in values or not _is_constant(values[name]):
                raise WholeFileNeeded(f"{name} is not a plain constant")
        return {name: values[name] for name in sorted(names)}, None
    except WholeFileNeeded as exc:
        return {}, str(exc)


def renderer_sources() -> list[Path]:
    """The files whose change makes each cached image invalid: the modules of ``pixel_modules``
    and the data files in the folders of ``PIXEL_MODULES`` (``data_files``). Not the file of
    ``CONSTANTS_MODULE``, if the values of its constants are in the key (``constants_in_key``)."""
    known = tiers._modules()
    names = pixel_modules()
    if constants_in_key()[1] is None:
        names -= {CONSTANTS_MODULE}
    return sorted({*(known[name] for name in names), *data_files()})


@functools.cache
def source_modules() -> frozenset[str]:
    """The names of the modules of ``renderer_sources``."""
    known = {path: name for name, path in tiers._modules().items()}
    return frozenset(known[p] for p in renderer_sources() if p in known)


@functools.cache
def _file_hash(path: str) -> bytes:
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).digest()


def _code_owner(obj: Any) -> bytes:
    """For a class or a function that is not a part of the renderer sources (for example an
    object of a test file): the hash of the source file of its module, because ``source_hash``
    does not read that file. A change of that file then changes the key. Empty for the
    renderer sources. ``TypeError`` for a different module of the app: such a module uses other
    modules (for example a study and its helper), and the key would not see a change of them."""
    name = getattr(obj, "__module__", None)
    if name in source_modules():
        return b""
    if name and name.partition(".")[0] == "flopshot":
        raise TypeError(f"{name} is not a part of the renderer sources: no fingerprint")
    file = getattr(sys.modules.get(name or ""), "__file__", None)
    if not file or not Path(file).is_file():
        raise TypeError(f"no source file for {obj!r}: no fingerprint")
    return b"file:" + _file_hash(file)


def _code(h: Any, code: types.CodeType) -> None:
    """The instructions of a function and of the functions inside it, their constants and the
    names that they use."""
    h.update(code.co_code)
    h.update(repr(code.co_names).encode())
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            _code(h, const)
        else:
            h.update(repr(const).encode())


def opencv_version() -> str:
    """The version of the installed OpenCV distribution (read from its metadata: no import of
    ``cv2``), or ``none``."""
    try:
        return importlib.metadata.version(OPENCV_DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        return "none"


@functools.cache
def source_hash() -> str:
    """The SHA-256 of the renderer sources (paths and contents; line ends do not count), of
    the constants of ``constants_in_key`` (names, types and values), of the versions of Python,
    NumPy and OpenCV, and of the type of the computer."""
    h = hashlib.sha256()
    h.update(f"format {FORMAT}\n".encode())
    for path in renderer_sources():
        h.update(path.relative_to(tiers.SRC).as_posix().encode() + b"\0")
        h.update(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).digest())
    h.update(f"constants {fingerprint(constants_in_key()[0])}\n".encode())
    machine = (
        platform.python_implementation(),
        sys.version_info[:3],
        np.__version__,
        opencv_version(),
        sys.platform,
        platform.machine(),
        sys.byteorder,
    )
    h.update(repr(machine).encode())
    return h.hexdigest()


def matrix_products() -> str:
    """A short hash of some small products of matrices: the name of the type of this processor,
    for the log of a workflow. The last bits of such a product are different on processors with and
    without AVX-512 (OpenBLAS has different code for them). The geometry of a scene comes from such
    products, and it is in the key. Thus a frame whose parameters have the same bits on the two
    types has one key, and the types share it; each other frame has one key for each type (README,
    section "The cache of the rendered frames", point "GitHub")."""
    rng = np.random.default_rng(1)
    a, b, v = rng.normal(size=(100, 3, 3)), rng.normal(size=(100, 3, 3)), rng.normal(size=(100, 3))
    h = hashlib.sha256()
    for k in range(len(a)):
        h.update((a[k] @ b[k]).tobytes() + (a[k] @ v[k]).tobytes() + (v[k] @ a[k]).tobytes())
    return h.hexdigest()[:8]


# --------------------------------------------------------------------------- the fingerprint


def _type_name(t: type) -> bytes:
    return f"{t.__module__}.{t.__qualname__}".encode()


def _attributes(obj: object) -> list[tuple[str, Any]]:
    """The fields of an object: of a dataclass, or the slots and the ``__dict__``."""
    if dataclasses.is_dataclass(obj):
        return [(f.name, getattr(obj, f.name)) for f in dataclasses.fields(obj)]
    names: set[str] = set(getattr(obj, "__dict__", {}))
    for cls in type(obj).__mro__:
        slots = cls.__dict__.get("__slots__", ())
        names.update((slots,) if isinstance(slots, str) else slots)
    names -= {"__dict__", "__weakref__"}
    return [(n, getattr(obj, n)) for n in sorted(names) if hasattr(obj, n)]


def _feed(h: Any, value: Any, stack: tuple[int, ...]) -> None:
    """Add ``value`` to the hash ``h``: its type and all its contents, with no dependency on
    the identity of the objects. An object of a type that is not known here raises
    ``TypeError`` (the cache must not make a key from a part of a scene)."""
    if value is None or isinstance(value, bool | int | str | bytes):
        h.update(f"{type(value).__name__}:{value!r};".encode())
    elif isinstance(value, float):
        h.update(f"f:{value.hex()};".encode())
    elif isinstance(value, complex):
        h.update(f"c:{value.real.hex()},{value.imag.hex()};".encode())
    elif isinstance(value, np.ndarray):
        if value.dtype.hasobject:
            raise TypeError("an array of objects has no fingerprint")
        h.update(f"a:{value.dtype.str}:{value.shape};".encode())
        h.update(np.ascontiguousarray(value).tobytes())
    elif isinstance(value, np.generic):
        h.update(f"n:{value.dtype.str};".encode() + value.tobytes())
    elif isinstance(value, enum.Enum):
        if type(value).__module__.partition(".")[0] == "flopshot":
            _code_owner(type(value))  # an enum of a different module of the app: TypeError
        h.update(b"e:" + _type_name(type(value)) + f".{value.name};".encode())
    elif isinstance(value, os.PathLike):
        h.update(f"p:{os.fspath(value)};".encode())
    else:
        if id(value) in stack:
            raise TypeError("an object that contains itself has no fingerprint")
        inner = (*stack, id(value))
        if isinstance(value, tuple | list):
            h.update(f"{type(value).__name__}[{len(value)}:".encode())
            for item in value:
                _feed(h, item, inner)
        elif isinstance(value, Mapping | set | frozenset):
            # The order of a mapping or a set is not a part of its value.
            pairs = value.items() if isinstance(value, Mapping) else ((v,) for v in value)
            parts = []
            for pair in pairs:
                sub = hashlib.sha256()
                for item in pair:
                    _feed(sub, item, inner)
                parts.append(sub.digest())
            kind = "map" if isinstance(value, Mapping) else "set"
            h.update(f"{kind}[{len(parts)}:".encode() + b"".join(sorted(parts)))
        elif isinstance(value, functools.partial):
            h.update(b"partial[")
            for item in (value.func, value.args, value.keywords):
                _feed(h, item, inner)
        elif isinstance(value, types.MethodType):
            h.update(b"method[")
            _feed(h, value.__self__, inner)
            _feed(h, value.__func__, inner)
        elif isinstance(value, types.FunctionType):
            h.update(f"function[{value.__module__}.{value.__qualname__}:".encode())
            h.update(_code_owner(value))
            _code(h, value.__code__)
            _feed(h, value.__defaults__, inner)
            _feed(h, value.__kwdefaults__, inner)
            _feed(h, [c.cell_contents for c in value.__closure__ or ()], inner)
        elif isinstance(value, type | types.BuiltinFunctionType | types.ModuleType):
            raise TypeError(f"no fingerprint for {value!r}")
        elif (
            dataclasses.is_dataclass(value)
            or hasattr(value, "__dict__")
            or hasattr(type(value), "__slots__")
        ):
            h.update(b"o:" + _type_name(type(value)) + b"{")
            for cls in type(value).__mro__[:-1]:
                h.update(_code_owner(cls))
            for name, item in _attributes(value):
                h.update(name.encode() + b"=")
                _feed(h, item, inner)
            h.update(b"}")
            return
        else:
            raise TypeError(f"no fingerprint for an object of type {type(value).__name__}")
        h.update(b"]")


def fingerprint(*values: Any) -> str:
    """The SHA-256 of the values: equal contents give an equal text, in each process."""
    h = hashlib.sha256()
    _feed(h, values, ())
    return h.hexdigest()


def electrons_key(rig: Any, settings: Any, scene: Any, cam: str, flashes: Any) -> str:
    """The key of the result of ``Renderer(rig, settings).render_electrons(scene, cam,
    flashes)``. ``TypeError``: a part of the scene has no fingerprint."""
    return fingerprint(source_hash(), rig, settings, scene, cam, tuple(flashes))


# --------------------------------------------------------------------------- the files


def default_root() -> Path:
    try:
        user = getpass.getuser()
    except Exception:  # no user name in the environment
        user = "unknown"
    return Path(tempfile.gettempdir()) / f"pytest-of-{user}" / "flopshot-render-cache"


def cache_root() -> Path | None:
    """The folder of the cache, or None if the environment variable says ``off``."""
    value = os.environ.get(ENV_FOLDER, "").strip()
    if value.lower() in ("off", "0", "no", "false"):
        return None
    return Path(value).resolve() if value else default_root()


@dataclasses.dataclass(slots=True)
class Counts:
    """What the cache did in this process."""

    hits: int = 0
    renders: int = 0
    written: int = 0
    damaged: int = 0
    verified: int = 0
    #: Renders without the cache: the code of the renderer was changed at run time, the
    #: renderer was a subclass, or a part of the scene had no fingerprint.
    not_kept: int = 0


MAGIC = b"flopshot render cache %d\n" % FORMAT


def pack(key: str, electrons: np.ndarray) -> bytes:
    """The bytes of a cache file: a line with the format, a line of JSON (the key, the shape,
    the SHA-256 of the array bytes), then the array, compressed with no loss. The 32-bit
    patterns of the values are changed to the differences along each row, then the 4 bytes of
    each value are put in 4 planes: zlib then makes the file approximately 4 times smaller
    than the array (a full-size frame: 4 MB to 1 MB)."""
    if electrons.dtype != np.float32 or electrons.ndim != 2:
        raise ValueError("the cache keeps a float32 array with 2 dimensions")
    e = np.ascontiguousarray(electrons)
    head = {"key": key, "shape": list(e.shape), "sha256": hashlib.sha256(e.tobytes()).hexdigest()}
    delta = np.diff(e.view(np.uint32), axis=1, prepend=np.uint32(0)).astype(np.uint32)
    planes = np.ascontiguousarray(delta.view(np.uint8).reshape(-1, 4).T)
    return MAGIC + json.dumps(head).encode() + b"\n" + zlib.compress(planes.tobytes(), 6)


def unpack(key: str, data: bytes) -> np.ndarray:
    """The array of a cache file (a new array that can be written). ``ValueError`` if the
    bytes are not the complete file of this key: each error of the decoding (also, for
    example, ``RecursionError`` or ``OverflowError`` from a damaged head line) gives it."""
    if not data.startswith(MAGIC):
        raise ValueError("not a file of the cache")
    line, sep, body = data[len(MAGIC) :].partition(b"\n")
    try:
        head = json.loads(line)
        rows, columns = (int(v) for v in head["shape"])
        if not sep or head["key"] != key:
            raise ValueError("not the file of this key")
        planes = np.frombuffer(zlib.decompress(body), np.uint8).reshape(4, rows * columns)
        delta = np.ascontiguousarray(planes.T).view(np.uint32).reshape(rows, columns)
        electrons = np.cumsum(delta, axis=1, dtype=np.uint32).view(np.float32)
        if hashlib.sha256(electrons.tobytes()).hexdigest() != head["sha256"]:
            raise ValueError("the checksum of the array is wrong")
    except Exception as exc:  # each error of a damaged file: a new render
        raise ValueError(
            f"a damaged file of the cache: {type(exc).__name__} {str(exc)[:200]}"
        ) from exc
    return electrons


class RenderCache:
    """The files of one state of the renderer sources: ``<root>/<source hash>/<key>.bin``."""

    def __init__(self, root: Path, state: str | None = None) -> None:
        self.root = root
        self.folder = root / (state or source_hash())[:20]
        self.counts = Counts()
        self._lock = threading.Lock()

    def path(self, key: str) -> Path:
        return self.folder / key[:2] / f"{key}.bin"

    def load(self, key: str) -> np.ndarray | None:
        """A new array with the kept result, or None (no file, or a file that is damaged: the
        file contains its key and a checksum of the array)."""
        path = self.path(key)
        try:
            data = path.read_bytes()
        except OSError:
            return None
        try:
            electrons = unpack(key, data)
        except ValueError:
            with self._lock:
                self.counts.damaged += 1
            with contextlib.suppress(OSError):
                path.unlink()
            return None
        with self._lock:
            self.counts.hits += 1
        return electrons

    def save(self, key: str, electrons: np.ndarray) -> None:
        """Write the result: to a temporary file of the same folder, then a rename (atomic: a
        different process sees no file or the complete file). An error of the disk does not
        stop the test: the cache is only a help."""
        path = self.path(key)
        tmp = path.with_name(f".{key[:16]}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(pack(key, electrons))
            os.replace(tmp, path)
        except OSError:
            with contextlib.suppress(OSError):
                tmp.unlink()
            return
        with self._lock:
            self.counts.written += 1

    def rendered(self) -> None:
        with self._lock:
            self.counts.renders += 1

    def files(self) -> list[Path]:
        return sorted(self.root.glob("*/*/*.bin")) if self.root.is_dir() else []


def state_folders(root: Path) -> list[Path]:
    """The folders of the cache in ``root``: one for each state of the renderer sources. The name
    is 20 hexadecimal digits. ``prune`` and the command ``clear`` remove only these folders: if
    the environment variable names a folder with other data by mistake, that data stays."""
    if not root.is_dir():
        return []
    digits = set("0123456789abcdef")
    return [p for p in root.iterdir() if p.is_dir() and len(p.name) == 20 and set(p.name) <= digits]


def clear(root: Path) -> list[Path]:
    """Remove the cache in ``root``: the state folders and the list of ``remember``. The folder
    itself is removed only when it is then empty. It gives the removed folders."""
    removed = state_folders(root)
    for p in (*removed, *_dying(root)):
        shutil.rmtree(p, ignore_errors=True)
    for name in (LIST_FILE, OLD_MARK):
        (root / name).unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        root.rmdir()
    return removed


def prune(root: Path, keep: int = KEEP_OLD_STATES) -> list[Path]:
    """Remove the folders of old renderer states, but not the newest ``keep`` of them and not
    the folder of the current state. It gives the removed folders.

    A different process can do the same at the same time. Thus a folder first gets a different
    name: the removal of its files changes its time to now, and the other process would then
    take it as the newest old state and remove a state that must stay."""
    current = source_hash()[:20]
    old = [p for p in state_folders(root) if p.name != current]
    old.sort(key=_mtime, reverse=True)
    removed = []
    # Also the folders that a process renamed and did not remove, because it was stopped. The new
    # name does not change the time of a folder: the folder of an old state counts as old at
    # once, and two processes can remove it at the same time. This does no damage: the errors of
    # the removal are ignored. The time limit only makes this less frequent.
    dying = [p for p in _dying(root) if _mtime(p) < time.time() - DYING_OLD_S]
    for p in old[keep:]:
        with contextlib.suppress(OSError):  # a different process removes it or uses it
            dying.append(p.rename(p.with_name(f"{DYING}{p.name}-{uuid.uuid4().hex}")))
            removed.append(p)
    for p in dying:
        shutil.rmtree(p, ignore_errors=True)
    return removed


def _dying(root: Path) -> list[Path]:
    """The folders that ``prune`` renamed and that are not removed yet."""
    return [p for p in root.glob(f"{DYING}*") if DYING_NAME.fullmatch(p.name) and p.is_dir()]


def _mtime(path: Path) -> float:
    """The time of the last change, or 0 for a path that a different process removed."""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


# --------------------------------------------------------------------------- the new files


def _states_of_files(root: Path) -> dict[str, list[int]]:
    """The files of the current state of the sources: the path below ``root`` -> [size, time of
    the last change]. A damaged file that a run replaced thus counts as a new file."""
    folder = root / source_hash()[:20]
    out = {}
    for path in sorted(folder.glob("*/*.bin")):
        stat = path.stat()
        out[path.relative_to(root).as_posix()] = [stat.st_size, stat.st_mtime_ns]
    return out


def remember(root: Path) -> int:
    """Keep the list of the files that the cache has now (``LIST_FILE``). It gives their number."""
    files = _states_of_files(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / LIST_FILE).write_text(json.dumps(files), encoding="utf-8")
    return len(files)


def export_new(root: Path, target: Path) -> list[Path]:
    """Copy the files that are not in the list of ``remember`` (without a list: all files) to
    ``target``, with the same path below the root. It gives the copies. Call it when no test
    runs. With no new file it does not make ``target``."""
    before: dict[str, list[int]] = {}
    with contextlib.suppress(FileNotFoundError):
        before = json.loads((root / LIST_FILE).read_text(encoding="utf-8"))
    out = []
    for name, state in _states_of_files(root).items():
        if before.get(name) != state:
            copy = target / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / name, copy)
            out.append(copy)
    return out


# --------------------------------------------------------------------------- the patch

_ACTIVE: RenderCache | None = None
_ORIGINAL: dict[str, Any] = {}
_DEPTH = 0


def the_cache() -> RenderCache | None:
    """The cache that ``active()`` uses now, or None."""
    return _ACTIVE


def applies_to(module_name: str) -> bool:
    """False for the tests of the renderer itself (``ALWAYS_RENDER``)."""
    return not module_name.rpartition(".")[2].startswith(ALWAYS_RENDER)


def _verify() -> bool:
    return os.environ.get(ENV_VERIFY, "").strip() not in ("", "0")


_MISSING = object()
#: Values that cannot change in place: equal identity is equal value.
_IMMUTABLE = (type(None), bool, int, float, complex, str, bytes, enum.Enum, np.generic)
#: The other values that ``code_is_changed`` examines (with their fingerprint): containers,
#: arrays and dataclass objects.
_VALUES = (np.ndarray, tuple, list, dict, set, frozenset)
_CODE = (
    types.FunctionType,
    type,
    staticmethod,
    classmethod,
    property,
    functools.partial,
    functools.cached_property,
)
#: The code and the values of the pixel modules at the start of the first ``active()``: (the
#: ``__dict__`` of a module or of a class, the name, the value, its fingerprint or None for
#: code, True if the value can change in place).
_PRISTINE: list[tuple[Any, str, Any, str | None, bool]] | None = None


def _immutable(value: Any) -> bool:
    """True for a value that cannot change in place: a scalar, a text, an enum, and a tuple, a
    frozenset or a frozen dataclass object of such values."""
    if isinstance(value, _IMMUTABLE):
        return True
    if type(value) in (tuple, frozenset):
        return all(_immutable(v) for v in value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        params = getattr(type(value), "__dataclass_params__", None)
        return bool(params and params.frozen) and all(
            _immutable(getattr(value, f.name)) for f in dataclasses.fields(value)
        )
    return False


def _fingerprint_or_none(value: Any) -> str | None:
    try:
        return fingerprint(value)
    except (TypeError, RecursionError):
        return None


def _kept_value(value: Any) -> tuple[str | None, bool] | None:
    """For the snapshot: (the fingerprint or None for code, True if the value can change in
    place), or None for a value that is not kept."""
    if isinstance(value, _CODE):
        return None, False
    if _immutable(value):
        return _fingerprint_or_none(value), False
    if isinstance(value, _VALUES) or (
        dataclasses.is_dataclass(value) and not isinstance(value, type)
    ):
        fp = _fingerprint_or_none(value)
        return None if fp is None else (fp, True)
    return None


def _take_snapshot() -> list[tuple[Any, str, Any, str | None, bool]]:
    """Keep the code and the values of the pixel modules (``pixel_modules``: the modules of a
    render and the modules of the app that they import directly; no other module is
    imported): each function, class and value of a module and of its classes that has a
    fingerprint, and the methods with two underscores of a class (``__init__``,
    ``__post_init__``, ``__call__`` ...). ``active()`` calls it before the first test of a
    module, when no test has changed the code."""
    out: list[tuple[Any, str, Any, str | None, bool]] = []
    for name in sorted(pixel_modules()):
        module = importlib.import_module(name)
        owners = [(vars(module), False)]
        owners += [
            (vars(v), True)
            for v in vars(module).values()
            if isinstance(v, type) and v.__module__ == name
        ]
        for owner, is_class in owners:
            for attr, value in list(owner.items()):
                # A name with two underscores: only the own code of a class (``__init__``,
                # ``__post_init__`` ...).
                dunder = attr.startswith("__") and attr.endswith("__")
                if dunder and not (is_class and isinstance(value, _CODE)):
                    continue
                if not is_class and f"{name}.{attr}" in RUN_TIME_STATE:
                    continue
                kept = _kept_value(value)
                if kept is not None:
                    out.append((owner, attr, value, *kept))
    return out


def code_is_changed() -> str | None:
    """The name of a function, a class or a value of the pixel modules that is not the object
    of the start (a test replaced it, for example with ``monkeypatch``) or that has a different
    content (a test changed an array or a table in place), or None. The key of the cache has
    the source files, not such a change: then the cache is not used.

    Fast (it runs before each render): code and immutable values are compared by identity;
    only the values that can change in place (arrays, tables) get their fingerprint again."""
    for owner, attr, value, fp, mutable in _PRISTINE or ():
        now = owner.get(attr, _MISSING)
        if now is value:
            same = not mutable or _fingerprint_or_none(now) == fp
        elif now is _PATCHES.get(attr, _MISSING) and attr in _ORIGINAL:
            same = True  # the patch of ``active()``
        else:
            same = fp is not None and _fingerprint_or_none(now) == fp
        if not same:
            return attr
    return None


def _render_electrons(self: Any, scene: Any, cam: str, flashes: Any) -> np.ndarray:
    """``Renderer.render_electrons`` with the cache."""
    original = _ORIGINAL["render_electrons"]
    cache = _ACTIVE
    if cache is None:
        return original(self, scene, cam, flashes)
    key = None
    if type(self) is _ORIGINAL["Renderer"] and code_is_changed() is None:
        with contextlib.suppress(TypeError):
            key = electrons_key(self.rig, self.settings, scene, cam, flashes)
    if key is None:
        cache.counts.not_kept += 1
        return original(self, scene, cam, flashes)
    kept = cache.load(key)
    if kept is not None:
        if _verify():
            fresh = original(self, scene, cam, flashes)
            if fresh.dtype != kept.dtype or not np.array_equal(fresh, kept):
                raise AssertionError(f"the cached render {key} is not equal to a new render")
            cache.counts.verified += 1
        return kept
    electrons = original(self, scene, cam, flashes)
    cache.rendered()
    cache.save(key, electrons)
    return electrons


class _Result(Future):
    """The result of a task of a pool, after the cache got the electrons of the worker."""

    def __init__(self, inner: Future | None = None) -> None:
        super().__init__()
        self.inner = inner

    def cancel(self) -> bool:
        if self.inner is not None and not self.inner.cancel():
            return False
        return super().cancel()


def _submit(self: Any, task: Any) -> Future:
    """``RenderPool.submit`` with the cache: a kept result needs no worker (the noise and the
    8 bits are made here, as ``render_camera`` makes them). Else the worker also gives the
    electrons, and they go into the cache."""
    from flopshot.synth.render import camera_rng, expose

    original = _ORIGINAL["submit"]
    cache = _ACTIVE
    if cache is None or _verify():
        return original(self, task)
    key = None
    if code_is_changed() is None:
        with contextlib.suppress(TypeError):
            key = electrons_key(task.rig, task.settings, task.scene, task.cam, task.flashes)
    if key is None:
        cache.counts.not_kept += 1
        return original(self, task)
    kept = cache.load(key)
    if kept is not None:
        done = _Result()
        rng = None if task.seed is None else camera_rng(task.seed, task.cam)
        image = expose(kept, task.rig.sensor(task.cam), rng)
        done.set_result((image, kept if task.electrons else None))
        return done
    inner = original(self, dataclasses.replace(task, electrons=True))
    out = _Result(inner)

    def finish(f: Future) -> None:
        # The outer result always gets the cancel, the exception or the result of the worker.
        # An error of the cache (for example of ``save``) does not fail the render.
        try:
            if f.cancelled():
                Future.cancel(out)
                return
            error = f.exception()
            if error is not None:
                _give(out, error=error)
                return
            image, electrons = f.result()
            result = (image, electrons if task.electrons else None)
        except BaseException as exc:
            _give(out, error=exc)
            return
        try:
            cache.rendered()
            cache.save(key, electrons)
        except Exception:
            pass  # the cache is only a help: the result is given
        _give(out, result=result)

    inner.add_done_callback(finish)
    return out


def _give(out: Future, result: Any = None, error: BaseException | None = None) -> None:
    """Set the result or the exception of ``out`` (nothing if it is already done)."""
    with contextlib.suppress(InvalidStateError, RuntimeError):
        if out.set_running_or_notify_cancel():
            if error is not None:
                out.set_exception(error)
            else:
                out.set_result(result)


_PATCHES = {"render_electrons": _render_electrons, "submit": _submit}


@contextlib.contextmanager
def active(root: Path | None = None) -> Iterator[RenderCache | None]:
    """While this context runs, the renders of this process use the cache of ``root`` (None:
    ``cache_root()``). Without a folder (the value ``off``) it changes nothing. A context
    inside a different context uses the cache of the outer one."""
    global _ACTIVE, _DEPTH
    from flopshot.synth.parallel import RenderPool
    from flopshot.synth.render import Renderer

    folder = root if root is not None else cache_root()
    if folder is None or _DEPTH:
        _DEPTH += 1
        try:
            yield _ACTIVE
        finally:
            _DEPTH -= 1
        return
    global _PRISTINE
    if _PRISTINE is None:
        _PRISTINE = _take_snapshot()
    _ORIGINAL["Renderer"] = Renderer
    _ORIGINAL["render_electrons"] = Renderer.render_electrons
    _ORIGINAL["submit"] = RenderPool.submit
    _ACTIVE = _cache_of(folder) if root is None else RenderCache(folder)
    Renderer.render_electrons = _render_electrons  # type: ignore[method-assign]
    RenderPool.submit = _submit  # type: ignore[method-assign]
    _DEPTH = 1
    try:
        yield _ACTIVE
    finally:
        _DEPTH = 0
        Renderer.render_electrons = _ORIGINAL.pop("render_electrons")  # type: ignore[method-assign]
        RenderPool.submit = _ORIGINAL.pop("submit")  # type: ignore[method-assign]
        _ORIGINAL.pop("Renderer")
        _ACTIVE = None


@contextlib.contextmanager
def always_render() -> Iterator[None]:
    """While this context runs, the renders do not use the cache (inside ``active()``)."""
    global _ACTIVE
    kept, _ACTIVE = _ACTIVE, None
    try:
        yield
    finally:
        _ACTIVE = kept


_CACHES: dict[Path, RenderCache] = {}


def _cache_of(root: Path) -> RenderCache:
    """One object for each folder, so that the counts of a test run are complete."""
    cache = _CACHES.get(root)
    if cache is None:
        cache = _CACHES[root] = RenderCache(root)
        # The folder of this state is the newest; the folders of old states go.
        with contextlib.suppress(OSError):
            cache.folder.mkdir(parents=True, exist_ok=True)
            os.utime(cache.folder)
            prune(root)
    return cache


def _add(total: Counts, more: Mapping[str, int]) -> None:
    for f in dataclasses.fields(Counts):
        setattr(total, f.name, getattr(total, f.name) + int(more.get(f.name, 0)))


def counts() -> dict[str, int]:
    """The counts of this process, for ``summary`` of a different process (JSON can hold them)."""
    total = Counts()
    for cache in _CACHES.values():
        _add(total, dataclasses.asdict(cache.counts))
    return dataclasses.asdict(total)


def summary(extra: Iterable[Mapping[str, int]] = ()) -> str | None:
    """One line for the end of a test run, or None if no render used the cache. ``extra``: the
    ``counts`` of other processes that used the same folder (the workers of ``pytest-xdist``).
    They are added to the counts of this process."""
    totals = {root: dataclasses.replace(cache.counts) for root, cache in _CACHES.items()}
    folder = cache_root()
    if folder is not None:
        for more in extra:
            _add(totals.setdefault(folder, Counts()), more)
    lines = []
    for root, c in totals.items():
        if c.hits or c.renders or c.damaged or c.not_kept:
            lines.append(
                f"render cache {root}: {c.hits} from the cache, {c.renders} rendered, "
                f"{c.written} written, {c.damaged} damaged files, "
                f"{c.not_kept} renders without the cache"
                + (f", {c.verified} compared with a new render" if c.verified else "")
            )
    return "\n".join(lines) or None


# --------------------------------------------------------------------------- the commands


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("command", choices=("info", "clear", "key", "remember", "export"))
    parser.add_argument("folder", nargs="?", type=Path, help="export: where the new files go")
    args = parser.parse_args(argv)
    if (args.command == "export") != (args.folder is not None):
        parser.error("export needs a folder, and only export has one")
    if args.command == "key":
        print(source_hash()[:20])
        return 0
    root = cache_root()
    if root is None:
        print(f"the cache is off ({ENV_FOLDER})")
        return 0
    if args.command == "clear":
        removed = clear(root)
        print(f"removed {len(removed)} state folders of {root}")
        return 0
    if args.command == "remember":
        print(f"{remember(root)} files in the cache {root}")
        print(f"processor: {platform.processor() or platform.machine()}")
        print(f"matrix products: {matrix_products()} (the type of the processor)")
        return 0
    if args.command == "export":
        new = export_new(root, args.folder)
        size = sum(p.stat().st_size for p in new)
        print(f"{len(new)} new files ({size / 1e6:.1f} MB) copied to {args.folder}")
        return 0
    files = RenderCache(root).files()
    here = [p for p in files if p.parts[-3] == source_hash()[:20]]
    size = sum(p.stat().st_size for p in files)
    print(f"folder: {root}")
    print(f"files: {len(files)} ({size / 1e6:.1f} MB), {len(here)} of the current renderer sources")
    constants, reason = constants_in_key()
    if reason is None:
        print(f"constants of {CONSTANTS_MODULE} in the key: {', '.join(constants) or 'none'}")
    else:
        print(f"the whole file of {CONSTANTS_MODULE} is in the key: {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
