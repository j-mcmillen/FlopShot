"""``CameraService.set_rotation`` between two frames (issue #556): the test layer and the OpenCV
layer with fake devices. No camera closes."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from test_camera_service_opencv import FakeDevice, make_layer, read_frame

from flopshot.cameras.interface import Frame
from flopshot.cameras.service import CameraEvent, CameraService, FrameExpired, ServiceConfig
from flopshot.cameras.test_layer import TestCameraLayer

W, H = 32, 16
PLAIN = np.arange(W * H, dtype=np.uint16).astype(np.uint8).reshape(H, W)
TURNED = PLAIN[::-1, ::-1]


class Picture:
    """A source with the same picture for each frame: a turn is visible."""

    description = "picture"

    def image(self, index: int, t_ns: int | None = None) -> Any:
        return PLAIN.copy(), "png-gray8", W, H


class Rec:
    def __init__(self) -> None:
        self.items: list[Any] = []

    def __call__(self, item: Any) -> None:
        self.items.append(item)

    def events(self, kind: str) -> list[CameraEvent]:
        return [i for i in list(self.items) if isinstance(i, CameraEvent) and i.kind == kind]


def wait(test: Callable[[], Any], seconds: float = 5.0) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if value := test():
            return value
        time.sleep(0.005)
    pytest.fail("nothing in the time limit")


def turned(frame: Frame) -> bool:
    if np.array_equal(frame.payload, TURNED):
        return True
    assert np.array_equal(frame.payload, PLAIN)
    return False


def test_the_first_frame_after_the_change_is_turned_and_the_old_frames_are_gone() -> None:
    rec, layer = Rec(), TestCameraLayer(Picture(), fps=200)
    config = ServiceConfig(mode="stream", stream_frames_to_sink=True)
    service = CameraService("a", layer, rec, config)
    service.start()
    try:
        wait(lambda: len(service.frames_between(0, 2**62)) >= 10)
        service.set_rotation(180, 7)
        (event,) = wait(lambda: rec.events("rotation"))
        wait(lambda: len(service.frames_between(0, 2**62)) >= 10)
        assert event.detail == {"rotation": 180, "request": 7, "reason": ""}
        assert all(turned(f) for f in service.frames_between(0, 2**62))
        # All the frames in the sequence of the sink: old, then the event, then turned.
        k = rec.items.index(event)
        frames = [(i, turned(f)) for i, f in enumerate(list(rec.items)) if isinstance(f, Frame)]
        assert {t for i, t in frames if i < k} == {False}
        assert {t for i, t in frames if i > k} == {True}
        assert service.settings()["rotation"] == 180
        assert (layer.opens, layer.closes) == (1, 0)
    finally:
        service.stop()


def test_a_trigger_frame_that_nobody_took_goes_out_before_the_event() -> None:
    rec, layer = Rec(), TestCameraLayer(Picture(), trigger_delay_s=0.0)
    service = CameraService("a", layer, rec, ServiceConfig(mode="trigger"))
    service.start()
    try:
        wait(lambda: service.connected)
        layer.trigger()
        wait(service.latest)
        service.set_rotation(180)
        wait(lambda: rec.events("rotation"))
        kinds = [type(i) for i in rec.items if not isinstance(i, CameraEvent)]
        assert kinds == [Frame, FrameExpired] and service.latest() is None
        layer.trigger()
        assert turned(wait(service.latest))
    finally:
        service.stop()


def test_a_refusal_directly_before_the_change_keeps_the_rotation() -> None:
    rec, layer = Rec(), TestCameraLayer(Picture(), fps=200)
    service = CameraService("a", layer, rec, ServiceConfig(mode="stream"))
    service.start()
    try:
        wait(service.latest)

        def broken() -> str:
            raise RuntimeError("no answer")

        for refusal in (lambda: "The strobe is armed.", broken):
            n = len(rec.events("rotation"))
            service.set_rotation(180, refusal=refusal)
            event = wait(lambda n=n: rec.events("rotation")[n:])[0]
            assert event.detail["reason"]
        assert rec.events("error") == [] and service.settings()["rotation"] == 0
        assert not any(turned(f) for f in service.frames_between(0, 2**62))
    finally:
        service.stop()


def test_a_camera_that_is_not_connected_keeps_the_rotation_for_its_next_open() -> None:
    rec, layer = Rec(), TestCameraLayer(Picture(), fps=200)
    config = ServiceConfig(mode="stream", reconnect_s=0.05)
    service = CameraService("a", layer, rec, config)
    service.start()
    try:
        wait(service.latest)
        layer.unplug()
        wait(lambda: rec.events("disconnected"))
        service.set_rotation(180)
        wait(lambda: rec.events("rotation"))
        assert service.settings()["rotation"] == 180  # before the camera is back
        layer.plug()
        connected = wait(lambda: rec.events("connected")[1:])[0]
        assert connected.detail["settings"]["rotation"] == 180
        assert turned(wait(lambda: (f := service.latest()) and turned(f) and f))
    finally:
        service.stop()


class FormatOfLastFrame(TestCameraLayer):
    """As the OpenCV layer: the settings tell the pixels of the last frame, not of the next one."""

    pixels = ""

    def read(self, timeout_s: float) -> Any:
        raw = super().read(timeout_s)
        if raw is not None:
            self.pixels = "turned" if self._rotation else "plain"
        return raw

    def settings(self) -> dict[str, Any]:
        return {**super().settings(), "pixels": self.pixels}


def test_the_settings_have_the_format_of_the_turned_frames() -> None:
    layer = FormatOfLastFrame(Picture(), fps=200)
    service = CameraService("a", layer, Rec(), ServiceConfig(mode="stream"))
    service.start()
    try:
        wait(lambda: service.settings().get("pixels") == "plain")
        service.set_rotation(180)
        wait(lambda: service.settings()["pixels"] == "turned")
    finally:
        service.stop()


def test_a_bad_value_is_refused_at_once() -> None:
    service = CameraService("a", TestCameraLayer(), Rec())
    with pytest.raises(ValueError, match="0 or 180"):
        service.set_rotation(90)


@pytest.mark.parametrize("backend", ["DSHOW", "MSMF"])
def test_the_opencv_layer_turns_the_next_frame_and_does_not_close(backend: str) -> None:
    device = FakeDevice("cam")
    layer, world = make_layer(backend, device)
    layer.open()
    read_frame(layer)
    before = layer.settings()
    layer.set_rotation(180)
    assert before["rotation"] == 0 and layer.settings()["rotation"] == 180
    assert layer.is_open
    raw = read_frame(layer)
    assert raw.encoding == "png-gray8"  # also a raw MJPG frame: decoded, then turned
    layer.close()
    layer.open()
    assert layer.settings()["rotation"] == 180
    layer.close()
    with pytest.raises(ValueError):
        layer.set_rotation(90)
