"""The compiled kernels of the shot analysis (issue #572): the library of ``software/host/native``.

The library is written in Rust. It calculates two parts of the detector that use most of its
time: ``geometry.undistort``, and the light of one sphere with its derivatives
(``shading._shade_pixels``). **Its results have the same bits as the NumPy code.** The NumPy code
stays: it is the reference, and the app uses it when the library is not there. Thus the library
changes only the time, and it changes no version of an algorithm.

Which code runs (``status``, and ``flopshot --env`` shows it):

- NumPy, if the environment variable ``FLOPSHOT_NATIVE`` is ``0``;
- NumPy, if the folder of the package has no library (the wheel ``py3-none-any``, or a checkout
  where nobody built it), if it does not load, or if its interface has a different version
  (``ABI``);
- NumPy, in a checkout, if the library is not from the Rust sources of the checkout
  (``native_sources``): it can give old results. An installed wheel has no sources and no such
  check: its build makes the library from the sources of the same package;
- else the library. It uses AVX2 if the processor has it; the results are the same without it.

The first call loads the library and writes one line in the log. README, section "The compiled
kernels", tells how to build it.

``undistort`` and ``shade_pixels`` examine their arrays before the call. They return None for an
array that the library cannot use (a different type, not contiguous): the caller then uses NumPy.
More than one thread can use the functions at the same time: the library has no state, and the
workspace (``ShadeBuffers``) belongs to the caller.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from flopshot import native_sources

log = logging.getLogger(__name__)

#: ``0``: use NumPy.
VARIABLE = "FLOPSHOT_NATIVE"
#: The interface that this module knows: ``ABI`` of ``native/src/lib.rs``.
ABI = 2
#: The name of the library in the folder of the package. ``hatch_build.py`` and
#: ``native/build_library.py`` have the same names. Not ``.so`` on Linux: Python looks at a file
#: with that end in a package as a module that it can import.
FILE_NAME = "_flopshot_native" + {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".elf")

#: The code of the kernels: the best code for the processor, or the code for each processor (only
#: for the tests: the results are the same).
BEST_CODE = 1
BASELINE_CODE = 0

#: The number of the values of a sphere (``kernels::SPHERE_VALUES``), of the arrays of the
#: workspace (``WORK_ARRAYS``) and of the derivatives (``DERIVATIVES``).
SPHERE_VALUES = 23
WORK_ARRAYS = 5
DERIVATIVES = 6
#: The indices of the lit samples have 32 bits.
_SAMPLES_MAX = 2**32 - 1

#: The command that builds the library, for the text of ``status``.
BUILD_COMMAND = "uv run python native/build_library.py"

_SIZE = ctypes.c_size_t
_CODE = ctypes.c_uint32
_PTR = ctypes.c_void_p
_FUNCTIONS = {
    "flopshot_undistort": [_CODE, _SIZE, _PTR, _PTR, _PTR, _PTR, _PTR, ctypes.c_uint32],
    "flopshot_shade_find": [_CODE, _PTR, _SIZE, *[_PTR] * 7],
    "flopshot_shade_light": [
        *(_CODE, _PTR, _SIZE, _PTR, _PTR, _PTR),
        *(_SIZE, _PTR, _PTR, _SIZE, _PTR, _SIZE, _PTR),
    ],
    "flopshot_shade_derivatives": [
        *(_CODE, _PTR, _SIZE, *[_PTR] * 6),
        *(_SIZE, _PTR, _PTR, _SIZE, _PTR),
    ],
}


class NativeError(RuntimeError):
    """The library reports an error: a fault of the program, not of the image."""


@dataclass(frozen=True, slots=True)
class Status:
    """The code that the analysis uses."""

    library: ctypes.CDLL | None
    #: One line for a person.
    text: str


def _open(path: Path) -> ctypes.CDLL:
    """The library with the types of its functions. ``OSError`` or ``AttributeError``: it is not
    a library that this module knows."""
    library = ctypes.CDLL(str(path))
    library.flopshot_native_abi.argtypes = []
    library.flopshot_native_abi.restype = ctypes.c_uint32
    found = int(library.flopshot_native_abi())
    if found != ABI:
        raise OSError(f"its interface has the version {found}, the app needs {ABI}")
    library.flopshot_native_avx2.argtypes = []
    library.flopshot_native_avx2.restype = ctypes.c_uint32
    for name, types in _FUNCTIONS.items():
        function = getattr(library, name)
        function.argtypes = types
        function.restype = ctypes.c_int64
    return library


def _hash_in(library: ctypes.CDLL) -> str:
    """The hash of the sources from which the library was built. Empty: it does not know it."""
    function = library.flopshot_native_sources
    function.argtypes, function.restype = [_PTR, _SIZE], ctypes.c_int64
    text = ctypes.create_string_buffer(256)
    length = _examine(function(ctypes.addressof(text), len(text)))
    return text.raw[:length].decode("ascii", "replace")


def load(path: Path | None = None, crate: Path = native_sources.CRATE) -> Status:
    """Look for the library and load it. Use ``status`` for the state of the process.

    ``crate``: the folder of the Rust sources. If it is there, the library must be from it."""
    if os.environ.get(VARIABLE, "").strip() == "0":
        return Status(None, f"NumPy ({VARIABLE} is 0)")
    path = Path(__file__).with_name(FILE_NAME) if path is None else path
    if not path.is_file():
        return Status(None, "NumPy (this installation has no compiled library)")
    try:
        library = _open(path)
        sources, built_from = native_sources.sources_hash(crate), _hash_in(library)
    except (OSError, AttributeError, NativeError) as exc:
        return Status(None, f"NumPy (the library {path.name} is not usable: {exc})")
    if sources is not None and built_from != sources:
        fault = "is not from the Rust sources of this checkout"
        if not built_from:
            fault = "does not tell its Rust sources"
        return Status(
            None,
            f"NumPy (the library {path.name} {fault}; to build it again, do this in "
            f"software/host: {BUILD_COMMAND})",
        )
    code = "AVX2" if library.flopshot_native_avx2() else "no AVX2"
    return Status(library, f"compiled library {path.name}, interface {ABI}, {code}")


class _State:
    """The state of the module, in one object (``blasthreads.py`` tells why)."""

    def __init__(self) -> None:
        self.status: Status | None = None


_STATE = _State()
_LOCK = threading.Lock()


def status() -> Status:
    """The code that this process uses. The first call loads the library."""
    found = _STATE.status
    if found is None:
        with _LOCK:
            found = _STATE.status
            if found is None:
                found = load()
                log.info("kernels of the analysis: %s", found.text)
                _STATE.status = found
    return found


def _usable(a: np.ndarray, dtype: type, size: int) -> bool:
    """True if the library can read ``size`` elements at the address of the array."""
    return (
        type(a) is np.ndarray
        and a.dtype == dtype
        and a.ndim == 1
        and a.size == size
        and a.flags.c_contiguous
        and a.flags.aligned
    )


def _examine(result: int) -> int:
    if result < 0:
        raise NativeError(f"the compiled kernel reports the error {result}")
    return result


def undistort(
    dist: tuple[float, ...],
    xd: np.ndarray,
    yd: np.ndarray,
    iterations: int,
    code: int = BEST_CODE,
) -> tuple[np.ndarray, np.ndarray] | None:
    """The Newton iterations of ``geometry.undistort``, or None: use NumPy."""
    library = status().library
    if library is None:
        return None
    xd, yd = np.asarray(xd, dtype=np.float64), np.asarray(yd, dtype=np.float64)
    if xd.shape != yd.shape or not all(
        type(a) is np.ndarray and a.flags.c_contiguous and a.flags.aligned for a in (xd, yd)
    ):
        return None
    coefficients = np.array(dist, dtype=np.float64)
    if coefficients.shape != (5,):
        return None
    x, y = np.empty(xd.shape, dtype=np.float64), np.empty(xd.shape, dtype=np.float64)
    _examine(
        library.flopshot_undistort(
            code,
            xd.size,
            xd.ctypes.data,
            yd.ctypes.data,
            x.ctypes.data,
            y.ctypes.data,
            coefficients.ctypes.data,
            iterations,
        )
    )
    return x, y


class ShadeBuffers:
    """The workspace of ``shade_pixels`` for ``size`` samples. One call at a time uses it."""

    __slots__ = ("size", "work", "lit", "edge", "cover")

    def __init__(self, size: int) -> None:
        self.size = size
        self.work = np.empty(WORK_ARRAYS * size, dtype=np.float64)
        self.lit = np.empty(size, dtype=np.uint32)
        self.edge = np.empty(size, dtype=np.float64)
        self.cover = np.empty(size, dtype=np.float64)


def shade_pixels(
    sphere: tuple[float, ...],
    rays: tuple[np.ndarray, np.ndarray, np.ndarray],
    weight: np.ndarray,
    owner: np.ndarray,
    n_pixels: int,
    buffers: ShadeBuffers | None = None,
    code: int = BEST_CODE,
) -> tuple[np.ndarray, Callable[[], np.ndarray] | None] | None:
    """The light of each pixel, and a function that gives the 6 derivatives of each pixel as an
    array (6, ``n_pixels``): for the light position, then for ``xc``, ``yc`` and ``rc``. None in
    place of the function: no sample has light. None in place of the pair: use NumPy.

    ``sphere``: the values in the sequence of ``kernels::Sphere``. The function of the derivatives
    is correct until the next call with the same ``buffers``."""
    library = status().library
    if library is None:
        return None
    n = weight.size
    if (
        n > _SAMPLES_MAX
        or not _usable(owner, np.int64, n)
        or not all(_usable(a, np.float64, n) for a in (*rays, weight))
    ):
        return None
    values = np.array(sphere, dtype=np.float64)
    if values.shape != (SPHERE_VALUES,):
        raise ValueError(f"a sphere has {SPHERE_VALUES} values, not {values.shape}")
    work = ShadeBuffers(n) if buffers is None or buffers.size < n else buffers
    on_edge = ctypes.c_int64(0)
    p_sphere, p_work, p_lit = values.ctypes.data, work.work.ctypes.data, work.lit.ctypes.data
    p_rays = tuple(a.ctypes.data for a in rays)
    p_weight, p_owner, p_cover = weight.ctypes.data, owner.ctypes.data, work.cover.ctypes.data
    found = _examine(
        library.flopshot_shade_find(
            *(code, p_sphere, n, *p_rays, p_work, p_lit),
            *(work.edge.ctypes.data, ctypes.addressof(on_edge)),
        )
    )
    # NumPy and not the library: the last bits of an arc cosine are not the same in each library.
    angles = np.arccos(work.edge[: on_edge.value])
    pixels = np.empty(n_pixels, dtype=np.float64)
    kept = _examine(
        library.flopshot_shade_light(
            *(code, p_sphere, n, p_weight, p_owner, p_work, found, p_lit, p_cover),
            *(angles.size, angles.ctypes.data, n_pixels, pixels.ctypes.data),
        )
    )
    if kept == 0:
        return pixels, None

    def derivatives() -> np.ndarray:
        # The names of this function keep the arrays of the addresses.
        out = np.empty((DERIVATIVES, n_pixels), dtype=np.float64)
        _examine(
            library.flopshot_shade_derivatives(
                *(code, values.ctypes.data, n, *(a.ctypes.data for a in rays)),
                *(weight.ctypes.data, owner.ctypes.data, work.work.ctypes.data),
                *(kept, work.lit.ctypes.data, work.cover.ctypes.data),
                *(n_pixels, out.ctypes.data),
            )
        )
        return out

    return pixels, derivatives
