"""The Media Foundation layer of the stream mode with a simulated source (issue #603)."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import numpy as np
import pytest
from fake_camera import FakeDevice
from fake_source import PERIOD_NS, SimCamera, SimClock, picture

from flopshot.cameras import opencv_layer
from flopshot.cameras.capture_lib import CLOSE_LIMIT_S, QUEUE_FRAMES
from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.interface import (
    CameraDisconnected,
    CameraError,
    CameraLayer,
    RawFrame,
)
from flopshot.cameras.jpeg import JpegImage, decode_grey
from flopshot.cameras.mf_layer import FIRST_FRAME_S, MfCameraLayer, MfConfig
from flopshot.cameras.opencv_layer import OpenCvCameraLayer, OpenCvConfig
from flopshot.cameras.service import (
    LOSS_REPORT_S,
    STOP_LIMIT_S,
    CameraEvent,
    CameraService,
    ServiceConfig,
)
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL

LINK = r"\\?\usb#vid_0c45&pid_636d#link"


def entry(vid: str = "0C45", pid: str = "636D", link: str | None = LINK) -> CameraDevice:
    return CameraDevice(
        number=0,
        name="USB Camera",
        instance_id=rf"USB\VID_{vid}&PID_{pid}&MI_00\6&1&0&0000",
        dshow_index=0,
        dshow_path="path",
        msmf_index=0,
        msmf_link=link,
        serial="SN1",
    )


@pytest.fixture(autouse=True)
def own_open_layers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opencv_layer, "_open_layers", opencv_layer.weakref.WeakSet())


def make(
    device: CameraDevice | None = None, access: bool = True, **config: Any
) -> tuple[MfCameraLayer, SimCamera]:
    camera = SimCamera(FakeDevice.model_0c45(), SimClock())
    found = device or entry()
    layer = MfCameraLayer(
        lambda: found,
        MfConfig(**config),
        source_factory=lambda *args: camera.factory(*args),
        controls_for=lambda _d: camera.controls() if access else None,
        clock=camera.clock,
    )
    return layer, camera


def frames(layer: MfCameraLayer, count: int) -> list[RawFrame]:
    out: list[RawFrame] = []
    for _ in range(20 * count):
        raw = layer.read(0.1)
        if raw is not None:
            out.append(raw)
        if len(out) == count:
            return out
    pytest.fail(f"only {len(out)} frames")


def test_the_layer_gives_the_bytes_of_the_camera_with_the_time_of_the_frame() -> None:
    layer, camera = make(rotation=180)
    assert isinstance(layer, CameraLayer)
    assert not layer.is_open
    layer.open()
    assert layer.is_open
    assert camera.opened == [(LINK, 1280, 800, 120.0)]
    got = frames(layer, 400)
    assert all(isinstance(f.payload, JpegImage) and f.payload == picture() for f in got)
    assert {(f.encoding, f.width, f.height, f.payload.rotation) for f in got} == {  # type: ignore[union-attr]
        ("jpeg", 1280, 800, 180)
    }
    # The turn: the spot of the picture is at the lower right.
    grey = decode_grey(got[0].payload)
    assert grey is not None and grey[-50:, -50:].mean() > 150 > 50 > grey[:50, :50].mean()
    times = np.array([f.t_ns for f in got])
    true = np.array([camera.sources[0].lines[f.arrival_ns] for f in got])  # type: ignore[index]
    assert (np.diff(times) > 0).all()
    assert all(f.t_ns < (f.arrival_ns or 0) for f in got)
    sure = np.array([f.time_source == "frame_clock" for f in got])
    assert not sure[:100].any() and sure[130:].all()
    assert np.abs(times - true)[sure].max() < 1e6
    assert sum(f.lost_before for f in got) == 0


def test_the_settings_have_the_keys_of_the_directshow_layer() -> None:
    layer, camera = make()
    layer.open()
    frames(layer, 200)
    settings = layer.settings()
    opencv = OpenCvCameraLayer(lambda: None, OpenCvConfig()).settings()
    assert set(opencv) <= set(settings)
    assert set(camera.device.controls) <= set(settings)
    expected = {
        "mode": "stream",
        "backend": "MF",
        "format": "MJPG",
        "encoding": "jpeg",
        "pixels": "unchanged",
        "requested_format": "MJPG",
        "requested_fps": 120.0,
        "output_ok": True,
        "controls_source": "device",
        "exposure_auto": False,
        "focus_flag": "Manual",
        "focus_stream": True,
        "stream_focus": "manual",
        "usb_id": "0C45:636D",
        "frame_clock": "locked",
        "frames_lost": 0,
    }
    assert {k: settings[k] for k in expected} == expected
    assert settings["fps"] == pytest.approx(1e9 / PERIOD_NS, abs=0.05)
    assert settings["ranges"]["exposure"] == list(camera.device.controls["exposure"][2:4])
    identity = layer.identity()
    assert identity is not None and identity.serial == "SN1"


def test_lost_and_damaged_frames_are_counted() -> None:
    layer, camera = make()
    camera.lose = {200, 201, 202, 300}
    camera.damage = {250}
    layer.open()
    got = frames(layer, 380)
    lost = [(i, f.lost_before) for i, f in enumerate(got) if f.lost_before]
    assert [n for _, n in lost] == [3, 1, 1]
    assert layer.lost == 5 and layer.damaged == 1
    assert layer.settings()["frames_lost"] == 5
    times = np.array([f.t_ns for f in got])
    true = np.array([camera.sources[0].lines[f.arrival_ns] for f in got])  # type: ignore[index]
    assert np.abs(times - true)[130:].max() < 1e6


def test_a_loss_during_the_open_is_not_a_loss_of_the_session() -> None:
    """A camera misses frames directly after its first one (measured with the 0C45:636D)."""
    layer, camera = make()
    camera.lose = {1, 2}
    layer.open()
    got = frames(layer, 200)
    assert layer.lost == 0 and all(f.lost_before == 0 for f in got)
    assert layer.settings()["frames_lost"] == 0


def test_a_slow_consumer_loses_frames_and_the_layer_counts_them() -> None:
    layer, camera = make()
    layer.open()
    frames(layer, 200)
    camera.clock.advance(300e6)  # the simulated queue has 64 frames (the real one 256): no loss
    frames(layer, 100)
    assert layer.lost == 0
    camera.clock.advance(1e9)
    got = frames(layer, 100)
    dropped = camera.sources[0].stats().dropped
    assert dropped > 40
    assert sum(f.lost_before for f in got) == layer.lost == dropped
    assert all(f.time_source == "frame_clock" for f in got[70:])


def constant(_stamp: int) -> int:
    return 0


@pytest.mark.parametrize(
    "stamp_of",
    [
        lambda s: s - 999 * 10**9,
        lambda s: s - 200_000_000,
        lambda s: s - 40_000_000,
        lambda s: s + 50_000_000,
        lambda s: s + 5_000_000,
        constant,
    ],
    ids=["-999 s", "-200 ms", "-40 ms", "+50 ms", "+5 ms", "0"],
)
def test_sample_times_on_a_different_clock_are_not_used(stamp_of: Callable[[int], int]) -> None:
    layer, camera = make()
    camera.stamp_of = stamp_of
    camera.lose = {300, 301}
    layer.open()
    got = frames(layer, 500)
    assert all(f.time_source == "arrival" for f in got)
    # Each time can be used: not after the arrival, not much older, and it increases.
    arrivals = list(camera.sources[0].lines)[-len(got) :]
    late = np.array(arrivals) - np.array([f.t_ns for f in got])
    assert late.min() >= 0 and late.max() <= 500e6
    assert (np.diff([f.t_ns for f in got]) > 0).all()
    # Then as the frames of DirectShow.
    assert all(f.arrival_ns is None for f in got[260:]) and (late[260:] == 0).all()
    state = layer.frame_state()
    assert state["frame_clock"] == "arrival" and state["fps"] is None
    # Two frames are lost: the mark tells one or more. No loss is invented.
    assert layer.lost == sum(f.lost_before for f in got) == 1
    assert any("arrival counts" in note for note in layer.notes)
    # The next open examines the camera again.
    layer.close()
    camera.stamp_of = lambda s: s
    layer.open()
    assert frames(layer, 200)[-1].time_source == "frame_clock"


def test_the_frames_that_a_slow_consumer_loses_count_also_with_wrong_sample_times() -> None:
    layer, camera = make()
    camera.stamp_of = constant
    layer.open()
    frames(layer, 260)
    before = layer.lost
    camera.clock.advance(1e9)
    frames(layer, 100)
    assert layer.lost - before == camera.sources[0].stats().dropped > 40


def test_one_late_block_or_one_wrong_sample_time_is_no_wrong_clock() -> None:
    layer, camera = make()
    layer.open()
    frames(layer, 200)
    base = camera.clock.now
    # 0.3 s of old times, and one time after its arrival.
    camera.stamp_of = lambda s: s - 60_000_000 if 0 < s - base < 300_000_000 else s
    frames(layer, 60)
    base_2 = camera.clock.now
    camera.stamp_of = lambda s: s + 30_000_000 if 0 < s - base_2 < 16_000_000 else s
    got = frames(layer, 300)
    assert layer.frame_state()["frame_clock"] != "arrival"
    assert got[-1].time_source == "frame_clock"


def test_a_jump_of_the_sample_time_is_no_loss() -> None:
    layer, camera = make()
    layer.open()
    frames(layer, 200)
    base = camera.clock.now
    camera.stamp_of = lambda s: s + 10**10 if s > base else s
    got = frames(layer, 400)
    assert layer.lost <= 1
    assert all(f.t_ns <= (f.arrival_ns or f.t_ns) for f in got)
    assert layer.frame_state()["frame_clock"] == "arrival"


def test_a_frame_after_a_loss_does_not_wait_longer_than_100_ms() -> None:
    layer, camera = make()
    layer.open()
    frames(layer, 200)
    source = camera.sources[0]
    for step in range(7):
        alone = source.number + 5 + step
        camera.lose = set(range(alone - 3, alone)) | set(range(alone + 1, alone + 60))
        while True:
            raw = layer.read(0.02)
            if raw is None:
                continue
            waited = camera.clock.now - (raw.arrival_ns or 0)
            assert waited <= 101e6
            if raw.lost_before:
                break
        frames(layer, 150)


@pytest.mark.parametrize("two_sets", [False, True])
def test_the_open_puts_the_exposure_back(two_sets: bool) -> None:
    layer, camera = make()
    camera.device.controls["exposure"][:2] = [-9, FLAG_MANUAL]
    camera.start_sets_auto = True
    camera.first_set_only_flag = two_sets
    if two_sets:
        original = camera.factory

        def changed(*args: Any) -> Any:
            camera.device.controls["exposure"][0] = -5
            return original(*args)

        layer._source_factory = changed
    layer.open()
    assert camera.device.controls["exposure"][:2] == [-9, FLAG_MANUAL]
    assert layer.settings()["exposure"] == -9
    assert layer.settings()["exposure_auto"] is False
    assert any("verified True" in note for note in layer.notes)


def test_controls_are_set_again_until_the_camera_has_them() -> None:
    layer, camera = make()
    camera.first_set_only_flag = True
    layer.open()
    camera.device.controls["exposure"][1] = FLAG_AUTO
    result = layer.set_controls({"exposure": -10, "gain": 5})
    assert result["exposure"]["sets"] == 2 and result["exposure"]["verified"] is True
    assert result["gain"] == {
        "set": 5,
        "verified": True,
        "sets": 1,
        "device": {"value": 5, "auto": False},
    }
    assert layer.settings()["gain"] == 5
    assert layer.set_controls({"gain": 10**6})["gain"]["verified"] is False
    with pytest.raises(ValueError, match="unknown camera controls"):
        layer.set_controls({"focus": 1})


def test_a_long_exposure_starts_the_frame_clock_again() -> None:
    layer, camera = make()
    camera.device.controls["exposure"][:2] = [-9, FLAG_MANUAL]
    layer.open()
    frames(layer, 200)
    layer.set_controls({"exposure": -11})
    assert layer.settings()["frame_clock"] == "locked"
    layer.set_controls({"exposure": -5})
    assert layer.settings()["frame_clock"] == "search"
    camera.period = 33e6
    got = frames(layer, 150)
    assert got[-1].time_source == "frame_clock"
    assert layer.settings()["fps"] == pytest.approx(1e9 / 33e6, abs=0.05)


def test_the_controls_of_the_source_without_directshow_access() -> None:
    layer, _ = make(access=False)
    layer.open()
    settings = layer.settings()
    assert settings["controls_source"] == "source"
    assert settings["focus_stream"] is True
    assert layer.set_controls({"exposure": -10})["exposure"]["verified"] is True
    assert layer.set_controls({"contrast": 1})["contrast"]["verified"] is False


def test_the_stream_flag_is_set_before_the_start_and_before_the_release() -> None:
    layer, camera = make()
    camera.device.controls["focus"][1] = FLAG_AUTO  # another program left the trigger mode
    layer.open()
    assert camera.device.controls["focus"][1] == FLAG_MANUAL
    camera.device.controls["focus"][1] = FLAG_AUTO
    assert layer.set_mode("stream")["verified"] is True
    camera.device.controls["focus"][1] = FLAG_AUTO
    assert opencv_layer.restore_open_layers() == 1  # the end of the program without close()
    camera.device.controls["focus"][1] = FLAG_AUTO
    layer.close()
    layer.close()
    assert camera.flag_at_release == [FLAG_MANUAL]
    assert not layer.is_open
    assert opencv_layer.restore_open_layers() == 0


def test_the_trigger_mode_is_refused() -> None:
    layer, _ = make()
    layer.open()
    with pytest.raises(CameraError, match="no trigger mode"):
        layer.set_mode("trigger")
    assert layer.settings()["mode"] == "stream"
    frames(layer, 3)


def test_the_open_errors_tell_the_cause_and_release_the_camera() -> None:
    layer, camera = make()
    camera.in_use = True
    with pytest.raises(CameraError, match="another program uses the camera"):
        layer.open()
    assert camera.sources[-1].closed and not layer.is_open
    camera.in_use, camera.silent = False, True
    with pytest.raises(CameraError, match="gave no frame in 1.5 s"):
        layer.open()
    assert camera.sources[-1].closed
    camera.silent = False
    layer.open()  # and then it opens
    second, other = make()
    other.silent = True
    with pytest.raises(CameraError, match="Probable cause: the USB bandwidth"):
        second.open()
    third, small = make()
    small.data = picture(640, 400)
    with pytest.raises(CameraError, match="sends 640x400"):
        third.open()


def test_a_camera_that_cannot_be_used_is_refused_before_the_open() -> None:
    layer, camera = make(entry("1234", "5678"))
    with pytest.raises(CameraError, match="1234:5678"):
        layer.open()
    layer, _ = make(entry(), stream_focus="auto")  # not the value of the table
    with pytest.raises(CameraError):
        layer.open()
    layer, _ = make(entry(link=None))
    with pytest.raises(CameraError, match="Media Foundation does not show"):
        layer.open()
    layer = MfCameraLayer(lambda: None, source_factory=camera.factory)
    with pytest.raises(CameraError, match="not connected"):
        layer.open()
    assert camera.opened == []


def test_a_lost_camera_gives_its_last_frames_and_then_an_error() -> None:
    layer, camera = make()
    layer.open()
    frames(layer, 200)
    camera.clock.advance(50e6)
    camera.sources[0]._produce()
    camera.gone = True
    count = 0
    with pytest.raises(CameraDisconnected, match="gone"):
        while True:
            count += layer.read(0.1) is not None
    assert count > 0
    assert layer.is_alive() is False
    layer.close()
    assert camera.sources[0].closed


# ----- with the camera service ---------------------------------------------------------------


class Items:
    def __init__(self, camera: SimCamera) -> None:
        self.q: queue.Queue[Any] = queue.Queue()
        self.camera = camera

    def wait(self, kind: str, seconds: float = 60.0) -> CameraEvent:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                item = self.q.get(timeout=0.01)
            except queue.Empty:
                if all(s.closed for s in self.camera.sources):  # no read moves the clock
                    self.camera.clock.advance(100e6)
                continue
            if isinstance(item, CameraEvent) and item.kind == kind:
                return item
        pytest.fail(f"no event {kind}")


@pytest.fixture
def run() -> Iterator[Callable[..., tuple[CameraService, SimCamera, Items]]]:
    made: list[CameraService] = []

    def start(change: Callable[[SimCamera], None] = lambda _c: None) -> Any:
        layer, camera = make()
        camera.pause_s = 0.0002
        change(camera)
        items = Items(camera)
        service = CameraService(
            "a", layer, items.q.put, ServiceConfig(mode="stream"), clock=camera.clock
        )
        made.append(service)
        service.start()
        return service, camera, items

    yield start
    for service in made:
        assert service.stop(10)


def until(done: Callable[[], bool], seconds: float = 60.0) -> None:
    """A long limit: it is only for a stop of the service, not for a slow computer."""
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "too late"
        time.sleep(0.005)


def test_the_service_opens_a_silent_camera_again(run: Any) -> None:
    service, camera, items = run()
    assert items.wait("connected").detail["settings"]["backend"] == "MF"
    until(lambda: service.latest() is not None)
    camera.silent = True
    assert "no frame for 5 s" in items.wait("disconnected").text
    assert camera.flag_at_release == [FLAG_MANUAL]
    camera.silent = False
    items.wait("connected")
    number = service.latest().sequence if service.latest() else 0
    until(lambda: (f := service.latest()) is not None and f.sequence > number)
    assert len(camera.sources) >= 2


def test_the_service_reports_a_camera_that_is_gone(run: Any) -> None:
    _service, camera, items = run()
    items.wait("connected")
    camera.gone = True
    items.wait("disconnected")
    items.wait("open_failed")
    camera.gone = False
    items.wait("connected")


def test_the_service_refuses_the_trigger_mode_and_connects_again(run: Any) -> None:
    service, camera, items = run()
    items.wait("connected")
    service.set_mode("trigger")
    event = items.wait("error")
    assert "stays in stream mode" in event.text
    assert service.mode == service.wanted_mode == "stream"
    camera.gone = True
    items.wait("disconnected")
    camera.gone = False
    items.wait("connected")  # not a try for the trigger mode again and again


def test_the_service_tells_a_loss_one_time_and_counts_all(run: Any) -> None:
    def lose(camera: SimCamera) -> None:
        for at in range(200, 1200, 50):
            camera.lose |= {at, at + 1}

    service, camera, items = run(lose)
    event = items.wait("error")
    assert event.detail["what"] == "frames"
    assert "lost" in event.text and event.detail["frames_lost"] >= 2
    until(lambda: camera.sources[0].number > 1400)
    assert service.settings()["frames_lost"] == 40
    camera.silent = True
    items.wait("disconnected")
    more = []
    while not items.q.empty():
        more.append(items.q.get())
    assert not [i for i in more if isinstance(i, CameraEvent) and i.kind == "error"]


def test_the_service_counts_the_losses_of_the_session_over_a_new_connection(run: Any) -> None:
    def lose(camera: SimCamera) -> None:
        camera.lose = {200, 201, 202}

    service, camera, items = run(lose)
    until(lambda: camera.sources[0].number > 400)
    camera.gone = True
    items.wait("disconnected")
    camera.lose, camera.gone = set(), False
    settings = items.wait("connected").detail["settings"]
    assert settings["frames_lost"] == service.settings()["frames_lost"] == 3


def test_the_service_tells_wrong_sample_times_one_time_for_each_open(run: Any) -> None:
    def wrong(camera: SimCamera) -> None:
        camera.stamp_of = lambda stamp: stamp - 200_000_000

    service, camera, items = run(wrong)
    event = items.wait("error")
    assert event.detail["what"] == "frame_clock" and "--camera-backend dshow" in event.text
    assert service.settings()["frame_clock"] == "arrival"
    until(lambda: camera.sources[0].number > 1000)
    later = [e for e in list(items.q.queue) if isinstance(e, CameraEvent) and e.kind == "error"]
    assert not [e for e in later if e.detail["what"] == "frame_clock"]
    camera.gone = True
    items.wait("disconnected")
    camera.gone = False
    items.wait("connected")
    assert items.wait("error").detail["what"] == "frame_clock"


def test_the_silence_is_measured_with_the_arrival() -> None:
    """``t_ns`` can be before the arrival. Only the arrival tells that the camera sends."""
    layer, camera = make()
    events: list[Any] = []
    service = CameraService(
        "a", layer, events.append, ServiceConfig(mode="stream"), clock=camera.clock
    )
    layer.open()
    now = camera.clock.now
    old = now - 6 * 10**9
    service._deliver(RawFrame(old, JpegImage(picture()), "jpeg", 1280, 800, arrival_ns=now))
    service._check_alive()
    assert layer.is_open and not events


def test_the_stop_waits_for_the_release_of_a_silent_camera(
    run: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """The first frame: 1.5 s at most. The release of a camera without frames: 4.3 s."""
    assert STOP_LIMIT_S >= FIRST_FRAME_S + CLOSE_LIMIT_S + 1.0
    released = threading.Event()

    def slow(camera: SimCamera) -> None:
        original = camera.factory

        def factory(*args: Any) -> Any:
            source = original(*args)
            close = source.close
            source.close = lambda: (released.wait(20), close())  # type: ignore[method-assign]
            return source

        camera.factory = factory  # type: ignore[method-assign]

    service, _camera, items = run(slow)
    items.wait("connected")
    service.request_stop()  # does not wait
    with caplog.at_level(logging.ERROR, logger="flopshot"):
        assert service.stop(0.1) is False
    assert "did not stop in 0.1 s" in caplog.text
    released.set()
    assert service.stop() is True


def test_the_rotation_changes_from_the_next_frame_on(run: Any) -> None:
    service, _camera, items = run()
    items.wait("connected")
    until(lambda: service.latest() is not None)
    service.set_rotation(180)
    items.wait("rotation")
    until(lambda: service.latest() is not None)
    assert service.latest().payload.rotation == 180
    assert service.settings()["rotation"] == 180


def test_no_word_in_the_log_for_a_normal_session(
    run: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="flopshot"):
        service, camera, items = run()
        items.wait("connected")
        until(lambda: camera.sources[0].number > 500)
        assert service.stop(10)
    assert not caplog.records


def numbers_of(f: RawFrame) -> tuple:
    return (f.t_ns, f.arrival_ns, f.time_source, f.lost_before, hash(f.payload))


@pytest.mark.parametrize("fault", ["none", "stamps", "late stamps", "exposure"])
def test_the_batches_have_the_frames_of_the_single_reads(fault: str) -> None:
    """Two equal cameras, one read with ``read`` and one with ``read_all``, frame by frame: with
    lost and damaged frames, pauses of 0 to 1.2 s, and a queue that is full."""
    rng = np.random.default_rng(675)
    pauses = rng.choice([3e6, 9e6, 17e6, 60e6, 110e6, 300e6, 1.2e9], 160)
    lose = {int(n) for n in rng.integers(150, 2500, 60)} | set(range(700, 712))
    both = []
    for batch in (False, True):
        layer, camera = make()
        camera.lose, camera.damage = lose, {333, 334, 901}
        if fault == "stamps":
            camera.stamp_of = lambda s: s + 50_000_000
        elif fault == "late stamps":
            camera.stamp_of = lambda s: s - 60_000_000 if s // 10**9 % 3 == 0 else s
        layer.open()
        got: list[RawFrame] = []
        for k, pause in enumerate(pauses):
            camera.clock.advance(pause)
            if fault == "exposure" and k == 80:
                layer.set_controls({"exposure": -5})
            # All the frames that wait. No result: perhaps a frame waits for its number.
            source, part = camera.sources[0], True
            source._produce()
            while part or source._queue:
                if batch:
                    frames_of_call = layer.read_all(0.0)
                else:
                    raw = layer.read(0.0)
                    frames_of_call = [] if raw is None else [raw]
                got += frames_of_call
                part = bool(frames_of_call)
        assert camera.sources[0].stats().dropped > 100
        assert layer.late == camera.sources[0].stats().dropped
        both.append(([numbers_of(f) for f in got], layer.frame_state()))
    assert len(both[0][0]) > 1000
    assert len(both[0][0]) == len(both[1][0])
    assert [a for a, b in zip(both[0][0], both[1][0], strict=True) if a != b] == []
    assert both[0][1] == both[1][1]


def test_a_reader_that_is_late_loses_no_frame_and_needs_one_call() -> None:
    layer, camera = make()
    camera.queue = QUEUE_FRAMES
    layer.open()
    frames(layer, 200)
    source = camera.sources[0]
    calls = 0
    original = source.read_all

    def counted(timeout_s: float) -> Any:
        nonlocal calls
        calls += 1
        return original(timeout_s)

    source.read_all = counted  # type: ignore[method-assign]
    arrivals: list[int] = []
    for pause in 50 * [100e6] + [1.5e9]:
        camera.clock.advance(pause)
        got = layer.read_all(0.1)
        arrivals += [f.arrival_ns or 0 for f in got]
        assert len(got) >= 11
    assert calls == 51
    wanted = [a for a in source.lines if arrivals[0] <= a <= arrivals[-1]]
    assert arrivals == wanted and len(arrivals) > 750
    assert layer.lost == layer.late == source.stats().dropped == 0


def test_the_rest_of_the_frames_comes_before_the_error_also_in_a_batch() -> None:
    layer, camera = make()
    layer.open()
    frames(layer, 200)
    camera.clock.advance(50e6)
    camera.sources[0]._produce()
    camera.gone = True
    assert len(layer.read_all(0.1)) >= 5
    with pytest.raises(CameraDisconnected, match="gone"):
        layer.read_all(0.1)


def test_a_batch_without_frames_ends_at_the_time_limit() -> None:
    layer, camera = make()
    layer.open()
    frames(layer, 10)
    camera.silent = True
    layer.read_all(0.1)
    start = camera.clock.now
    assert layer.read_all(0.1) == []
    assert camera.clock.now - start == 100_000_000


def test_the_log_tells_which_lost_frames_the_app_read_too_late(
    caplog: pytest.LogCaptureFixture,
) -> None:
    layer, camera = make()
    items: list[Any] = []
    service = CameraService(
        "a", layer, items.append, ServiceConfig(mode="stream"), clock=camera.clock
    )
    service._wait_and_open()

    def run(count: int) -> None:
        for _ in range(count):
            service._read_once()

    run(200)
    camera.lose = set(range(camera.sources[0].number + 5, camera.sources[0].number + 8))
    run(50)
    camera.clock.advance(1e9)  # the simulated queue has 64 frames (the real one 256)
    with caplog.at_level(logging.WARNING, logger="flopshot.cameras.service"):
        run(200)
    dropped = camera.sources[0].stats().dropped
    lost = [i for i in items if isinstance(i, CameraEvent) and i.detail.get("what") == "frames"]
    assert sum(i.detail["frames_lost"] for i in lost) == dropped + 3
    assert lost[-1].detail["frames_lost"] == layer.lost == dropped + 3 and layer.late == dropped
    told = "{0} frames lost, {1} of them because the app read the frames too late"
    total = "since its open: {0} frames lost, {1} read too late"
    assert f"{told}; {total}".format(layer.lost, dropped) in caplog.text

    # The next loss is not of the app: the message tells the new loss and the two totals.
    caplog.clear()
    camera.lose = set(range(camera.sources[0].number + 5, camera.sources[0].number + 7))
    with caplog.at_level(logging.WARNING, logger="flopshot.cameras.service"):
        run(round(LOSS_REPORT_S * 130))
    assert "camera a: 2 frames lost, 0 of them because the app read" in caplog.text
    assert total.format(dropped + 5, dropped) in caplog.text
