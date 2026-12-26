"""The OpenCV camera layer with the fake camera of the probe tests, and the A/B assignment."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from typing import Any

import cv2
import numpy as np
import pytest
from fake_camera import (  # fast_empty_reads: an autouse fixture
    REAL_EMPTY_READ_MIN_S,
    FakeCapture,
    FakeControls,
    FakeDevice,
    FakeWorld,
    fast_empty_reads,  # noqa: F401
)

from flopshot.cameras import HW_TRANSFORMS_VARIABLE, opencv_layer
from flopshot.cameras.assignment import (
    CameraLocator,
    CameraSelection,
    DeviceFinder,
    assign,
    identity_of,
    make_locators,
    matches,
)
from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.interface import CameraDisconnected, CameraError, CameraLayer
from flopshot.cameras.opencv_layer import SETTABLE_CONTROLS, OpenCvCameraLayer, OpenCvConfig
from flopshot.cameras.payload import PIXELS_UNCHANGED, jpeg_info
from flopshot.cameras.probe.reader import TimedReader
from flopshot.cameras.service import CameraEvent, CameraService, ServiceConfig
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL, ControlState, DshowDevice
from flopshot.cameras.windows.mf import MfDevice

LOCATION_0 = "PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(1)"
LOCATION_1 = "PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(2)"
TEST_TRIGGER_CHECK_S = 0.3


def usb_device(
    number: int,
    serial: str | None = None,
    location: str | None = None,
    usb: tuple[str, str] = ("32E4", "9281"),
) -> CameraDevice:
    last = serial or f"5&2C0B1E8B&0&{number + 1}"
    vid, pid = usb
    instance = rf"USB\VID_{vid}&PID_{pid}\{last}"
    low = f"vid_{vid}&pid_{pid}".lower()
    return CameraDevice(
        number=number,
        name="U20CAM-9281M" if usb == ("32E4", "9281") else "USB Camera",
        instance_id=instance,
        dshow_index=number,
        dshow_path=rf"\\?\usb#{low}#{last.lower()}#{{65e8773d}}\global",
        msmf_index=number,
        msmf_link=rf"\\?\usb#{low}#{last.lower()}#{{e5323777}}\global",
        usb_parent=instance,
        usb_location_path=location,
        serial=serial,
    )


def make_layer(
    backend: str,
    device: FakeDevice,
    controls: bool = True,
    opener: Any = None,
    usb: tuple[str, str] = ("32E4", "9281"),
    **config: Any,
) -> tuple[OpenCvCameraLayer, FakeWorld]:
    world = FakeWorld({backend: {0: device}})
    entry = usb_device(0, "SN0001", LOCATION_0, usb)
    # A short frame check of the trigger mode: the fake streams at 100 frames each second.
    config.setdefault("trigger_check_s", TEST_TRIGGER_CHECK_S)
    layer = OpenCvCameraLayer(
        lambda: entry,
        OpenCvConfig(backend=backend, **config),
        opener=opener or world.open,
        controls_for=(lambda _d: FakeControls(device)) if controls else (lambda _d: None),
    )
    return layer, world


def model_fake(model: str) -> tuple[FakeDevice, tuple[str, str]]:
    """A fake camera of a model of models.py and its USB VID:PID."""
    vid, pid = model.split(":")
    if model == "0C45:636D":
        return FakeDevice.model_0c45(trigger_wait_s=0.2), (vid, pid)
    return FakeDevice("cam", trigger_wait_s=0.2), (vid, pid)


def read_frame(layer: OpenCvCameraLayer, seconds: float = 3.0) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        raw = layer.read(0.1)
        if raw is not None:
            return raw
    pytest.fail("no frame")


# ----- OpenCV layer ------------------------------------------------------------------------


def test_opencv_layer_is_a_camera_layer() -> None:
    layer, _ = make_layer("DSHOW", FakeDevice("cam"))
    assert isinstance(layer, CameraLayer)


def test_dshow_trigger_mode_stops_the_frames_and_close_restores_the_stream() -> None:
    device = FakeDevice("cam")
    layer, world = make_layer("DSHOW", device)
    layer.open()
    assert layer.is_open and layer.settings()["mode"] == "stream"
    identity = layer.identity()
    assert identity is not None
    assert (identity.name, identity.path, identity.serial) == ("U20CAM-9281M", LOCATION_0, "SN0001")
    result = layer.set_mode("trigger")
    assert result["verified"] is True and device.trigger_mode
    assert layer.settings()["trigger_verified"] is True
    # The fake waits 1 s without a trigger, then read() fails: that is not a disconnect.
    deadline = time.monotonic() + 1.4
    while time.monotonic() < deadline:
        assert layer.read(0.1) is None
    assert layer.is_alive() is True
    result = layer.set_mode("stream")
    assert result["verified"] is True and not device.trigger_mode
    layer.set_mode("trigger")
    layer.close()
    assert not device.trigger_mode  # never left in trigger mode
    assert not world.captures[0].opened  # released
    assert layer.abandoned == 0 and not layer.is_open


def test_dshow_gives_grey_from_bgr_and_marks_the_conversion() -> None:
    device = FakeDevice("cam")
    layer, _ = make_layer("DSHOW", device)
    assert layer.config.output == "default"  # DSHOW: no raw output
    layer.open()
    layer.set_mode("stream")
    settings = layer.settings()
    assert {"pixels", "format", "frame_note"} <= set(settings)  # before the first frame too
    assert settings["pixels"] is None
    before = time.perf_counter_ns()
    raw = read_frame(layer)
    assert raw.t_ns >= before
    assert raw.encoding == "png-gray8" and (raw.width, raw.height) == (1280, 800)
    assert raw.payload.shape == (800, 1280)
    assert int(raw.payload[400, 600]) == int(device.level())
    settings = layer.settings()
    assert settings["output"] == "default" and settings["output_ok"] is None
    assert settings["format"] == "YUY2"
    assert settings["pixels"] == "converted from YUY2 to BGR by DirectShow, green channel"
    assert settings["frame_note"] is None
    assert settings["backend"] == "DSHOW" and settings["controls_source"] == "device"
    layer.close()


def test_dshow_with_raw_output_is_found_out_at_the_first_frame() -> None:
    """OpenCV 5.1.0 CAP_DSHOW: set(CONVERT_RGB, 0) returns True, but the frames are BGR."""
    device = FakeDevice("cam")
    layer, _ = make_layer("DSHOW", device, output="raw")
    layer.open()
    assert layer.settings()["output_set"] is True  # the answer of set() proves nothing
    assert layer.settings()["output_ok"] is None  # not known before the first frame
    read_frame(layer)
    settings = layer.settings()
    assert settings["output_ok"] is False
    assert settings["pixels"] != PIXELS_UNCHANGED
    assert any("output raw was requested" in n for n in layer.notes)
    layer.close()


def test_the_default_config_is_dshow_1280x800_10fps_on_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Owner decision (11 December 2026): DirectShow by default. CAP_MSMF gave no frames of
    the 0C45:636D cameras; it stays selectable (with output raw by default)."""
    monkeypatch.setattr(sys, "platform", "win32")
    config = OpenCvConfig()
    assert (config.backend, config.output) == ("DSHOW", "default")
    assert (config.stream_focus, config.rotation) == (None, 0)
    assert OpenCvConfig(backend="MSMF").output == "raw"
    assert (config.width, config.height, config.fps) == (1280, 800, 10.0)
    assert OpenCvConfig(backend="DSHOW").output == "default"
    assert OpenCvConfig(backend="DSHOW", output="raw").output == "raw"
    with pytest.raises(ValueError):
        OpenCvConfig(output="grey")  # type: ignore[arg-type]


def test_msmf_raw_mjpeg_frames_are_the_jpeg_bytes() -> None:
    device = FakeDevice("cam")
    layer, _ = make_layer("MSMF", device, fourcc="MJPG", width=1280, height=800, fps=120)
    layer.open()
    raw = read_frame(layer)
    assert raw.encoding == "jpeg" and isinstance(raw.payload, bytes)
    info = jpeg_info(raw.payload)
    assert info is not None and info.end == len(raw.payload)
    decoded = cv2.imdecode(np.frombuffer(raw.payload, np.uint8), cv2.IMREAD_GRAYSCALE)
    assert decoded.shape == (800, 1280)
    settings = layer.settings()
    assert settings["format"] == "MJPG" and settings["pixels"] == PIXELS_UNCHANGED
    assert settings["output_ok"] is True
    assert layer.set_mode("trigger")["verified"] is True and device.trigger_mode
    layer.close()
    assert not device.trigger_mode


def test_msmf_raw_yuy2_frames_are_the_y_plane() -> None:
    device = FakeDevice("cam", native=[("YUY2", 640, 400, 30.0)])
    layer, _ = make_layer("MSMF", device, fourcc="YUY2", width=640, height=400, fps=30)
    layer.open()
    raw = read_frame(layer)
    assert raw.encoding == "png-gray8" and raw.payload.shape == (400, 640)
    assert np.all(raw.payload[1:, :] == int(device.level()))
    assert layer.settings()["format"] == "YUY2"
    assert layer.settings()["pixels"] == PIXELS_UNCHANGED
    layer.close()


def test_controls_are_set_and_read_back_on_the_device() -> None:
    device = FakeDevice("cam")
    layer, _ = make_layer("DSHOW", device)
    layer.open()
    results = layer.set_controls({"exposure": -9, "gain": 20})
    assert results["exposure"]["verified"] and results["gain"]["verified"]
    assert device.controls["exposure"][:2] == [-9, FLAG_MANUAL]
    assert device.controls["gain"][:2] == [20, FLAG_MANUAL]
    settings = layer.settings()
    assert (settings["exposure"], settings["exposure_auto"], settings["gain"]) == (-9, False, 20)
    assert "log2" in settings["exposure_unit"]
    with pytest.raises(ValueError):
        layer.set_controls({"focus": 1})  # the mode uses focus
    layer.close()


def test_settings_have_the_ranges_that_the_device_gives() -> None:
    """Issue #35: a control without a known range has no entry."""

    class PartRanges(FakeControls):
        def read_all(self) -> dict[str, ControlState]:
            states = super().read_all()
            states["gain"].minimum = states["gain"].maximum = None  # GetRange failed
            states["brightness"] = ControlState("brightness", "fake", value=3, minimum=0)
            return states

    device = FakeDevice("cam")
    layer, _ = make_layer("DSHOW", device)
    assert layer.settings()["ranges"] == {}  # not open: nothing was read
    layer._controls_for = lambda _d: PartRanges(device)
    layer.open()
    settings = layer.settings()
    lo, hi = device.controls["exposure"][2:4]
    assert settings["ranges"]["exposure"] == [lo, hi]
    assert settings["gain"] is not None and "gain" not in settings["ranges"]
    assert settings["brightness"] == 3 and "brightness" not in settings["ranges"]
    layer.close()


def test_the_ranges_have_the_control_names_of_the_settings_window() -> None:
    """Review 1 of #439: the names of `set_controls`, not the DirectShow names."""
    device = FakeDevice("cam")
    expected = {}
    for i, (name, device_name) in enumerate(SETTABLE_CONTROLS.items()):
        lo, hi = -20 - i, 20 + i  # a different range for each control
        device.controls[device_name] = [-6, FLAG_MANUAL, lo, hi, 1, 0]
        expected[name] = [lo, hi]
    layer, _ = make_layer("DSHOW", device)
    layer.open()
    ranges = layer.settings()["ranges"]
    layer.close()
    assert {name: ranges.get(name) for name in SETTABLE_CONTROLS} == expected
    assert "white_balance" not in ranges and "backlight_compensation" not in ranges


@pytest.mark.parametrize(
    ("name", "value", "lo", "hi", "used"),
    [
        ("gain", 10, 0, 0, False),
        ("brightness", 500, -64, 64, False),
        ("exposure", -6, -13, -7, False),
        ("gain", 10, 100, 0, False),  # minimum above maximum
        ("gain", None, 100, 0, False),
        ("gain", 10, 10, 10, True),  # one permitted value, and the control has it
        ("gain", 0, 0, 100, True),
        ("gain", 100, 0, 100, True),
        ("gain", None, 0, 100, True),  # the value is not known
    ],
)
def test_a_range_that_does_not_contain_the_value_is_left_out(
    name: str, value: int | None, lo: int, hi: int, used: bool, caplog: pytest.LogCaptureFixture
) -> None:
    """Review 2 of #439. The log has one line for each read, not for each `settings()`."""
    device = FakeDevice("cam")
    device.controls[name] = [value, FLAG_MANUAL, lo, hi, 1, 0]  # type: ignore[list-item]
    layer, _ = make_layer("DSHOW", device)
    with caplog.at_level(logging.DEBUG, logger="flopshot.cameras.opencv_layer"):
        layer.open()
        caplog.clear()
        layer._read_values()
        first, second = layer.settings(), layer.settings()
    layer.close()
    assert first["ranges"] == second["ranges"] and first[name] == value
    assert first["ranges"].get(name) == ([lo, hi] if used else None)
    assert "contrast" in first["ranges"]  # the other controls keep their range
    lines = [r for r in caplog.records if "is not used" in r.getMessage()]
    assert len(lines) == (0 if used else 1)


def test_settings_without_device_access_have_no_ranges() -> None:
    layer, _ = make_layer("DSHOW", FakeDevice("cam"), controls=False)
    layer.open()
    settings = layer.settings()
    assert settings["controls_source"] == "opencv" and settings["ranges"] == {}
    layer.close()


def test_the_service_gives_the_ranges_only_to_the_settings_window() -> None:
    """Issue #35: `settings()` and the connected event go to the records."""
    device = FakeDevice("cam")
    layer, _ = make_layer("DSHOW", device)
    items: list[Any] = []
    service = CameraService("a", layer, items.append, ServiceConfig(mode="stream"))
    service.start()
    try:
        deadline = time.monotonic() + 5.0
        while not service.connected:
            assert time.monotonic() < deadline
            time.sleep(0.02)
        shown, stored = service.settings_with_ranges(), service.settings()
        changed = service.settings_with_ranges()
        changed["ranges"]["gain"][0] = -999  # a copy: the service keeps its ranges
        changed["ranges"].clear()
        assert service.settings_with_ranges()["ranges"] == shown["ranges"] != {}
    finally:
        assert service.stop(10.0)
    assert shown["ranges"]["gain"] == device.controls["gain"][2:4]
    assert "ranges" not in stored and stored["gain"] == shown["gain"]
    (event,) = [i for i in items if isinstance(i, CameraEvent) and i.kind == "connected"]
    assert event.detail["settings"]["mode"] == "stream"
    assert "ranges" not in event.detail["settings"]


class NoGainCapture(FakeCapture):
    """OpenCV accepts no gain: the layer must set it on the device."""

    def set(self, prop: int, value: float) -> bool:
        return False if prop == cv2.CAP_PROP_GAIN else super().set(prop, value)


def test_controls_fall_back_to_the_device() -> None:
    device = FakeDevice("cam")
    layer, _ = make_layer("DSHOW", device, opener=lambda i, api: NoGainCapture(device))
    layer.open()
    result = layer.set_controls({"gain": 40})["gain"]
    assert result["opencv_ok"] is False
    assert result["device_set"]["ok"] and result["verified"]
    assert device.controls["gain"][0] == 40
    layer.close()


def test_controls_without_device_access() -> None:
    device = FakeDevice("cam")
    dshow, _ = make_layer("DSHOW", device, controls=False)
    dshow.open()
    assert dshow.set_controls({"gain": 30})["gain"]["verified"] is True
    assert dshow.settings()["controls_source"] == "opencv"
    assert dshow.settings()["gain"] == 30.0
    assert dshow.is_alive() is None  # no device access: cannot tell
    dshow.close()
    msmf, _ = make_layer("MSMF", FakeDevice("cam2"), controls=False, fourcc="MJPG")
    msmf.open()
    assert msmf.set_controls({"gain": 30})["gain"]["verified"] is None  # MSMF get() is useless
    assert msmf.settings()["controls_source"] is None and msmf.settings()["gain"] is None
    msmf.close()


def test_open_errors() -> None:
    layer = OpenCvCameraLayer(lambda: None, OpenCvConfig())
    with pytest.raises(CameraError, match="not connected"):
        layer.open()
    no_index = r"USB\VID_32E4&PID_9281\X"
    entry = CameraDevice(number=0, name="cam", instance_id=no_index)  # no OpenCV index
    with pytest.raises(CameraError, match="index"):
        OpenCvCameraLayer(lambda: entry, OpenCvConfig()).open()
    world = FakeWorld({"DSHOW": {}})  # the index does not open
    layer = OpenCvCameraLayer(lambda: usb_device(0), OpenCvConfig(), opener=world.open)
    with pytest.raises(CameraError, match="did not open"):
        layer.open()
    assert not layer.is_open
    with pytest.raises(ValueError):
        OpenCvConfig(backend="V4L2")
    with pytest.raises(ValueError):
        OpenCvConfig(fourcc="MJPEG")


def test_a_closed_capture_is_a_disconnect() -> None:
    device = FakeDevice("cam")
    layer, world = make_layer("DSHOW", device)
    layer.open()
    read_frame(layer)
    world.captures[0].opened = False  # the camera went away
    with pytest.raises(CameraDisconnected):
        for _ in range(10):
            layer.read(0.1)
    layer.close()


class InstantFailCapture:
    """read() fails at once and the capture stays "open", as a driver can do."""

    def __init__(self) -> None:
        self.released = False

    def isOpened(self) -> bool:
        return True

    def read(self) -> tuple[bool, None]:
        return False, None

    def get(self, prop: int) -> float:
        return 0.0

    def set(self, prop: int, value: float) -> bool:
        return True

    def release(self) -> None:
        self.released = True


@pytest.mark.parametrize("mode", ["stream", "trigger"])
def test_fast_failures_without_device_access_are_a_disconnect(mode: str) -> None:
    capture = InstantFailCapture()
    layer, _ = make_layer("DSHOW", FakeDevice("cam"), controls=False, opener=lambda i, a: capture)
    layer.open()
    layer.set_mode(mode)  # type: ignore[arg-type]
    start = time.monotonic()
    with pytest.raises(CameraDisconnected):
        for _ in range(20):
            assert layer.read(0.05) is None
    assert time.monotonic() - start >= 0.18  # no loop without a pause
    layer.close()
    assert capture.released


def test_fast_failures_in_trigger_mode_with_a_live_device_are_normal() -> None:
    capture = InstantFailCapture()
    layer, _ = make_layer("DSHOW", FakeDevice("cam"), opener=lambda i, a: capture)
    layer.open()
    layer.set_mode("trigger")
    for _ in range(12):
        assert layer.read(0.01) is None
    layer.close()


def test_is_alive_finds_a_lost_device_and_a_lost_trigger_mode() -> None:
    device = FakeDevice("cam")
    layer, _ = make_layer("DSHOW", device)
    assert layer.is_alive() is False  # not open
    layer.open()
    layer.set_mode("trigger")
    assert layer.is_alive() is True
    device.controls["focus"][1] = FLAG_AUTO  # the camera was reset
    assert layer.is_alive() is False
    device.controls["focus"][1] = FLAG_MANUAL

    class Gone(FakeControls):
        def get(self, name: str) -> tuple[int, int]:
            # DirectShowControls when the path is not in the DirectShow list.
            raise LookupError("no DirectShow device with the path p")

    class Busy(FakeControls):
        def get(self, name: str) -> tuple[int, int]:
            raise OSError("HRESULT 0x800700AA: the device is in use")

    layer._controls = Gone(device)
    assert layer.is_alive() is False
    layer._controls = Busy(device)
    assert layer.is_alive() is None  # an error of the check: cannot tell
    assert any("device is in use" in n for n in layer.notes)
    layer._controls = FakeControls(device)
    layer.close()


def test_service_with_the_opencv_layer_sets_the_trigger_mode_again_after_a_reset() -> None:
    device = FakeDevice("cam")
    layer, world = make_layer("DSHOW", device, fourcc="MJPG", width=640, height=400, fps=60)
    items: list[Any] = []
    service = CameraService(
        "a", layer, items.append, ServiceConfig(mode="trigger", liveness_s=0.1, reconnect_s=0.2)
    )
    service.start()
    try:
        deadline = time.monotonic() + 5.0
        while not any(isinstance(i, CameraEvent) and i.kind == "connected" for i in items):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert device.trigger_mode
        device.controls["focus"][1] = FLAG_AUTO  # a USB reset: back to stream mode
        while len([i for i in items if isinstance(i, CameraEvent) and i.kind == "connected"]) < 2:
            assert time.monotonic() < deadline + 5.0
            time.sleep(0.02)
        kinds = [i.kind for i in items if isinstance(i, CameraEvent)]
        assert "disconnected" in kinds
        assert device.trigger_mode  # set again
        assert len(world.captures) == 2
    finally:
        assert service.stop(10.0)
    assert not device.trigger_mode
    assert not any(c.opened for c in world.captures)


def test_msmf_sets_the_variable_for_hardware_transforms(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(opencv_layer.HW_TRANSFORMS_VARIABLE, raising=False)
    layer, _ = make_layer("MSMF", FakeDevice("cam"), fourcc="MJPG")
    layer.open()
    import os

    assert os.environ[opencv_layer.HW_TRANSFORMS_VARIABLE] == "0"
    assert any("prepare_environment" in n for n in layer.notes)  # too late: say so
    layer.close()


def run_python(code: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != HW_TRANSFORMS_VARIABLE}
    return subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True, env=env
    )


def test_prepare_environment_before_and_after_cv2() -> None:
    code = (
        "import os, sys, flopshot.cameras as c\n"
        "assert 'cv2' not in sys.modules\n"
        "first = c.prepare_environment()\n"
        "import cv2\n"
        "second = c.prepare_environment()\n"
        "print(first, second, os.environ[c.HW_TRANSFORMS_VARIABLE])\n"
    )
    result = run_python(code)
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["True", "False", "0"]


def test_probe_sets_the_variable_before_cv2_loads() -> None:
    """The probe command line calls prepare_environment() before the first import of cv2."""
    code = (
        "import importlib.abc, os, sys\n"
        f"VAR = {HW_TRANSFORMS_VARIABLE!r}\n"
        "seen = {}\n"
        "class Hook(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, name, path, target=None):\n"
        "        if name == 'cv2' and 'env' not in seen:\n"
        "            seen['env'] = os.environ.get(VAR)\n"
        "        return None\n"
        "sys.meta_path.insert(0, Hook())\n"
        "from flopshot.cameras.probe import cli\n"
        "assert 'cv2' not in sys.modules\n"
        "cli.discover = lambda opener, backends: ([], {'errors': []})\n"
        "cli.main(['--list'])\n"
        "print(seen)\n"
        "sys.exit(0 if seen.get('env') == '0' else 1)\n"
    )
    result = run_python(code)
    assert result.returncode == 0, result.stdout + result.stderr


# ----- review fixes: mode, close, atexit, reader, liveness ---------------------------------


class StuckCapture(FakeCapture):
    """OpenCV cannot set Focus Auto (set(AUTOFOCUS, 1) fails)."""

    def _set(self, prop: int, value: float) -> bool:
        if prop == cv2.CAP_PROP_AUTOFOCUS and value:
            return False
        return super()._set(prop, value)


class StuckControls(FakeControls):
    """The device refuses Focus Auto `failures` times (a busy driver)."""

    def __init__(self, device: FakeDevice, failures: int) -> None:
        super().__init__(device)
        self.failures = failures
        self.auto_attempts = 0

    def set(self, name: str, value: int, flags: int) -> None:
        if name == "focus" and not flags & FLAG_MANUAL:
            self.auto_attempts += 1
            if self.failures > 0:
                self.failures -= 1
                raise OSError("busy")
        super().set(name, value, flags)


def test_close_restores_the_stream_mode_after_a_failed_change() -> None:
    """Proof of the review: set_mode("stream") failed, then close() did not try again."""
    device = FakeDevice("cam")
    controls = StuckControls(device, failures=1)
    entry = usb_device(0, "SN0001", LOCATION_0)
    layer = OpenCvCameraLayer(
        lambda: entry,
        OpenCvConfig(backend="DSHOW"),
        opener=lambda i, a: StuckCapture(device),
        controls_for=lambda _d: controls,
    )
    layer.open()
    assert layer.set_mode("trigger")["verified"] is True
    result = layer.set_mode("stream")
    assert result["verified"] is False and device.trigger_mode
    assert result["layer_mode"] == "trigger"  # the mode did not change
    assert layer.settings()["mode"] == "trigger"
    layer.close()  # a second attempt
    assert controls.auto_attempts == 2
    assert not device.trigger_mode


def test_close_notes_a_restore_that_is_not_confirmed() -> None:
    device = FakeDevice("cam")
    controls = StuckControls(device, failures=10)
    entry = usb_device(0, "SN0001", LOCATION_0)
    layer = OpenCvCameraLayer(
        lambda: entry,
        OpenCvConfig(backend="DSHOW"),
        opener=lambda i, a: StuckCapture(device),
        controls_for=lambda _d: controls,
    )
    layer.open()
    layer.set_mode("trigger")
    layer.close()
    assert device.trigger_mode
    assert any("not confirmed (Focus does not have the stream flag)" in n for n in layer.notes)


def test_close_restores_a_camera_found_in_trigger_mode_without_a_mode_change() -> None:
    device = FakeDevice("cam")
    device.controls["focus"][1] = FLAG_MANUAL  # left in trigger mode by an earlier run
    layer, _ = make_layer("DSHOW", device)
    layer.open()
    assert layer.settings()["mode"] == "trigger"
    layer.close()
    assert not device.trigger_mode


def test_a_trigger_mode_that_is_not_confirmed_does_not_change_the_layer_mode() -> None:
    device = FakeDevice("cam")

    class NoManual(FakeControls):
        def set(self, name: str, value: int, flags: int) -> None:
            if name == "focus" and flags & FLAG_MANUAL:
                raise OSError("busy")
            super().set(name, value, flags)

    class NoAutofocus(FakeCapture):
        def _set(self, prop: int, value: float) -> bool:
            return False if prop == cv2.CAP_PROP_AUTOFOCUS else super()._set(prop, value)

    entry = usb_device(0, "SN0001", LOCATION_0)
    layer = OpenCvCameraLayer(
        lambda: entry,
        OpenCvConfig(backend="DSHOW"),
        opener=lambda i, a: NoAutofocus(device),
        controls_for=lambda _d: NoManual(device),
    )
    layer.open()
    result = layer.set_mode("trigger")
    assert result["verified"] is False and result["layer_mode"] == "stream"
    assert layer.settings()["mode"] == "stream" and not device.trigger_mode
    layer.close()


@pytest.mark.parametrize("model", ["32E4:9281", "0C45:636D"])
def test_the_atexit_hook_sets_the_stream_flag_on_open_cameras(model: str) -> None:
    device, usb = model_fake(model)
    layer, world = make_layer("DSHOW", device, usb=usb)
    layer.open()
    layer.set_mode("trigger")
    assert device.trigger_mode
    assert layer in opencv_layer._open_layers
    assert opencv_layer.restore_open_layers() >= 1
    assert not device.trigger_mode
    assert world.captures[0].opened  # the hook does not close the capture
    assert layer.restore_stream_flag() is False  # Focus has the stream flag already
    assert device.controls["focus"][1] == device.stream_flag
    layer.close()
    assert layer not in opencv_layer._open_layers


class BlockingCapture(FakeCapture):
    """read() waits until `go` is set (a CAP_MSMF read can wait up to 10 s)."""

    def __init__(self, device: FakeDevice) -> None:
        super().__init__(device)
        self.go = threading.Event()
        self.released = threading.Event()

    def read(self) -> tuple[bool, np.ndarray | None]:
        self.go.wait(10.0)
        return False, None

    def release(self) -> None:
        super().release()
        self.released.set()


def test_timed_reader_releases_an_abandoned_capture_when_the_read_returns() -> None:
    capture = BlockingCapture(FakeDevice("cam"))
    reader = TimedReader(capture)
    assert reader.read(0.01) is None
    assert reader.close(0.05) is False  # the read still waits
    assert reader.abandoned and not capture.released.is_set()
    capture.go.set()
    assert capture.released.wait(2.0)
    assert reader.released_late


def test_timed_reader_closes_normally_when_the_read_ends_in_time() -> None:
    capture = BlockingCapture(FakeDevice("cam"))
    reader = TimedReader(capture)
    assert reader.read(0.01) is None
    threading.Timer(0.05, capture.go.set).start()
    assert reader.close(2.0) is True
    assert not reader.abandoned and not capture.released.is_set()


def test_layer_close_with_a_read_that_does_not_end(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opencv_layer, "CLOSE_TIMEOUT_S", 0.05)
    device = FakeDevice("cam")
    capture = BlockingCapture(device)
    layer, _ = make_layer("DSHOW", device, opener=lambda i, a: capture)
    layer.open()
    assert layer.read(0.01) is None
    layer.close()
    assert layer.abandoned == 1 and not layer.is_open
    assert not capture.released.is_set()  # not while read() runs
    capture.go.set()
    assert capture.released.wait(2.0)  # released by the reader thread


class SlowFailCapture(InstantFailCapture):
    """read() fails after 0.6 s (longer than FAST_FAIL_S)."""

    def read(self) -> tuple[bool, None]:
        time.sleep(0.6)
        return False, None


def test_no_sleep_after_a_slow_failure() -> None:
    capture = SlowFailCapture()
    # No frame check in set_mode: its reads would change the timing of this test.
    layer, _ = make_layer(
        "DSHOW",
        FakeDevice("cam"),
        controls=False,
        opener=lambda i, a: capture,
        trigger_check_s=0.0,
    )
    layer.open()
    layer.set_mode("trigger")
    assert layer.read(0.5) is None  # time-out: the read continues
    start = time.monotonic()
    assert layer.read(0.5) is None  # the slow failure arrives after about 0.1 s
    assert time.monotonic() - start < 0.4  # before the fix: the rest of the 0.5 s
    layer.close()


def test_a_refused_second_device_instance_is_not_a_disconnect() -> None:
    """Proof of the review: Focus get() raised "device in use" -> reconnect loop."""
    device = FakeDevice("cam")
    world = FakeWorld({"DSHOW": {0: device}})

    class Busy(FakeControls):
        def get(self, name: str) -> tuple[int, int]:
            raise OSError("HRESULT 0x800700AA: the device is in use")

        def read_all(self) -> dict[str, Any]:
            raise OSError("busy")

        def set(self, name: str, value: int, flags: int) -> None:
            raise OSError("busy")

    entry = usb_device(0, "SN0001", LOCATION_0)
    layer = OpenCvCameraLayer(
        lambda: entry,
        OpenCvConfig(backend="DSHOW"),
        opener=world.open,
        controls_for=lambda _d: Busy(device),
    )
    items: list[Any] = []
    service = CameraService(
        "a", layer, items.append, ServiceConfig(mode="trigger", liveness_s=0.2, reconnect_s=0.2)
    )
    service.start()
    try:
        time.sleep(1.5)
    finally:
        assert service.stop(5.0)
    kinds = [i.kind for i in items if isinstance(i, CameraEvent)]
    assert kinds.count("connected") == 1 and kinds.count("disconnected") == 0


# ----- camera A and camera B ---------------------------------------------------------------


def devices_three() -> list[CameraDevice]:
    first = usb_device(0, None, LOCATION_0)
    second = usb_device(1, "SN0002", LOCATION_1)
    virtual = CameraDevice(number=2, name="OBS Virtual Camera", dshow_index=2)
    return [virtual, first, second]


def test_assignment_by_enumeration_order_uses_usb_cameras() -> None:
    virtual, first, second = devices_three()
    result = assign([virtual, first, second], CameraSelection())
    assert result == {"a": first, "b": second}
    assert assign([virtual], CameraSelection()) == {"a": virtual, "b": None}


def test_assignment_by_serial_or_path_ignores_the_case() -> None:
    virtual, first, second = devices_three()
    devices = [virtual, first, second]
    result = assign(devices, CameraSelection(a="sn0002", b=LOCATION_0.lower()))
    assert result == {"a": second, "b": first}
    assert matches(first, first.dshow_path or "")
    assert matches(first, (first.msmf_link or "").upper())
    assert matches(first, f"  {first.instance_id}  ")
    assert not matches(first, "SN0002")
    # A with a setting, B without: B takes the first free USB camera.
    assert assign(devices, CameraSelection(a=LOCATION_1)) == {"a": second, "b": first}


def test_a_camera_with_a_setting_never_falls_back_to_the_order() -> None:
    virtual, first, second = devices_three()
    result = assign([virtual, first, second], CameraSelection(a="SN9999"))
    assert result["a"] is None
    assert result["b"] is first  # B has no setting
    result = assign([virtual, first, second], CameraSelection(a="SN0002", b="SN0002"))
    assert result == {"a": second, "b": None}  # one device for one camera only
    assert assign([virtual, first], CameraSelection(b="SN0002")) == {"a": first, "b": None}


def test_identity_for_shot_json() -> None:
    _, first, _ = devices_three()
    assert identity_of(first).to_dict() == {
        "name": "U20CAM-9281M",
        "path": LOCATION_0,
        "serial": None,
    }
    bare = CameraDevice(number=0, name="cam", instance_id=r"USB\VID_1&PID_2\X")
    assert identity_of(bare).path == r"USB\VID_1&PID_2\X"


def test_locators_keep_their_device_when_the_order_changes() -> None:
    virtual, first, second = devices_three()
    current = [virtual, first, second]
    locators = make_locators(CameraSelection(), lambda: list(current))
    assert locators["a"]() is first and locators["b"]() is second
    current = [second, first]  # a reconnect changed the order
    assert locators["a"]() is first and locators["b"]() is second
    current = [second]
    assert locators["a"]() is None  # camera A is not connected
    assert locators["b"]() is second


def test_a_late_camera_b_does_not_take_camera_a() -> None:
    _, first, second = devices_three()
    current = [second]
    locators = make_locators(CameraSelection(), lambda: list(current))
    assert locators["a"]() is second  # only one camera at the start: it is A
    assert locators["b"]() is None
    current = [first, second]  # B appears before A in the order
    assert locators["b"]() is first
    assert locators["a"]() is second


def test_locator_with_a_setting() -> None:
    _, first, second = devices_three()
    locator = CameraLocator("b", CameraSelection(b="SN0002"), lambda: [first, second])
    assert locator() is second
    assert locator.pinned is None  # the setting identifies it: no pin


def test_device_finder_joins_the_lists_and_keeps_the_pnp_list() -> None:
    calls = {"pnp": 0}
    entry = usb_device(0, "SN0001", LOCATION_0)
    ds = [DshowDevice(0, "U20CAM-9281M", entry.dshow_path)]
    mf = [MfDevice(0, "U20CAM-9281M", entry.msmf_link)]

    def pnp() -> list[dict[str, Any]]:
        calls["pnp"] += 1
        return [
            {
                "instance_id": entry.instance_id,
                "location": "Port_#0001.Hub_#0001",
                "location_paths": [LOCATION_0],
            }
        ]

    finder = DeviceFinder(lambda: ds, lambda: mf, pnp, windows=True)
    found = finder()
    assert len(found) == 1
    assert found[0].serial == "SN0001" and found[0].usb_location_path == LOCATION_0
    assert (found[0].dshow_index, found[0].msmf_index) == (0, 0)
    finder()
    assert calls["pnp"] == 1  # same devices: no new PowerShell call
    other = usb_device(1, "SN0002", LOCATION_1)
    ds.append(DshowDevice(1, "U20CAM-9281M", other.dshow_path))
    finder()
    assert calls["pnp"] == 2  # a new device: read the PnP list again


def test_device_finder_asks_powershell_once_for_a_device_outside_the_pnp_list() -> None:
    """Proof of the review: a capture card not in the Camera class gave a PowerShell call
    at each locate() (every 2 s)."""
    calls = {"pnp": 0}
    cam = r"\\?\usb#vid_32e4&pid_9281&mi_00#7&1&0&0000#{65e8773d}\global"
    card = r"\\?\pci#ven_1cd7&dev_0010#4&1&0&00e4#{65e8773d}\global"
    ds = [DshowDevice(0, "U20CAM", cam), DshowDevice(1, "Capture card", card)]

    def pnp() -> list[dict[str, Any]]:
        calls["pnp"] += 1
        return [{"instance_id": r"USB\VID_32E4&PID_9281&MI_00\7&1&0&0000", "location_paths": []}]

    finder = DeviceFinder(lambda: ds, lambda: [], pnp, windows=True)
    for _ in range(5):
        finder()
    assert calls["pnp"] == 1 and finder.pnp_calls == 1
    ds.append(DshowDevice(2, "U20CAM", cam.replace("7&1&0", "7&2&0")))
    finder()
    assert calls["pnp"] == 2  # a new device: ask again


def test_the_order_fallback_prefers_the_flopshot_cameras() -> None:
    """Proof of the review: a laptop webcam became camera A."""
    webcam = CameraDevice(
        number=0, name="Integrated Camera", instance_id=r"USB\VID_04F2&PID_B6D9&MI_00\6&1&0&0000"
    )
    cam1 = CameraDevice(
        number=1, name="USB Camera", instance_id=r"USB\VID_32E4&PID_9281&MI_00\7&1&0&0000"
    )
    cam2 = CameraDevice(number=2, name="U20CAM-9281M", instance_id=r"USB\VID_9999&PID_0001\X")
    assert cam1.is_flopshot_camera and cam2.is_flopshot_camera  # by VID:PID, by name
    assert not webcam.is_flopshot_camera
    assert assign([webcam, cam1, cam2], CameraSelection()) == {"a": cam1, "b": cam2}
    assert assign([webcam, cam1], CameraSelection()) == {"a": cam1, "b": None}
    assert assign([webcam], CameraSelection()) == {"a": webcam, "b": None}


def test_locator_records_the_source_and_the_layer_reports_it() -> None:
    _, first, second = devices_three()
    by_order = CameraLocator("a", CameraSelection(), lambda: [first, second])
    assert by_order() is first and by_order.source == "order"
    assert by_order() is first and by_order.source == "order"  # pinned: still the fallback
    by_setting = CameraLocator("a", CameraSelection(a="SN0002"), lambda: [first, second])
    assert by_setting() is second and by_setting.source == "setting"
    nothing = CameraLocator("a", CameraSelection(a="SN9999"), lambda: [first, second])
    assert nothing() is None and nothing.source is None
    device = FakeDevice("cam")
    world = FakeWorld({"DSHOW": {0: device, 1: device}})
    layer = OpenCvCameraLayer(
        CameraLocator("a", CameraSelection(), lambda: [first]),
        OpenCvConfig(backend="DSHOW"),
        opener=world.open,
        controls_for=lambda _d: FakeControls(device),
    )
    layer.open()
    assert layer.settings()["device_source"] == "order"
    layer.close()


def test_device_finder_errors_and_other_platforms() -> None:
    def broken() -> list[Any]:
        raise OSError("COM failed")

    finder = DeviceFinder(broken, broken, broken, windows=True)
    assert finder() == []
    assert len(finder.errors) == 2
    other = DeviceFinder(windows=False)()
    assert [d.dshow_index for d in other] == [0, 1]


# ----- camera models: the meaning of the Focus flag (models.py) ----------------------------


@pytest.mark.parametrize("model", ["32E4:9281", "0C45:636D"])
def test_the_layer_uses_the_focus_flags_of_the_camera_model(model: str) -> None:
    """The 0C45:636D cameras give frames only with Focus Manual: the old layer (Focus Auto =
    stream mode for each camera) stopped their frames when it set the stream mode."""
    device, usb = model_fake(model)
    layer, world = make_layer("DSHOW", device, usb=usb)
    layer.open()
    settings = layer.settings()
    assert settings["mode"] == "stream" and settings["usb_id"] == model
    assert settings["focus_meaning_source"] == "model"
    assert settings["stream_focus"] == ("manual" if model == "0C45:636D" else "auto")
    assert layer.set_mode("stream")["verified"] is True and not device.trigger_mode
    read_frame(layer)
    result = layer.set_mode("trigger")
    assert result["verified"] is True and device.trigger_mode
    assert device.controls["focus"][1] != device.stream_flag
    assert layer.is_alive() is True
    assert layer.set_mode("stream")["verified"] is True and not device.trigger_mode
    read_frame(layer)
    layer.set_mode("trigger")
    layer.close()
    assert not device.trigger_mode and device.controls["focus"][1] == device.stream_flag
    assert not world.captures[0].opened


def test_empty_frames_in_trigger_mode_are_no_frames_and_no_disconnect() -> None:
    """CAP_DSHOW gives an empty frame (all pixels 0) at its read time limit (measured with
    the 0C45:636D cameras in Focus Auto, 11 December 2026)."""
    device, usb = model_fake("0C45:636D")
    layer, _ = make_layer("DSHOW", device, usb=usb)
    layer.open()
    layer.set_mode("trigger")
    deadline = time.monotonic() + 1.2
    while time.monotonic() < deadline:
        assert layer.read(0.3) is None  # never an empty frame as a frame
    assert layer.empty_frames >= 3
    assert layer.is_open
    layer.close()
    assert not device.trigger_mode


def test_empty_frames_in_stream_mode_are_failed_reads() -> None:
    device, usb = model_fake("0C45:636D")
    layer, _ = make_layer("DSHOW", device, usb=usb, controls=False)
    layer.open()
    read_frame(layer)
    device.controls["focus"][1] = FLAG_AUTO  # the camera stops its frames by itself
    with pytest.raises(CameraDisconnected, match="empty frame"):
        for _ in range(20):
            layer.read(0.5)
    assert layer.empty_frames == opencv_layer.STREAM_FAILURES
    layer.close()  # no device access: OpenCV sets Focus Manual again
    assert not device.trigger_mode


def test_an_unknown_camera_model_does_not_open() -> None:
    device = FakeDevice.model_0c45()
    layer, world = make_layer("DSHOW", device, usb=("1234", "5678"))
    with pytest.raises(CameraError, match="1234:5678") as info:
        layer.open()
    assert "--camera-stream-focus" in str(info.value)
    assert world.captures == []  # refused before the capture opened
    assert device.controls["focus"][1] == FLAG_MANUAL  # not changed


def test_an_unknown_camera_model_opens_with_the_stream_focus_setting() -> None:
    device = FakeDevice.model_0c45(trigger_wait_s=0.2)
    layer, _ = make_layer("DSHOW", device, usb=("1234", "5678"), stream_focus="manual")
    layer.open()
    settings = layer.settings()
    assert settings["stream_focus"] == "manual"
    assert settings["focus_meaning_source"] == "setting"
    assert layer.set_mode("trigger")["verified"] is True and device.trigger_mode
    layer.close()
    assert not device.trigger_mode
    with pytest.raises(ValueError):
        OpenCvConfig(stream_focus="on")


def test_a_stream_focus_setting_that_differs_from_the_table_is_refused_before_the_open() -> None:
    """Before the review fix the setting had priority over the table: a 0C45:636D camera
    with --camera-stream-focus auto stayed in its no-frames mode (also after close)."""
    device, usb = model_fake("0C45:636D")
    layer, world = make_layer("DSHOW", device, usb=usb, stream_focus="auto")
    with pytest.raises(CameraError) as info:
        layer.open()
    text = str(info.value)
    assert "0C45:636D" in text and "Focus Manual" in text and "--camera-stream-focus auto" in text
    assert world.captures == []  # refused before the capture opened
    assert device.controls["focus"][1] == FLAG_MANUAL and not device.trigger_mode


def test_a_stream_focus_setting_equal_to_the_table_is_accepted_and_the_note_is_shown() -> None:
    device, usb = model_fake("0C45:636D")
    layer, _ = make_layer("DSHOW", device, usb=usb, stream_focus="manual")
    layer.open()
    settings = layer.settings()
    assert settings["focus_meaning_source"] == "model" and settings["stream_focus"] == "manual"
    meaning = opencv_layer.focus_meaning_for(usb)
    assert meaning is not None and meaning.note
    assert any(meaning.note in note and "0C45:636D" in note for note in layer.notes)
    read_frame(layer)
    layer.close()


def test_the_focus_flag_in_the_settings_is_the_raw_flag_and_its_meaning() -> None:
    """Not "focus_auto": a reader could take Auto for the stream mode of each model."""
    device, usb = model_fake("0C45:636D")
    layer, _ = make_layer("DSHOW", device, usb=usb)
    layer.open()
    settings = layer.settings()
    assert "focus_auto" not in settings
    assert (settings["focus_flag"], settings["focus_stream"]) == ("Manual", True)
    layer.set_mode("trigger")
    settings = layer.settings()
    assert (settings["focus_flag"], settings["focus_stream"]) == ("Auto", False)
    layer.close()


@pytest.mark.parametrize("with_controls", [True, False])
def test_close_after_an_interrupt_leaves_a_0c45_camera_in_stream_mode(
    with_controls: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    device, usb = model_fake("0C45:636D")
    layer, _ = make_layer("DSHOW", device, usb=usb, controls=with_controls)
    layer.open()
    seen: list[bool] = []

    def interrupt(self: OpenCvCameraLayer) -> dict[str, Any]:
        seen.append(device.trigger_mode)
        raise KeyboardInterrupt  # Ctrl+C inside set_mode, after the trigger flag was set

    monkeypatch.setattr(OpenCvCameraLayer, "_frames_stop_check", interrupt)
    try:
        with pytest.raises(KeyboardInterrupt):
            layer.set_mode("trigger")
    finally:
        layer.close()
    assert seen == [True]  # the interrupt came while the camera was in trigger mode
    assert not device.trigger_mode and device.controls["focus"][1] == FLAG_MANUAL


# ----- dark frames and empty reads (review of PR #200, F1) ---------------------------------


def test_dark_frames_in_stream_mode_are_frames_and_no_disconnect() -> None:
    """A dark scene gives fast frames with all pixels 0. Before the fix they counted as empty
    frames: CameraDisconnected after 5 of them."""
    device = FakeDevice.model_0c45(trigger_wait_s=0.2, dark=True)
    layer, _ = make_layer("DSHOW", device, usb=("0C45", "636D"))
    layer.open()
    frames = [read_frame(layer) for _ in range(3 * opencv_layer.STREAM_FAILURES)]
    assert all(not np.asarray(f.payload).any() for f in frames)
    assert layer.empty_frames == 0 and layer.is_open
    layer.close()


def test_dark_frames_in_trigger_mode_are_given(monkeypatch: pytest.MonkeyPatch) -> None:
    from flopshot.cameras.probe import reader as reader_module

    # The real limit: a read waits for the trigger, and the trigger comes within 0.8 s.
    monkeypatch.setattr(reader_module, "EMPTY_READ_MIN_S", REAL_EMPTY_READ_MIN_S)
    device = FakeDevice.model_0c45(trigger_wait_s=1.0, dark=True)
    layer, _ = make_layer("DSHOW", device, usb=("0C45", "636D"))
    layer.open()
    assert layer.set_mode("trigger")["verified"] is True
    got = []
    for _ in range(3):
        device.trigger()
        got.append(read_frame(layer, 2.0))
    assert all(not np.asarray(f.payload).any() for f in got)  # all pixels 0, but given
    layer.close()
    assert not device.trigger_mode


def test_slow_empty_frames_of_the_real_read_time_limit_are_not_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the real limit (0.8 s): the fake waits 1 s like CAP_DSHOW, then gives all 0."""
    from flopshot.cameras.probe import reader as reader_module

    monkeypatch.setattr(reader_module, "EMPTY_READ_MIN_S", REAL_EMPTY_READ_MIN_S)
    assert REAL_EMPTY_READ_MIN_S == 0.8
    device = FakeDevice.model_0c45(trigger_wait_s=1.0)
    layer, _ = make_layer("DSHOW", device, usb=("0C45", "636D"), trigger_check_s=0.0)
    layer.open()
    layer.set_mode("trigger")
    deadline = time.monotonic() + 2.6
    while time.monotonic() < deadline:
        assert layer.read(0.3) is None
    assert layer.empty_frames >= 2 and layer.is_open
    layer.close()


# ----- the trigger mode needs "the frames stop" (full probe run 3, G2) ---------------------


def test_the_trigger_mode_is_not_verified_when_the_frames_go_on() -> None:
    """The 0C45:636D cameras in MJPG 1280x800 at 120 fps: Focus reads back Auto (trigger),
    but the frames go on. Before the fix set_mode reported verified True."""
    device, usb = model_fake("0C45:636D")
    device.streams_in_trigger = True
    layer, _ = make_layer("DSHOW", device, usb=usb)
    layer.open()
    result = layer.set_mode("trigger")
    assert result["verified"] is False and result["layer_mode"] == "stream"
    assert result["frame_check"]["streams"] is True
    assert result["frame_check"]["frames_after_settle"] > result["frame_check"]["limit"]
    # The layer set the stream flag again: the camera is in a known state.
    assert device.controls["focus"][1] == FLAG_MANUAL
    assert layer.settings()["mode"] == "stream" and layer.settings()["trigger_verified"] is False
    assert any("did not stop" in note for note in layer.notes)
    layer.close()


def test_the_frame_check_permits_the_watch_frames() -> None:
    device, usb = model_fake("0C45:636D")
    device.streams_in_trigger = True  # 100 frames each second, as watch frames at 100 Hz
    layer, _ = make_layer("DSHOW", device, usb=usb)
    layer.trigger_rate_hz = 500.0
    layer.open()
    assert layer.set_mode("trigger")["verified"] is True
    layer.close()


def test_the_trigger_flag_is_set_with_the_device_call_first() -> None:
    device, usb = model_fake("0C45:636D")
    layer, _ = make_layer("DSHOW", device, usb=usb)
    layer.open()
    actions = layer.set_mode("trigger")["actions"]
    assert actions[0]["call"].startswith("device Set(focus") and actions[0]["ok"] is True
    assert not any("CAP_PROP_AUTOFOCUS" in a.get("call", "") for a in actions)
    layer.close()
    # Without device access: through OpenCV.
    device, usb = model_fake("0C45:636D")
    layer, _ = make_layer("DSHOW", device, usb=usb, controls=False)
    layer.open()
    actions = layer.set_mode("trigger")["actions"]
    assert actions[0]["call"] == "set(CAP_PROP_AUTOFOCUS, 1)" and device.trigger_mode
    layer.close()


def test_a_trigger_frame_during_the_frame_check_is_not_lost() -> None:
    device, usb = model_fake("0C45:636D")
    layer, _ = make_layer("DSHOW", device, usb=usb)
    layer.open()
    read_frame(layer)
    triggered: list[int] = []

    def trigger() -> None:
        triggered.append(time.perf_counter_ns())
        device.trigger()

    timer = threading.Timer(0.15, trigger)
    timer.start()
    result = layer.set_mode("trigger")
    timer.join()
    assert result["verified"] is True and result["frame_check"]["frames_after_settle"] == 1
    held = len(layer._held)
    got = [layer.read(0.0) for _ in range(held)]  # no wait: the frames of the check
    assert all(raw is not None for raw in got)
    assert got[-1].t_ns > triggered[0]  # the triggered frame, with its own time
    layer.close()


# ----- two cameras on one USB controller (full probe run 3, G1) ----------------------------


def test_the_second_camera_that_does_not_open_gets_the_usb_bandwidth_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Only the layers of this test count as open.
    monkeypatch.setattr(opencv_layer, "_open_layers", opencv_layer.weakref.WeakSet())
    first, usb = model_fake("0C45:636D")
    layer_a, _ = make_layer("DSHOW", first, usb=usb)
    layer_a.open()
    try:
        world_b = FakeWorld({"DSHOW": {}})  # index 0 of B does not open
        layer_b = OpenCvCameraLayer(
            lambda: usb_device(0, "SN0002", LOCATION_1, usb),
            OpenCvConfig(backend="DSHOW"),
            opener=world_b.open,
            controls_for=lambda _d: None,
        )
        with pytest.raises(CameraError) as info:
            layer_b.open()
        text = str(info.value)
        assert "did not open" in text and "USB bandwidth" in text
        assert "separate USB host controllers" in text
    finally:
        layer_a.close()
    # Alone, the same failure has the short text.
    layer_c = OpenCvCameraLayer(
        lambda: usb_device(0, "SN0002", LOCATION_1, usb),
        OpenCvConfig(backend="DSHOW"),
        opener=FakeWorld({"DSHOW": {}}).open,
        controls_for=lambda _d: None,
    )
    with pytest.raises(CameraError) as info:
        layer_c.open()
    assert "USB bandwidth" not in str(info.value)


class NoSizeCapture(FakeCapture):
    """Opens, but its frame size reads -1 after the mode change (measured: the second camera
    on one USB controller)."""

    def get(self, prop: int) -> float:
        if prop in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT):
            return -1.0
        return super().get(prop)


def test_a_second_camera_that_does_not_take_its_mode_gets_the_usb_bandwidth_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(opencv_layer, "_open_layers", opencv_layer.weakref.WeakSet())
    first, usb = model_fake("0C45:636D")
    layer_a, _ = make_layer("DSHOW", first, usb=usb)
    layer_a.open()
    second, _ = model_fake("0C45:636D")
    capture = NoSizeCapture(second)
    try:
        layer_b, _ = make_layer("DSHOW", second, usb=usb, opener=lambda i, a: capture)
        with pytest.raises(CameraError, match="USB bandwidth") as info:
            layer_b.open()
        assert "1280x800 YUY2 10 fps" in str(info.value)
        assert not capture.opened  # released
    finally:
        layer_a.close()


# ----- rotation --------------------------------------------------------------------------


@pytest.mark.parametrize("rotation", [0, 180])
def test_the_layer_turns_the_grey_frames_by_the_rotation(rotation: int) -> None:
    """The marker pixel of the fake camera (frame[0, 0]) is at the turned position.

    The marker of the fake is 1 + (time in us) % 251: 1 to 251. The level of the frame is
    set to 255, out of that range: the marker is never equal to the level (with the level
    of the fake camera, 21, it was equal in 1 of 251 frames, and the test failed)."""
    device, usb = model_fake("0C45:636D")
    device.level = lambda: 255.0  # type: ignore[method-assign]
    layer, _ = make_layer("DSHOW", device, usb=usb, rotation=rotation)
    layer.open()
    raw = read_frame(layer)
    marker_at = (0, 0) if rotation == 0 else (raw.height - 1, raw.width - 1)
    level = int(device.level())
    assert int(raw.payload[marker_at]) != level  # the marker pixel of the fake camera
    assert int(raw.payload[400, 600]) == level
    assert raw.payload.flags["C_CONTIGUOUS"]
    assert layer.settings()["rotation"] == rotation
    layer.close()


def test_the_layer_turns_msmf_jpeg_frames_to_grey() -> None:
    device = FakeDevice("cam")
    layer, _ = make_layer(
        "MSMF", device, fourcc="MJPG", width=1280, height=800, fps=120, rotation=180
    )
    layer.open()
    raw = read_frame(layer)
    assert raw.encoding == "png-gray8" and raw.payload.shape == (800, 1280)
    settings = layer.settings()
    assert "JPEG decoded to grey" in settings["pixels"]
    assert settings["rotation"] == 180
    layer.close()


def test_a_bad_rotation_is_refused() -> None:
    with pytest.raises(ValueError):
        OpenCvConfig(rotation=90)
