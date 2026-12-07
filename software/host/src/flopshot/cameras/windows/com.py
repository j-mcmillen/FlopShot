"""Small COM helpers for ctypes: GUID, calls through a vtable, a COM thread.

Each public operation runs in its own short thread that initialises COM (multithreaded
apartment) and releases it at the end. Thus the probe never shares a COM object between
threads, and it does not change the COM state of the threads that OpenCV uses.
"""

from __future__ import annotations

import ctypes
import struct
import sys
import threading
import uuid
from collections.abc import Callable
from typing import Any

COINIT_MULTITHREADED = 0x0
CLSCTX_INPROC_SERVER = 0x1
S_OK = 0
S_FALSE = 1

# Slots of IUnknown.
QUERY_INTERFACE = 0
RELEASE = 2


class ComUnavailable(RuntimeError):
    """The platform has no COM (not Windows)."""


class ComError(RuntimeError):
    """A COM call returned a failure code."""

    def __init__(self, what: str, hr: int) -> None:
        self.hr = hr & 0xFFFFFFFF
        super().__init__(f"{what} failed: HRESULT 0x{self.hr:08X}")


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_string(cls, text: str) -> GUID:
        value = uuid.UUID(text)
        guid = cls()
        guid.Data1 = value.time_low
        guid.Data2 = value.time_mid
        guid.Data3 = value.time_hi_version
        for i, byte in enumerate(value.bytes[8:]):
            guid.Data4[i] = byte
        return guid

    def to_uuid(self) -> uuid.UUID:
        head = struct.pack(">IHH", self.Data1, self.Data2, self.Data3)
        return uuid.UUID(bytes=head + bytes(self.Data4))

    def __str__(self) -> str:
        return "{" + str(self.to_uuid()).upper() + "}"


class VARIANT(ctypes.Structure):
    """VARIANT with the size of the platform (16 bytes on 32-bit, 24 bytes on 64-bit)."""

    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("reserved1", ctypes.c_ushort),
        ("reserved2", ctypes.c_ushort),
        ("reserved3", ctypes.c_ushort),
        ("value", ctypes.c_void_p),
        ("extra", ctypes.c_void_p),
    ]


VT_BSTR = 8


def is_available() -> bool:
    return sys.platform == "win32"


def _require_windows() -> None:
    if not is_available():
        raise ComUnavailable("COM is available on Windows only")


def call(obj: ctypes.c_void_p, slot: int, argtypes: tuple[Any, ...], *args: Any) -> int:
    """Call slot `slot` of the vtable of the interface pointer `obj`. Returns the HRESULT."""
    if not obj or not obj.value:
        raise ComError(f"call of vtable slot {slot} on a null pointer", -1)
    functype = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)  # type: ignore[attr-defined]
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    function = functype(vtable[slot])
    return int(function(obj, *args))


def check(hr: int, what: str) -> int:
    if hr < 0:
        raise ComError(what, hr)
    return hr


def release(obj: ctypes.c_void_p | None) -> None:
    """Release an interface pointer. Ignores a null pointer."""
    if obj is not None and obj.value:
        call(obj, RELEASE, ())
        obj.value = None


def query_interface(obj: ctypes.c_void_p, iid: GUID, what: str) -> ctypes.c_void_p:
    out = ctypes.c_void_p()
    check(
        call(
            obj,
            QUERY_INTERFACE,
            (ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)),
            ctypes.byref(iid),
            ctypes.byref(out),
        ),
        what,
    )
    return out


def ole32() -> Any:
    _require_windows()
    lib = ctypes.WinDLL("ole32")  # type: ignore[attr-defined]
    lib.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    lib.CoInitializeEx.restype = ctypes.c_long
    lib.CoCreateInstance.argtypes = [
        ctypes.POINTER(GUID),
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    lib.CoCreateInstance.restype = ctypes.c_long
    lib.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    lib.CoTaskMemFree.restype = None
    return lib


def oleaut32() -> Any:
    _require_windows()
    lib = ctypes.WinDLL("oleaut32")  # type: ignore[attr-defined]
    lib.VariantClear.argtypes = [ctypes.POINTER(VARIANT)]
    lib.VariantClear.restype = ctypes.c_long
    return lib


def run_in_com_thread[T](function: Callable[[], T], timeout_s: float = 30.0) -> T:
    """Run `function` in a new thread with COM initialised. Re-raises its exception."""
    _require_windows()
    result: dict[str, Any] = {}

    def worker() -> None:
        lib = ole32()
        hr = lib.CoInitializeEx(None, COINIT_MULTITHREADED)
        try:
            result["value"] = function()
        except BaseException as exc:  # handed to the caller
            result["error"] = exc
        finally:
            if hr >= 0:
                lib.CoUninitialize()

    thread = threading.Thread(target=worker, name="flopshot-com", daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        raise TimeoutError(f"COM operation did not finish in {timeout_s} s")
    if "error" in result:
        raise result["error"]
    return result["value"]
