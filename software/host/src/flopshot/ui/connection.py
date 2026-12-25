"""The stored connection of the capture app (issue #422): the controller and the cameras that
the user selected on the connection page.

``flopshot`` without ``--sim``, ``--port`` and ``--tcp`` shows the connection page with the
stored connection selected (ui/app.py ``run_app``). This module has no widget. It has:

- ``Connection`` and its load and save in the preference store (keys ``connection/...``). Other
  code does not read these keys directly.
- The lists for the page: the serial ports (``list_ports``) and the cameras (``list_cameras``).
  They open no port and no camera.
- ``apply_connection``: the options of the app with the connection in them, and
  ``same_camera``: two selection texts select the same device.

A stored connection is a selection only. It never contains a command, and the start with a
stored connection never arms the strobe.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from flopshot.cameras.assignment import DeviceFinder, identity_of, matches
from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.identity import CameraIdentity, camera_identity
from flopshot.cameras.rotation import Store
from flopshot.firmware.update import PortIdentity, _same_port

if TYPE_CHECKING:
    from flopshot.ui.app import AppOptions

log = logging.getLogger(__name__)

#: The values of ``Connection.controller``.
CONTROLLERS = ("sim", "serial", "tcp")
#: The modes of the real cameras (``--camera-mode``).
CAMERA_MODES = ("stream", "trigger")

KEY = "connection/{name}"

SAME_CAMERA_TEXT = "camera A and camera B must be different cameras"


@dataclass(frozen=True)
class Connection:
    """The controller and the cameras. Raises ``ValueError`` with a text for the user if the
    selected controller has no usable address, or if the two cameras are the same device.

    The address of a controller that is not selected (for example ``port`` with ``sim``) stays
    in the object and in the store: the page can show it again. It is not examined.

    The form ``HOST:PORT`` of ``tcp`` is examined by ``tcp_error`` of ui/app.py: only that
    module of the user interface imports ``flopshot.link.transport`` (test_core_safety.py)."""

    controller: str  # "sim" | "serial" | "tcp"
    port: str | None = None
    port_usb_id: str | None = None  # the USB numbers of the port at the time of the save
    tcp: str | None = None
    camera_a: CameraIdentity | None = None  # None: the order fallback; no name after a load
    camera_b: CameraIdentity | None = None
    camera_mode: str = "stream"

    def __post_init__(self) -> None:
        if self.controller not in CONTROLLERS:
            raise ValueError(f"the controller must be sim, serial or tcp, not {self.controller!r}")
        if self.controller == "serial" and not (self.port and self.port.strip()):
            raise ValueError("select the serial port of the controller")
        if self.controller == "tcp" and not (self.tcp and self.tcp.strip()):
            raise ValueError("give the TCP address of the controller as HOST:PORT")
        if self.camera_mode not in CAMERA_MODES:
            raise ValueError(f"camera mode must be stream or trigger, not {self.camera_mode!r}")
        if self.camera_a and self.camera_b and self.camera_a.same_device(self.camera_b):
            raise ValueError(SAME_CAMERA_TEXT)


def _text(store: Store, name: str) -> str | None:
    """A stored text, or None if there is none or if it is empty."""
    raw = store.value(KEY.format(name=name))
    if raw is None:
        return None
    if not isinstance(raw, str):  # for example a list: a comma in a file that a person changed
        raise ValueError(f"{KEY.format(name=name)} is not a text: {raw!r}")
    return raw.strip() or None


def _camera(store: Store, name: str) -> CameraIdentity | None:
    value, kind = _text(store, name), _text(store, f"{name}_kind")
    if value is None and kind is None:
        return None
    return CameraIdentity(kind or "", value or "")


def load_connection(store: Store | None) -> Connection | None:
    """The stored connection. None if nothing is stored, or if a value is damaged (a warning
    goes to the log). Never an exception. ``stored_connection`` of ui/app.py also examines the
    form of the TCP address."""
    if store is None:
        return None
    try:
        controller = _text(store, "controller")
        if controller is None:
            return None
        return Connection(
            controller=controller,
            port=_text(store, "port"),
            port_usb_id=_text(store, "port_usb_id"),
            tcp=_text(store, "tcp"),
            camera_a=_camera(store, "camera_a"),
            camera_b=_camera(store, "camera_b"),
            camera_mode=_text(store, "camera_mode") or "stream",
        )
    except Exception as exc:  # a damaged file must not stop the start of the app
        log.warning("the stored connection is damaged and is not used: %s", exc)
        return None


def save_connection(store: Store | None, connection: Connection) -> None:
    """Store the connection. It replaces each value of the earlier one."""
    if store is None:
        return
    a, b = connection.camera_a, connection.camera_b
    values = {
        "controller": connection.controller,
        "port": connection.port,
        "port_usb_id": connection.port_usb_id,
        "tcp": connection.tcp,
        "camera_a": a.value if a else None,
        "camera_a_kind": a.kind if a else None,
        "camera_b": b.value if b else None,
        "camera_b_kind": b.kind if b else None,
        "camera_mode": connection.camera_mode,
    }
    for name, value in values.items():
        store.setValue(KEY.format(name=name), value or "")
    store.sync()


@dataclass(frozen=True)
class PortInfo:
    """A serial port that the system lists. ``usb_id``: the USB numbers as "303A:1001"."""

    device: str
    description: str
    usb_id: str | None


def list_ports(source: Callable[[], Iterable[Any]] | None = None) -> list[PortInfo]:
    """The serial ports of the system. Opens no port. An empty list if the system gives an
    error (a warning goes to the log). ``source``: a list for the tests, in place of
    ``serial.tools.list_ports.comports``."""
    try:
        if source is None:
            from serial.tools.list_ports import comports as source
        found = [
            PortInfo(
                p.device,
                p.description or "",
                PortIdentity(p.vid, p.pid, p.description).usb_id,
            )
            for p in source()
            if p.device
        ]
    except Exception as exc:
        log.warning("the system did not give the list of the serial ports: %s", exc)
        return []
    return sorted(found, key=lambda p: (len(p.device), p.device))  # COM5 before COM10


def port_changed_text(connection: Connection, ports: Sequence[PortInfo]) -> str | None:
    """A warning if the stored port is in the list with other USB numbers than at the time of
    the save: possibly another device has the name of the port now. None if the numbers are the
    same, if no numbers are stored, or if the port is not in the list."""
    if connection.controller != "serial" or not connection.port or not connection.port_usb_id:
        return None
    for info in ports:
        if not _same_port(info.device, connection.port):
            continue
        if (info.usb_id or "").casefold() == connection.port_usb_id.casefold():
            return None
        now = f"the USB numbers {info.usb_id}" if info.usb_id else "no USB numbers"
        return (
            f"{info.device} is possibly not the controller: it now has {now}, but it had "
            f"{connection.port_usb_id} when you selected it. Examine the port before you connect."
        )
    return None


@dataclass(frozen=True)
class CameraList:
    """The cameras that the system lists, and the errors of the list (texts of
    ``DeviceFinder``: "PnP: ...", "DirectShow: ...", "Media Foundation: ...")."""

    devices: list[CameraDevice]
    errors: tuple[str, ...] = ()

    def _error_of(self, part: str) -> bool:
        return any(error.startswith(f"{part}:") for error in self.errors)

    @property
    def failed(self) -> bool:
        """There is no list: the two parts that list the cameras failed."""
        return self._error_of("DirectShow") and self._error_of("Media Foundation")

    @property
    def identities_known(self) -> bool:
        """False: the serial numbers and the USB location paths are not known (the PnP part
        failed, or there is no list). A camera that is connected is then possibly not found by
        its identity."""
        return not self.failed and not self._error_of("PnP")


def list_cameras(finder: Callable[[], list[CameraDevice]] | None = None) -> CameraList:
    """The cameras that the system lists, and the errors of the list. Opens no camera. On
    Windows this can take some seconds (``DeviceFinder`` starts PowerShell): do not call it in
    the UI thread."""
    if finder is None:
        finder = DeviceFinder()
    devices = finder()
    errors = tuple(getattr(finder, "errors", ()))
    for error in errors:
        log.warning("list of the cameras: %s", error)
    return CameraList(devices, errors)


@dataclass(frozen=True)
class CameraOption:
    """One camera for the lists of the page."""

    label: str  # the text for the user
    identity: CameraIdentity | None  # None: it cannot be selected (no serial number, no path)

    @property
    def selection(self) -> str | None:
        """The text that ``--camera-a`` and ``CameraSelection`` accept for this camera."""
        return None if self.identity is None else self.identity.value


def camera_option(device: CameraDevice) -> CameraOption:
    """The text and the identity value of a camera of ``list_cameras``."""
    identity = camera_identity(identity_of(device))
    if identity is None:
        return CameraOption(f"{device.name} (no serial number and no path)", None)
    what = "serial number" if identity.kind == "usb-serial" else "path"
    return CameraOption(f"{device.name} ({what} {identity.value})", identity)


def same_camera(a: str | None, b: str | None, devices: Sequence[CameraDevice] = ()) -> bool:
    """The selection texts of camera A and camera B (``--camera-a``) select the same device:
    the texts are the same, or they are two texts of one device of ``devices`` (for example its
    serial number and its path). An empty text (automatic) is never the same."""
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return False
    if a.casefold() == b.casefold():
        return True
    found_a, found_b = ([id(d) for d in devices if matches(d, text)] for text in (a, b))
    return len(found_a) == 1 and found_a == found_b


def apply_connection(options: AppOptions, connection: Connection) -> AppOptions:
    """New options with the connection in them. A camera option of the command line
    (``--camera-a``, ``--camera-b``, ``--camera-mode``) has priority over the connection. Thus
    the result can have a fault that ``connection`` does not have (``connection_fault`` of
    ui/app.py)."""
    a, b = connection.camera_a, connection.camera_b
    return replace(
        options,
        sim=connection.controller == "sim",
        port=connection.port if connection.controller == "serial" else None,
        tcp=connection.tcp if connection.controller == "tcp" else None,
        camera_a=options.camera_a if options.camera_a is not None else (a.value if a else None),
        camera_b=options.camera_b if options.camera_b is not None else (b.value if b else None),
        camera_mode=options.camera_mode if options.camera_mode_given else connection.camera_mode,
    )
