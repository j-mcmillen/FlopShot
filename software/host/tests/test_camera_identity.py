"""The identity value of a camera (cameras/identity.py, issue #422)."""

from __future__ import annotations

import pytest

from flopshot.cameras.identity import CameraIdentity, camera_identity
from flopshot.cameras.interface import DeviceIdentity


def test_the_serial_number_is_used_before_the_path() -> None:
    value = camera_identity(DeviceIdentity("USB Camera", "PCIROOT(0)#USB(1)", "SN01"))
    assert value == CameraIdentity("usb-serial", "SN01", "USB Camera")


def test_a_camera_without_a_serial_number_has_the_path() -> None:
    value = camera_identity(DeviceIdentity("USB Camera", "PCIROOT(0)#USB(1)", None))
    assert value == CameraIdentity("usb-path", "PCIROOT(0)#USB(1)", "USB Camera")


def test_no_serial_number_and_no_path_give_no_identity() -> None:
    assert camera_identity(None) is None
    assert camera_identity(DeviceIdentity("OpenCV index 0", None, None)) is None
    assert camera_identity(DeviceIdentity("x", "  ", "")) is None


def test_the_comparison_ignores_the_case_and_the_name() -> None:
    a = CameraIdentity("usb-path", "PCIROOT(0)#USB(1)", "one")
    assert a.same_device(CameraIdentity("usb-path", "pciroot(0)#usb(1)", "two"))
    assert not a.same_device(CameraIdentity("usb-serial", "PCIROOT(0)#USB(1)", "one"))
    assert not a.same_device(CameraIdentity("usb-path", "PCIROOT(0)#USB(2)", "one"))


def test_the_json_form_is_read_again() -> None:
    a = CameraIdentity("usb-serial", "SN01", "USB Camera")
    assert CameraIdentity.from_json(a.json()) == a
    assert CameraIdentity.from_json(None) is None
    for bad in ("SN01", {"kind": "usb-serial"}, {"kind": "other", "value": "x"}, {"kind": 1}):
        with pytest.raises(ValueError):
            CameraIdentity.from_json(bad)
