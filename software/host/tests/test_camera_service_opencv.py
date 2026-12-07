"""The OpenCV camera layer with the fake camera of the probe tests, and the A/B assignment."""

from __future__ import annotations

import time
from typing import Any

import cv2
import numpy as np
import pytest
from fake_camera import FakeCapture, FakeControls, FakeDevice, FakeWorld

from flopshot.cameras import opencv_layer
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
from flopshot.cameras.opencv_layer import OpenCvCameraLayer, OpenCvConfig
from flopshot.cameras.payload import PIXELS_UNCHANGED, jpeg_info
from flopshot.cameras.service import CameraEvent, CameraService, ServiceConfig
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL, DshowDevice
from flopshot.cameras.windows.mf import MfDevice

LOCATION_0 = "PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(1)"
LOCATION_1 = "PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(2)"


def usb_device(number: int, serial: str | None = None, location: str | None = None) -> CameraDevice:
    last = serial or f"5&2C0B1E8B&0&{number + 1}"
    instance = rf"USB\VID_32E4&PID_9281\{last}"
    return CameraDevice(
        number=number,
        name="U20CAM-9281M",
        instance_id=instance,
        dshow_index=number,
        dshow_path=rf"\\?\usb#vid_32e4&pid_9281#{last.lower()}#{{65e8773d}}\global",
        msmf_index=number,
        msmf_link=rf"\\?\usb#vid_32e4&pid_9281#{last.lower()}#{{e5323777}}\global",
        usb_parent=instance,
        usb_location_path=location,
        serial=serial,
    )


def make_layer(
    backend: str,
    device: FakeDevice,
    controls: bool = True,
    opener: Any = None,
    **config: Any,
) -> tuple[OpenCvCameraLayer, FakeWorld]:
    world = FakeWorld({backend: {0: device}})
    entry = usb_device(0, "SN0001", LOCATION_0)
    layer = OpenCvCameraLayer(
        lambda: entry,
        OpenCvConfig(backend=backend, **config),
        opener=opener or world.open,
        controls_for=(lambda _d: FakeControls(device)) if controls else (lambda _d: None),
    )
    return layer, world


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


def test_dshow_without_raw_frames_gives_grey_and_marks_the_conversion() -> None:
    device = FakeDevice("cam")
    layer, _ = make_layer("DSHOW", device)
    layer.open()
    layer.set_mode("stream")
    before = time.perf_counter_ns()
    raw = read_frame(layer)
    assert raw.t_ns >= before
    assert raw.encoding == "png-gray8" and (raw.width, raw.height) == (1280, 800)
    assert raw.payload.shape == (800, 1280)
    assert int(raw.payload[400, 600]) == int(device.level())
    settings = layer.settings()
    assert settings["output_ok"] is False  # the fake DSHOW refuses CONVERT_RGB 0
    assert settings["format"] == "YUY2"
    assert settings["pixels"].startswith("converted from YUY2")
    assert settings["backend"] == "DSHOW" and settings["controls_source"] == "device"
    layer.close()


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
    entry = CameraDevice(number=0, name="cam")  # no OpenCV index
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
            raise OSError("device removed")

    layer._controls = Gone(device)
    assert layer.is_alive() is False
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
    layer.close()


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


def test_device_finder_errors_and_other_platforms() -> None:
    def broken() -> list[Any]:
        raise OSError("COM failed")

    finder = DeviceFinder(broken, broken, broken, windows=True)
    assert finder() == []
    assert len(finder.errors) == 2
    other = DeviceFinder(windows=False)()
    assert [d.dshow_index for d in other] == [0, 1]


def test_opencv_layer_modules_do_not_import_qt() -> None:
    import subprocess
    import sys

    code = (
        "import sys, flopshot.cameras.opencv_layer, flopshot.cameras.assignment; "
        "qt = ('PySide6', 'pyqtgraph', 'shiboken6'); "
        "sys.exit(1 if [m for m in sys.modules if m.split('.')[0] in qt] else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
