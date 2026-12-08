"""Which device is camera A and which is camera B.

The setting of each camera is a text: the USB serial number, or a device path. A device
path is any of the paths that `flopshot-camera-probe --list` shows for the device: the USB
location path, the USB instance path, the DirectShow device path or the Media Foundation
symbolic link (devices.py). The comparison ignores the case.

Without a setting, the cameras get the devices in the enumeration order (the "order
fallback"): the first is camera A, the second camera B. The order fallback takes the
FlopShot cameras only (VID:PID or name, devices.py) if there is one; else the USB cameras;
else all devices. Thus a laptop webcam does not become camera A next to a FlopShot
camera. A camera WITH a setting never falls back to the order: if no device agrees with
its setting, it is "not connected". Thus A and B do not change places silently.

The enumeration order can change when a camera connects again. Thus a `CameraLocator`
remembers the device that it found first and finds the same device again later. It
remembers it in memory only: after a restart of the app, or with the cameras on other
ports, the order fallback can give A and B the other way round. Set the serial number or
the path of each camera in the settings to prevent this. The locator records the source
of its last device ("setting" or "order"); the camera service tells the core when a
camera came from the order fallback.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from flopshot.cameras import devices as dev
from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.interface import CameraId, DeviceIdentity

DeviceList = Callable[[], list[CameraDevice]]


@dataclass(frozen=True)
class CameraSelection:
    """The settings: the serial number or a device path of camera A and camera B, or None."""

    a: str | None = None
    b: str | None = None

    def for_camera(self, camera: CameraId) -> str | None:
        text = self.a if camera == "a" else self.b
        return text.strip() if text and text.strip() else None


def device_keys(device: CameraDevice) -> list[str]:
    """The texts that identify the device, in lower case: serial number and paths."""
    keys = [
        device.serial,
        device.usb_location_path,
        f"{device.usb_controller} {device.usb_port}"
        if device.usb_controller and device.usb_port
        else None,
        device.instance_id,
        device.usb_parent,
        device.dshow_path,
        device.msmf_link,
    ]
    return [k.casefold() for k in keys if k]


def matches(device: CameraDevice, text: str) -> bool:
    return text.strip().casefold() in device_keys(device)


def identity_of(device: CameraDevice) -> DeviceIdentity:
    """`cameras.<x>.device` of shot.json. path: the USB location path if known (stable)."""
    path = device.usb_location_path or device.instance_id or device.dshow_path or device.msmf_link
    return DeviceIdentity(device.name, path, device.serial)


def candidates(devices: Sequence[CameraDevice]) -> list[CameraDevice]:
    """The devices for the order fallback: the FlopShot cameras if there is one, else the
    USB cameras, else all."""
    known = [d for d in devices if d.is_flopshot_camera]
    if known:
        return known
    usb = [d for d in devices if d.is_usb]
    return usb or list(devices)


def assign(
    devices: Sequence[CameraDevice], selection: CameraSelection
) -> dict[CameraId, CameraDevice | None]:
    """The device of camera A and of camera B (None: not connected). See the module text."""
    result: dict[CameraId, CameraDevice | None] = {"a": None, "b": None}
    used: set[int] = set()
    for camera in ("a", "b"):
        text = selection.for_camera(camera)
        if text is None:
            continue
        found = [d for d in devices if matches(d, text)]
        if len(found) == 1 and id(found[0]) not in used:
            result[camera] = found[0]
            used.add(id(found[0]))
    # Devices that agree with a setting are reserved for that camera, also if that camera
    # took no device (two devices agree with it).
    reserved = {
        id(d)
        for camera in ("a", "b")
        if (text := selection.for_camera(camera)) is not None
        for d in devices
        if matches(d, text)
    }
    free = [d for d in candidates(devices) if id(d) not in reserved and id(d) not in used]
    for camera in ("a", "b"):
        if selection.for_camera(camera) is None and free:
            result[camera] = free.pop(0)
    return result


class DeviceFinder:
    """Lists the cameras: DirectShow and Media Foundation, joined with the PnP data.

    The PnP list needs PowerShell (slow). The finder keeps it, and asks PowerShell again
    only when a device appears that it did not ask about before. A device that the PnP list
    does not have (it is not in the Camera or Image class) does not make it ask again. On a
    computer without COM (not Windows), it gives OpenCV indices 0 and 1.
    """

    def __init__(
        self,
        list_dshow: Callable[[], list[Any]] | None = None,
        list_msmf: Callable[[], list[Any]] | None = None,
        list_pnp: Callable[[], list[dict[str, Any]]] | None = None,
        windows: bool | None = None,
    ) -> None:
        from flopshot.cameras.windows import com, dshow, mf, pnp

        self._windows = com.is_available() if windows is None else windows
        self._list_dshow = list_dshow or dshow.list_devices
        self._list_msmf = list_msmf or mf.list_devices
        self._list_pnp = list_pnp or pnp.list_cameras
        self._pnp: list[dict[str, Any]] | None = None
        self._asked: set[str] = set()  # instance paths that PowerShell was asked about
        self._lock = threading.Lock()
        self.errors: list[str] = []
        self.pnp_calls = 0

    def __call__(self) -> list[CameraDevice]:
        if not self._windows:
            return dev.fallback_devices(2)
        with self._lock:
            ds = self._safe(self._list_dshow, "DirectShow")
            mf = self._safe(self._list_msmf, "Media Foundation")
            if ds is None and mf is None:
                return []
            ds_rows = [(d.index, d.name, d.device_path) for d in ds or []]
            mf_rows = [(d.index, d.name, d.symbolic_link) for d in mf or []]
            ids: set[str] = {
                i
                for _, _, path in ds_rows + mf_rows
                if (i := dev.instance_id_from_interface_path(path)) is not None
            }
            known = {str(r.get("instance_id", "")).upper() for r in self._pnp or []}
            if self._pnp is None or not ids <= known | self._asked:
                self.pnp_calls += 1
                pnp_rows = self._safe(self._list_pnp, "PnP")
                if pnp_rows is not None:
                    self._pnp = pnp_rows
                    self._asked |= ids
            return dev.merge(ds_rows, mf_rows, self._pnp or [])

    def _safe(self, function: Callable[[], Any], what: str) -> Any:
        try:
            return function()
        except Exception as exc:
            self.errors = [*self.errors[-9:], f"{what}: {type(exc).__name__}: {exc}"]
            return None


class CameraLocator:
    """Finds the device of one camera. Use it as the `locate` function of the OpenCV layer.

    After the first device is found, the locator finds that device again by its identity
    (serial number or USB location path), also if the enumeration order changed. The two
    locators of `make_locators` share these "pins": a device that camera A found first is
    never given to camera B by the order fallback.
    """

    def __init__(
        self,
        camera: CameraId,
        selection: CameraSelection,
        finder: DeviceList,
        pins: dict[CameraId, str] | None = None,
        lock: threading.Lock | None = None,
    ) -> None:
        self.camera = camera
        self.selection = selection
        self.finder = finder
        self.pins: dict[CameraId, str] = {} if pins is None else pins
        self._lock = lock or threading.Lock()
        # The source of the last device: "setting" or "order" (the order fallback, also a
        # device that an earlier order fallback pinned). None if no device was found.
        self.source: str | None = None

    @property
    def pinned(self) -> str | None:
        with self._lock:
            return self.pins.get(self.camera)

    def __call__(self) -> CameraDevice | None:
        devices = self.finder()
        with self._lock:
            effective = CameraSelection(
                a=self.pins.get("a") or self.selection.a,
                b=self.pins.get("b") or self.selection.b,
            )
            device = assign(devices, effective)[self.camera]
            if device is not None and effective.for_camera(self.camera) is None:
                # Found by the order fallback: remember it (an OpenCV index is not stable).
                kind, value = device.identity
                if kind in ("usb-serial", "usb-port", "instance-path"):
                    self.pins[self.camera] = value
            if device is None:
                self.source = None
            elif self.selection.for_camera(self.camera) is not None:
                self.source = "setting"
            else:
                self.source = "order"
            return device


def make_locators(
    selection: CameraSelection, finder: DeviceList | None = None
) -> dict[CameraId, CameraLocator]:
    """The locators of camera A and camera B, with one finder and shared pins."""
    finder = finder or DeviceFinder()
    pins: dict[CameraId, str] = {}
    lock = threading.Lock()
    return {camera: CameraLocator(camera, selection, finder, pins, lock) for camera in ("a", "b")}
