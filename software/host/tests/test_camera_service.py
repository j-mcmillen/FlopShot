"""The camera service with the test camera layer: timing, ring, trigger, disconnect, stop.

No test needs a camera. The times are real but short; each wait has a deadline.
"""

from __future__ import annotations

import queue
import statistics
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from flopshot.cameras.interface import CameraError, CameraLayer, Frame
from flopshot.cameras.ring import RingLimits
from flopshot.cameras.service import (
    CameraEvent,
    CameraService,
    FrameExpired,
    ServiceConfig,
    ServiceItem,
)
from flopshot.cameras.test_layer import SyntheticImages, TestCameraLayer, make_trigger_hook

MS = 1_000_000
SMALL = SyntheticImages(width=64, height=48, blobs=[(20, 20)], radius=4)  # 3072 bytes


class Collector:
    """The sink of a service: a queue, with helpers to wait for items."""

    def __init__(self) -> None:
        self.q: queue.Queue[ServiceItem] = queue.Queue()
        self.seen: list[ServiceItem] = []

    def __call__(self, item: ServiceItem) -> None:
        self.q.put(item)

    def wait(self, pred: Callable[[ServiceItem], bool], timeout: float = 3.0) -> Any:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                pytest.fail("the expected item did not arrive")
            try:
                item = self.q.get(timeout=remaining)
            except queue.Empty:
                continue
            self.seen.append(item)
            if pred(item):
                return item

    def drain(self, seconds: float = 0.0) -> list[ServiceItem]:
        """All items that arrive in `seconds` (and the items already there)."""
        deadline = time.monotonic() + seconds
        out = []
        while True:
            try:
                item = self.q.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                if time.monotonic() >= deadline:
                    self.seen += out
                    return out
                continue
            out.append(item)

    def frames(self, items: list[ServiceItem] | None = None) -> list[Frame]:
        return [i for i in (self.seen if items is None else items) if isinstance(i, Frame)]


def event(kind: str) -> Callable[[ServiceItem], bool]:
    return lambda item: isinstance(item, CameraEvent) and item.kind == kind


def is_frame(item: ServiceItem) -> bool:
    return isinstance(item, Frame)


@pytest.fixture
def services() -> Iterator[Callable[..., CameraService]]:
    made: list[CameraService] = []

    def make(
        layer: CameraLayer, sink: Collector, camera: str = "a", **config: Any
    ) -> CameraService:
        config.setdefault("reconnect_s", 0.2)
        service = CameraService(camera, layer, sink, ServiceConfig(**config))  # type: ignore[arg-type]
        service.start()
        made.append(service)
        return service

    yield make
    for service in made:
        assert service.stop(5.0)


def test_the_test_layer_is_a_camera_layer() -> None:
    assert isinstance(TestCameraLayer(), CameraLayer)


def test_stream_frames_in_order_with_the_set_rate(services: Callable[..., CameraService]) -> None:
    layer = TestCameraLayer(SMALL, fps=100.0)
    sink = Collector()
    services(layer, sink, mode="stream")
    connected = sink.wait(event("connected"))
    assert connected.detail["mode"] == "stream"
    assert connected.detail["device"]["name"] == "FlopShot test camera"
    frames = sink.frames(sink.drain(0.6))
    assert len(frames) >= 30
    assert [f.sequence for f in frames] == list(range(frames[0].sequence, frames[-1].sequence + 1))
    assert frames[0].sequence == 0
    times = [f.t_ns for f in frames]
    assert all(b > a for a, b in zip(times, times[1:], strict=False))
    assert all(f.camera == "a" and f.encoding == "png-gray8" for f in frames)
    mean_ms = statistics.mean((b - a) / MS for a, b in zip(times, times[1:], strict=False))
    assert 7.0 < mean_ms < 14.0  # 100 fps: 10 ms


def test_frame_time_is_taken_when_the_frame_arrives(services: Callable[..., CameraService]) -> None:
    layer = TestCameraLayer(SMALL, fps=50.0)
    sink = Collector()
    services(layer, sink, mode="stream")
    before = time.perf_counter_ns()
    item = sink.wait(lambda i: is_frame(i) and i.t_ns >= before)
    after = time.perf_counter_ns()
    assert before <= item.t_ns <= after


def test_ring_queries_by_time_window(services: Callable[..., CameraService]) -> None:
    layer = TestCameraLayer(SMALL, fps=100.0)
    sink = Collector()
    service = services(layer, sink, mode="stream")
    sink.wait(event("connected"))
    frames = sink.frames(sink.drain(0.4))
    assert len(frames) >= 20
    middle = frames[5:15]
    got = service.frames_between(middle[0].t_ns, middle[-1].t_ns)
    assert [f.sequence for f in got] == [f.sequence for f in middle]
    assert got[0] is middle[0]  # the same object: no copy of the image
    assert service.first_between(middle[0].t_ns + 1, middle[-1].t_ns) is middle[1]
    taken = service.take_first_between(middle[0].t_ns, middle[-1].t_ns)
    assert taken is middle[0]
    assert service.take(middle[0].sequence) is None
    assert service.take(middle[2].sequence) is middle[2]
    left = service.frames_between(middle[0].t_ns, middle[-1].t_ns)
    assert [f.sequence for f in left] == [f.sequence for f in middle if f not in (taken, middle[2])]
    latest = service.latest()
    assert latest is not None and latest.sequence >= frames[-1].sequence


def test_trigger_mode_gives_one_frame_for_each_trigger_after_the_delay(
    services: Callable[..., CameraService],
) -> None:
    layer = TestCameraLayer(SMALL, trigger_delay_s=0.05)
    sink = Collector()
    service = services(layer, sink, mode="trigger")
    sink.wait(event("connected"))
    assert layer.mode == "trigger"
    assert sink.frames(sink.drain(0.3)) == []  # no trigger: no frame
    for _ in range(3):
        t_trigger = time.perf_counter_ns()
        assert layer.trigger(t_trigger)
        frame = sink.wait(is_frame)
        delay_ms = (frame.t_ns - t_trigger) / MS
        assert 50.0 <= delay_ms < 250.0
        # The core takes the frame for its shot (design section 7, step 4).
        assert service.take_first_between(t_trigger - 20 * MS, t_trigger + 1000 * MS) is frame
    assert sink.frames(sink.drain(0.2)) == []  # exactly one frame for each trigger
    assert [f.sequence for f in sink.frames()] == [0, 1, 2]


def test_one_hook_triggers_two_cameras(services: Callable[..., CameraService]) -> None:
    layer_a = TestCameraLayer(SMALL, trigger_delay_s=0.02)
    layer_b = TestCameraLayer(SMALL, trigger_delay_s=0.03)
    sink = Collector()
    services(layer_a, sink, camera="a", mode="trigger")
    services(layer_b, sink, camera="b", mode="trigger")
    sink.wait(event("connected"))
    sink.wait(event("connected"))
    hook = make_trigger_hook(layer_a, layer_b)
    t_trigger = time.perf_counter_ns()
    hook(t_trigger)
    first = sink.wait(is_frame)
    second = sink.wait(is_frame)
    assert {first.camera, second.camera} == {"a", "b"}
    assert all(f.t_ns >= t_trigger + 20 * MS for f in (first, second))


def test_a_trigger_in_stream_mode_is_ignored() -> None:
    layer = TestCameraLayer(SMALL)
    assert not layer.trigger()  # not open
    layer.open()
    layer.set_mode("stream")
    assert not layer.trigger()
    assert layer.ignored_triggers == 2


def test_trigger_frames_that_no_one_takes_expire_as_orphans(
    services: Callable[..., CameraService],
) -> None:
    layer = TestCameraLayer(SMALL, trigger_delay_s=0.0)
    sink = Collector()
    service = services(layer, sink, mode="trigger", ring=RingLimits(trigger_keep_s=0.3))
    sink.wait(event("connected"))
    layer.trigger()
    kept = sink.wait(is_frame)
    layer.trigger()
    taken_frame = sink.wait(is_frame)
    assert service.take(taken_frame.sequence) is taken_frame
    expired = sink.wait(lambda i: isinstance(i, FrameExpired))
    assert expired.frame is kept
    assert (time.perf_counter_ns() - kept.t_ns) / MS >= 300.0
    later = sink.drain(0.5)
    assert not [i for i in later if isinstance(i, FrameExpired)]  # the taken frame: no orphan
    assert len(service.ring) == 0


def test_stream_frames_leave_the_ring_without_a_report(
    services: Callable[..., CameraService],
) -> None:
    layer = TestCameraLayer(SMALL, fps=100.0)
    sink = Collector()
    service = services(layer, sink, mode="stream", ring=RingLimits(stream_keep_s=0.1))
    sink.wait(event("connected"))
    items = sink.drain(0.5)
    assert not [i for i in items if isinstance(i, FrameExpired)]
    assert len(service.ring) <= 15  # about 0.1 s at 100 fps
    assert service.ring.dropped > 0


def test_memory_limit_of_the_ring(services: Callable[..., CameraService]) -> None:
    layer = TestCameraLayer(SMALL, fps=200.0)
    frame_bytes = 64 * 48
    sink = Collector()
    service = services(
        layer, sink, mode="stream", ring=RingLimits(stream_keep_s=10.0, max_bytes=5 * frame_bytes)
    )
    sink.wait(event("connected"))
    for _ in range(10):
        time.sleep(0.03)
        assert service.ring.nbytes <= 5 * frame_bytes
    assert len(service.ring) == 5
    frames = sink.frames(sink.drain(0.05))
    assert frames, "the frames continue"
    assert service.ring.dropped > 0


def test_disconnect_and_reconnect(services: Callable[..., CameraService]) -> None:
    layer = TestCameraLayer(SMALL, trigger_delay_s=0.0)
    sink = Collector()
    service = services(layer, sink, mode="trigger", reconnect_s=0.2)
    sink.wait(event("connected"))
    layer.trigger()
    sink.wait(is_frame)
    layer.unplug()
    lost = sink.wait(event("disconnected"))
    assert "unplugged" in lost.detail["reason"]
    assert not service.connected and not layer.is_open
    failed = sink.wait(event("open_failed"))
    assert "unplugged" in failed.text
    items = sink.drain(0.6)  # about 3 more attempts
    assert not [i for i in items if isinstance(i, CameraEvent) and i.kind == "open_failed"]
    assert service.running
    layer.plug()
    again = sink.wait(event("connected"))
    assert again.detail["mode"] == "trigger"
    assert service.connected and layer.opens == 2
    assert layer.modes == ["trigger", "trigger"]  # the mode is set again after the open
    layer.trigger()
    frame = sink.wait(is_frame)
    assert frame.sequence == 1  # the numbers continue


def test_failed_opens_are_tried_again_each_reconnect_time(
    services: Callable[..., CameraService],
) -> None:
    layer = TestCameraLayer(SMALL)
    layer.fail_opens = 2
    sink = Collector()
    start = time.monotonic()
    services(layer, sink, mode="trigger", reconnect_s=0.15)
    sink.wait(event("connected"))
    elapsed = time.monotonic() - start
    assert elapsed >= 0.29  # two failures, 0.15 s apart
    kinds = [i.kind for i in sink.seen if isinstance(i, CameraEvent)]
    assert kinds == ["open_failed", "connected"]  # the same reason is reported one time
    assert layer.opens == 1


class DeadLayer(TestCameraLayer):
    """The camera does not answer the liveness check, and read() gives nothing."""

    __test__ = False

    def __init__(self) -> None:
        super().__init__(SMALL)
        self.alive = True

    def is_alive(self) -> bool | None:
        return self.alive and self.is_open


def test_liveness_check_finds_a_silent_disconnect(services: Callable[..., CameraService]) -> None:
    layer = DeadLayer()
    sink = Collector()
    services(layer, sink, mode="trigger", liveness_s=0.1)
    sink.wait(event("connected"))
    assert sink.drain(0.3) == []  # alive: nothing happens
    layer.alive = False
    lost = sink.wait(event("disconnected"))
    assert lost.detail["reason"] == "the camera does not answer"


def test_stream_mode_without_frames_opens_the_camera_again(
    services: Callable[..., CameraService],
) -> None:
    layer = TestCameraLayer(SMALL, fps=0.5)
    sink = Collector()
    services(layer, sink, mode="stream", stream_silence_s=0.3)
    sink.wait(event("connected"))
    lost = sink.wait(event("disconnected"))
    assert "no frame" in lost.detail["reason"]
    sink.wait(event("connected"))


class SlowStartLayer(TestCameraLayer):
    """After a change to stream mode, the first frame comes 0.2 s later (a real camera)."""

    __test__ = False

    def set_mode(self, mode: Any) -> dict[str, Any]:
        result = super().set_mode(mode)
        self._next_ns = time.perf_counter_ns() + 200 * MS
        return result


def test_a_change_to_stream_mode_gives_the_camera_time_for_its_first_frame(
    services: Callable[..., CameraService],
) -> None:
    layer = SlowStartLayer(SMALL, fps=20.0)
    sink = Collector()
    service = services(layer, sink, mode="trigger", stream_silence_s=0.3)
    sink.wait(event("connected"))
    time.sleep(0.5)  # longer than the silence limit, without frames (trigger mode)
    service.set_mode("stream")
    sink.wait(is_frame)
    kinds = [i.kind for i in sink.seen if isinstance(i, CameraEvent)]
    assert "disconnected" not in kinds


class BadFrameLayer(TestCameraLayer):
    __test__ = False

    def read(self, timeout_s: float) -> Any:
        time.sleep(0.01)
        raise CameraError("unknown raw frame layout")


def test_a_read_error_is_reported_once_and_the_service_continues(
    services: Callable[..., CameraService],
) -> None:
    layer = BadFrameLayer(SMALL)
    sink = Collector()
    service = services(layer, sink, mode="trigger")
    sink.wait(event("connected"))
    error = sink.wait(event("error"))
    assert "layout" in error.text
    assert [i for i in sink.drain(0.3) if isinstance(i, CameraEvent)] == []
    assert service.running and service.connected


def test_commands_change_the_mode_and_the_controls(services: Callable[..., CameraService]) -> None:
    layer = TestCameraLayer(SMALL, fps=100.0)
    sink = Collector()
    service = services(layer, sink, mode="trigger", controls={"exposure": -9})
    connected = sink.wait(event("connected"))
    assert connected.detail["settings"]["exposure"] == -9.0
    assert sink.frames(sink.drain(0.2)) == []
    service.set_mode("stream")
    changed = sink.wait(event("mode"))
    assert changed.detail["mode"] == "stream" and changed.detail["result"]["verified"]
    sink.wait(is_frame)
    assert service.mode == "stream" and service.settings()["mode"] == "stream"
    service.set_controls({"gain": 12})
    sink.wait(event("controls"))
    assert service.settings()["gain"] == 12.0
    assert service.settings()["exposure"] == -9.0
    with pytest.raises(ValueError):
        service.set_mode("video")  # type: ignore[arg-type]


def test_commands_while_disconnected_apply_at_the_next_open(
    services: Callable[..., CameraService],
) -> None:
    layer = TestCameraLayer(SMALL)
    layer.unplug()
    sink = Collector()
    service = services(layer, sink, mode="trigger")
    sink.wait(event("open_failed"))
    service.set_mode("stream")
    service.set_controls({"gain": 5})
    time.sleep(0.1)
    layer.plug()
    connected = sink.wait(event("connected"))
    assert connected.detail["mode"] == "stream"
    assert connected.detail["settings"]["gain"] == 5.0


class UnconfirmedLayer(TestCameraLayer):
    __test__ = False

    def set_mode(self, mode: Any) -> dict[str, Any]:
        result = super().set_mode(mode)
        return {**result, "verified": False}


def test_a_mode_that_the_camera_does_not_confirm_gives_an_error_event(
    services: Callable[..., CameraService],
) -> None:
    sink = Collector()
    services(UnconfirmedLayer(SMALL), sink, mode="trigger")
    sink.wait(event("connected"))
    error = sink.wait(event("error"))
    assert "not confirmed" in error.text


def test_a_failing_sink_does_not_stop_the_service(services: Callable[..., CameraService]) -> None:
    layer = TestCameraLayer(SMALL, fps=100.0)
    received: list[ServiceItem] = []

    class Flaky(Collector):
        def __call__(self, item: ServiceItem) -> None:
            received.append(item)
            if len(received) % 2:
                raise RuntimeError("queue full")
            super().__call__(item)

    sink = Flaky()
    service = services(layer, sink, mode="stream")
    time.sleep(0.3)
    assert service.running
    assert len(received) > 10


def test_stop_ends_the_thread_and_closes_the_camera() -> None:
    layer = TestCameraLayer(SMALL)
    sink = Collector()
    service = CameraService("b", layer, sink, ServiceConfig(mode="trigger"))
    service.start()
    sink.wait(event("connected"))
    layer.trigger()
    sink.wait(is_frame)
    start = time.monotonic()
    assert service.stop(2.0)
    assert time.monotonic() - start < 1.0
    assert not service.running
    assert not layer.is_open and layer.closes == 1
    stopped = sink.wait(event("stopped"))
    assert stopped.camera == "b"
    assert not service.connected
    assert service.stop()  # a second stop is harmless
    orphans = service.remove_all()
    assert [f.sequence for f in orphans] == [0]  # the frame that no one took


def test_stop_while_the_camera_is_disconnected() -> None:
    layer = TestCameraLayer(SMALL)
    layer.unplug()
    sink = Collector()
    service = CameraService("a", layer, sink, ServiceConfig(reconnect_s=10.0))
    service.start()
    sink.wait(event("open_failed"))
    start = time.monotonic()
    assert service.stop(2.0)
    assert time.monotonic() - start < 1.0
