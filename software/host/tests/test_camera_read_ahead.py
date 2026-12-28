"""The reader thread of a camera with a high frame rate reads ahead (issue #532): a camera thread
that comes late does not lose a frame."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fake_camera import FakeControls, FakeDevice
from test_camera_service_opencv import make_layer

from flopshot.cameras.opencv_layer import STREAM_READ_AHEAD, OpenCvConfig
from flopshot.cameras.probe.reader import TimedReader
from flopshot.cameras.service import CameraService, ServiceConfig

PERIOD_S = 0.02


class NewestFrame:
    """A capture that keeps only the newest frame, as DirectShow: a frame that nobody read before
    the next one is lost. The value of the first pixel is the number of the frame."""

    def __init__(self) -> None:
        self.start = time.perf_counter()
        self.last = -1
        self.fail = False
        self.values: dict[int, float] = {}
        self.reading = threading.Event()
        self.set_while_reading = 0

    def isOpened(self) -> bool:  # noqa: N802 (OpenCV name)
        return True

    def release(self) -> None:
        return None

    def get(self, prop: int) -> float:
        return self.values.get(prop, 0.0)

    def set(self, prop: int, value: float) -> bool:
        self.set_while_reading += self.reading.is_set()
        self.values[prop] = value
        return True

    def read(self) -> tuple[bool, np.ndarray | None]:
        if self.fail:
            return False, None
        self.reading.set()
        due = self.start + (self.last + 1) * PERIOD_S
        time.sleep(max(0.0, due - time.perf_counter()))
        self.last = max(self.last + 1, int((time.perf_counter() - self.start) / PERIOD_S))
        self.reading.clear()
        return True, np.full((4, 4, 3), self.last % 251, dtype=np.uint8)


def _numbers(reader: TimedReader, n: int, pause_s: float) -> list[int]:
    """The numbers of ``n`` frames for a caller that waits ``pause_s`` after each 4th one."""
    out = []
    for k in range(n):
        event = reader.read(2.0)
        assert event is not None and event.frame is not None
        out.append(int(event.frame[0, 0, 0]))
        if k % 4 == 3:
            time.sleep(pause_s)
    return out


@pytest.mark.parametrize("ahead", [0, 12])
def test_a_late_caller_loses_frames_only_without_the_reading_ahead(ahead: int) -> None:
    reader = TimedReader(NewestFrame(), read_device_time=False)
    reader.read_ahead(ahead)
    # A pause of 3 periods after each 4 frames.
    numbers = _numbers(reader, 24, 3 * PERIOD_S)
    lost = numbers[-1] - numbers[0] + 1 - len(numbers)
    assert (lost >= 8) if ahead == 0 else (lost <= 2), numbers  # 2: a loaded computer
    assert reader.close() is True


def test_the_reserve_has_a_limit_and_a_failure_ends_it() -> None:
    capture = NewestFrame()
    reader = TimedReader(capture, read_device_time=False)
    reader.read_ahead(3)
    assert reader.read(2.0) is not None
    assert reader.wait_idle(2.0)  # the thread stops with 3 frames
    last = capture.last
    time.sleep(3 * PERIOD_S)
    assert capture.last == last and reader.pending
    reader.read_ahead(0)
    capture.fail = True
    events = [reader.read(2.0) for _ in range(3)]
    assert all(e is not None and e.ok for e in events) and not reader.pending
    reader.read_ahead(3)
    assert reader.read(2.0).ok is False  # type: ignore[union-attr]
    assert reader.wait_idle(0.5) and not reader.pending  # it does not repeat by itself
    assert reader.close() is True


def test_the_layer_reads_ahead_only_in_stream_mode_and_stops_for_the_controls() -> None:
    capture = NewestFrame()
    device = FakeDevice("cam")
    layer, _ = make_layer(
        "DSHOW", device, opener=lambda *_: capture, fourcc="MJPG", fps=60.0, read_ahead=4
    )
    layer._controls_for = lambda _d: FakeControls(device)
    layer.open()
    reader: Any = layer._reader
    assert reader._ahead == 4
    for _ in range(5):
        assert layer.read(1.0) is not None
        layer.set_controls({"gain": 3.0})
    assert capture.set_while_reading == 0
    assert reader._ahead == 4
    settings = layer.settings()
    assert (settings["requested_format"], settings["requested_fps"]) == ("MJPG", 60.0)
    device.trigger_wait_s = 0.0
    layer.config = OpenCvConfig(backend="DSHOW", trigger_check_s=0.0, read_ahead=4)
    layer.set_mode("trigger")
    assert reader._ahead == 0
    layer.set_mode("stream")
    assert reader._ahead == 4
    layer.close()


def test_the_camera_service_keeps_the_frames_when_another_thread_computes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The conversion of a frame can take longer than a frame period for a short time."""
    from flopshot.cameras import opencv_layer

    real, calls = opencv_layer.from_opencv, []

    def slow(*args: Any) -> Any:
        calls.append(1)
        if len(calls) % 8 == 0:
            time.sleep(4 * PERIOD_S)
        return real(*args)

    monkeypatch.setattr(opencv_layer, "from_opencv", slow)
    capture = NewestFrame()
    layer, _ = make_layer(
        "DSHOW",
        FakeDevice("cam"),
        opener=lambda *_: capture,
        width=4,
        height=4,
        read_ahead=STREAM_READ_AHEAD,
    )
    service = CameraService("a", layer, lambda _item: None, ServiceConfig(mode="stream"))
    service.start()
    try:
        time.sleep(60 * PERIOD_S)
    finally:
        service.stop()
    frames = service.frames_between(0, 2**62)
    numbers = [int(f.payload[0, 0]) for f in frames]  # type: ignore[index]
    assert len(numbers) >= 30
    assert numbers[-1] - numbers[0] + 1 - len(numbers) <= 2, numbers


def test_the_switch_interval_of_a_stream_session(tmp_path: Path) -> None:
    from integration_rig import start_app

    from flopshot.core.app import STREAM_SWITCH_S
    from flopshot.runner.simulate import make_sim_setup
    from flopshot.sim.stream import StreamShutters

    before = sys.getswitchinterval()
    for stream in (None, StreamShutters(period_us=50_000, exposure_us=45_000)):
        setup = make_sim_setup(seed=1, stream=stream)
        try:
            app, _ = start_app(tmp_path / str(stream is None), setup)
            want = before if stream is None else STREAM_SWITCH_S
            assert sys.getswitchinterval() == pytest.approx(want)
            app.end()
            assert sys.getswitchinterval() == pytest.approx(before)
        finally:
            setup.close()
