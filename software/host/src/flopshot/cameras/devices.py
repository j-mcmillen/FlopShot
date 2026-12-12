"""Camera devices: join the DirectShow, Media Foundation and PnP lists into one list.

OpenCV gives a camera index only. On Windows the index of CAP_DSHOW is the position in the
DirectShow enumeration, and the index of CAP_MSMF is the position in the Media Foundation
enumeration. Both enumerations give the device interface path. The path contains the
USB instance path, which also identifies the device in PnP. This module joins the lists
with the instance path.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from flopshot.cameras.models import CAMERA_MODELS

_VID_PID = re.compile(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", re.IGNORECASE)

# The cameras of FlopShot: the camera models of models.py (the VID:PID that the device paths
# show, see instance_id_from_interface_path; the camera probe --list shows it). 32E4:9281 is
# the Innomaker U20CAM-9281M of the datasheet; 0C45:636D is the camera of the owner (USB name
# "USB Camera", measured 11 December 2026). 0C45 is the vendor ID of a chip maker that many
# webcams use: a webcam with the same VID:PID counts as a FlopShot camera too.
FLOPSHOT_CAMERA_VID_PIDS: frozenset[tuple[str, str]] = frozenset(CAMERA_MODELS)
FLOPSHOT_CAMERA_NAMES: tuple[str, ...] = ("U20CAM-9281M",)
_USB_ROOT = re.compile(r"^(.*?#USBROOT\(\d+\))", re.IGNORECASE)


def instance_id_from_interface_path(path: str | None) -> str | None:
    r"""USB instance path from a device interface path.

    \\?\usb#vid_32e4&pid_9281&mi_00#7&1a2b3c&0&0000#{e5323777-...}\global
    gives USB\VID_32E4&PID_9281&MI_00\7&1A2B3C&0&0000.
    """
    if not path:
        return None
    text = path.strip()
    for prefix in ("\\\\?\\", "\\??\\", "\\\\.\\"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
            break
    parts = text.split("#")
    if len(parts) < 3 or not parts[0] or not parts[1] or not parts[2]:
        return None
    return "\\".join(parts[:3]).upper()


def vid_pid(instance_id: str | None) -> tuple[str, str] | None:
    if not instance_id:
        return None
    match = _VID_PID.search(instance_id)
    return (match.group(1).upper(), match.group(2).upper()) if match else None


def usb_serial(parent_instance_id: str | None) -> str | None:
    r"""The serial number in the instance path of the USB device, if the device has one.

    Windows uses the serial number as the last part: USB\VID_1234&PID_5678\SN0001.
    Without a serial number, Windows makes a part from the port, with "&" in it:
    USB\VID_1234&PID_5678\5&2C0B1E8B&0&3. That part changes when the port changes.
    """
    if not parent_instance_id or not parent_instance_id.upper().startswith("USB\\"):
        return None
    last = parent_instance_id.rsplit("\\", 1)[-1]
    if not last or "&" in last:
        return None
    return last


def usb_controller(location_paths: list[str]) -> str | None:
    """The host controller part of a location path, for example PCIROOT(0)#PCI(1400)#USBROOT(0).

    Two cameras on the same host controller share its USB 2.0 bandwidth (480 Mbit/s).
    """
    for path in location_paths:
        match = _USB_ROOT.match(path)
        if match:
            return match.group(1)
    return None


@dataclass
class CameraDevice:
    """One camera, with its OpenCV index for each backend and its identification."""

    number: int
    name: str
    instance_id: str | None = None
    dshow_index: int | None = None
    dshow_path: str | None = None
    msmf_index: int | None = None
    msmf_link: str | None = None
    usb_parent: str | None = None
    usb_port: str | None = None
    usb_location_path: str | None = None
    usb_controller: str | None = None
    serial: str | None = None
    pnp: dict[str, Any] | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"camera{self.number}"

    @property
    def is_usb(self) -> bool:
        return bool(self.instance_id and self.instance_id.startswith("USB\\"))

    @property
    def identity(self) -> tuple[str, str]:
        """(kind, value) of the best stable identification."""
        if self.serial:
            return "usb-serial", self.serial
        if self.usb_location_path:
            return "usb-port", self.usb_location_path
        if self.usb_port and self.usb_controller:
            return "usb-port", f"{self.usb_controller} {self.usb_port}"
        if self.instance_id:
            return "instance-path", self.instance_id
        return "opencv-index", f"dshow={self.dshow_index} msmf={self.msmf_index}"

    @property
    def vid_pid(self) -> tuple[str, str] | None:
        """The USB VID:PID of the instance path: the camera model (models.py)."""
        return vid_pid(self.instance_id)

    @property
    def is_flopshot_camera(self) -> bool:
        """The VID:PID or the name is that of the FlopShot cameras (not a laptop webcam)."""
        if vid_pid(self.instance_id) in FLOPSHOT_CAMERA_VID_PIDS:
            return True
        name = self.name.casefold()
        return any(known.casefold() in name for known in FLOPSHOT_CAMERA_NAMES)

    def index_for(self, backend: str) -> int | None:
        return self.msmf_index if backend == "MSMF" else self.dshow_index

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        kind, value = self.identity
        data["label"] = self.label
        data["identity_kind"] = kind
        data["identity"] = value
        data["vid_pid"] = vid_pid(self.instance_id)
        return data


def merge(
    dshow: list[tuple[int, str, str | None]],
    msmf: list[tuple[int, str, str | None]],
    pnp: list[dict[str, Any]],
) -> list[CameraDevice]:
    """Join the lists. dshow and msmf entries are (index, name, interface path).

    The result has the Media Foundation devices first (in MSMF order), then the devices that
    only DirectShow lists (for example virtual cameras).
    """
    by_key: dict[str, CameraDevice] = {}
    order: list[CameraDevice] = []

    def entry(key: str | None, name: str) -> CameraDevice:
        if key and key in by_key:
            return by_key[key]
        device = CameraDevice(number=len(order), name=name, instance_id=key)
        order.append(device)
        if key:
            by_key[key] = device
        return device

    for index, name, link in msmf:
        device = entry(instance_id_from_interface_path(link), name)
        device.msmf_index, device.msmf_link = index, link
    for index, name, path in dshow:
        device = entry(instance_id_from_interface_path(path), name)
        device.dshow_index, device.dshow_path = index, path
        if not device.name:
            device.name = name
    pnp_by_id = {str(row.get("instance_id", "")).upper(): row for row in pnp}
    for device in order:
        row = pnp_by_id.get(device.instance_id or "")
        if row is None:
            if device.instance_id:
                device.notes.append("not in the PnP list")
            continue
        device.pnp = row
        if "&MI_" in (device.instance_id or ""):
            # Interface of a composite USB device: the parent is the USB device.
            device.usb_parent = row.get("parent")
            device.usb_port = row.get("parent_location")
            paths = list(row.get("parent_location_paths") or [])
        else:
            # The camera is the USB device itself. Its parent is the hub.
            device.usb_parent = device.instance_id
            device.usb_port = row.get("location")
            paths = list(row.get("location_paths") or [])
        device.usb_location_path = paths[0] if paths else None
        device.usb_controller = usb_controller(paths)
        device.serial = usb_serial(device.usb_parent)
    names = [d.name for d in order]
    for device in order:
        if names.count(device.name) > 1:
            device.notes.append("same name as another camera: use the identity, not the name")
    return order


def fallback_devices(count: int) -> list[CameraDevice]:
    """Devices with the same index for both backends, when no enumeration is available."""
    devices = []
    for i in range(count):
        device = CameraDevice(number=i, name=f"OpenCV index {i}", dshow_index=i, msmf_index=i)
        device.notes.append("no device enumeration: the index can differ between backends")
        devices.append(device)
    return devices
