"""Camera enumeration: interface paths, the join of the lists, PnP output, COM helpers."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from flopshot.cameras import devices as dev
from flopshot.cameras.windows import com, pnp
from flopshot.cameras.windows.com import GUID
from flopshot.cameras.windows.mf import subtype_name, unpack_pair

PATH_A = (
    r"\\?\usb#vid_0c45&pid_6366&mi_00#7&2a1b3c4d&0&0000"
    r"#{e5323777-f976-4f5b-9b55-b94699c46e44}\global"
)
PATH_A_DSHOW = (
    r"\\?\usb#vid_0c45&pid_6366&mi_00#7&2a1b3c4d&0&0000"
    r"#{65e8773d-8f56-11d0-a3b9-00a0c90629a3}\global"
)
PATH_B = (
    r"\\?\usb#vid_0c45&pid_6366&mi_00#7&99887766&0&0000"
    r"#{e5323777-f976-4f5b-9b55-b94699c46e44}\global"
)
ID_A = r"USB\VID_0C45&PID_6366&MI_00\7&2A1B3C4D&0&0000"
ID_B = r"USB\VID_0C45&PID_6366&MI_00\7&99887766&0&0000"


def test_instance_id_from_interface_path() -> None:
    assert dev.instance_id_from_interface_path(PATH_A) == ID_A
    assert dev.instance_id_from_interface_path(PATH_A_DSHOW) == ID_A
    assert dev.instance_id_from_interface_path(None) is None
    assert dev.instance_id_from_interface_path("OBS Virtual Camera") is None
    assert dev.vid_pid(ID_A) == ("0C45", "6366")


def test_usb_serial_only_without_ampersand() -> None:
    assert dev.usb_serial(r"USB\VID_0C45&PID_6366\SN0001") == "SN0001"
    assert dev.usb_serial(r"USB\VID_0C45&PID_6366\5&2C0B1E8B&0&3") is None
    assert dev.usb_serial(r"PCI\VEN_8086&DEV_A36D\3&11583659&0&A0") is None
    assert dev.usb_serial(None) is None


def test_usb_controller_from_location_path() -> None:
    paths = ["PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(3)", "ACPI(_SB_)#ACPI(PCI0)"]
    assert dev.usb_controller(paths) == "PCIROOT(0)#PCI(1400)#USBROOT(0)"
    assert dev.usb_controller([]) is None


def _pnp_row(instance: str, parent: str, port: str, path: str) -> dict:
    return {
        "name": "USB Camera",
        "instance_id": instance,
        "location": "0000.0014.0000.003.000.000.000.000.000",
        "location_paths": [],
        "parent": parent,
        "parent_location": port,
        "parent_location_paths": [path],
    }


def test_merge_joins_backends_by_instance_path() -> None:
    dshow = [
        (0, "OBS Virtual Camera", None),
        (1, "USB Camera", PATH_A_DSHOW),
        (2, "USB Camera", PATH_B),
    ]
    msmf = [(0, "USB Camera", PATH_B), (1, "USB Camera", PATH_A)]
    pnp_rows = [
        _pnp_row(
            ID_A,
            r"USB\VID_0C45&PID_6366\5&1&0&3",
            "Port_#0003.Hub_#0001",
            "PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(3)",
        ),
        _pnp_row(
            ID_B,
            r"USB\VID_0C45&PID_6366\SN0002",
            "Port_#0004.Hub_#0001",
            "PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(4)",
        ),
    ]
    devices = dev.merge(dshow, msmf, pnp_rows)
    assert [d.name for d in devices] == ["USB Camera", "USB Camera", "OBS Virtual Camera"]
    b, a, virtual = devices
    assert (b.msmf_index, b.dshow_index, b.instance_id) == (0, 2, ID_B)
    assert (a.msmf_index, a.dshow_index, a.instance_id) == (1, 1, ID_A)
    assert (virtual.msmf_index, virtual.dshow_index, virtual.is_usb) == (None, 0, False)
    assert b.identity == ("usb-serial", "SN0002")
    assert a.identity == ("usb-port", "PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(3)")
    assert a.usb_port == "Port_#0003.Hub_#0001"
    assert a.usb_controller == b.usb_controller == "PCIROOT(0)#PCI(1400)#USBROOT(0)"
    assert any("same name" in n for n in a.notes)
    assert [d.number for d in devices] == [0, 1, 2]
    assert a.index_for("MSMF") == 1 and a.index_for("DSHOW") == 1
    data = a.to_dict()
    assert data["label"] == "camera1" and data["identity_kind"] == "usb-port"
    json.dumps(data)


def test_merge_camera_that_is_the_usb_device() -> None:
    path = r"\\?\usb#vid_1234&pid_5678#sn42#{e5323777-f976-4f5b-9b55-b94699c46e44}\global"
    row = {
        "instance_id": r"USB\VID_1234&PID_5678\SN42",
        "location": "Port_#0002.Hub_#0003",
        "location_paths": ["PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(2)"],
        "parent": r"USB\ROOT_HUB30\4&1&0&0",
        "parent_location": None,
        "parent_location_paths": [],
    }
    (device,) = dev.merge([], [(0, "Cam", path)], [row])
    assert device.serial == "SN42"
    assert device.usb_port == "Port_#0002.Hub_#0003"
    assert device.identity == ("usb-serial", "SN42")


def test_fallback_devices() -> None:
    devices = dev.fallback_devices(2)
    assert [(d.dshow_index, d.msmf_index) for d in devices] == [(0, 0), (1, 1)]
    assert devices[0].identity[0] == "opencv-index"


def test_pnp_parse_output_shapes() -> None:
    single = json.dumps({"instance_id": "X", "parent_location_paths": "P", "location_paths": None})
    rows = pnp.parse_output(single)
    assert rows[0]["parent_location_paths"] == ["P"] and rows[0]["location_paths"] == []
    many = json.dumps([{"instance_id": "A", "parent_location_paths": ["P", None]}, 5])
    rows = pnp.parse_output(many)
    assert len(rows) == 1 and rows[0]["parent_location_paths"] == ["P"]
    assert pnp.parse_output("  ") == []
    # PowerShell can write a UTF-8 byte order mark first.
    assert pnp.parse_output("\ufeff" + many) == rows
    assert pnp.parse_output("\ufeff\r\n") == []


def test_pnp_starts_powershell_without_a_console_window(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[dict] = []

    def run(command: list[str], **options: object) -> SimpleNamespace:
        started.append({"program": command[0], **options})
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(pnp, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(pnp.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(pnp.subprocess, "run", run)
    assert pnp.list_cameras() == []
    assert started[0]["program"] == "powershell.exe"
    assert started[0]["creationflags"] == 0x08000000


def test_pnp_script_is_encoded_utf16() -> None:
    import base64

    text = base64.b64decode(pnp.encoded_script()).decode("utf-16-le")
    assert "Get-PnpDevice" in text and "ConvertTo-Json" in text
    assert "UTF8Encoding $false" in text  # UTF-8 without a byte order mark


def test_guid_round_trip_and_subtypes() -> None:
    text = "c60ac5fe-252a-478f-a0ef-bc8fa5f7cad3"
    assert str(GUID.from_string(text)) == "{" + text.upper() + "}"
    mjpg = GUID.from_string("47504a4d-0000-0010-8000-00aa00389b71")
    yuy2 = GUID.from_string("32595559-0000-0010-8000-00aa00389b71")
    rgb24 = GUID.from_string("00000014-0000-0010-8000-00aa00389b71")
    assert subtype_name(mjpg) == "MJPG"
    assert subtype_name(yuy2) == "YUY2"
    assert subtype_name(rgb24) == "RGB24"
    argb32 = GUID.from_string("00000015-0000-0010-8000-00aa00389b71")
    rgb32 = GUID.from_string("00000016-0000-0010-8000-00aa00389b71")
    assert (subtype_name(argb32), subtype_name(rgb32)) == ("ARGB32", "RGB32")
    assert subtype_name(GUID.from_string(text)).startswith("{")
    assert unpack_pair((1280 << 32) | 800) == (1280, 800)


@pytest.mark.skipif(com.is_available(), reason="checks the behaviour on other platforms")
def test_com_not_available_off_windows() -> None:
    with pytest.raises(com.ComUnavailable):
        com.run_in_com_thread(lambda: 1)


# ----- ctypes vtable calls, with fake COM objects in Python -------------------------------


@pytest.fixture
def fake_com(monkeypatch: pytest.MonkeyPatch):
    """Make fake COM objects. Off Windows, WINFUNCTYPE is CFUNCTYPE (same on x64)."""
    import ctypes

    if not hasattr(ctypes, "WINFUNCTYPE"):
        monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
    keep: list[object] = []

    def make(methods: dict) -> ctypes.c_void_p:
        vtable = (ctypes.c_void_p * 40)()
        for slot, (argtypes, function) in methods.items():
            callback = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(function)
            keep.append(callback)
            vtable[slot] = ctypes.cast(callback, ctypes.c_void_p).value
        holder = ctypes.c_void_p(ctypes.addressof(vtable))
        keep.extend([vtable, holder])
        return ctypes.c_void_p(ctypes.addressof(holder))

    return make


def test_vtable_call_and_release(fake_com) -> None:
    import ctypes

    released = []
    obj = fake_com({com.RELEASE: ((), lambda this: released.append(this) or 0)})
    com.release(obj)
    assert len(released) == 1 and obj.value is None
    com.release(obj)  # a null pointer: nothing happens
    assert len(released) == 1
    with pytest.raises(com.ComError):
        com.call(ctypes.c_void_p(), 3, ())
    with pytest.raises(com.ComError, match="0x80070057"):
        com.check(-2147024809, "Set")


def test_dshow_read_one_control_through_the_vtable(fake_com) -> None:
    import ctypes

    from flopshot.cameras.windows import dshow

    lp = ctypes.POINTER(ctypes.c_long)
    seen = []

    def get_range(this, prop, lo, hi, step, default, caps):
        seen.append(("range", prop))
        lo[0], hi[0], step[0], default[0], caps[0] = 1, 1023, 1, 1, 3
        return 0

    def get(this, prop, value, flags):
        seen.append(("get", prop))
        value[0], flags[0] = 1, dshow.FLAG_AUTO
        return 0

    camera = fake_com(
        {3: ((ctypes.c_long, lp, lp, lp, lp, lp), get_range), 5: ((ctypes.c_long, lp, lp), get)}
    )
    state = dshow._read_one("focus", ctypes.c_void_p(), camera)
    assert seen == [("range", 6), ("get", 6)]
    assert (state.value, state.flags, state.minimum, state.maximum) == (1, 1, 1, 1023)
    assert state.auto is True and state.error is None
    missing = dshow._read_one("gain", ctypes.c_void_p(), camera)
    assert missing.error == "IAMVideoProcAmp not available"


def test_mf_mode_of_media_type_through_the_vtable(fake_com) -> None:
    import ctypes

    from flopshot.cameras.windows import mf

    pg = ctypes.POINTER(GUID)

    def get_guid(this, key, out):
        assert key.contents.to_uuid() == mf.MF_MT_SUBTYPE.to_uuid()
        out[0] = GUID.from_string("47504a4d-0000-0010-8000-00aa00389b71")
        return 0

    def get_uint64(this, key, out):
        if key.contents.to_uuid() == mf.MF_MT_FRAME_SIZE.to_uuid():
            out[0] = (1280 << 32) | 800
        else:
            out[0] = (120 << 32) | 1
        return 0

    media_type = fake_com(
        {10: ((pg, pg), get_guid), 8: ((pg, ctypes.POINTER(ctypes.c_uint64)), get_uint64)}
    )
    mode = mf._mode_of(media_type, 0, 3)
    assert (mode.subtype, mode.width, mode.height, mode.fps, mode.index) == (
        "MJPG",
        1280,
        800,
        120.0,
        3,
    )


def test_dshow_index_counts_every_moniker_like_opencv_getdevice(
    fake_com, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A moniker without a property bag keeps its index (videoInput::getDevice)."""
    import ctypes

    from flopshot.cameras.windows import dshow

    keep: list[object] = []
    released: list[int] = []
    e_fail = -2147467259

    def release(this: int) -> int:
        released.append(this)
        return 0

    def bag(values: dict[str, str]) -> ctypes.c_void_p:
        def read(this: int, key: str, var, _log) -> int:
            if key not in values:
                return e_fail
            text = ctypes.create_unicode_buffer(values[key])
            keep.append(text)
            var.contents.vt = com.VT_BSTR
            var.contents.value = ctypes.addressof(text)
            return 0

        argtypes = (ctypes.c_wchar_p, ctypes.POINTER(com.VARIANT), ctypes.c_void_p)
        return fake_com({com.RELEASE: ((), release), 3: (argtypes, read)})

    def moniker(storage: ctypes.c_void_p | None) -> ctypes.c_void_p:
        def bind_to_storage(this: int, ctx, left, iid, out) -> int:
            if storage is None:
                return e_fail
            out[0] = storage.value
            return 0

        argtypes = (
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p),
        )
        return fake_com({com.RELEASE: ((), release), 9: (argtypes, bind_to_storage)})

    monikers = [
        moniker(None),  # OpenCV index 0: no property bag
        moniker(bag({"FriendlyName": "USB Camera", "DevicePath": PATH_A_DSHOW})),
        moniker(bag({"Description": "Other", "DevicePath": PATH_B})),
    ]
    queue = list(monikers)

    def next_moniker(this: int, count: int, out, fetched) -> int:
        if not queue:
            return com.S_FALSE
        out[0] = queue.pop(0).value
        fetched[0] = 1
        return com.S_OK

    pv = ctypes.POINTER(ctypes.c_void_p)
    enum = fake_com(
        {
            com.RELEASE: ((), release),
            3: ((ctypes.c_uint32, pv, ctypes.POINTER(ctypes.c_uint32)), next_moniker),
        }
    )

    def create_class_enumerator(this: int, category, out, flags: int) -> int:
        out[0] = enum.value
        return 0

    devenum = fake_com(
        {
            com.RELEASE: ((), release),
            3: ((ctypes.POINTER(GUID), pv, ctypes.c_uint32), create_class_enumerator),
        }
    )

    class Ole32:
        @staticmethod
        def CoCreateInstance(clsid, outer, context, iid, out) -> int:
            out._obj.value = devenum.value
            return 0

    class OleAut32:
        @staticmethod
        def VariantClear(var) -> int:
            return 0

    monkeypatch.setattr(com, "ole32", lambda: Ole32)
    monkeypatch.setattr(com, "oleaut32", lambda: OleAut32)
    devices = dshow._list_devices()
    assert devices == [
        dshow.DshowDevice(1, "USB Camera", PATH_A_DSHOW),
        dshow.DshowDevice(2, "Other", PATH_B),
    ]
    # Every moniker, both bags, the enumerator and the device enumerator are released.
    assert len(released) == 3 + 2 + 2
