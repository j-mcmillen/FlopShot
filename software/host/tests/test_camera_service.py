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
    services(layer, sink, mode="stream", stream_frames_to_sink=True)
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
    services(layer, sink, mode="stream", stream_frames_to_sink=True)
    before = time.perf_counter_ns()
    item = sink.wait(lambda i: is_frame(i) and i.t_ns >= before)
    after = time.perf_counter_ns()
    assert before <= item.t_ns <= after


def test_ring_queries_by_time_window(services: Callable[..., CameraService]) -> None:
    layer = TestCameraLayer(SMALL, fps=100.0)
    sink = Collector()
    service = services(layer, sink, mode="stream", stream_frames_to_sink=True)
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
        layer,
        sink,
        mode="stream",
        ring=RingLimits(stream_keep_s=10.0, max_bytes=5 * frame_bytes),
        stream_frames_to_sink=True,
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
    service = services(
        layer, sink, mode="trigger", stream_silence_s=0.3, stream_frames_to_sink=True
    )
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
    service = services(
        layer, sink, mode="trigger", controls={"exposure": -9}, stream_frames_to_sink=True
    )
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
    service = services(layer, sink, mode="stream", stream_frames_to_sink=True)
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


# ----- review fixes: stream frames, mode changes, trigger-mode guard, liveness, sink -------


def is_expired(item: ServiceItem) -> bool:
    return isinstance(item, FrameExpired)


def test_stream_frames_go_to_the_ring_only_by_default(
    services: Callable[..., CameraService],
) -> None:
    layer = TestCameraLayer(SMALL, fps=100.0)
    sink = Collector()
    service = services(layer, sink, mode="stream")
    sink.wait(event("connected"))
    items = sink.drain(0.4)
    assert sink.frames(items) == []  # the core pulls stream frames from the ring
    assert len(service.ring) >= 20
    latest = service.latest()
    assert latest is not None
    assert service.take(latest.sequence) is latest


class FailTrigger(TestCameraLayer):
    """set_mode("trigger") raises (scripts/exp_orphans.py of the review, case 1)."""

    __test__ = False

    def set_mode(self, mode: Any) -> dict[str, Any]:
        if mode == "trigger":
            raise CameraError("Focus control not supported")
        return super().set_mode(mode)


class IgnoresTrigger(TestCameraLayer):
    """Says "not confirmed" and keeps streaming (scripts/exp_orphans.py, case 2)."""

    __test__ = False

    def set_mode(self, mode: Any) -> dict[str, Any]:
        super().set_mode("stream")
        return {"mode": mode, "verified": False}


def test_a_failed_change_to_trigger_mode_keeps_the_stream_mode(
    services: Callable[..., CameraService],
) -> None:
    layer = FailTrigger(SMALL, fps=100.0)
    sink = Collector()
    service = services(layer, sink, mode="stream", ring=RingLimits(trigger_keep_s=0.2))
    sink.wait(event("connected"))
    service.set_mode("trigger")
    error = sink.wait(event("error"))
    assert "not set" in error.text and "stays in stream mode" in error.text
    items = sink.drain(0.6)
    assert service.mode == "stream" and service.wanted_mode == "trigger"
    assert not [i for i in items if is_expired(i)]  # before the fix: about 50 orphans
    assert sink.frames(items) == []
    assert service.remove_all() == []


def test_a_trigger_mode_that_is_not_confirmed_keeps_the_mode_of_the_layer(
    services: Callable[..., CameraService],
) -> None:
    layer = IgnoresTrigger(SMALL, fps=100.0)
    sink = Collector()
    service = services(layer, sink, mode="trigger", ring=RingLimits(trigger_keep_s=0.2))
    connected = sink.wait(event("connected"))
    assert connected.detail["mode"] == "stream"
    error = sink.wait(event("error"))
    assert "not confirmed" in error.text
    items = sink.drain(0.6)
    assert service.mode == "stream"
    assert not [i for i in items if is_expired(i)]
    assert service.remove_all() == []


class StreamsInTrigger(TestCameraLayer):
    """Confirms the trigger mode (or cannot tell: verified None) but streams."""

    __test__ = False

    def __init__(self, *args: Any, verified: bool | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.verified = verified
        self.streams = True

    def set_mode(self, mode: Any) -> dict[str, Any]:
        super().set_mode("stream" if self.streams else mode)
        self._mode_wanted = mode
        return {"mode": mode, "verified": self.verified}

    def settings(self) -> dict[str, Any]:
        return {**super().settings(), "mode": self._mode_wanted}

    def really_enter_trigger_mode(self) -> None:
        self.streams = False
        TestCameraLayer.set_mode(self, "trigger")


@pytest.mark.parametrize("verified", [None, True])
def test_a_camera_that_streams_in_trigger_mode_gives_one_error_and_no_orphans(
    services: Callable[..., CameraService], verified: bool | None
) -> None:
    layer = StreamsInTrigger(SMALL, fps=100.0, trigger_delay_s=0.0, verified=verified)
    sink = Collector()
    service = services(layer, sink, mode="trigger", ring=RingLimits(trigger_keep_s=0.3))
    sink.wait(event("connected"))
    error = sink.wait(event("error"))
    assert "streams in trigger mode" in error.text
    items = sink.drain(1.0)
    assert service.mode == "trigger"
    assert not [i for i in items if is_expired(i)]  # the first frames too
    assert len(sink.frames(items)) <= 1  # filed as stream frames: ring only
    assert not [i for i in items if isinstance(i, CameraEvent) and i.kind == "error"]
    assert len(service.ring) > 50  # in the ring, with the keep time of the stream mode
    # The camera takes the trigger mode at last: its frames are trigger frames again.
    layer.really_enter_trigger_mode()
    sink.drain(1.2)  # the guard looks at the last second
    assert layer.trigger()
    frame = sink.wait(is_frame)
    expired = sink.wait(is_expired)
    assert expired.frame is frame


class FlakyAlive(TestCameraLayer):
    __test__ = False

    def __init__(self) -> None:
        super().__init__(SMALL)
        self.answers: list[Any] = []

    def is_alive(self) -> bool | None:
        if not self.answers:
            return True
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_one_failed_liveness_check_is_not_a_disconnect(
    services: Callable[..., CameraService],
) -> None:
    layer = FlakyAlive()
    layer.answers = [False, True, False, None, OSError("busy"), False, True]
    sink = Collector()
    services(layer, sink, mode="trigger", liveness_s=0.05)
    sink.wait(event("connected"))
    deadline = time.monotonic() + 3.0
    while layer.answers:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    items = sink.drain(0.2)
    assert not [i for i in items if isinstance(i, CameraEvent) and i.kind == "disconnected"]
    layer.answers = [False, False]
    lost = sink.wait(event("disconnected"))
    assert lost.detail["reason"] == "the camera does not answer"


class ConvertedLayer(TestCameraLayer):
    """A layer that asked for raw frames and got converted ones (as CAP_DSHOW)."""

    __test__ = False

    def __init__(self) -> None:
        super().__init__(SMALL, trigger_delay_s=0.0)
        self.frames_read = 0

    def read(self, timeout_s: float) -> Any:
        raw = super().read(timeout_s)
        if raw is not None:
            self.frames_read += 1
        return raw

    def settings(self) -> dict[str, Any]:
        settings = super().settings()
        if self.frames_read:
            settings.update(
                output="raw",
                output_ok=False,
                pixels="converted from YUY2 to BGR by DirectShow, green channel",
            )
        return settings


def test_raw_output_with_changed_pixels_gives_one_error_event(
    services: Callable[..., CameraService],
) -> None:
    layer = ConvertedLayer()
    sink = Collector()
    service = services(layer, sink, mode="trigger")
    sink.wait(event("connected"))
    layer.trigger()
    error = sink.wait(event("error"))
    assert "'raw' was requested" in error.text and "DirectShow" in error.text
    assert error.detail["pixels"].startswith("converted")
    layer.trigger()
    sink.wait(is_frame)
    layer.unplug()  # a new connection: the same reason is not reported again
    sink.wait(event("disconnected"))
    layer.plug()
    sink.wait(event("connected"))
    layer.trigger()
    sink.wait(is_frame)
    items = sink.drain(0.2)
    assert not [i for i in items if isinstance(i, CameraEvent) and i.kind == "error"]
    assert service.settings()["output_ok"] is False


class OrderFallbackLayer(TestCameraLayer):
    __test__ = False

    def settings(self) -> dict[str, Any]:
        return {**super().settings(), "device_source": "order"}


def test_the_connected_event_says_when_the_camera_came_from_the_order_fallback(
    services: Callable[..., CameraService],
) -> None:
    sink = Collector()
    services(OrderFallbackLayer(SMALL), sink, mode="trigger")
    connected = sink.wait(event("connected"))
    assert connected.detail["device_source"] == "order"
    assert "order of the USB cameras" in connected.text
    other = Collector()
    services(TestCameraLayer(SMALL), other, camera="b", mode="trigger")
    connected = other.wait(event("connected"))
    assert connected.detail["device_source"] is None
    assert "order" not in connected.text


def test_a_failing_sink_is_logged_once_each_second(
    services: Callable[..., CameraService], caplog: pytest.LogCaptureFixture
) -> None:
    layer = TestCameraLayer(SMALL, fps=200.0)

    def broken(item: ServiceItem) -> None:
        raise RuntimeError("queue full")

    with caplog.at_level("ERROR", logger="flopshot.cameras.service"):
        service = services(layer, broken, mode="stream", stream_frames_to_sink=True)
        time.sleep(0.8)
        assert service.running
    lines = [r for r in caplog.records if "sink failed" in r.getMessage()]
    assert 1 <= len(lines) <= 2  # about 160 failures


class FrozenClock:
    def __init__(self) -> None:
        self.t = 10**12

    def __call__(self) -> int:
        return self.t


def test_a_test_clock_that_does_not_advance_does_not_block_stop() -> None:
    """scripts/exp_fakeclock.py of the review: stop(1.0) gave False, the layer stayed open."""
    clock = FrozenClock()
    layer = TestCameraLayer(SMALL, clock=clock)
    sink = Collector()
    service = CameraService("a", layer, sink, ServiceConfig(mode="trigger"), clock=clock)
    service.start()
    sink.wait(event("connected"))
    start = time.monotonic()
    assert service.stop(1.0)
    assert time.monotonic() - start < 0.5
    assert not layer.is_open


def test_frame_payloads_are_read_only(services: Callable[..., CameraService]) -> None:
    layer = TestCameraLayer(SMALL, trigger_delay_s=0.0)
    sink = Collector()
    services(layer, sink, mode="trigger")
    sink.wait(event("connected"))
    layer.trigger()
    frame = sink.wait(is_frame)
    with pytest.raises(ValueError):
        frame.payload[0, 0] = 1
