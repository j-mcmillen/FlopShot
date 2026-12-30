"""The compiled kernels of the shot analysis (issue #572): the library of ``software/host/native``.

The library is written in Rust. It calculates the parts of the detector that use most of its
time: ``geometry.undistort``, the light of one sphere with its derivatives
(``shading._shade_pixels``), and for the dim ball images of stream mode the fit and the circle
through the edge pixels (``dimfit.minimise`` and ``dimfit.edge_circle``, issue #587).
**Its results have the same bits as the NumPy code** (for finite pixels: ``dimfit.py`` tells the
limit). The NumPy code stays: it is the reference,
and the app uses it when the library is not there. Thus the library changes only the time, and it
changes no version of an algorithm.

Which code runs (``status``, and ``flopshot --env`` shows it):

- NumPy, if the environment variable ``FLOPSHOT_NATIVE`` is ``0``;
- the library in the folder of the package;
- in a checkout, else the library in the store of this user (``native_store``, issue #582):
  ``native/build_library.py`` puts each library there too, for the other worktrees of git. An
  installed wheel never uses the store;
- else NumPy: the wheel ``py3-none-any``, or a checkout where nobody built the library.

The app does not use a library that does not load or whose interface has a different version
(``ABI``). In a checkout, it also does not use a library from other sources (``native_sources``):
other Rust sources give old results, and with other NumPy code the library hides the change of that
code. An installed wheel has no sources and no such check: its build makes the library from the
sources of the same package. The library uses AVX2 if the processor has it; the results are the
same without it.

The first call loads the library and writes one line in the log. README, section "The compiled
kernels", tells how to build it.

The functions examine their arrays before the call. They return None for an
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

from flopshot import native_sources, native_store

log = logging.getLogger(__name__)

#: ``0``: use NumPy.
VARIABLE = "FLOPSHOT_NATIVE"
#: The interface that this module knows: ``ABI`` of ``native/src/lib.rs``.
ABI = 4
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
#: The parameters of one dim ball image (``dimfit::PARAMETERS``).
DIM_PARAMETERS = 6
#: The settings of ``dim_circle`` (``dimcircle::CIRCLE_SETTINGS``), and the two numbers that give
#: them: the tolerances and the angle bins (``TOLERANCES``, ``ARC_BINS``).
CIRCLE_SETTINGS = 18
CIRCLE_SHAPE = (3, 64)
#: The indices of the lit samples have 32 bits.
_SAMPLES_MAX = 2**32 - 1

#: The command that builds the library, for the text of ``status``.
BUILD_COMMAND = "uv run python native/build_library.py"
#: After the name of a library of ``native_store``, in the text of ``status``.
IN_STORE = " of the store of this user"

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
    "flopshot_dim_circle": [_CODE, _PTR, _SIZE, _SIZE, _SIZE, _CODE, _SIZE, *[_PTR] * 5],
    "flopshot_dim_minimise": [
        *(_CODE, _PTR, _PTR, _SIZE, _CODE, _CODE, _CODE),
        *(_SIZE, *[_PTR] * 7, _SIZE, _PTR, _PTR, _PTR),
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


def _fault_of_sources(built_from: str, crate: Path, any_reference: bool) -> str | None:
    """Why the checkout does not use a library with this text (``native_sources.text_in``)."""
    again = f"to build it again, do this in software/host: {BUILD_COMMAND}"
    wanted = native_sources.built_text(crate)
    if wanted is None or built_from == wanted:
        return None
    if not built_from:
        return f"does not tell its Rust sources; {again}"
    if built_from.partition("-")[0] != wanted.partition("-")[0]:
        return f"is not from the Rust sources of this checkout; {again}"
    if any_reference:
        return None
    return (
        "is from a different version of the NumPy code of the kernels; if the results of that code "
        f"changed, change the Rust code too; {again}"
    )


def _examine_library(path: Path, place: str, crate: Path, any_reference: bool) -> Status:
    name = path.name + place
    try:
        library = _open(path)
        built_from = native_sources.text_in(library)
    except (OSError, AttributeError) as exc:
        # The text goes into problem reports: without the folder of the user.
        text = str(exc).replace(repr(str(path))[1:-1], path.name).replace(str(path), path.name)
        return Status(None, f"NumPy (the library {name} is not usable: {text})")
    fault = _fault_of_sources(built_from, crate, any_reference)
    if fault is not None:
        return Status(None, f"NumPy (the library {name} {fault})")
    code = "AVX2" if library.flopshot_native_avx2() else "no AVX2"
    return Status(library, f"compiled library {name}, interface {ABI}, {code}")


def load(
    path: Path | None = None, crate: Path = native_sources.CRATE, *, any_reference: bool = False
) -> Status:
    """Look for the library and load it. Use ``status`` for the state of the process.

    ``path``: the library in the folder of the package. ``crate``: the folder of the Rust sources.
    If it is there, the library must be from it, and the store of the user is examined too.
    ``any_reference``: also use a library that was built with other NumPy code (only for the tests
    that compare the two)."""
    if os.environ.get(VARIABLE, "").strip() == "0":
        return Status(None, f"NumPy ({VARIABLE} is 0)")
    path = Path(__file__).with_name(FILE_NAME) if path is None else path
    fault: Status | None = None
    if path.is_file():
        found = _examine_library(path, "", crate, any_reference)
        if found.library is not None:
            return found
        fault = found
    wanted = native_sources.built_text(crate)
    if wanted is not None:
        for shared in native_store.find(FILE_NAME, wanted, ABI):
            found = _examine_library(shared, IN_STORE, crate, any_reference)
            if found.library is not None:
                native_store.note_use(shared)
                return found
            fault = fault or found
    return fault or Status(None, "NumPy (this installation has no compiled library)")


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


def dim_minimise(
    settings: np.ndarray,
    table: np.ndarray,
    iterations: int,
    trials: int,
    move: bool,
    pixels: tuple[np.ndarray, ...],
    use: np.ndarray,
    p: np.ndarray,
    code: int = BEST_CODE,
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """The result of ``dimfit.minimise``, or None: use NumPy. ``pixels``: the unit rays (3), the
    grey level, the background and its hidden part. ``ValueError``: ``p`` does not have one row of
    ``DIM_PARAMETERS`` for each ball image."""
    library = status().library
    if library is None:
        return None
    n = use.size
    if (
        len(pixels) != 6
        or not all(_usable(a, np.float64, n) for a in pixels)
        or not _usable(use, np.bool_, n)
        or p.dtype != np.float64
    ):
        return None
    if p.ndim != 2 or p.shape[1] != DIM_PARAMETERS:
        raise ValueError(f"{DIM_PARAMETERS} parameters for each ball image, not {p.shape}")
    out = np.array(p, dtype=np.float64, order="C")
    residuals = np.empty(n, dtype=np.float64)
    matrix = np.empty((out.size, out.size), dtype=np.float64)
    _examine(
        library.flopshot_dim_minimise(
            *(code, settings.ctypes.data, table.ctypes.data, table.size),
            *(iterations, trials, int(move), n, *(a.ctypes.data for a in pixels)),
            *(use.ctypes.data, len(out), out.ctypes.data),
            *(residuals.ctypes.data, matrix.ctypes.data),
        )
    )
    return out, residuals, matrix


def dim_circle(
    settings: np.ndarray,
    shape: tuple[int, int],
    newton_steps: int,
    edges: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
    circle: tuple[float, float, float],
    code: int = BEST_CODE,
) -> tuple[float, ...] | None:
    """The result of ``dimfit.edge_circle``: the circle and its arc, or an empty tuple: no circle.
    None: use NumPy. ``shape``: the number of the tolerances and of the angle bins, which give the
    number of the ``settings``. ``edges``: the places (2) and the directions (2) of the edge pixels.
    ``ValueError``: the library has arrays for other settings."""
    library = status().library
    n = edges[0].size
    if library is None or not all(_usable(a, np.float64, n) for a in edges):
        return None
    if not _usable(settings, np.float64, CIRCLE_SETTINGS) or tuple(shape) != CIRCLE_SHAPE:
        raise ValueError(
            f"the library needs {CIRCLE_SETTINGS} settings with {CIRCLE_SHAPE[0]} tolerances and "
            f"{CIRCLE_SHAPE[1]} angle bins (native/src/dimcircle.rs), not {settings.size} with "
            f"{shape[0]} tolerances and {shape[1]} angle bins"
        )
    values = np.array([*circle, 0.0], dtype=np.float64)
    found = _examine(
        library.flopshot_dim_circle(
            *(code, settings.ctypes.data, settings.size, *shape, newton_steps, n),
            *(*(a.ctypes.data for a in edges), values.ctypes.data),
        )
    )
    return tuple(values.tolist()) if found else ()
