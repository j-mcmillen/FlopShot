"""The identity of each camera in the camera calibration, and its check (issue #422;
software/docs/calibration.md section 10.1).

The lens values of a camera calibration belong to one camera. Camera A and camera B can change
places, for example when they come from the sequence of the devices. The rotation and the image
size are then the same as before, and only the identity of the camera shows the fault.
``compare_devices`` compares the identities of the calibration with the present ones:

1. An identity is not there (an old file, or a camera without a serial number and without a
   path), or the two values cannot be compared (one is a serial number, the other a USB path;
   or the two cameras have the same serial number): a warning, the calibration is used.
2. The cameras are exchanged (the identity of camera A in the calibration is the present camera
   B, and the reverse), or a USB serial number is different, or a camera has the serial number
   that the other camera had (also when this camera had a USB path or no identity: a serial
   number stays with its camera): a problem, the calibration is not used.
3. A USB path is different and the cameras are not exchanged: a warning, the calibration is
   used. The camera is possibly the same camera on another USB port. A camera on the USB port
   of the other camera has its own warning, also when this camera had a serial number or no
   identity.

A USB path is the port, not the camera: the texts for a path name the port, and never the
device.

This module imports no OpenCV and no Qt.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from flopshot.cameras.identity import CameraIdentity

CAMERAS: tuple[str, str] = ("a", "b")

#: The codes of the warnings.
NOT_IN_CALIBRATION = "no_identity_in_calibration"
NOT_REPORTED = "no_identity_of_camera"
NOT_COMPARABLE = "identity_not_comparable"
SAME_SERIAL = "same_serial"
OTHER_PORT = "other_usb_port"
#: The camera is on the USB port that the other camera had at the calibration, and the other
#: camera is not the device of this one (or did not connect yet).
PORT_OF_OTHER = "usb_port_of_other_camera"

# The app shows the connection page only at its start.
_SELECT = (
    "close the app, start it again and select the correct device for camera A and for camera B "
    "on the connection page (or use --camera-a and --camera-b)"
)
# For a USB path: the cables can be the cause.
_CABLES = f"put the USB cables back, or {_SELECT}"


@dataclass(frozen=True, slots=True)
class DeviceWarning:
    """One warning of the check. ``camera``: the camera, or None for the two cameras."""

    code: str
    camera: str | None
    text: str


@dataclass(frozen=True, slots=True)
class DeviceCheck:
    """The result of ``compare_devices``. ``problem``: the text of a mismatch (the calibration
    must not be used), or None."""

    problem: str | None = None
    warnings: tuple[DeviceWarning, ...] = ()


def devices_from_json(data: Any) -> dict[str, CameraIdentity | None]:
    """The field ``devices`` of ``capture.json`` or of the result file: an object with exactly
    ``a`` and ``b``, each an identity value or null. Raises ``ValueError`` for other data."""
    if not isinstance(data, Mapping) or set(data) != set(CAMERAS):
        raise ValueError("devices must be an object with a and b")
    out: dict[str, CameraIdentity | None] = {}
    for cam in CAMERAS:
        try:
            out[cam] = CameraIdentity.from_json(data[cam])
        except ValueError as exc:
            raise ValueError(f"devices, camera {cam.upper()}: {exc}") from exc
    return out


def devices_json(devices: Mapping[str, CameraIdentity | None]) -> dict[str, Any]:
    """The JSON form of the field ``devices``: always ``a`` and ``b``."""
    out: dict[str, Any] = {}
    for cam in CAMERAS:
        identity = devices.get(cam)
        out[cam] = None if identity is None else identity.json()
    return out


def device_text(identity: CameraIdentity | None) -> str:
    """The identity in plain words, for a message."""
    if identity is None:
        return "no identity"
    kind = "serial number" if identity.kind == "usb-serial" else "USB path"
    return f"{kind} {identity.value}"


def names_text(cameras: list[str]) -> str:
    return " and ".join(f"camera {c.upper()}" for c in cameras)


def _sentence(text: str) -> str:
    return text[0].upper() + text[1:]


def _same(x: CameraIdentity | None, y: CameraIdentity | None) -> bool:
    return x is not None and y is not None and x.same_device(y)


def _was_other(cam: str, identity: CameraIdentity | None) -> str:
    """Camera ``cam`` has ``identity``, which the other camera had at the calibration."""
    other = "B" if cam == "a" else "A"
    path = identity is not None and identity.kind == "usb-path"
    what = (
        f"on the USB port that camera {other} had"
        if path
        else f"the device that was camera {other}"
    )
    return f"camera {cam.upper()} is {what} at the calibration ({device_text(identity)})"


def compare_devices(
    stored: Mapping[str, CameraIdentity | None] | None,
    present: Mapping[str, CameraIdentity | None],
) -> DeviceCheck:
    """Compare the identities of the calibration with the present cameras (module text).

    ``stored``: the field ``devices`` of the calibration (None: an old file). ``present``: the
    identity of each camera that reported (None: it reported no identity). A camera that is
    not in ``present`` did not connect yet: it is not compared."""
    stored = {c: (stored or {}).get(c) for c in CAMERAS}
    # Two equal identities (for example the test cameras) are never "exchanged".
    distinct = not _same(stored["a"], stored["b"])
    if distinct and _same(stored["a"], present.get("b")) and _same(stored["b"], present.get("a")):
        kinds = {x.kind for x in stored.values() if x is not None}
        what = "camera A and camera B"
        if kinds == {"usb-path"}:  # nothing tells which camera is on the port
            what = f"the USB ports of {what}"
        remedy = _sentence(_CABLES if "usb-path" in kinds else _SELECT)
        return DeviceCheck(
            f"{what} are exchanged: {_was_other('a', stored['b'])}, and "
            f"{_was_other('b', stored['a'])}. {remedy}, or do the calibration again."
        )

    warnings: list[DeviceWarning] = []
    missing = [c for c in CAMERAS if stored[c] is None]
    if missing:
        warnings.append(
            DeviceWarning(
                NOT_IN_CALIBRATION,
                missing[0] if len(missing) == 1 else None,
                f"it has no identity of {names_text(missing)} (an older file, or pictures "
                "without this information). The app cannot check that camera A and camera B "
                "did not change places. A new calibration with flopshot-calibrate capture "
                "stores the identity.",
            )
        )
    for cam in CAMERAS:
        if cam not in present:
            continue
        was, now = stored[cam], present[cam]
        name = f"camera {cam.upper()}"
        other = "b" if cam == "a" else "a"
        # Before the comparison with the identity of this camera: that one can be of another
        # kind, or not there.
        if now is not None and distinct and _same(stored[other], now):
            if now.kind == "usb-serial":
                had = "no identity of it" if was is None else f"the {device_text(was)}"
                return DeviceCheck(
                    f"{_was_other(cam, now)}. For {name} the calibration has {had}. "
                    f"{_sentence(_SELECT)}, or do the calibration again with this camera."
                )
            warnings.append(
                DeviceWarning(
                    PORT_OF_OTHER,
                    cam,
                    f"{_was_other(cam, now)}. Camera A and camera B possibly changed places, or "
                    "the cameras are on other USB ports. Examine the pictures of the two "
                    f"cameras. If they changed places, {_CABLES}.",
                )
            )
        elif was is None:
            continue
        elif now is None:
            warnings.append(
                DeviceWarning(
                    NOT_REPORTED,
                    cam,
                    f"{name} reports no serial number and no USB path. The app cannot check "
                    f"that it is the camera of the calibration ({device_text(was)}).",
                )
            )
        elif was.kind != now.kind:
            warnings.append(
                DeviceWarning(
                    NOT_COMPARABLE,
                    cam,
                    f"{name} reports the {device_text(now)}, the calibration has the "
                    f"{device_text(was)}. The app cannot compare them, thus it cannot check "
                    "that it is the camera of the calibration.",
                )
            )
        elif was.same_device(now):
            continue
        elif was.kind == "usb-serial":
            return DeviceCheck(
                f"{name} is another device: it has the {device_text(now)}, the calibration was "
                f"made with the {device_text(was)}. {_sentence(_SELECT)}, or do "
                "the calibration again with this camera."
            )
        else:
            warnings.append(
                DeviceWarning(
                    OTHER_PORT,
                    cam,
                    f"{name} has the {device_text(now)}, the calibration was made with the "
                    f"{device_text(was)}. It is possibly the same camera on another USB "
                    "port, or it is another camera. If it is another camera, do the "
                    "calibration again.",
                )
            )
    a = stored["a"]
    if a is not None and a.kind == "usb-serial" and not distinct:
        warnings.append(
            DeviceWarning(
                SAME_SERIAL,
                None,
                f"camera A and camera B have the same {device_text(a)}. The app cannot check "
                "that they did not change places.",
            )
        )
    return DeviceCheck(None, tuple(warnings))


__all__ = [
    "DeviceCheck",
    "DeviceWarning",
    "compare_devices",
    "device_text",
    "devices_from_json",
    "devices_json",
]
