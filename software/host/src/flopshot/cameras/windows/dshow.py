"""DirectShow through ctypes: the capture devices and their camera controls.

`list_devices` gives the devices in the order of the DirectShow video input category.
OpenCV CAP_DSHOW uses the same order for its camera index. When it opens camera N,
videoInput::getDevice in modules/videoio/src/cap_dshow.cpp counts every moniker of the
category, also one whose property bag cannot be opened. (videoInput::listDevices skips
such a moniker without a count, but the index of an open comes from getDevice.) The probe
counts like getDevice.

The controls are the classic IAMVideoProcAmp and IAMCameraControl properties. The UVC
driver of Windows (usbvideo.sys) maps them to the UVC controls. Exposure uses log2
seconds in this interface: -13 is 2^-13 s = 122 us.
"""

from __future__ import annotations

import ctypes
from dataclasses import asdict, dataclass
from typing import Any

from flopshot.cameras.windows import com
from flopshot.cameras.windows.com import GUID, VARIANT

CLSID_SYSTEM_DEVICE_ENUM = GUID.from_string("62BE5D10-60EB-11d0-BD3B-00A0C911CE86")
IID_ICREATE_DEV_ENUM = GUID.from_string("29840822-5B84-11D0-BD3B-00A0C911CE86")
CLSID_VIDEO_INPUT_DEVICE_CATEGORY = GUID.from_string("860BB310-5D01-11d0-BD3B-00A0C911CE86")
IID_IPROPERTY_BAG = GUID.from_string("55272A00-42CB-11CE-8135-00AA004BB851")
IID_IBASE_FILTER = GUID.from_string("56A86895-0AD4-11CE-B03A-0020AF0BA770")
IID_IAM_VIDEO_PROC_AMP = GUID.from_string("C6E13360-30AC-11D0-A18C-00A0C9118956")
IID_IAM_CAMERA_CONTROL = GUID.from_string("C6E13370-30AC-11D0-A18C-00A0C9118956")

# Same limit as OpenCV (VI_MAX_CAMERAS).
MAX_DEVICES = 20

FLAG_AUTO = 0x1
FLAG_MANUAL = 0x2

# IAMVideoProcAmp property numbers (VideoProcAmpProperty).
PROC_AMP = {
    "brightness": 0,
    "contrast": 1,
    "hue": 2,
    "saturation": 3,
    "sharpness": 4,
    "gamma": 5,
    "color_enable": 6,
    "white_balance": 7,
    "backlight_compensation": 8,
    "gain": 9,
}
# IAMCameraControl property numbers (CameraControlProperty, KSPROPERTY_VIDCAP_CAMERACONTROL).
# 19 is KSPROPERTY_CAMERACONTROL_AUTO_EXPOSURE_PRIORITY. AMCap shows it as
# "Low Light Compensation". The probe only reads it.
CAMERA_CONTROL = {
    "pan": 0,
    "tilt": 1,
    "roll": 2,
    "zoom": 3,
    "exposure": 4,
    "iris": 5,
    "focus": 6,
    "low_light_compensation": 19,
}

# vtable slots
_CREATE_CLASS_ENUMERATOR = 3
_ENUM_NEXT = 3
_BIND_TO_OBJECT = 8
_BIND_TO_STORAGE = 9
_BAG_READ = 3
_GET_RANGE = 3
_SET = 4
_GET = 5


@dataclass(frozen=True)
class DshowDevice:
    index: int
    name: str
    device_path: str | None


@dataclass
class ControlState:
    name: str
    interface: str
    value: int | None = None
    flags: int | None = None
    minimum: int | None = None
    maximum: int | None = None
    step: int | None = None
    default: int | None = None
    caps: int | None = None
    error: str | None = None

    @property
    def auto(self) -> bool | None:
        return None if self.flags is None else bool(self.flags & FLAG_AUTO)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["auto"] = self.auto
        return data


def _read_string(bag: ctypes.c_void_p, name: str, aut: Any) -> str | None:
    var = VARIANT()
    hr = com.call(
        bag,
        _BAG_READ,
        (ctypes.c_wchar_p, ctypes.POINTER(VARIANT), ctypes.c_void_p),
        name,
        ctypes.byref(var),
        None,
    )
    try:
        if hr < 0 or var.vt != com.VT_BSTR or not var.value:
            return None
        return ctypes.wstring_at(var.value)
    finally:
        aut.VariantClear(ctypes.byref(var))


def _monikers() -> list[tuple[int, ctypes.c_void_p, str, str | None]]:
    """Monikers with their OpenCV index, name and device path. The caller releases them.

    The index counts every moniker, like videoInput::getDevice. A moniker whose property
    bag cannot be opened keeps its index, but it is not in the list.
    """
    lib = com.ole32()
    aut = com.oleaut32()
    devenum = ctypes.c_void_p()
    com.check(
        lib.CoCreateInstance(
            ctypes.byref(CLSID_SYSTEM_DEVICE_ENUM),
            None,
            com.CLSCTX_INPROC_SERVER,
            ctypes.byref(IID_ICREATE_DEV_ENUM),
            ctypes.byref(devenum),
        ),
        "CoCreateInstance(SystemDeviceEnum)",
    )
    enum = ctypes.c_void_p()
    result: list[tuple[int, ctypes.c_void_p, str, str | None]] = []
    count = 0
    try:
        hr = com.check(
            com.call(
                devenum,
                _CREATE_CLASS_ENUMERATOR,
                (ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint32),
                ctypes.byref(CLSID_VIDEO_INPUT_DEVICE_CATEGORY),
                ctypes.byref(enum),
                0,
            ),
            "CreateClassEnumerator",
        )
        if hr == com.S_FALSE or not enum.value:
            return result  # no video input device
        while count < MAX_DEVICES:
            moniker = ctypes.c_void_p()
            fetched = ctypes.c_uint32()
            hr = com.call(
                enum,
                _ENUM_NEXT,
                (ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32)),
                1,
                ctypes.byref(moniker),
                ctypes.byref(fetched),
            )
            if hr != com.S_OK or not moniker.value:
                break
            index = count
            count += 1
            bag = ctypes.c_void_p()
            hr = com.call(
                moniker,
                _BIND_TO_STORAGE,
                (
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.POINTER(GUID),
                    ctypes.POINTER(ctypes.c_void_p),
                ),
                None,
                None,
                ctypes.byref(IID_IPROPERTY_BAG),
                ctypes.byref(bag),
            )
            if hr < 0:
                com.release(moniker)  # OpenCV cannot open it, but it has an index
                continue
            try:
                name = _read_string(bag, "FriendlyName", aut) or _read_string(
                    bag, "Description", aut
                )
                path = _read_string(bag, "DevicePath", aut)
            except BaseException:
                com.release(moniker)
                raise
            finally:
                com.release(bag)
            result.append((index, moniker, name or "", path))
    except BaseException:
        for _, moniker, _, _ in result:
            com.release(moniker)
        raise
    finally:
        com.release(enum)
        com.release(devenum)
    return result


def _list_devices() -> list[DshowDevice]:
    monikers = _monikers()
    try:
        return [DshowDevice(index, name, path) for index, _, name, path in monikers]
    finally:
        for _, moniker, _, _ in monikers:
            com.release(moniker)


def list_devices() -> list[DshowDevice]:
    """The DirectShow video input devices. The index is the OpenCV CAP_DSHOW index."""
    return com.run_in_com_thread(_list_devices)


def _with_interfaces(device_path: str, action: Any) -> Any:
    """Bind the filter of `device_path` and call action(proc_amp, camera_control)."""
    monikers = _monikers()
    filt = ctypes.c_void_p()
    proc_amp = ctypes.c_void_p()
    camera = ctypes.c_void_p()
    try:
        match = [m for _, m, _, path in monikers if path and path.lower() == device_path.lower()]
        if not match:
            raise LookupError(f"no DirectShow device with the path {device_path}")
        com.check(
            com.call(
                match[0],
                _BIND_TO_OBJECT,
                (
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.POINTER(GUID),
                    ctypes.POINTER(ctypes.c_void_p),
                ),
                None,
                None,
                ctypes.byref(IID_IBASE_FILTER),
                ctypes.byref(filt),
            ),
            "BindToObject(IBaseFilter)",
        )
        try:
            proc_amp = com.query_interface(filt, IID_IAM_VIDEO_PROC_AMP, "QI IAMVideoProcAmp")
        except com.ComError:
            proc_amp = ctypes.c_void_p()
        try:
            camera = com.query_interface(filt, IID_IAM_CAMERA_CONTROL, "QI IAMCameraControl")
        except com.ComError:
            camera = ctypes.c_void_p()
        return action(proc_amp, camera)
    finally:
        com.release(camera)
        com.release(proc_amp)
        com.release(filt)
        for _, moniker, _, _ in monikers:
            com.release(moniker)


def _interface_for(name: str, proc_amp: ctypes.c_void_p, camera: ctypes.c_void_p) -> tuple:
    if name in PROC_AMP:
        return proc_amp, PROC_AMP[name], "IAMVideoProcAmp"
    if name in CAMERA_CONTROL:
        return camera, CAMERA_CONTROL[name], "IAMCameraControl"
    raise KeyError(f"unknown control {name}")


def _read_one(name: str, proc_amp: ctypes.c_void_p, camera: ctypes.c_void_p) -> ControlState:
    iface, prop, iface_name = _interface_for(name, proc_amp, camera)
    state = ControlState(name=name, interface=iface_name)
    if not iface.value:
        state.error = f"{iface_name} not available"
        return state
    lp = ctypes.POINTER(ctypes.c_long)
    vals = [ctypes.c_long() for _ in range(5)]
    hr = com.call(
        iface,
        _GET_RANGE,
        (ctypes.c_long, lp, lp, lp, lp, lp),
        prop,
        *[ctypes.byref(v) for v in vals],
    )
    errors = []
    if hr >= 0:
        state.minimum, state.maximum, state.step, state.default, state.caps = (
            v.value for v in vals
        )
    else:
        errors.append(f"GetRange HRESULT 0x{hr & 0xFFFFFFFF:08X}")
    value, flags = ctypes.c_long(), ctypes.c_long()
    hr = com.call(
        iface, _GET, (ctypes.c_long, lp, lp), prop, ctypes.byref(value), ctypes.byref(flags)
    )
    if hr >= 0:
        state.value, state.flags = value.value, flags.value
    else:
        errors.append(f"Get HRESULT 0x{hr & 0xFFFFFFFF:08X}")
    state.error = "; ".join(errors) or None
    return state


class DirectShowControls:
    """The camera controls of one device, found by its DirectShow device path.

    Each call binds its own filter instance of the device in a COM thread and releases it
    at the end. This is a second instance next to the one of an open OpenCV capture:
    OpenCV CAP_DSHOW reuses its own filter for each property change (videoInput::getDevice,
    "reuse existing filter"). The probe records each error; only the hardware can show
    whether every driver accepts the second instance while a capture streams.
    """

    def __init__(self, device_path: str) -> None:
        self.device_path = device_path

    def read_all(self) -> dict[str, ControlState]:
        names = list(PROC_AMP) + list(CAMERA_CONTROL)

        def action(proc_amp: ctypes.c_void_p, camera: ctypes.c_void_p) -> dict:
            return {name: _read_one(name, proc_amp, camera) for name in names}

        return com.run_in_com_thread(lambda: _with_interfaces(self.device_path, action))

    def get(self, name: str) -> tuple[int, int]:
        def action(proc_amp: ctypes.c_void_p, camera: ctypes.c_void_p) -> tuple[int, int]:
            state = _read_one(name, proc_amp, camera)
            if state.value is None or state.flags is None:
                raise com.ComError(f"Get {name}: {state.error}", -1)
            return state.value, state.flags

        return com.run_in_com_thread(lambda: _with_interfaces(self.device_path, action))

    def set(self, name: str, value: int, flags: int) -> None:
        def action(proc_amp: ctypes.c_void_p, camera: ctypes.c_void_p) -> None:
            iface, prop, iface_name = _interface_for(name, proc_amp, camera)
            if not iface.value:
                raise com.ComError(f"{iface_name} not available", -1)
            hr = com.call(
                iface,
                _SET,
                (ctypes.c_long, ctypes.c_long, ctypes.c_long),
                prop,
                int(value),
                int(flags),
            )
            com.check(hr, f"Set {name}={value} flags={flags}")

        com.run_in_com_thread(lambda: _with_interfaces(self.device_path, action))
