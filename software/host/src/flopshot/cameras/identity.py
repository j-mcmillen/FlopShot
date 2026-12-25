"""The identity value of a camera (issue #422).

The identity value tells which device a camera was. The camera calibration stores it for
camera A and for camera B (calibration.md section 8), and the stored connection of the capture
app uses its ``value`` as the selection of a camera (ui/connection.py).

The value comes from the ``DeviceIdentity`` that the camera layer reports
(``cameras.<x>.device`` of shot.json): the capture of the calibration pictures and the core
both get it from the camera layer, thus the two values can be compared.

- ``kind`` "usb-serial": ``value`` is the USB serial number. It stays with the camera.
- ``kind`` "usb-path": the camera has no serial number; ``value`` is the path of the device
  (the USB location path if it is known). It stays with the USB port: it changes when the
  camera is connected to another port.

A device without a serial number and without a path has no identity value (None).

The JSON form is ``{"kind": ..., "value": ..., "name": ...}``. ``name`` is for the reader only:
the comparison does not use it. The comparison of ``value`` ignores the case.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from flopshot.cameras.interface import DeviceIdentity

KINDS: tuple[str, str] = ("usb-serial", "usb-path")


@dataclass(frozen=True, slots=True)
class CameraIdentity:
    kind: str
    value: str
    name: str = ""

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"the kind of a camera identity must be one of {', '.join(KINDS)}")
        if not self.value.strip():
            raise ValueError("the value of a camera identity must not be empty")

    def same_device(self, other: CameraIdentity) -> bool:
        """The two values are of the same device (``name`` is not compared)."""
        return self.kind == other.kind and self.value.casefold() == other.value.casefold()

    def json(self) -> dict[str, str]:
        return {"kind": self.kind, "value": self.value, "name": self.name}

    @classmethod
    def from_json(cls, data: Any) -> CameraIdentity | None:
        """The value of a JSON field. None gives None. Raises ``ValueError`` for other data
        that is not an identity value."""
        if data is None:
            return None
        if not isinstance(data, Mapping):
            raise ValueError("a camera identity must be an object or null")
        kind, value, name = data.get("kind"), data.get("value"), data.get("name", "")
        if not isinstance(kind, str) or not isinstance(value, str) or not isinstance(name, str):
            raise ValueError("kind, value and name of a camera identity must be texts")
        return cls(kind, value, name)


def camera_identity(device: DeviceIdentity | None) -> CameraIdentity | None:
    """The identity value of the device that the camera layer reports, or None."""
    if device is None:
        return None
    if device.serial and device.serial.strip():
        return CameraIdentity("usb-serial", device.serial.strip(), device.name)
    if device.path and device.path.strip():
        return CameraIdentity("usb-path", device.path.strip(), device.name)
    return None
