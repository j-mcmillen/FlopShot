"""The Media Foundation layer of the stream mode with a simulated source (issue #603)."""

from __future__ import annotations

import logging
import queue
import time
from collections.abc import Callable, Iterator
from typing import Any

import numpy as np
import pytest
from fake_camera import FakeDevice
from fake_source import PERIOD_NS, SimCamera, SimClock, picture

from flopshot.cameras import opencv_layer
from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.interface import (
    CameraDisconnected,
    CameraError,
    CameraLayer,
    RawFrame,
)
from flopshot.cameras.jpeg import JpegImage, decode_grey
from flopshot.cameras.mf_layer import MfCameraLayer, MfConfig
from flopshot.cameras.opencv_layer import OpenCvCameraLayer, OpenCvConfig
from flopshot.cameras.service import CameraEvent, CameraService, ServiceConfig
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
        source_factory=camera.factory,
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


def test_a_slow_consumer_loses_frames_without_a_mark_and_the_layer_counts_them() -> None:
    layer, camera = make()
    layer.open()
    frames(layer, 200)
    camera.clock.advance(300e6)  # the queue keeps 64 frames: no loss
    frames(layer, 100)
    assert layer.lost == 0
    camera.clock.advance(1e9)
    got = frames(layer, 100)
    dropped = camera.sources[0].stats().dropped
    assert dropped > 40
    assert sum(f.lost_before for f in got) == layer.lost == dropped
    assert all(f.time_source == "frame_clock" for f in got[70:])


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
