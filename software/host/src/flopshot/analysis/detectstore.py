"""The stored detections: the result of the detect step on the disk, for evaluations (issue #582).

An evaluation of a later step (associate, fit, spin) analyses the same records again and again.
Each time, the detector calculates the same ``FrameDetections`` from the same images, and this is
the largest part of the processor time. ``StoredDetector`` is a detector that contains a
``ClassicDetector`` and keeps its results in a folder. Only the evaluation tool uses it. The live
analysis, ``flopshot-analyse`` and the official benchmarks always calculate.

**The rule: a wrong hit is worse than a miss.** An old detection after a change of the code would
make an evaluation wrong, and nothing would show it. Thus the key (SHA-256) contains all that can
change the result, and a value that this module does not know gives a calculation without the store:

- the image: its bytes, its shape and its type;
- all the fields of the ``DetectContext``, found by reflection: a new field is in the key without a
  change here;
- the name and the version of the detector;
- the source files of the detector (``detector_modules``): ``flopshot.analysis.detect`` and all the
  modules of the app that it imports, found in their source text, and the data files in the folder
  of the detector. An edit that is not committed also changes the key;
- the code as it is in this process (``_LoadedCode``): the values of the module constants and the
  instructions and the default values of the functions and of the methods of these modules. Thus a
  constant or a function that a script or a test changes at run time gives a different key, and so
  does a file that was changed after the import;
- the environment: Python, NumPy, OpenCV, the system, the processor (its features, and the code that
  OpenBLAS selects for it), the number of the threads of BLAS and of OpenCV, and the compiled
  kernels (``flopshot.native``: the hashes of the sources that are in the loaded library) or NumPy.
  The kernels give the same bits as NumPy, but the store must not hide a fault of them: a run with
  them does not use the results of a run without them.

A change of ``associate.py``, ``fit.py``, ``settings.py`` and of the other later steps does not
change the key: the detector does not import them (``NOT_RUN`` has the one exception, with its
reason). ``analysis/types.py`` and ``analysis/calibration.py`` are in the key as complete files.

**What the key does not see:** a function of NumPy, OpenCV or the Python library that a script
replaces (``cv2.GaussianBlur = ...``), code of the app that runs only during the import of the
packages above the detector (``flopshot/__init__.py``, ``flopshot/analysis/__init__.py``) and that
changes such a function, and a setting of NumPy or OpenCV that is not in the list above. After the
first use of the store, an object of ``StoredDetector`` also does not see a new value inside an
object of the modules that stays: ``_LoadedCode`` tells which.

**A hit gives the same bits** as the calculation, also the sign of a zero and the bits of a NaN,
and new objects for each call. ``FrameDetections`` has no time field. But the times of an analysis
(``AnalysisResult``, a stopwatch around ``analyse_record``) are shorter with a hit: do not use the
store to measure times. A warning of NumPy during the calculation does not come again with a hit.

``analysis/pipeline.py`` runs the frames in threads only for the type ``ClassicDetector``. With a
``StoredDetector`` they run one after the other: an evaluation has more than one process.

**The files.** ``<folder>/<state of the code>/<2 characters>/<key>.bin``: a line with the format,
the key and a checksum, then compressed JSON. The reader makes only the plain data types of the
detector: a file cannot run code (no pickle). A file that is damaged is a miss and is written again.
A write is a temporary file and then a rename, thus more than one process can use the folder. If the
folder cannot be written, the detector calculates without the store and writes one line to the log.
``prune`` keeps the folder below ``LIMIT_BYTES``: the states of old code go first, then the oldest
files.

The folder (``default_folder``) is in the cache folder of the user. The environment variable
``FLOPSHOT_DETECTIONS`` gives a different folder, or stops the store with ``off``.

Commands::

    python -m flopshot.analysis.detectstore info     the folder, the number of files, their size
    python -m flopshot.analysis.detectstore clear    removes the stored detections
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import dataclasses
import enum
import functools
import hashlib
import importlib
import json
import logging
import operator
import os
import platform
import re
import struct
import sys
import threading
import time
import types
import uuid
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from threadpoolctl import ThreadpoolController

import flopshot
from flopshot import native, native_sources
from flopshot.analysis.detect import ClassicDetector, DetectContext
from flopshot.analysis.types import FrameDetections

__all__ = ["StoredDetector", "clear", "default_folder", "detector_modules", "prune", "usage"]

log = logging.getLogger(__name__)

#: A folder for the stored detections, or ``off``.
VARIABLE = "FLOPSHOT_DETECTIONS"
#: The format of a file. A change of the format or of the key changes each key.
FORMAT = 1
#: The largest size of all the files on the disk. ``prune`` removes files until ``KEEP_PART`` of it
#: is used. A file has approximately 1 kB and uses one block: the limit is 48 000 frames.
LIMIT_BYTES = 200_000_000
BLOCK_BYTES = 4096
KEEP_PART = 0.8
#: A process looks at the size at its first write and then after this number of writes, but not if
#: a process did it less than ``PRUNE_PAUSE_S`` before.
WRITES_PER_PRUNE = 2000
PRUNE_PAUSE_S = 600.0
#: The store stops its writes in this process after this number of errors one after the other.
ERRORS_MAX = 3
#: A temporary file with this age is from a process that was stopped.
TEMPORARY_OLD_S = 3600.0

#: The package whose code gives the detections. The search for the imports starts here.
START = "flopshot.analysis.detect"
#: Functions of the modules of the detector that the detector does not run: the search does not
#: follow the imports inside them. ``_first_settings`` makes the default of
#: ``AnalysisInput.settings``. A detector gets no ``AnalysisInput``, and with this import each
#: change of a threshold of the later steps would make the store empty. A test makes sure that the
#: detector does not run it.
NOT_RUN = frozenset({("flopshot.analysis.types", "_first_settings")})
#: Module values that are not a part of the calculation, or that ``_kernels`` puts in the key.
NOT_IN_KEY = frozenset(
    {
        ("flopshot.native", "_STATE"),
        ("flopshot.native", "_LOCK"),
    }
)

_STATE_NAME = re.compile("[0-9a-f]{20}")
_GROUP_NAME = re.compile("[0-9a-f]{2}")
_FILE_NAME = re.compile(r"[0-9a-f]{64}\.bin")
_TEMPORARY_NAME = re.compile(r"[0-9a-f]{32}\.tmp")
_USED = "used"
_PRUNED = "pruned"


class NoKey(Exception):
    """A value that this module does not know: no key, thus no store. The text tells which."""


# --------------------------------------------------------------------------- the folder


def default_folder() -> Path:
    """The folder of ``FLOPSHOT_DETECTIONS``, or ``FlopShot/detections`` in the cache folder of the
    user. It is not in the folder of the shot data."""
    value = os.environ.get(VARIABLE, "").strip()
    if value and not _is_off(value):
        return Path(value).expanduser().absolute()
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "FlopShot" / "detections"
    base = os.environ.get("XDG_CACHE_HOME")
    return (Path(base) if base else Path.home() / ".cache") / "flopshot" / "detections"


def _is_off(value: str) -> bool:
    return value.strip().lower() in ("off", "0", "no", "false")


# --------------------------------------------------------------------------- the source files


def _module_path(name: str) -> tuple[Path, bool] | None:
    """The source file of a module of the app and True for a package. None: no such module."""
    top, *parts = name.split(".")
    if top != "flopshot":
        return None
    base = Path(flopshot.__file__).parent.joinpath(*parts)
    if (base / "__init__.py").is_file():
        return base / "__init__.py", True
    if parts and base.with_name(base.name + ".py").is_file():
        return base.with_name(base.name + ".py"), False
    return None


def _statements(node: ast.AST, module: str) -> Iterator[ast.AST]:
    """The nodes of the source that can run: not the blocks ``if TYPE_CHECKING``, and not the
    functions of ``NOT_RUN``."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef) and (module, child.name) in NOT_RUN:
            continue
        if isinstance(child, ast.If) and ast.unparse(child.test) in (
            "TYPE_CHECKING",
            "typing.TYPE_CHECKING",
        ):
            for other in child.orelse:
                yield other
                yield from _statements(other, module)
            continue
        yield child
        yield from _statements(child, module)


def _imports(source: str, name: str, is_package: bool) -> set[str]:
    """The modules of the app that the source imports, also inside a function. ``NoKey``: the source
    imports a package whose version is not in the key, or it can load a module that this search does
    not see."""
    found: set[str] = set()
    for node in _statements(ast.parse(source), name):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.partition(".")[0]
                if top == "importlib" or (top == "flopshot" and alias.asname is None):
                    raise NoKey(f"{name}, line {node.lineno}: import {alias.name}")
                if top == "flopshot":
                    found.add(alias.name)
                elif not _is_library(top):
                    raise NoKey(f"{name}, line {node.lineno}: the package {top}")
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                up = name.split(".")
                up = up[: len(up) - node.level + (1 if is_package else 0)]
                base = ".".join([*up, base] if base else up)
            if base.partition(".")[0] == "importlib":
                raise NoKey(f"{name}, line {node.lineno}: import from {base}")
            if base.partition(".")[0] != "flopshot":
                if not _is_library(base):
                    raise NoKey(f"{name}, line {node.lineno}: the package {base}")
                continue
            for alias in node.names:
                full = f"{base}.{alias.name}"
                # A name that is not a module comes from the file of the package or of the module.
                found.add(base if _module_path(full) is None else full)
        elif isinstance(node, ast.Name) and node.id in ("__import__", "exec", "eval"):
            raise NoKey(f"{name}, line {node.lineno}: {node.id}")
    found.discard(name)
    return found


def _source(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _read_sources() -> dict[str, bytes]:
    """The source text of each module that the detector can run, by the name of the module."""
    out: dict[str, bytes] = {}
    todo = [START]
    while todo:
        name = todo.pop()
        if name in out:
            continue
        place = _module_path(name)
        if place is None:
            raise NoKey(f"the module {name} has no source file")
        out[name] = _source(place[0])
        todo.extend(_imports(out[name].decode("utf-8"), name, place[1]))
    return out


def detector_modules() -> tuple[str, ...]:
    """The names of the modules of the app whose source is in the key."""
    return tuple(sorted(_read_sources()))


def _data_files() -> list[tuple[str, Path]]:
    """The files in the folder of the detector that are not Python files (for example the model of
    a trained detector): the detector can read them."""
    place = _module_path(START)
    assert place is not None
    folder = place[0].parent
    return sorted(
        (path.relative_to(folder).as_posix(), path)
        for path in folder.rglob("*")
        if path.is_file()
        and path.suffix not in (".py", ".pyc")
        and "__pycache__" not in path.parts
        and not path.name.startswith(".")
    )


# --------------------------------------------------------------------------- the fingerprint


def _name_of(obj: Any) -> str:
    return f"{getattr(obj, '__module__', None)}.{getattr(obj, '__qualname__', None)}"


def _by_name(obj: Any) -> bool:
    """True if the name of a class or of a function gives this object: its module has it."""
    found: Any = sys.modules.get(getattr(obj, "__module__", None) or "")
    for part in (getattr(obj, "__qualname__", None) or "?").split("."):
        found = getattr(found, part, None)
    return found is obj


def _is_library(module: str | None) -> bool:
    """True for a module whose version is in the key: the Python library, NumPy and OpenCV."""
    top = (module or "").partition(".")[0]
    return top in sys.stdlib_module_names or top in ("numpy", "cv2")


class _Feed:
    """Adds values to a hash: their types and all their contents. ``modules``: the modules of the
    detector; a class or a function of a different module of the app or of a script is not known."""

    def __init__(self, modules: frozenset[str]) -> None:
        self.modules = modules
        self.h = hashlib.sha256()
        #: The functions whose contents are in the hash (``_LoadedCode.is_current``).
        self.functions: list[types.FunctionType] = []

    def text(self, kind: str, text: str) -> None:
        data = text.encode("utf-8", "surrogatepass")
        self.h.update(f"{kind}:{len(data)}:".encode())
        self.h.update(data)

    def value(self, v: Any) -> None:
        """``NoKey``: a type that is not known here."""
        t = type(v)
        if v is None or t in (bool, int):
            self.text(t.__name__, repr(v))
        elif t is str:
            self.text("str", v)
        elif t is float:
            self.h.update(b"float:" + struct.pack("<d", v))
        elif t is complex:
            self.h.update(b"complex:" + struct.pack("<dd", v.real, v.imag))
        elif t is types.EllipsisType:
            self.text("constant", "...")
        elif t is slice:
            self.text("constant", "slice")
            self.value((v.start, v.stop, v.step))
        elif isinstance(v, Path) and _is_library(t.__module__):
            # Relative to the checkout: two checkouts with the same code have the same keys.
            root = Path(flopshot.__file__).parents[2]
            inside = v.is_relative_to(root)
            self.text("path", v.relative_to(root).as_posix() if inside else str(v))
        elif t is bytes:
            self.h.update(f"bytes:{len(v)}:".encode() + v)
        elif t is np.ndarray:
            self.array(v)
        elif isinstance(v, np.generic) and _is_library(t.__module__) and not v.dtype.hasobject:
            self.text("scalar", v.dtype.str)
            self.h.update(v.tobytes())
        elif t in (tuple, list):
            self.h.update(f"{t.__name__}:{len(v)}:".encode())
            for item in v:
                self.value(item)
        elif t in (dict, types.MappingProxyType):
            self.h.update(f"dict:{len(v)}:".encode())
            for key, item in v.items():
                self.value(key)
                self.value(item)
        elif t in (set, frozenset):
            self.h.update(f"{t.__name__}:{len(v)}:".encode())
            for digest in sorted(self.apart(item) for item in v):
                self.h.update(digest)
        elif isinstance(v, enum.Enum) and self.known(t):
            self.text("enum", f"{_name_of(t)}.{v.name}")
        elif dataclasses.is_dataclass(v) and not isinstance(v, type) and self.known(t):
            names = [f.name for f in dataclasses.fields(v)]
            if set(getattr(v, "__dict__", ())) - set(names):
                raise NoKey(f"an object of {_name_of(t)} has values that are not fields")
            self.text("dataclass", f"{_name_of(t)}:{len(names)}")
            for name in names:
                self.text("field", name)
                self.value(getattr(v, name))
        else:
            raise NoKey(f"a value of the type {_name_of(t)}")

    def known(self, t: type) -> bool:
        return t.__module__ in self.modules and _by_name(t)

    def array(self, a: np.ndarray) -> None:
        if a.dtype.hasobject or a.dtype.names is not None:
            raise NoKey(f"an array of the type {a.dtype}")
        # The sequence in the memory can select a different loop of NumPy.
        self.text("array", f"{a.dtype.str}:{a.shape}:{a.flags.c_contiguous}")
        self.h.update(a.data if a.flags.c_contiguous and a.size else a.tobytes())

    def apart(self, v: Any) -> bytes:
        other = _Feed(self.modules)
        other.value(v)
        return other.h.digest()

    # The code of the loaded modules.

    def code(self, code: types.CodeType) -> None:
        self.text("code", f"{code.co_name}:{code.co_argcount}:{code.co_posonlyargcount}")
        self.text("code", f"{code.co_kwonlyargcount}:{code.co_flags}")
        self.h.update(code.co_code + code.co_exceptiontable)
        for names in (code.co_names, code.co_varnames, code.co_freevars, code.co_cellvars):
            self.text("names", repr(names))
        for const in code.co_consts:
            if isinstance(const, types.CodeType):
                self.code(const)
            else:
                self.value(const)

    def function(self, f: types.FunctionType) -> None:
        self.functions.append(f)
        self.text("function", _name_of(f))
        self.code(f.__code__)
        self.value(f.__defaults__)
        self.value(f.__kwdefaults__)
        if vars(f).keys() - {"__wrapped__"}:
            raise NoKey(f"the function {_name_of(f)} has attributes")
        for cell in f.__closure__ or ():
            self.member(cell.cell_contents, "")

    def member(self, v: Any, owner: str) -> None:
        """A value of a module or of a class. ``owner``: the name of the module that defines it.
        The contents of a class or a function are in the key one time: at its definition."""
        t = type(v)
        module = getattr(v, "__module__", None)
        if t is types.FunctionType:
            if module in self.modules and _globals_are_of(v, module):
                if module == owner or not _by_name(v):
                    self.function(v)
                else:
                    self.text("name", _name_of(v))
            elif _is_library(module) and _by_name(v):
                self.text("name", _name_of(v))
            elif _is_library(module) and _globals_are_of(v, module):
                self.function(v)  # for example the hook that ``typing`` gives to a protocol
            else:
                raise NoKey(f"the function {_name_of(v)}")
        elif isinstance(v, type):
            if not _by_name(v) and not _is_library(module):
                raise NoKey(f"the class {_name_of(v)}")
            if module in self.modules and module == owner:
                self.type(v)
            elif module in self.modules or _is_library(module):
                self.text("name", _name_of(v))
            else:
                raise NoKey(f"the class {_name_of(v)}")
        elif t is types.ModuleType:
            name = v.__name__
            if sys.modules.get(name) is not v or not (name in self.modules or _is_library(name)):
                raise NoKey(f"the module {name}")
            self.text("module", name)
        elif t in (staticmethod, classmethod):
            self.text("member", t.__name__)
            self.member(v.__func__, owner)
        elif t is property:
            for f in (v.fget, v.fset, v.fdel):
                self.member(f, owner)
        elif t is functools.partial:
            self.text("member", "partial")
            self.member(v.func, "")
            self.value(v.args)
            self.value(v.keywords)
        elif t in (types.BuiltinFunctionType, np.ufunc):
            self.text("name", f"{module}.{v.__name__}")
        elif t is functools._lru_cache_wrapper:
            self.text("member", "cache")
            self.member(v.__wrapped__, owner)
        elif t.__module__ in ("typing", "types", "collections.abc", "__future__"):
            self.text("typing", repr(v))
        elif t in (dict, list, tuple):
            self.h.update(f"{t.__name__}:{len(v)}:".encode())
            for item in v.items() if t is dict else v:
                self.member(item, "")
        else:
            self.value(v)

    def made_by_dataclass(self, f: types.FunctionType) -> None:
        self.functions.append(f)
        self.code(f.__code__)
        for v in (*(f.__defaults__ or ()), *(f.__kwdefaults__ or {}).values()):
            if v is getattr(dataclasses, "_HAS_DEFAULT_FACTORY", self):
                self.text("field", "a factory")  # ``type`` adds it
            else:
                self.member(v, "")

    def type(self, t: type) -> None:
        self.text("class", _name_of(t))
        for base in t.__mro__[1:]:
            self.text("base", _name_of(base))
        is_dataclass = "__dataclass_fields__" in vars(t)
        for name, v in sorted(vars(t).items()):
            if name in _CLASS_NAMES or isinstance(
                v, types.MemberDescriptorType | types.GetSetDescriptorType
            ):
                continue
            self.text("member", name)
            if name == "__dataclass_fields__":
                for f in v.values():
                    self.text("field", f"{f.name}:{f.init}:{f.repr}:{f.hash}:{f.compare}")
                    for default in (f.default, f.default_factory):
                        if default is dataclasses.MISSING:
                            self.text("field", "no default")
                        else:
                            self.member(default, "")
            elif name == "__dataclass_params__":
                self.text("params", repr(v))
            elif (
                is_dataclass
                and isinstance(v, types.FunctionType)
                and v.__code__.co_filename == "<string>"
            ):
                self.made_by_dataclass(v)
            else:
                self.member(v, t.__module__)


#: Names of a class that are not a part of a calculation, or that change during a run.
_CLASS_NAMES = frozenset(
    {
        *("__doc__", "__module__", "__annotations__", "__annotate__", "__annotate_func__"),
        *("__annotations_cache__", "__static_attributes__", "__firstlineno__", "_abc_impl"),
        *("__abstractmethods__", "__parameters__", "__protocol_attrs__", "__dict__"),
        *("__non_callable_proto_members__", "__weakref__", "__repr__"),
        "__slotnames__",  # ``pickle`` adds it
    }
)


def _globals_are_of(f: types.FunctionType, module: str) -> bool:
    """True if the function reads its global names from the loaded module."""
    return f.__globals__ is getattr(sys.modules.get(module), "__dict__", None)


# --------------------------------------------------------------------------- the state of the code


class _LoadedCode:
    """The state of the code of the detector in this process: ``digest``. ``is_current`` tells if a
    module value, a class member, an array of the modules, or the instructions or the default values
    of a function changed after that. It is fast, and it runs before each use of the store.

    It does not see a new value inside an object that stays, for example a field of a constant
    dataclass (``object.__setattr__``) or an element of a list in a tuple: a new object of
    ``StoredDetector`` sees it."""

    def __init__(self) -> None:
        sources = _read_sources()
        self.modules = frozenset(sources)
        feed = _Feed(self.modules)
        feed.text("format", str(FORMAT))
        for name in sorted(sources):
            feed.text("source", name)
            feed.value(sources[name])
        for name, path in _data_files():
            feed.text("data", name)
            feed.value(path.read_bytes())
        self._places: list[Any] = []
        self._changeable: list[tuple[Any, bytes]] = []
        for name in sorted(sources):
            module = importlib.import_module(name)
            self._places.append(vars(module))
            feed.text("module", name)
            for key, value in sorted(vars(module).items()):
                if (
                    (key.startswith("__") and key.endswith("__"))
                    or (name, key) in NOT_IN_KEY
                    or type(value) is logging.Logger
                ):
                    continue
                feed.text("key", key)
                try:
                    feed.member(value, name)
                except NoKey as exc:
                    raise NoKey(f"{name}.{key}: {exc}") from None
                if isinstance(value, type) and value.__module__ == name:
                    self._places.append(vars(value))
                elif type(value) in (np.ndarray, dict, list, set):
                    self._changeable.append((value, self._digest(value)))
        self.digest = feed.h.hexdigest()
        self._ids = [self._read(place) for place in self._places]
        # The objects stay alive: a new object cannot get the identity of an old one.
        self._objects = [list(place.values()) for place in self._places]
        self._functions = feed.functions
        self._parts = self._read_functions()

    @staticmethod
    def _read(place: Any) -> list[int]:
        return list(map(id, place.values()))

    def _read_functions(self) -> list[Any]:
        """The parts of the functions that a program can replace. A dictionary of default values
        can also change in its place."""
        parts: list[Any] = []
        for f in self._functions:
            named = f.__kwdefaults__
            parts += (f.__code__, f.__defaults__, named)
            if named:
                parts += named.values()
        return parts

    def _digest(self, value: Any) -> bytes:
        feed = _Feed(self.modules)
        feed.member(value, "")
        return feed.h.digest()

    def is_current(self) -> bool:
        try:
            parts = self._read_functions()
            return (
                all(
                    self._read(place) == ids
                    for place, ids in zip(self._places, self._ids, strict=True)
                )
                and len(parts) == len(self._parts)
                and all(map(operator.is_, parts, self._parts))
                and all(self._digest(value) == old for value, old in self._changeable)
            )
        except (NoKey, RuntimeError):  # RuntimeError: a different thread adds a name now
            return False


# --------------------------------------------------------------------------- the environment


@functools.cache
def _computer() -> str:
    """The versions and the processor: they do not change while the process runs."""
    core: Any = sys.modules.get("numpy._core._multiarray_umath")
    features = getattr(core, "__cpu_features__", None)
    parts = [
        platform.python_implementation(),
        sys.version,
        np.__version__,
        cv2.__version__,
        cv2.getBuildInformation(),
        cv2.getCPUFeaturesLine(),
        platform.platform(),
        platform.machine(),
        platform.processor(),
        repr(platform.libc_ver()) if sys.platform != "win32" else "",
        repr(sorted(features.items())) if isinstance(features, dict) else "",
    ]
    return repr(parts)


@functools.cache
def _threadpools() -> ThreadpoolController:
    return ThreadpoolController()


def _threads() -> str:
    """The BLAS libraries (their version, the code that they use for this processor and their number
    of threads) and the settings of OpenCV. A product of matrices can have different last bits with
    a different number of threads (``flopshot.blasthreads``)."""
    pools = [
        [str(pool.get(k)) for k in ("internal_api", "version", "architecture", "num_threads")]
        for pool in _threadpools().info()
        if pool.get("user_api") == "blas"
    ]
    return repr((sorted(pools), cv2.getNumThreads(), cv2.useOptimized(), cv2.ipp.useIPP()))


@functools.lru_cache(maxsize=4)
def _library(library: Any) -> str:
    """The compiled kernels: the hashes of the sources that are in the library, and the code for the
    processor. Not the files of the checkout: they can change after the load of the library. A
    library without the hashes: the hash of its file."""
    built_from = native_sources.text_in(library)
    if not built_from:
        built_from = hashlib.sha256(Path(library._name).read_bytes()).hexdigest()
    return f"compiled {built_from} AVX2 {library.flopshot_native_avx2()}"


def _kernels() -> str:
    library = native.status().library
    return "NumPy" if library is None else _library(library)


# --------------------------------------------------------------------------- the file


def _pack_value(v: Any, modules: frozenset[str]) -> Any:
    """The value as JSON. ``NoKey``: a type that the reader does not know."""
    t = type(v)
    if v is None or t in (bool, int, str):
        return v
    if t is float:
        return {"f": struct.pack(">d", v).hex()}
    if t is tuple:
        return [_pack_value(item, modules) for item in v]
    if isinstance(v, np.generic) and t.__module__ == "numpy" and v.dtype.kind in "biuf":
        return {"n": [v.dtype.str, v.tobytes().hex()]}
    if t is np.ndarray and v.dtype.kind in "biuf" and v.flags.c_contiguous:
        return {"a": [v.dtype.str, list(v.shape), bool(v.flags.writeable), v.tobytes().hex()]}
    known = t.__module__ in modules and _by_name(t)
    if known and isinstance(v, enum.Enum):
        return {"e": [t.__module__, t.__qualname__, v.name]}
    if known and dataclasses.is_dataclass(t):
        names = [f.name for f in dataclasses.fields(t)]
        if set(getattr(v, "__dict__", ())) - set(names):
            raise NoKey(f"an object of {_name_of(t)} has values that are not fields")
        fields = [_pack_value(getattr(v, name), modules) for name in names]
        return {"d": [t.__module__, t.__qualname__, names, fields]}
    raise NoKey(f"a result of the type {_name_of(t)}")


def _class_of(module: Any, name: Any, modules: frozenset[str]) -> Any:
    """A class of the modules of the detector. ``ValueError`` for each other name."""
    if module not in modules or not isinstance(name, str):
        raise ValueError("a class that is not a class of the detector")
    found = getattr(sys.modules.get(module), name, None)
    if not isinstance(found, type) or found.__module__ != module:
        raise ValueError(f"no class {name}")
    return found


def _unpack_value(v: Any, modules: frozenset[str]) -> Any:
    if v is None or type(v) in (bool, int, str):
        return v
    if type(v) is list:
        return tuple(_unpack_value(item, modules) for item in v)
    if type(v) is not dict or len(v) != 1:
        raise ValueError("not a value of a stored detection")
    ((kind, data),) = v.items()
    if kind == "f":
        return struct.unpack(">d", bytes.fromhex(data))[0]
    if kind in ("n", "a"):
        dtype = np.dtype(data[0])
        if dtype.kind not in "biuf":
            raise ValueError("not an array of numbers")
        if kind == "n":
            (scalar,) = np.frombuffer(bytes.fromhex(data[1]), dtype)
            return scalar
        array = np.frombuffer(bytes.fromhex(data[3]), dtype).reshape(data[1]).copy()
        array.flags.writeable = data[2]
        return array
    if kind == "e":
        cls = _class_of(data[0], data[1], modules)
        if not issubclass(cls, enum.Enum):
            raise ValueError("not an enum")
        return cls[data[2]]
    if kind == "d":
        cls = _class_of(data[0], data[1], modules)
        if not dataclasses.is_dataclass(cls):
            raise ValueError("not a dataclass")
        if data[2] != [f.name for f in dataclasses.fields(cls)] or len(data[3]) != len(data[2]):
            raise ValueError("the fields are not the fields of the class")
        # Not the constructor: ``__post_init__`` ran before the write, and it can change a value.
        out = object.__new__(cls)
        for name, item in zip(data[2], data[3], strict=True):
            object.__setattr__(out, name, _unpack_value(item, modules))
        return out
    raise ValueError("not a value of a stored detection")


def _head(key: str, body: bytes) -> bytes:
    checksum = hashlib.sha256(body).hexdigest()
    return f"flopshot detections {FORMAT} {key} {checksum}\n".encode()


def pack(key: str, result: FrameDetections, modules: frozenset[str]) -> bytes:
    """The bytes of a file. ``NoKey``: the result has a type that the reader does not know."""
    text = json.dumps(_pack_value(result, modules), separators=(",", ":"))
    body = zlib.compress(text.encode(), 6)
    return _head(key, body) + body


def unpack(key: str, data: bytes, modules: frozenset[str]) -> FrameDetections:
    """The result of a file: new objects. ``ValueError``: not the complete file of this key."""
    head, sep, body = data.partition(b"\n")
    if not sep or head + sep != _head(key, body):
        raise ValueError("not the complete file of this key")
    try:
        result = _unpack_value(json.loads(zlib.decompress(body)), modules)
    except Exception as exc:  # each error of the decoding: a new calculation
        raise ValueError(f"{type(exc).__name__}: {str(exc)[:200]}") from exc
    if type(result) is not FrameDetections:
        raise ValueError("not a result of a detector")
    return result


# --------------------------------------------------------------------------- the detector


class StoredDetector:
    """A detector that keeps the results of ``detector`` (default: ``ClassicDetector()``) on the
    disk. The module text tells the rules.

    ``folder``: the folder of the files. It is used also if ``FLOPSHOT_DETECTIONS`` is ``off``.
    ``None``: ``default_folder()``, and no store if the variable is ``off``.

    ``name``, ``version`` and each other attribute are those of the detector inside. Exception:
    ``detect_all`` (``analysis/pipeline.py`` looks for it) is never there, because it would go
    around the store. Only a ``ClassicDetector`` without attributes of its own is stored: the key
    does not know the code of another detector, which then calculates each time.

    ``hits`` and ``misses`` count the calls of ``detect`` of this object: from the disk, and
    calculated. ``not_kept``: the misses that the store could not keep (no key, no folder)."""

    def __init__(self, folder: Path | None = None, detector: ClassicDetector | None = None) -> None:
        self._detector = ClassicDetector() if detector is None else detector
        self._given = None if folder is None else Path(folder)
        off = folder is None and _is_off(os.environ.get(VARIABLE, ""))
        #: The folder of the files. ``None``: no store.
        self.folder: Path | None = None if off else (self._given or default_folder())
        self.hits = 0
        self.misses = 0
        self.not_kept = 0
        self._lock = threading.Lock()
        self._code: _LoadedCode | None = None
        self._used: set[str] = set()
        self._writes = 0
        self._errors = 0
        self._told: set[str] = set()

    def __reduce__(self) -> Any:
        """For a worker process: a new object with the same folder and its own counts."""
        return StoredDetector, (self._given, self._detector)

    @property
    def name(self) -> str:
        return self._detector.name

    @property
    def version(self) -> str:
        return self._detector.version

    def __getattr__(self, name: str) -> Any:
        # Only for a name that this object does not have.
        if name.startswith("_") or name == "detect_all":
            raise AttributeError(name)
        return getattr(self._detector, name)

    def detect(self, image: np.ndarray, context: DetectContext) -> FrameDetections:
        place = self._place(image, context)
        if place is not None:
            path, key, code, threads = place
            found = self._load(path, key, code)
            if found is not None:
                with self._lock:
                    self.hits += 1
                return found
        result = self._detector.detect(image, context)
        # The same check again: another thread can change a value during the calculation.
        kept = (
            place is not None
            and code.is_current()
            and _threads() == threads
            and self._store(path, key, code, result)
        )
        with self._lock:
            self.misses += 1
            self.not_kept += not kept
        return result

    # The key.

    def _place(
        self, image: np.ndarray, context: DetectContext
    ) -> tuple[Path, str, _LoadedCode, str] | None:
        """The file, the key, the state of the code and the threads of a call. None: no store for
        it."""
        if self.folder is None:
            return None
        try:
            if type(self._detector) is not ClassicDetector or vars(self._detector):
                raise NoKey("the detector is not a plain ClassicDetector")
            if type(context) is not DetectContext or type(image) is not np.ndarray:
                raise NoKey("the image or the context is not of the usual type")
            code, threads = self._current_code(), _threads()
            feed = _Feed(code.modules)
            for text in (code.digest, _computer(), threads, _kernels(), self.name, self.version):
                feed.value(text)
            feed.value(context)
            feed.array(image)
        except NoKey as exc:
            self._tell(f"no stored detections: {exc}")
            return None
        except Exception as exc:  # for example a source file that cannot be read
            self._tell(f"no stored detections: {type(exc).__name__}: {exc}")
            return None
        key = feed.h.hexdigest()
        return self.folder / code.digest[:20] / key[:2] / f"{key}.bin", key, code, threads

    def _current_code(self) -> _LoadedCode:
        with self._lock:
            if self._code is None or not self._code.is_current():
                self._code = None
                self._code = _LoadedCode()
            return self._code

    def _tell(self, text: str) -> None:
        """One line in the log for each reason."""
        with self._lock:
            if text in self._told:
                return
            self._told.add(text)
        log.warning("%s", text)

    # The files.

    def _load(self, path: Path, key: str, code: _LoadedCode) -> FrameDetections | None:
        try:
            data = path.read_bytes()
        except OSError:
            return None
        try:
            found = unpack(key, data, code.modules)
        except ValueError as exc:
            log.info("a damaged file of the stored detections: %s", exc)
            with contextlib.suppress(OSError):
                path.unlink()
            return None
        self._mark(path.parent.parent)
        return found

    def _mark(self, state: Path) -> None:
        """The time of the last use of a state of the code, for ``prune``: one time in a process."""
        with self._lock:
            if state.name in self._used:
                return
            self._used.add(state.name)
        with contextlib.suppress(OSError):
            (state / _USED).touch()

    def _store(self, path: Path, key: str, code: _LoadedCode, result: FrameDetections) -> bool:
        if self._errors >= ERRORS_MAX:
            return False
        try:
            data = pack(key, result, code.modules)
        except NoKey as exc:
            self._tell(f"a detection was not stored: {exc}")
            return False
        temporary = path.with_name(f"{uuid.uuid4().hex}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_bytes(data)
        except OSError as exc:
            with contextlib.suppress(OSError):
                temporary.unlink()
            with self._lock:
                self._errors += 1
                stop = self._errors == ERRORS_MAX
            if stop:
                self._tell(
                    "the detections of this process are not stored now, the folder "
                    f"cannot be written: {type(exc).__name__}: {exc.strerror}"
                )
            return False
        try:
            os.replace(temporary, path)
        except OSError:
            # Windows: a different process reads or writes the same file. It has the same contents.
            with contextlib.suppress(OSError):
                temporary.unlink()
            return path.is_file()
        with self._lock:
            self._errors = 0
            self._writes += 1
            look = self._writes % WRITES_PER_PRUNE == 1
        self._mark(path.parent.parent)
        if look and self.folder is not None:
            _prune_sometimes(self.folder, code.digest[:20])
        return True


# --------------------------------------------------------------------------- the size


def _entries(folder: str | Path) -> list[os.DirEntry[str]]:
    try:
        with os.scandir(folder) as entries:
            return list(entries)
    except OSError:
        return []


def _states(folder: Path) -> list[os.DirEntry[str]]:
    """The folders of the states of the code. Other files and folders are never touched."""
    return [
        e
        for e in _entries(folder)
        if _STATE_NAME.fullmatch(e.name) and e.is_dir(follow_symlinks=False)
    ]


def _files(state: str) -> list[tuple[float, int, str]]:
    """The time of the write, the size on the disk and the path of each file of a state."""
    out = []
    for group in _entries(state):
        if not _GROUP_NAME.fullmatch(group.name) or not group.is_dir(follow_symlinks=False):
            continue
        for e in _entries(group.path):
            if _FILE_NAME.fullmatch(e.name) or _TEMPORARY_NAME.fullmatch(e.name):
                with contextlib.suppress(OSError):
                    info = e.stat(follow_symlinks=False)
                    size = -(-info.st_size // BLOCK_BYTES) * BLOCK_BYTES
                    out.append((info.st_mtime, size, e.path))
    return out


def _remove_state(state: str) -> None:
    for _, _, path in _files(state):
        with contextlib.suppress(OSError):
            os.unlink(path)
    with contextlib.suppress(OSError):
        os.unlink(os.path.join(state, _USED))
    for group in _entries(state):
        if _GROUP_NAME.fullmatch(group.name):
            with contextlib.suppress(OSError):
                os.rmdir(group.path)
    with contextlib.suppress(OSError):
        os.rmdir(state)


def _last_use(state: str) -> float:
    for path in (os.path.join(state, _USED), state):
        with contextlib.suppress(OSError):
            return os.stat(path).st_mtime
    return 0.0


def prune(folder: Path, current: str | None = None, limit: int = LIMIT_BYTES) -> int:
    """If the files are larger than ``limit``: remove the states of the code, the one with the
    oldest use first and not ``current``, then the oldest files of ``current``, until
    ``KEEP_PART`` of the limit is used. It gives the size of the files that stay. It also removes
    the temporary files of processes that were stopped."""
    old = time.time() - TEMPORARY_OLD_S
    states: dict[str, list[tuple[float, int, str]]] = {}
    for state in _states(folder):
        states[state.path] = []
        for one in _files(state.path):
            if one[2].endswith(".tmp") and one[0] < old:
                with contextlib.suppress(OSError):
                    os.unlink(one[2])
            else:
                states[state.path].append(one)
    size = sum(one[1] for files in states.values() for one in files)
    if size <= limit:
        return size
    target = int(limit * KEEP_PART)
    others = sorted((s for s in states if os.path.basename(s) != current), key=_last_use)
    for state in others:
        if size <= target:
            return size
        _remove_state(state)
        size -= sum(one[1] for one in states.pop(state))
    for _, length, path in sorted(one for files in states.values() for one in files):
        if size <= target:
            break
        with contextlib.suppress(OSError):
            os.unlink(path)
            size -= length
    return size


def _prune_sometimes(folder: Path, current: str) -> None:
    """``prune``, if no process did it a short time before."""
    mark = folder / _PRUNED
    try:
        if 0.0 <= time.time() - mark.stat().st_mtime < PRUNE_PAUSE_S:
            return
    except OSError:
        pass
    with contextlib.suppress(OSError):
        mark.touch()
        prune(folder, current)


@dataclasses.dataclass(frozen=True, slots=True)
class Usage:
    """What the folder contains."""

    states: int
    files: int
    size: int


def usage(folder: Path) -> Usage:
    states = _states(folder)
    files = [one for state in states for one in _files(state.path)]
    return Usage(len(states), len(files), sum(one[1] for one in files))


def clear(folder: Path) -> Usage:
    """Remove the stored detections. Only files with the names of this module are removed. It gives
    what was removed."""
    before = usage(folder)
    for state in _states(folder):
        _remove_state(state.path)
    with contextlib.suppress(OSError):
        (folder / _PRUNED).unlink()
    with contextlib.suppress(OSError):
        folder.rmdir()  # only if it is empty
    after = usage(folder)
    return Usage(before.states - after.states, before.files - after.files, before.size - after.size)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m flopshot.analysis.detectstore",
        description="The stored detections of the evaluations (README, section "
        '"Stored detections").',
    )
    parser.add_argument("command", choices=("info", "clear"))
    command = parser.parse_args(argv).command
    folder = default_folder()
    if _is_off(os.environ.get(VARIABLE, "")):
        print(f"{VARIABLE} is off: evaluations do not store detections.")
    print(f"Folder: {folder}")
    found = clear(folder) if command == "clear" else usage(folder)
    verb = "Removed" if command == "clear" else "Stored"
    print(
        f"{verb}: {found.files} files, {found.size / 1e6:.1f} MB, "
        f"{found.states} states of the detector code (limit {LIMIT_BYTES / 1e6:.0f} MB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
