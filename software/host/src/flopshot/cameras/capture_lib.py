"""The compiled reader of the stream cameras (issue #603): the library of ``native/capture``.

The library reads a camera with an ``IMFSourceReader`` of Media Foundation and gives the JPEG bytes
that the camera sent. It decodes nothing. A callback of Windows takes the arrival time, asks for
the next frame, and puts this one in a queue of the library. Thus a pause of Python (its lock, or
a long calculation) loses no frame until the queue is full: then the oldest frame goes away, and
``stats`` counts it. ``read`` and ``read_all`` wait in the library without the lock of Python.
``read_all`` gives all the frames that wait. Thus a thread that was late needs the lock only one
time for all of them, and not one or more times for each (issue #675).

``open_source`` is a ``SourceFactory`` of ``capture_source.py``. The number of the lost frames, the
frame times and the silence of a camera are the work of the camera layer: a lost camera can also
give no error, only no frames.

**The library is optional.** ``library_state`` tells if it is there, and if not, the reason and the
command that builds it. The app then uses DirectShow. It is not there:

- on a system that is not Windows;
- if the environment variable ``FLOPSHOT_CAPTURE_LIBRARY`` is ``0``;
- if nobody built it. As for the kernels of the analysis (``flopshot.native``), a checkout uses the
  library in the folder of the package, else the one of the store of this user (``native_store``);
- if its interface has a different version (``ABI``), or, in a checkout, if other sources made it.

The import of this module loads no library. Each camera is a number of the library: a call after
the ``close``, or with a wrong number, is an error and not an access to free memory.
"""

from __future__ import annotations

import ctypes
import logging
import math
import os
import sys
import threading
import weakref
from dataclasses import dataclass
from pathlib import Path

from flopshot import native_sources, native_store
from flopshot.cameras.capture_source import (
    CONTROL_NAMES,
    CaptureSourceError,
    CaptureSourceLost,
    ControlValue,
    Sample,
    SourceStats,
)

log = logging.getLogger(__name__)

#: ``0``: do not use the library.
VARIABLE = "FLOPSHOT_CAPTURE_LIBRARY"
#: ``1``: the scheduler class "Capture" for the threads of Windows that bring the frames, see
#: ``open_source``. For a trial in the app.
MMCSS_VARIABLE = "FLOPSHOT_CAPTURE_MMCSS"
#: The interface that this module knows: ``ABI`` of ``native/capture/src/lib.rs``.
ABI = 2
#: The name in the folder of the package; ``native/build_library.py`` has the same.
FILE_NAME = "_flopshot_capture.dll"
#: The folder of the sources in a checkout. An installed wheel does not have it.
CRATE = native_sources.CRATE / "capture"
BUILD_COMMAND = "uv run python native/build_library.py"

#: The size of the queue: about 2 s of frames at 120 frames each second (5 to 12 MB, only while
#: Python is late). A frame of the stream mode stays 4 s in the ring (ring.py): a frame that comes
#: 2 s late is still of use.
QUEUE_FRAMES = 256
#: The longest time of ``close``. The release of a camera that sends no frames needs 4.3 s.
CLOSE_LIMIT_S = 5.0
#: The buffer of one camera at the start. It becomes larger for a larger frame.
_BUFFER_BYTES = 1 << 20
#: The most frames of one ``read_all``. Python has its lock during the work on them: 64 frames are
#: some milliseconds.
BATCH_FRAMES = 64
#: Windows frequently gives two frames directly one after the other (blocks of 16 ms, see
#: frameclock.py). ``read_all`` waits this time after the first one and then takes the two.
GATHER_US = 1000

#: The results of the functions (``lib.rs``).
_ERROR_ARGUMENT, _ERROR_HANDLE, _ERROR_WINDOWS = -1, -3, -4
_READ_TIMEOUT, _READ_FRAME, _READ_CLOSED, _READ_ENDED, _READ_TOO_LARGE = range(5)

#: What failed at the open (``reader::Stage``).
_STAGES = {
    1: "Media Foundation does not start",
    2: "Windows cannot open the camera",
    3: "Windows makes no reader for the camera",
    4: "the camera does not have the format",
    5: "the stream does not start",
}
#: The usual errors, for a person.
_REASONS = {
    0x80070002: "no camera has this link",
    0x80070003: "no camera has this link",
    0x80070005: "no access: the privacy settings of Windows can block the camera",
    0xC00D3704: "a different program uses the camera",
    0xC00D3E84: "the stream ended",
    0xC00D3E85: "the camera is closed",
    0xC00D3EA2: "the camera is gone",
    0xC00D3EA3: "a different program took the camera",
}


class _OpenReport(ctypes.Structure):
    _fields_ = [("stage", ctypes.c_int32), ("hr", ctypes.c_int32), ("detail", ctypes.c_char * 240)]


class _FrameInfo(ctypes.Structure):
    _fields_ = [
        ("arrival_ns", ctypes.c_int64),
        ("stamp_ns", ctypes.c_int64),
        ("bytes", ctypes.c_uint64),
        ("discontinuity", ctypes.c_int32),
        ("hr", ctypes.c_int32),
    ]


class _BatchInfo(ctypes.Structure):
    _fields_ = [
        ("count", ctypes.c_uint64),
        ("dropped", ctypes.c_uint64),
        ("bytes", ctypes.c_uint64),
        ("hr", ctypes.c_int32),
    ]


_I32, _U32, _I64, _SIZE, _PTR = (
    ctypes.c_int32,
    ctypes.c_uint32,
    ctypes.c_int64,
    ctypes.c_size_t,
    ctypes.c_void_p,
)
_FORMAT = [ctypes.c_wchar_p, _SIZE, _U32, _U32, ctypes.c_double, _U32]
_FUNCTIONS = {
    "flopshot_capture_sources": [_PTR, _SIZE],
    "flopshot_capture_now": [],
    "flopshot_capture_open": [*_FORMAT, _U32, _PTR],
    "flopshot_capture_open_file": [*_FORMAT, _PTR],
    "flopshot_capture_read": [_I64, _U32, _PTR, _PTR, _SIZE],
    "flopshot_capture_read_all": [_I64, _U32, _U32, _PTR, _PTR, _SIZE, _PTR, _SIZE],
    "flopshot_capture_stats": [_I64, _PTR],
    "flopshot_capture_control_get": [_I64, _U32, _PTR, _PTR],
    "flopshot_capture_control_set": [_I64, _U32, _I32, _I32, _PTR],
    "flopshot_capture_close": [_I64, _U32],
}


@dataclass(frozen=True, slots=True)
class LibraryState:
    """``library`` is None: ``text`` tells the user why, and how to get it."""

    library: ctypes.CDLL | None
    text: str

    @property
    def available(self) -> bool:
        return self.library is not None


def _load_library(path: Path) -> ctypes.CDLL:
    """The library with the types of its functions. ``OSError`` or ``AttributeError``: it is not
    a library that this module knows."""
    library = ctypes.CDLL(str(path))
    library.flopshot_capture_abi.argtypes = []
    library.flopshot_capture_abi.restype = _U32
    found = int(library.flopshot_capture_abi())
    if found != ABI:
        raise OSError(f"its interface has the version {found}, the app needs {ABI}")
    for name, types in _FUNCTIONS.items():
        function = getattr(library, name)
        function.argtypes, function.restype = types, _I64
    return library


def _sources_of(library: ctypes.CDLL) -> str:
    """The hash that the build put into the library. Empty: a build without the script."""
    text = ctypes.create_string_buffer(256)
    length = library.flopshot_capture_sources(ctypes.addressof(text), len(text))
    return text.raw[: max(0, length)].decode("ascii", "replace")


def _examine(path: Path, place: str, wanted: str | None) -> LibraryState:
    name = path.name + place
    try:
        library = _load_library(path)
        built_from = _sources_of(library)
    except (OSError, AttributeError) as exc:
        # The text goes into problem reports: without the folder of the user.
        text = str(exc).replace(repr(str(path))[1:-1], path.name).replace(str(path), path.name)
        return LibraryState(None, f"the library {name} is not usable: {text}{_again(wanted)}")
    if wanted is not None and built_from != wanted:
        text = f"the library {name} is not from the sources of this checkout{_again(wanted)}"
        return LibraryState(None, text)
    return LibraryState(library, f"compiled library {name}, interface {ABI}")


def _again(wanted: str | None) -> str:
    """The command that builds the library. An installed wheel has no sources to build."""
    return "" if wanted is None else f". To build it, do this in software/host: {BUILD_COMMAND}"


def load(path: Path | None = None, crate: Path = CRATE) -> LibraryState:
    """Look for the library and load it. Use ``library_state`` for the state of the process.

    ``path``: the library in the folder of the package. ``crate``: the folder of the sources. If it
    is there, the library must be from it, and the store of the user is examined too."""
    if sys.platform != "win32":
        return LibraryState(None, "the compiled reader is only for Windows")
    if os.environ.get(VARIABLE, "").strip() == "0":
        return LibraryState(None, f"the compiled reader is off ({VARIABLE} is 0)")
    path = Path(native_sources.__file__).with_name(FILE_NAME) if path is None else path
    wanted = native_sources.sources_hash(crate)
    fault: LibraryState | None = None
    if path.is_file():
        found = _examine(path, "", wanted)
        if found.available:
            return found
        fault = found
    if wanted is not None:
        for shared in native_store.find(FILE_NAME, wanted, ABI):
            found = _examine(shared, " of the store of this user", wanted)
            if found.available:
                native_store.note_use(shared)
                return found
            fault = fault or found
    if fault is not None:
        return fault
    return LibraryState(None, f"this installation has no compiled reader{_again(wanted)}")


class _Process:
    """The state of the module, in one object."""

    def __init__(self) -> None:
        self.state: LibraryState | None = None


_PROCESS = _Process()
_LOCK = threading.Lock()


def library_state() -> LibraryState:
    """The library of this process. The first call loads it and writes one line in the log."""
    with _LOCK:
        if _PROCESS.state is None:
            _PROCESS.state = load()
            log.info("reader of the stream cameras: %s", _PROCESS.state.text)
        return _PROCESS.state


def _reason(hr: int) -> str:
    code = hr & 0xFFFFFFFF
    known = _REASONS.get(code)
    return f"{known} (0x{code:08X})" if known else f"error 0x{code:08X} of Windows"


def _limit_ms(timeout_s: float) -> int:
    return min(max(0, math.ceil(timeout_s * 1000)), 0xFFFFFFFF)


def _release(library: ctypes.CDLL, handle: int) -> None:
    """The end of a camera: ``close``, or the end of the object or of the process without it."""
    if library.flopshot_capture_close(handle, int(CLOSE_LIMIT_S * 1000)) == 1:
        log.warning("the release of a camera needs more than %.0f s: it goes on", CLOSE_LIMIT_S)


class LibrarySource:
    """A ``CaptureSource``: one open camera of the library. ``open_source`` makes it."""

    def __init__(self, library: ctypes.CDLL, handle: int) -> None:
        self._library = library
        self._handle = handle
        self._buffer = ctypes.create_string_buffer(_BUFFER_BYTES)
        self._infos = (_FrameInfo * BATCH_FRAMES)()
        self._reading = threading.Lock()  # the buffers belong to one read
        self._last = SourceStats(0, 0, 0)
        # Also without ``close``, for example at the end of the process: the camera stops.
        self._finish = weakref.finalize(self, _release, library, handle)

    def read(self, timeout_s: float) -> Sample | None:
        limit_ms = _limit_ms(timeout_s)
        info = _FrameInfo()
        with self._reading:
            while True:
                result = self._library.flopshot_capture_read(
                    *(self._handle, limit_ms, ctypes.addressof(info)),
                    *(ctypes.addressof(self._buffer), len(self._buffer)),
                )
                if result != _READ_TOO_LARGE:
                    break
                self._buffer = ctypes.create_string_buffer(2 * info.bytes)
            if result == _READ_FRAME:
                data = ctypes.string_at(self._buffer, info.bytes)
                return Sample(data, info.arrival_ns, info.stamp_ns, info.discontinuity != 0)
        self._no_frame(result, info.hr)
        return None

    def read_all(self, timeout_s: float) -> tuple[list[Sample], int]:
        limit_ms = _limit_ms(timeout_s)
        batch = _BatchInfo()
        with self._reading:
            while True:
                result = self._library.flopshot_capture_read_all(
                    *(self._handle, limit_ms, GATHER_US, ctypes.addressof(batch)),
                    *(ctypes.addressof(self._infos), BATCH_FRAMES),
                    *(ctypes.addressof(self._buffer), len(self._buffer)),
                )
                if result != _READ_TOO_LARGE:
                    break
                self._buffer = ctypes.create_string_buffer(2 * batch.bytes)
            if result == _READ_FRAME:
                samples = []
                start = ctypes.addressof(self._buffer)
                for info in self._infos[: batch.count]:
                    size = info.bytes
                    data = ctypes.string_at(start, size)
                    start += size
                    samples.append(
                        Sample(data, info.arrival_ns, info.stamp_ns, info.discontinuity != 0)
                    )
                return samples, batch.dropped
        self._no_frame(result, batch.hr)
        return [], 0

    def _no_frame(self, result: int, hr: int) -> None:
        """A read without a frame: nothing for a timeout and after ``close``, else an error."""
        if result in (_READ_TIMEOUT, _READ_CLOSED, _ERROR_HANDLE):  # a wrong handle: closed
            return
        if result == _READ_ENDED:
            code = hr & 0xFFFFFFFF
            raise CaptureSourceLost(f"the camera stopped: {_reason(code)}", code)
        raise CaptureSourceError(f"the reader reports the error {result}")

    def stats(self) -> SourceStats:
        """After ``close``: the last numbers before it."""
        numbers = (ctypes.c_uint64 * 3)()
        if self._library.flopshot_capture_stats(self._handle, ctypes.addressof(numbers)) == 0:
            self._last = SourceStats(*numbers)
        return self._last

    def _control(self, name: str) -> int:
        if name not in CONTROL_NAMES:
            raise KeyError(f"unknown control {name}")
        return CONTROL_NAMES.index(name)

    def _examine(self, result: int, hr: int, action: str) -> None:
        if result == _ERROR_WINDOWS:
            raise CaptureSourceError(f"{action}: {_reason(hr)}", hr & 0xFFFFFFFF)
        if result == _ERROR_HANDLE:
            raise CaptureSourceError(f"{action}: the camera is closed")
        if result != 0:
            raise CaptureSourceError(f"{action}: the reader reports the error {result}")

    def get_control(self, name: str) -> ControlValue:
        values, hr = (_I32 * 7)(), _I32()
        result = self._library.flopshot_capture_control_get(
            *(self._handle, self._control(name), ctypes.addressof(values), ctypes.addressof(hr))
        )
        self._examine(result, hr.value, f"cannot read the control {name}")
        return ControlValue(*values[:4])

    def set_control(self, name: str, value: int, flags: int) -> None:
        hr = _I32()
        result = self._library.flopshot_capture_control_set(
            *(self._handle, self._control(name), value, flags, ctypes.addressof(hr))
        )
        self._examine(result, hr.value, f"cannot set the control {name} to {value}")

    def close(self) -> None:
        if self._finish.alive:
            self.stats()
        self._finish()


def open_source(
    link: str,
    width: int,
    height: int,
    rate: float,
    *,
    frames: int = QUEUE_FRAMES,
    mmcss: bool | None = None,
) -> LibrarySource:
    """Open a camera and start its stream: a ``SourceFactory``. The camera must have an MJPG type
    with exactly this size and this rate.

    ``mmcss``: the threads of the reader get the class "Capture" of the scheduler of Windows. It is
    not the default: the loss under load (#603) was measured without it. None: the environment
    variable ``FLOPSHOT_CAPTURE_MMCSS`` decides."""
    library = _library()
    if mmcss is None:
        mmcss = os.environ.get(MMCSS_VARIABLE, "").strip() == "1"
    report = _OpenReport()
    handle = library.flopshot_capture_open(
        *(link, _units(link), width, height, rate, frames, int(mmcss), ctypes.addressof(report))
    )
    return _opened(library, handle, report, f"MJPG {width}x{height} with {rate:g} frames/s")


def _open_file(path: Path, width: int, height: int, rate: float, frames: int) -> LibrarySource:
    """As ``open_source`` with a video file (MJPG): only for the tests."""
    library = _library()
    report = _OpenReport()
    handle = library.flopshot_capture_open_file(
        *(str(path), _units(str(path)), width, height, rate, frames, ctypes.addressof(report))
    )
    return _opened(library, handle, report, f"MJPG {width}x{height} with {rate:g} frames/s")


def _library() -> ctypes.CDLL:
    state = library_state()
    if state.library is None:
        raise CaptureSourceError(state.text)
    return state.library


def _units(text: str) -> int:
    """The length for Windows: the UTF-16 units."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _opened(library: ctypes.CDLL, handle: int, report: _OpenReport, wanted: str) -> LibrarySource:
    if handle > 0:
        return LibrarySource(library, handle)
    if handle == _ERROR_ARGUMENT:
        raise CaptureSourceError(f"the reader refuses the values of the camera ({wanted})")
    if handle != _ERROR_WINDOWS:
        raise CaptureSourceError(f"the reader reports the error {handle}")
    text, way_out = _STAGES.get(report.stage, "the camera does not open"), ""
    if report.stage == 4:
        rates = report.detail.decode("utf-8", "replace")
        text += f" {wanted}" + (f" (only with {rates} frames/s)" if rates else "")
        way_out = ". Or use the option --camera-backend dshow"
    raise CaptureSourceError(f"{text}: {_reason(report.hr)}{way_out}", report.hr & 0xFFFFFFFF)
