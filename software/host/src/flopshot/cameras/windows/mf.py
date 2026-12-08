"""Media Foundation through ctypes: the capture devices and their native modes.

`list_devices` gives the devices in the order of MFEnumDeviceSources with the video capture
source type. OpenCV CAP_MSMF uses the same call and the same order for its camera index
(DeviceList::read in modules/videoio/src/cap_msmf.cpp).
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
from typing import Any

from flopshot.cameras.windows import com
from flopshot.cameras.windows.com import GUID

MF_VERSION = 0x00020070  # MF_SDK_VERSION 2 << 16 | MF_API_VERSION 0x70
MFSTARTUP_FULL = 0

MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE = GUID.from_string("c60ac5fe-252a-478f-a0ef-bc8fa5f7cad3")
MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_GUID = GUID.from_string(
    "8ac3587a-4ae7-42d8-99e0-0a6013eef90f"
)
MF_DEVSOURCE_ATTRIBUTE_FRIENDLY_NAME = GUID.from_string("60d0e559-52f8-4fa2-bbce-acdb34a8ec01")
MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_SYMBOLIC_LINK = GUID.from_string(
    "58f0aad8-22bf-4f8a-bb3d-d2c4978c6e2f"
)
MF_MT_SUBTYPE = GUID.from_string("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
MF_MT_FRAME_SIZE = GUID.from_string("1652c33d-d6b2-4012-b834-72030849a37d")
MF_MT_FRAME_RATE = GUID.from_string("c459a2e8-3d2c-4e44-b132-fee5156c7bb0")
IID_IMF_MEDIA_SOURCE = GUID.from_string("279a808d-aec7-40c8-9c6b-a6b492c78a66")

# The video subtypes are FOURCC values in the base GUID XXXXXXXX-0000-0010-8000-00AA00389B71.
_FORMAT_BASE_TAIL = bytes.fromhex("800000aa00389b71")
# D3DFORMAT values (d3d9types.h) of the RGB subtypes (mfapi.h): 21 is D3DFMT_A8R8G8B8
# (MFVideoFormat_ARGB32), 22 is D3DFMT_X8R8G8B8 (MFVideoFormat_RGB32).
_D3D_FORMATS = {20: "RGB24", 21: "ARGB32", 22: "RGB32", 23: "RGB565", 24: "RGB555", 50: "L8"}

# vtable slots
_GET_UINT64 = 8
_GET_GUID = 10
_GET_ALLOCATED_STRING = 13
_SET_GUID = 24
_ACTIVATE_OBJECT = 33
_SHUTDOWN_OBJECT = 34
_CREATE_PRESENTATION_DESCRIPTOR = 8
_SOURCE_SHUTDOWN = 12
_GET_STREAM_DESCRIPTOR_COUNT = 33
_GET_STREAM_DESCRIPTOR_BY_INDEX = 34
_GET_MEDIA_TYPE_HANDLER = 34
_GET_MEDIA_TYPE_COUNT = 4
_GET_MEDIA_TYPE_BY_INDEX = 5


@dataclass(frozen=True)
class MfDevice:
    index: int
    name: str
    symbolic_link: str | None


@dataclass(frozen=True)
class NativeMode:
    stream: int
    index: int
    subtype: str
    width: int
    height: int
    fps_num: int
    fps_den: int

    @property
    def fps(self) -> float:
        return self.fps_num / self.fps_den if self.fps_den else 0.0


def subtype_name(guid: GUID) -> str:
    """FOURCC text of a video subtype GUID, for example "MJPG" or "YUY2"."""
    if guid.Data2 == 0 and guid.Data3 == 0x0010 and bytes(guid.Data4) == _FORMAT_BASE_TAIL:
        if guid.Data1 in _D3D_FORMATS:
            return _D3D_FORMATS[guid.Data1]
        raw = guid.Data1.to_bytes(4, "little")
        if all(32 <= b < 127 for b in raw):
            return raw.decode("ascii")
        return f"0x{guid.Data1:08X}"
    return str(guid)


def unpack_pair(value: int) -> tuple[int, int]:
    """MF packs two UINT32 values into one UINT64: high part first."""
    return (value >> 32) & 0xFFFFFFFF, value & 0xFFFFFFFF


def _libs() -> tuple[Any, Any]:
    com.ole32()  # raises on other platforms
    mfplat = ctypes.WinDLL("mfplat")  # type: ignore[attr-defined]
    mf = ctypes.WinDLL("mf")  # type: ignore[attr-defined]
    mfplat.MFStartup.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
    mfplat.MFStartup.restype = ctypes.c_long
    mfplat.MFShutdown.argtypes = []
    mfplat.MFShutdown.restype = ctypes.c_long
    mfplat.MFCreateAttributes.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint32]
    mfplat.MFCreateAttributes.restype = ctypes.c_long
    mf.MFEnumDeviceSources.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    mf.MFEnumDeviceSources.restype = ctypes.c_long
    return mfplat, mf


def _allocated_string(attrs: ctypes.c_void_p, key: GUID) -> str | None:
    out = ctypes.c_void_p()
    length = ctypes.c_uint32()
    hr = com.call(
        attrs,
        _GET_ALLOCATED_STRING,
        (ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32)),
        ctypes.byref(key),
        ctypes.byref(out),
        ctypes.byref(length),
    )
    if hr < 0 or not out.value:
        return None
    try:
        return ctypes.wstring_at(out.value, length.value)
    finally:
        com.ole32().CoTaskMemFree(out)


def _uint64(attrs: ctypes.c_void_p, key: GUID) -> int | None:
    value = ctypes.c_uint64()
    hr = com.call(
        attrs,
        _GET_UINT64,
        (ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_uint64)),
        ctypes.byref(key),
        ctypes.byref(value),
    )
    return None if hr < 0 else value.value


def _enumerate(action: Any) -> Any:
    """Call action(entries) with the activation objects: (activate, name, symbolic link)."""
    mfplat, mf = _libs()
    com.check(mfplat.MFStartup(MF_VERSION, MFSTARTUP_FULL), "MFStartup")
    try:
        attrs = ctypes.c_void_p()
        com.check(mfplat.MFCreateAttributes(ctypes.byref(attrs), 1), "MFCreateAttributes")
        try:
            com.check(
                com.call(
                    attrs,
                    _SET_GUID,
                    (ctypes.POINTER(GUID), ctypes.POINTER(GUID)),
                    ctypes.byref(MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE),
                    ctypes.byref(MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_GUID),
                ),
                "SetGUID(source type)",
            )
            array = ctypes.POINTER(ctypes.c_void_p)()
            count = ctypes.c_uint32()
            com.check(
                mf.MFEnumDeviceSources(attrs, ctypes.byref(array), ctypes.byref(count)),
                "MFEnumDeviceSources",
            )
            activates = [ctypes.c_void_p(array[i]) for i in range(count.value)]
            try:
                entries = [
                    (
                        a,
                        _allocated_string(a, MF_DEVSOURCE_ATTRIBUTE_FRIENDLY_NAME) or "",
                        _allocated_string(
                            a, MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_SYMBOLIC_LINK
                        ),
                    )
                    for a in activates
                ]
                return action(entries)
            finally:
                for activate in activates:
                    com.release(activate)
                if array:
                    com.ole32().CoTaskMemFree(ctypes.cast(array, ctypes.c_void_p))
        finally:
            com.release(attrs)
    finally:
        mfplat.MFShutdown()


def list_devices() -> list[MfDevice]:
    """The Media Foundation video capture devices. The index is the OpenCV CAP_MSMF index."""

    def action(entries: list) -> list[MfDevice]:
        return [MfDevice(i, name, link) for i, (_, name, link) in enumerate(entries)]

    return com.run_in_com_thread(lambda: _enumerate(action))


def _mode_of(media_type: ctypes.c_void_p, stream: int, index: int) -> NativeMode:
    subtype = GUID()
    hr = com.call(
        media_type,
        _GET_GUID,
        (ctypes.POINTER(GUID), ctypes.POINTER(GUID)),
        ctypes.byref(MF_MT_SUBTYPE),
        ctypes.byref(subtype),
    )
    name = subtype_name(subtype) if hr >= 0 else "?"
    width, height = unpack_pair(_uint64(media_type, MF_MT_FRAME_SIZE) or 0)
    num, den = unpack_pair(_uint64(media_type, MF_MT_FRAME_RATE) or 0)
    return NativeMode(stream, index, name, width, height, num, den)


def _modes_of_source(source: ctypes.c_void_p) -> list[NativeMode]:
    modes: list[NativeMode] = []
    pd = ctypes.c_void_p()
    pp = ctypes.POINTER(ctypes.c_void_p)
    com.check(
        com.call(source, _CREATE_PRESENTATION_DESCRIPTOR, (pp,), ctypes.byref(pd)),
        "CreatePresentationDescriptor",
    )
    try:
        count = ctypes.c_uint32()
        com.check(
            com.call(
                pd,
                _GET_STREAM_DESCRIPTOR_COUNT,
                (ctypes.POINTER(ctypes.c_uint32),),
                ctypes.byref(count),
            ),
            "GetStreamDescriptorCount",
        )
        for s in range(count.value):
            selected = ctypes.c_int()
            sd = ctypes.c_void_p()
            com.check(
                com.call(
                    pd,
                    _GET_STREAM_DESCRIPTOR_BY_INDEX,
                    (ctypes.c_uint32, ctypes.POINTER(ctypes.c_int), pp),
                    s,
                    ctypes.byref(selected),
                    ctypes.byref(sd),
                ),
                "GetStreamDescriptorByIndex",
            )
            handler = ctypes.c_void_p()
            try:
                com.check(
                    com.call(sd, _GET_MEDIA_TYPE_HANDLER, (pp,), ctypes.byref(handler)),
                    "GetMediaTypeHandler",
                )
                n = ctypes.c_uint32()
                com.check(
                    com.call(
                        handler,
                        _GET_MEDIA_TYPE_COUNT,
                        (ctypes.POINTER(ctypes.c_uint32),),
                        ctypes.byref(n),
                    ),
                    "GetMediaTypeCount",
                )
                for k in range(n.value):
                    media_type = ctypes.c_void_p()
                    com.check(
                        com.call(
                            handler,
                            _GET_MEDIA_TYPE_BY_INDEX,
                            (ctypes.c_uint32, pp),
                            k,
                            ctypes.byref(media_type),
                        ),
                        "GetMediaTypeByIndex",
                    )
                    try:
                        modes.append(_mode_of(media_type, s, k))
                    finally:
                        com.release(media_type)
            finally:
                com.release(handler)
                com.release(sd)
    finally:
        com.release(pd)
    return modes


def native_modes(symbolic_link: str) -> list[NativeMode]:
    """The native modes (media types) that the device reports. Opens the device briefly."""

    def action(entries: list) -> list[NativeMode]:
        match = [a for a, _, link in entries if link and link.lower() == symbolic_link.lower()]
        if not match:
            raise LookupError(f"no Media Foundation device with the link {symbolic_link}")
        activate = match[0]
        source = ctypes.c_void_p()
        com.check(
            com.call(
                activate,
                _ACTIVATE_OBJECT,
                (ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)),
                ctypes.byref(IID_IMF_MEDIA_SOURCE),
                ctypes.byref(source),
            ),
            "ActivateObject(IMFMediaSource)",
        )
        try:
            return _modes_of_source(source)
        finally:
            com.call(source, _SOURCE_SHUTDOWN, ())
            com.release(source)
            com.call(activate, _SHUTDOWN_OBJECT, ())

    return com.run_in_com_thread(lambda: _enumerate(action))
