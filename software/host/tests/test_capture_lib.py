"""The compiled reader of the stream cameras (``flopshot.cameras.capture_lib``, issue #603).

**No test opens a camera**: the links here cannot exist. A video file is in the place of a camera
for the complete path from Windows to Python. The tests that need the library are skipped if nobody
built it (README, section "The compiled reader of the stream cameras"). With
``FLOPSHOT_TEST_NATIVE=require`` (the job ``kernels`` of the workflow ``host.yml``), a library that
is not there is a failure. The other tests use a fake library. The tests of the loading do not read
or write the store of the user.
"""

from __future__ import annotations

import ctypes
import gc
import logging
import os
import runpy
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest

from flopshot import native_sources, native_store
from flopshot.cameras import capture_check, capture_lib
from flopshot.cameras.capture_source import (
    CONTROL_NAMES,
    CaptureSourceError,
    CaptureSourceLost,
    ControlValue,
    Sample,
    SourceFactory,
    SourceStats,
)

HOST = Path(__file__).resolve().parents[1]
CATEGORY = "{e5323777-f976-4f5b-9b55-b94699c46e44}"
#: No camera can have this link.
NO_CAMERA = rf"\\?\usb#vid_0000&pid_0000&mi_00#flopshot-test-no-camera#{CATEGORY}\global"
SIZE = (1280, 800)
RATE = 120.0
PICTURE = b"\xff\xd8picture\xff\xd9"


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> ctypes.CDLL:
    """The library that the app would use, also if the variable switches it off for this run."""
    monkeypatch.delenv(capture_lib.VARIABLE, raising=False)
    state = capture_lib.load()
    if state.library is None:
        required = os.environ.get("FLOPSHOT_TEST_NATIVE", "").strip() == "require"
        if required and sys.platform == "win32":
            pytest.fail(f"FLOPSHOT_TEST_NATIVE is require, but: {state.text}")
        pytest.skip(state.text)
    monkeypatch.setattr(capture_lib._PROCESS, "state", state)
    return state.library


@pytest.fixture(scope="module")
def film(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """200 frames with a different grey level each."""
    path = tmp_path_factory.mktemp("film") / "film.avi"
    if not capture_lib.load().available:
        return path  # the fixture ``library`` skips the test
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), RATE, SIZE)
    for level in range(200):
        writer.write(np.full((SIZE[1], SIZE[0], 3), level, np.uint8))
    writer.release()
    return path


def _open(film: Path, frames: int = 400) -> capture_lib.LibrarySource:
    return capture_lib._open_file(film, *SIZE, RATE, frames)


# ------------------------------------------------------------------------------ the real library


def test_the_frames_go_from_windows_to_python(library: ctypes.CDLL, film: Path) -> None:
    source = _open(film)
    before = time.perf_counter_ns()
    samples = []
    with pytest.raises(CaptureSourceLost) as end:
        while (sample := source.read(10.0)) is not None:
            samples.append(sample)
    assert end.value.code == 0xC00D3E84  # the end of the file, after the last frame
    assert len(samples) == 200
    for level, sample in enumerate(samples):
        assert sample.data.startswith(b"\xff\xd8") and sample.data.endswith(b"\xff\xd9")
        assert abs(sample.stamp_ns - level * 1e9 / RATE) < 1e6
        assert not sample.discontinuity
    for level in (0, 77, 199):
        data = np.frombuffer(samples[level].data, np.uint8)
        grey = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
        assert grey.shape == SIZE[::-1] and abs(float(grey.mean()) - level) < 2
    arrivals = [s.arrival_ns for s in samples]
    assert arrivals == sorted(arrivals)
    assert before - 5e9 < arrivals[0] and arrivals[-1] <= time.perf_counter_ns()
    assert source.stats() == SourceStats(200, 0, 0)
    source.close()


def test_a_full_queue_drops_the_oldest_frames(library: ctypes.CDLL, film: Path) -> None:
    source = _open(film, frames=8)
    end = time.monotonic() + 20
    while source.stats().received < 200 and time.monotonic() < end:
        time.sleep(0.005)
    assert source.stats() == SourceStats(200, 192, 8)
    first, second = source.read(1.0), source.read(1.0)
    assert first is not None and second is not None
    assert first.discontinuity and not second.discontinuity
    assert round(first.stamp_ns * RATE / 1e9) == 192
    source.close()


def test_a_batch_has_the_frames_of_the_single_reads(library: ctypes.CDLL, film: Path) -> None:
    single, batch = _open(film), _open(film)
    wanted: list[Sample] = []
    with pytest.raises(CaptureSourceLost):
        while (sample := single.read(10.0)) is not None:
            wanted.append(sample)
    got: list[Sample] = []
    calls = 0
    with pytest.raises(CaptureSourceLost) as end:
        while True:
            samples, dropped = batch.read_all(10.0)
            assert 1 <= len(samples) <= capture_lib.BATCH_FRAMES and dropped == 0
            got += samples
            calls += 1
            time.sleep(0.02)  # a late reader: the frames wait
    assert end.value.code == 0xC00D3E84
    assert calls < 200
    parts = [[(s.data, s.stamp_ns, s.discontinuity) for s in part] for part in (got, wanted)]
    assert parts[0] == parts[1] and len(got) == 200
    assert [s.arrival_ns for s in got] == sorted(s.arrival_ns for s in got)
    single.close()
    batch.close()
    assert batch.read_all(5.0)[0] == []


def test_a_batch_after_a_full_queue_tells_the_dropped_frames(
    library: ctypes.CDLL, film: Path
) -> None:
    source = _open(film, frames=8)
    end = time.monotonic() + 20
    while source.stats().received < 200 and time.monotonic() < end:
        time.sleep(0.005)
    samples, dropped = source.read_all(1.0)
    assert dropped == 192
    assert [round(s.stamp_ns * RATE / 1e9) for s in samples] == list(range(192, 200))
    assert [s.discontinuity for s in samples] == [True] + 7 * [False]
    source.close()


def test_a_close_is_quick_and_the_second_does_nothing(library: ctypes.CDLL, film: Path) -> None:
    source = _open(film, frames=4)
    assert source.read(10.0) is not None
    start = time.monotonic()
    source.close()
    assert time.monotonic() - start < 4.0
    stats = source.stats()
    assert stats.received >= 1
    source.close()
    assert source.read(5.0) is None and source.stats() == stats
    assert time.monotonic() - start < 4.5
    with pytest.raises(CaptureSourceError, match="the camera is closed"):
        source.get_control("gain")


def test_many_threads_use_a_camera_that_closes(library: ctypes.CDLL, film: Path) -> None:
    faults: list[BaseException] = []

    def use(source: capture_lib.LibrarySource) -> None:
        try:
            while source.read(10.0) is not None:
                source.stats()
                with pytest.raises(CaptureSourceError):
                    source.get_control("exposure")  # a file has no controls
        except CaptureSourceLost:
            pass
        except BaseException as exc:
            faults.append(exc)

    for k in range(12):
        source = _open(film, frames=4)
        threads = [threading.Thread(target=use, args=(source,)) for _ in range(3)]
        for thread in threads:
            thread.start()
        time.sleep(0.002 * k)
        source.close()
        for thread in threads:
            thread.join(5.0)
            assert not thread.is_alive()
    assert faults == []


def test_a_source_without_a_close_stops(library: ctypes.CDLL, film: Path) -> None:
    source = _open(film, frames=4)
    handle = source._handle
    numbers = (ctypes.c_uint64 * 3)()
    assert library.flopshot_capture_stats(handle, ctypes.addressof(numbers)) == 0
    del source
    gc.collect()
    assert library.flopshot_capture_stats(handle, ctypes.addressof(numbers)) == -3


def test_only_the_exact_format_is_good(library: ctypes.CDLL, film: Path) -> None:
    with pytest.raises(CaptureSourceError, match=r"MJPG 1280x800 .*only with 120\.000 frames/s"):
        capture_lib._open_file(film, *SIZE, 119.88, 4)
    with pytest.raises(CaptureSourceError, match="MJPG 640x480.*--camera-backend dshow") as error:
        capture_lib._open_file(film, 640, 480, RATE, 4)
    assert "only with" not in str(error.value) and error.value.code == 0xC00D36B4


def _process_state() -> tuple[int, int]:
    """The private bytes and the number of the handles of this process."""
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    process = ctypes.c_void_p(kernel32.GetCurrentProcess())
    counters = (ctypes.c_size_t * 10)()  # PROCESS_MEMORY_COUNTERS_EX
    size = ctypes.sizeof(counters)
    assert kernel32.K32GetProcessMemoryInfo(process, ctypes.byref(counters), size)
    handles = ctypes.c_uint32()
    assert kernel32.GetProcessHandleCount(process, ctypes.byref(handles))
    return counters[9], handles.value


def test_a_camera_that_does_not_exist_is_a_clean_error(library: ctypes.CDLL) -> None:
    """Many times: an open that fails keeps nothing."""

    def fail(link: str) -> CaptureSourceError:
        with pytest.raises(CaptureSourceError) as error:
            capture_lib.open_source(link, *SIZE, RATE)
        return error.value

    first = fail(NO_CAMERA)
    assert "Windows cannot open the camera" in str(first)
    assert first.code is not None and first.code & 0x80000000
    assert fail("not a link").code is not None
    fail(NO_CAMERA)
    memory, handles = _process_state()
    for _ in range(12):
        fail(NO_CAMERA)
    more_memory, more_handles = _process_state()
    assert more_handles - handles < 12 and more_memory - memory < 4 << 20


def test_the_check_of_the_wheel_opens_no_camera(library: ctypes.CDLL, tmp_path: Path) -> None:
    """``tools/wheel_smoke.py --reader compiled``."""
    smoke = runpy.run_path(str(HOST / "tools" / "wheel_smoke.py"))
    command = [sys.executable, "-c", smoke["OPEN_NO_CAMERA"]]
    env = dict(os.environ)
    text = smoke["run"](command, cwd=tmp_path, env=env, limit_s=60)
    assert text.startswith("reader  compiled library") and "Windows cannot open the camera" in text
    with pytest.raises(smoke["SmokeError"], match="does not reach Windows"):
        env[capture_lib.VARIABLE] = "0"
        smoke["run"](command, cwd=tmp_path, env=env, limit_s=60)


def test_many_open_and_close_cycles_leak_nothing(library: ctypes.CDLL, film: Path) -> None:
    for _ in range(5):
        _open(film, frames=4).close()
    memory, handles = _process_state()
    for _ in range(40):
        _open(film, frames=4).close()
    more_memory, more_handles = _process_state()
    assert more_handles - handles < 20 and more_memory - memory < 16 << 20


def test_the_values_of_an_open_are_examined(library: ctypes.CDLL) -> None:
    for link, width, height, rate, frames in (
        ("", 1280, 800, 120.0, 4),
        (NO_CAMERA, 0, 800, 120.0, 4),
        (NO_CAMERA, 1280, 800, 0.0, 4),
        (NO_CAMERA, 1280, 800, float("nan"), 4),
        (NO_CAMERA, 1280, 800, 120.0, 0),
        (NO_CAMERA, 1280, 800, 120.0, 1 << 20),
    ):
        with pytest.raises(CaptureSourceError, match="refuses the values"):
            capture_lib.open_source(link, width, height, rate, frames=frames)


def test_a_wrong_handle_and_a_null_pointer_are_errors(library: ctypes.CDLL) -> None:
    info, numbers = capture_lib._FrameInfo(), (ctypes.c_uint64 * 8)()
    a, b = ctypes.addressof(info), ctypes.addressof(numbers)
    for handle in (0, -1, 1 << 40, -(1 << 63)):
        assert library.flopshot_capture_read(handle, 5000, a, b, 64) == -3
        assert library.flopshot_capture_stats(handle, b) == -3
        assert library.flopshot_capture_control_get(handle, 0, b, a) == -3
        assert library.flopshot_capture_control_set(handle, 0, 1, 2, a) == -3
        assert library.flopshot_capture_close(handle, 1000) == -3
    assert library.flopshot_capture_read(1, 0, None, b, 64) == -1
    assert library.flopshot_capture_read(1, 0, a, None, 64) == -1
    assert library.flopshot_capture_stats(1, None) == -1
    assert library.flopshot_capture_control_get(1, 99, b, a) == -1
    assert library.flopshot_capture_sources(None, 64) == -1
    assert library.flopshot_capture_sources(b, 5) == -1


def test_the_clock_is_the_one_of_python(library: ctypes.CDLL) -> None:
    """The same counter with the same rounding: the time of the library is between two times of
    Python, and it is one that Python can give."""
    kernel32 = ctypes.WinDLL("kernel32")
    frequency = ctypes.c_int64()
    assert kernel32.QueryPerformanceFrequency(ctypes.byref(frequency))
    closest = 1 << 62
    for _ in range(2000):
        before = time.perf_counter_ns()
        now = library.flopshot_capture_now()
        after = time.perf_counter_ns()
        assert before <= now <= after
        closest = min(closest, after - before)
        ticks = -(-now * frequency.value // 1_000_000_000)
        assert now == ticks * 1_000_000_000 // frequency.value
    assert closest < 100_000


# ------------------------------------------------------------------------------ a fake library


class FakeLibrary:
    """The functions of the library for one camera, with prepared answers of the reads."""

    def __init__(self, reads: list[Any], *, close: int = 0, open_report: Any = None) -> None:
        self.reads, self.close_result, self.open_report = reads, close, open_report
        self.opened: tuple = ()
        self.limits: list[int] = []
        self.closed: list[tuple[int, int]] = []
        self.controls: dict[int, tuple[int, int]] = {0: (-13, 2), 2: (15, 2)}

    def flopshot_capture_open(self, link: str, length: int, *args: Any) -> int:
        self.opened = (link, length, *args[:-1])
        if self.open_report is None:
            return 7
        report = capture_lib._OpenReport.from_address(args[-1])
        result, report.stage, report.hr, report.detail = self.open_report
        return result

    def flopshot_capture_read(self, handle: int, limit: int, info: int, data: int, n: int) -> int:
        assert handle == 7
        self.limits.append(limit)
        answer = self.reads[0]
        out = capture_lib._FrameInfo.from_address(info)
        if isinstance(answer, bytes):
            out.bytes = len(answer)
            if len(answer) > n:
                return 4
            ctypes.memmove(data, answer, len(answer))
            out.arrival_ns, out.stamp_ns, out.discontinuity = 11, 22, 1
            answer = 1
        elif isinstance(answer, tuple):
            answer, out.hr = answer
        self.reads.pop(0)
        return answer

    def flopshot_capture_read_all(
        self, handle: int, limit: int, gather: int, batch: int, infos: int, most: int, *data: int
    ) -> int:
        self.limits.append(limit)
        place, size = data
        answer = self.reads[0]
        out = capture_lib._BatchInfo.from_address(batch)
        if isinstance(answer, list):
            count = 0
            while answer and count < most and len(answer[0]) <= size:
                picture = answer.pop(0)
                ctypes.memmove(place, picture, len(picture))
                place, size = place + len(picture), size - len(picture)
                at = infos + count * ctypes.sizeof(capture_lib._FrameInfo)
                info = capture_lib._FrameInfo.from_address(at)
                info.bytes, info.arrival_ns, info.stamp_ns = len(picture), 11, 22
                info.discontinuity = int(count == 0)
                count += 1
            if not count:
                out.bytes = len(answer[0])
                return 4
            out.count, out.dropped = count, 3
            if not answer:
                self.reads.pop(0)
            return 1
        if isinstance(answer, tuple):
            answer, out.hr = answer
        self.reads.pop(0)
        return answer

    def flopshot_capture_stats(self, handle: int, out: int) -> int:
        if self.closed:
            return -3
        (ctypes.c_uint64 * 3).from_address(out)[:] = [5, 2, 1]
        return 0

    def flopshot_capture_control_get(self, handle: int, control: int, out: int, hr: int) -> int:
        if control not in self.controls:
            ctypes.c_int32.from_address(hr).value = -2147024891
            return -4
        value, flags = self.controls[control]
        (ctypes.c_int32 * 7).from_address(out)[:] = [value, flags, -20, 40, 1, 0, 3]
        return 0

    def flopshot_capture_control_set(self, handle: int, n: int, v: int, f: int, hr: int) -> int:
        self.controls[n] = (v, f)
        return 0 if v < 1000 else -2

    def flopshot_capture_close(self, handle: int, limit_ms: int) -> int:
        self.closed.append((handle, limit_ms))
        return self.close_result


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Callable[..., FakeLibrary]:
    def make(*reads: Any, **options: Any) -> FakeLibrary:
        library = FakeLibrary(list(reads), **options)
        state = capture_lib.LibraryState(library, "a fake library")  # type: ignore[arg-type]
        monkeypatch.setattr(capture_lib._PROCESS, "state", state)
        return library

    return make


def test_the_factory_and_the_reads(fake: Callable[..., FakeLibrary]) -> None:
    library = fake(PICTURE, 0, 2, (3, -1072875772), -2)
    factory: SourceFactory = capture_lib.open_source
    source = factory(NO_CAMERA + "\U0001f3cc", 1280, 800, 120.0)
    # The length is in the units of Windows; the queue has 256 frames, no scheduler class.
    assert library.opened == (
        NO_CAMERA + "\U0001f3cc",
        len(NO_CAMERA) + 2,
        1280,
        800,
        120.0,
        256,
        0,
    )
    sample = source.read(0.0101)
    assert sample is not None
    assert (sample.data, sample.arrival_ns, sample.stamp_ns) == (PICTURE, 11, 22)
    assert sample.discontinuity is True and type(sample.data) is bytes
    assert source.read(-1.0) is None and source.read(1e12) is None
    assert library.limits == [11, 0, 0xFFFFFFFF]
    with pytest.raises(CaptureSourceLost, match="a different program uses the camera") as error:
        source.read(1.0)
    assert error.value.code == 0xC00D3704
    with pytest.raises(CaptureSourceError, match="the error -2"):
        source.read(1.0)


def test_a_frame_that_is_larger_than_the_buffer(fake: Callable[..., FakeLibrary]) -> None:
    large = b"\xff\xd8" + bytes(range(256)) * 3000 + b"\xff\xd9"
    fake(large, PICTURE)
    source = capture_lib.open_source(NO_CAMERA, 1280, 800, 120.0)
    first, second = source.read(1.0), source.read(1.0)
    assert first is not None and first.data == large
    assert second is not None and second.data == PICTURE


def test_the_batches_of_a_library(fake: Callable[..., FakeLibrary]) -> None:
    large = b"\xff\xd8" + bytes(1 << 21) + b"\xff\xd9"
    library = fake([PICTURE, b"\xff\xd8x", large, PICTURE], 0, 2, -3, (3, -1072875772), -2)
    source = capture_lib.open_source(NO_CAMERA, 1280, 800, 120.0)
    samples, dropped = source.read_all(0.0101)
    assert [s.data for s in samples] == [PICTURE, b"\xff\xd8x"] and dropped == 3
    assert [s.discontinuity for s in samples] == [True, False]
    assert {(s.arrival_ns, s.stamp_ns) for s in samples} == {(11, 22)}
    assert [s.data for s in source.read_all(1.0)[0]] == [large, PICTURE]  # a larger buffer
    for _ in range(3):  # a timeout, a closed camera, a wrong handle
        assert source.read_all(1.0)[0] == []
    assert library.limits[0] == 11
    with pytest.raises(CaptureSourceLost, match="a different program uses the camera"):
        source.read_all(1.0)
    with pytest.raises(CaptureSourceError, match="the error -2"):
        source.read_all(1.0)


@pytest.mark.parametrize(("value", "wanted"), [(None, 0), ("0", 0), ("1", 1)])
def test_the_scheduler_class_is_a_trial(
    fake: Callable[..., FakeLibrary],
    monkeypatch: pytest.MonkeyPatch,
    value: str | None,
    wanted: int,
) -> None:
    monkeypatch.delenv(capture_lib.MMCSS_VARIABLE, raising=False)
    if value is not None:
        monkeypatch.setenv(capture_lib.MMCSS_VARIABLE, value)
    library = fake()
    capture_lib.open_source(NO_CAMERA, 1280, 800, 120.0)
    assert library.opened[-1] == wanted


def test_the_controls_have_names(fake: Callable[..., FakeLibrary]) -> None:
    library = fake()
    source = capture_lib.open_source(NO_CAMERA, 1280, 800, 120.0)
    assert source.get_control("exposure") == ControlValue(-13, 2, -20, 40)
    source.set_control("gain", 3, 2)
    assert library.controls[CONTROL_NAMES.index("gain")] == (3, 2)
    with pytest.raises(CaptureSourceError, match="control focus: no access") as error:
        source.get_control("focus")
    assert error.value.code == 0x80070005
    with pytest.raises(CaptureSourceError, match="cannot set the control gain to 1000"):
        source.set_control("gain", 1000, 2)
    with pytest.raises(KeyError, match="zoom"):
        source.get_control("zoom")


def test_one_close_and_the_numbers_after_it(
    fake: Callable[..., FakeLibrary], caplog: pytest.LogCaptureFixture
) -> None:
    library = fake(close=1)
    source = capture_lib.open_source(NO_CAMERA, 1280, 800, 120.0)
    source.close()
    assert "it goes on" in caplog.text
    source.close()
    del source
    gc.collect()
    assert library.closed == [(7, 5000)]
    source = capture_lib.open_source(NO_CAMERA, 1280, 800, 120.0)
    library.closed.clear()
    source.close()
    assert source.stats() == SourceStats(5, 2, 1)


@pytest.mark.parametrize(
    ("report", "text", "code"),
    [
        ((-4, 2, -2147024894, b""), "no camera has this link", 0x80070002),
        ((-4, 4, -1072875852, b"30.000, 60.000"), "only with 30.000, 60.000 fr", 0xC00D36B4),
        ((-4, 5, -5, b""), "the stream does not start: error 0xFFFFFFFB", 0xFFFFFFFB),
        ((-4, 99, -5, b""), "the camera does not open", 0xFFFFFFFB),
        ((-2, 0, 0, b""), "the error -2", None),
        ((-1, 0, 0, b""), "refuses the values", None),
    ],
)
def test_the_text_of_an_open_that_fails(
    fake: Callable[..., FakeLibrary], report: Any, text: str, code: int | None
) -> None:
    library = fake(open_report=report)
    with pytest.raises(CaptureSourceError, match=text) as error:
        capture_lib.open_source(NO_CAMERA, 1280, 800, 120.0)
    assert error.value.code == code and library.closed == []


# ------------------------------------------------------------------------------ the loader


@pytest.fixture
def no_library(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The place of a library that is not there, no store, and the rules of Windows."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv(capture_lib.VARIABLE, raising=False)
    monkeypatch.setenv(native_store.VARIABLE, "off")
    return tmp_path / capture_lib.FILE_NAME


def test_each_reason_has_a_text(no_library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    missing = capture_lib.load(no_library)
    assert not missing.available and "no compiled reader" in missing.text
    assert capture_lib.BUILD_COMMAND in missing.text and "\n" not in missing.text
    # An installed wheel has no sources: the command does not help there.
    wheel = capture_lib.load(no_library, no_library.parent / "no-crate")
    assert not wheel.available and capture_lib.BUILD_COMMAND not in wheel.text
    monkeypatch.setenv(capture_lib.VARIABLE, "0")
    assert "FLOPSHOT_CAPTURE_LIBRARY is 0" in capture_lib.load().text
    monkeypatch.setattr(sys, "platform", "linux")
    assert "only for Windows" in capture_lib.load().text


@pytest.mark.skipif(sys.platform != "win32", reason="a library of Windows")
def test_a_damaged_library_is_not_used(no_library: Path) -> None:
    no_library.write_bytes(b"not a library")
    state = capture_lib.load(no_library)
    assert not state.available and "is not usable" in state.text
    assert str(no_library.parent) not in state.text and no_library.parent.name not in state.text


def test_only_a_library_from_these_sources_is_used(
    no_library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    no_library.write_bytes(b"in place of a library")
    built_from = [native_sources.sources_hash(capture_lib.CRATE)]
    monkeypatch.setattr(capture_lib, "_load_library", lambda path: SimpleNamespace())
    monkeypatch.setattr(capture_lib, "_sources_of", lambda library: built_from[0])
    assert capture_lib.load(no_library).available
    for other in ("", "0" * 64):
        built_from[0] = other
        state = capture_lib.load(no_library)
        assert not state.available and "not from the sources of this checkout" in state.text
        assert capture_lib.BUILD_COMMAND in state.text
        assert capture_lib.load(no_library, no_library.parent / "no-crate").available


def test_a_checkout_uses_the_library_of_the_store(
    no_library: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(native_store.VARIABLE, str(tmp_path / "store"))
    monkeypatch.setattr(capture_lib, "_load_library", lambda path: SimpleNamespace(path=path))
    text = native_sources.sources_hash(capture_lib.CRATE)
    assert text is not None
    monkeypatch.setattr(capture_lib, "_sources_of", lambda library: text)
    made = tmp_path / "made"
    made.write_bytes(b"in place of a library")
    shared = native_store.share(made, capture_lib.FILE_NAME, text, capture_lib.ABI)
    state = capture_lib.load(no_library)
    assert state.library is not None and state.library.path == shared
    assert "of the store of this user" in state.text
    assert not capture_lib.load(no_library, tmp_path / "no-crate").available  # a wheel


def test_a_library_with_a_different_interface_is_not_used(
    library: ctypes.CDLL, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(native_store.VARIABLE, "off")
    path = Path(library._name)
    assert capture_lib.load(path).available
    assert capture_lib._sources_of(library) == native_sources.sources_hash(capture_lib.CRATE)
    monkeypatch.setattr(capture_lib, "ABI", capture_lib.ABI + 1)
    assert f"version {capture_lib.ABI - 1}, the app needs" in capture_lib.load(path).text


def test_the_state_is_found_one_time_and_has_one_log_line(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(capture_lib, "_PROCESS", capture_lib._Process())
    monkeypatch.setenv(capture_lib.VARIABLE, "0")
    monkeypatch.setattr(sys, "platform", "win32")
    with caplog.at_level(logging.INFO, logger=capture_lib.log.name):
        first = capture_lib.library_state()
        assert capture_lib.library_state() is first
    assert [r.getMessage() for r in caplog.records] == [
        f"reader of the stream cameras: {first.text}"
    ]
    with pytest.raises(CaptureSourceError, match="FLOPSHOT_CAPTURE_LIBRARY is 0"):
        capture_lib.open_source(NO_CAMERA, 1280, 800, 120.0)


def test_the_import_loads_no_library() -> None:
    code = (
        "from flopshot.cameras import capture_lib as c, capture_check\n"
        "assert c._PROCESS.state is None"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)


# ------------------------------------------------------------------------------ the build


@pytest.fixture
def builder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """``build_library.py`` of a copy of the project for Windows, with a store of its own."""
    package = tmp_path / "src" / "flopshot"
    ignore = shutil.ignore_patterns("target")
    shutil.copytree(native_sources.CRATE, tmp_path / "native", ignore=ignore)
    package.mkdir(parents=True)
    for module in (native_sources, native_store):
        shutil.copy(str(module.__file__), package)
    monkeypatch.setenv(native_store.VARIABLE, str(tmp_path / "store"))
    script = tmp_path / "native" / "build_library.py"
    tools = runpy.run_path(str(script))["main"].__globals__
    tools["LIBRARIES"] = (tools["KERNELS"], tools["CAPTURE"])
    tools["_examine"] = lambda library, what: 1
    yield tools


def test_the_hash_has_the_versions_of_the_dependencies(builder: dict[str, Any]) -> None:
    """Without it, the app uses an old library after a security update of a dependency."""
    capture, kernels = builder["CAPTURE"].crate, builder["KERNELS"].crate
    before = native_sources.sources_hash(capture), native_sources.sources_hash(kernels)
    assert before[0] == native_sources.sources_hash(capture_lib.CRATE)
    for crate in (capture, kernels):
        lock = crate / "Cargo.lock"
        data = lock.read_bytes().replace(b"\r\n", b"\n")
        lock.write_bytes(data.replace(b"\n", b"\r\n"))
        assert native_sources.sources_hash(crate) in before
        lock.write_bytes(data + b"# a new version\n")
    # The kernels have no dependency: their stored libraries stay valid.
    assert native_sources.sources_hash(kernels) == before[1]
    assert native_sources.sources_hash(capture) != before[0]


def test_the_names_of_the_build_are_those_of_the_app(builder: dict[str, Any]) -> None:
    what = builder["CAPTURE"]
    assert what.file_name == capture_lib.FILE_NAME
    lib = (capture_lib.CRATE / "src" / "lib.rs").read_text(encoding="utf-8")
    assert f'option_env!("{what.variable}")' in lib
    assert f"pub const ABI: u32 = {capture_lib.ABI};" in lib
    assert (HOST / capture_lib.BUILD_COMMAND.rsplit(" ", 1)[1]).is_file()
    # The kernels keep their hash, and thus the stored detections: this crate is not in it.
    before = native_sources.sources_hash(what.crate.parent)
    assert before == native_sources.sources_hash()
    (what.crate / "src" / "lib.rs").write_text("changed", encoding="utf-8")
    assert native_sources.sources_hash(what.crate.parent) == before
    assert native_sources.sources_hash(what.crate) != native_sources.sources_hash(capture_lib.CRATE)


@pytest.mark.parametrize("broken", ["kernels", "capture"])
def test_a_fault_of_one_build_does_not_stop_the_other(
    builder: dict[str, Any], tmp_path: Path, broken: str, capsys: pytest.CaptureFixture[str]
) -> None:
    made = tmp_path / "made"
    made.write_bytes(b"in place of a library")

    def build(crate: Path, target: Path, what: Any) -> Path:
        assert target == crate / "target"
        if what.key == broken:
            raise builder["BuildError"]("a fault")
        return made

    builder["build"] = build
    assert builder["main"]([]) == 1
    text = capsys.readouterr()
    libraries = {what.key: what for what in builder["LIBRARIES"]}
    bad = libraries.pop(broken)
    ((other, good),) = libraries.items()
    assert f"{bad.title}: a fault" in text.err and f"not done: {bad.title}\n" in text.err
    assert f"{good.title}: src/flopshot/{good.file_name}" in text.out
    assert (builder["PACKAGE"] / good.file_name).is_file()
    assert not (builder["PACKAGE"] / bad.file_name).exists()
    (stored,) = (tmp_path / "store").glob("*/*")
    assert stored.name == good.file_name
    # Only one of them, and the copy for the other checkouts without a build.
    assert builder["main"](["--only", other]) == 0
    assert builder["main"](["--only", other, "--share"]) == 0
    assert builder["main"](["--share"]) == 1


def test_only_the_reader_uses_the_network(
    builder: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands = {}

    def run(command: list[str], **options: Any) -> SimpleNamespace:
        what = "capture" if options["cwd"].name == "capture" else "kernels"
        commands[what] = (command, options["env"])
        return SimpleNamespace(returncode=1, stdout="stopped")

    monkeypatch.setattr(shutil, "which", lambda name: name)
    monkeypatch.setattr(subprocess, "run", run)
    assert builder["main"]([]) == 1
    assert all("--locked" in command for command, _ in commands.values())
    assert "--offline" in commands["kernels"][0] and "--offline" not in commands["capture"][0]
    env = commands["capture"][1]
    assert env["FLOPSHOT_CAPTURE_SOURCES"] == native_sources.sources_hash(capture_lib.CRATE)


# ------------------------------------------------------------------------------ the bench check


def _stamps(lost: dict[int, int], count: int = 2000, period: float = 8.29e6) -> np.ndarray:
    """Sample times in blocks of 16 ms. ``lost``: the number of the lost frames before a frame."""
    steps = np.array([1 + lost.get(k, 0) for k in range(count)])
    line = np.cumsum(steps) * period
    return (np.ceil(line / 16e6) * 16e6).astype(np.int64)


def test_the_check_counts_the_lost_frames() -> None:
    lost = {500: 1, 900: 7, 1950: 57}
    found = capture_check.lost_at_marks(_stamps(lost), [0, *lost])
    assert found is not None
    period, counts = found
    assert abs(period - 8.29e6) < 2e4 and counts == [1, 7, 57]
    assert capture_check.lost_at_marks(_stamps({}), [0]) == (pytest.approx(8.29e6, abs=2e4), [])
    assert capture_check.lost_at_marks(_stamps({}, 150), [0]) is None


def test_the_check_reads_and_stops(
    fake: Callable[..., FakeLibrary], capsys: pytest.CaptureFixture[str]
) -> None:
    library = fake(PICTURE, PICTURE, PICTURE, (3, -1072873822))
    arguments = ["--link", NO_CAMERA, "--seconds", "0.2", "--controls"]
    assert capture_check.main(arguments) == 1  # the camera is gone during the check
    text = capsys.readouterr().out
    assert "camera 0: 3 frames read, 5 received, 2 dropped by the queue" in text
    assert "ERROR the camera stopped: the camera is gone" in text
    assert "exposure: ControlValue(value=-13" in text and "% of one processor" in text
    assert "camera 0: stop after" in text
    assert library.closed == [(7, 5000)]
    with pytest.raises(SystemExit):
        capture_check.main([])


def test_the_check_tells_an_open_that_fails(
    fake: Callable[..., FakeLibrary], capsys: pytest.CaptureFixture[str]
) -> None:
    fake(open_report=(-4, 2, -2147024894, b""))
    assert capture_check.main(["--link", NO_CAMERA]) == 1
    assert "no camera has this link" in capsys.readouterr().err
