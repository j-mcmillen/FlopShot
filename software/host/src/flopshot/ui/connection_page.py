"""The connection page (issue #422): the dialog that asks for the controller and the cameras.

``flopshot`` without ``--sim``, ``--port`` and ``--tcp`` shows it before the main window
(``ask_on_page`` in ui/app.py). ``ask_connection`` gives the ``Connection`` of the user, or
None if the user closes the page. The page does not store the connection: ``run_app`` does.

- The page opens no port and sends nothing to the controller. It never arms the strobe.
- The list of the cameras can take some seconds on Windows. Thus a thread makes it.
- The live images. Only one process, and in it only one part, can use a camera at a time, and
  the session opens the cameras after this page. Thus the page opens the cameras only while
  "Show the live images" is set, always in stream mode, each camera in its own thread
  (``LiveCamera``). The thread that opened a camera also closes it. A new thread opens a camera
  only after all the earlier threads ended. The dialog does not close before all the threads
  ended: ``done`` waits for them.
- The command options. A field that ``--camera-a``, ``--camera-b`` or ``--camera-mode`` fixes
  shows the value of the option and cannot be changed. The live images use the value of the
  option, as the session does. The ``Connection`` of the page keeps the stored value of such a
  field, not the value of the option. With ``--no-cameras`` the page opens and lists no camera.
- The lists of the ports and of the cameras and the camera layers of the live images are
  arguments of ``ConnectionPage``: a test gives its own.
"""

from __future__ import annotations

import logging
import queue
import textwrap
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QShowEvent, QStandardItemModel
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.cameras.assignment import (
    CameraSelection,
    DeviceFinder,
    assign,
    identity_of,
    make_locators,
    matches,
)
from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.identity import CameraIdentity, camera_identity
from flopshot.cameras.interface import CameraLayer, RawFrame
from flopshot.firmware.update import _same_port
from flopshot.ui import style
from flopshot.ui.connection import (
    SAME_CAMERA_TEXT,
    CameraList,
    Connection,
    PortInfo,
    camera_option,
    list_cameras,
    list_ports,
    port_changed_text,
    same_camera,
)
from flopshot.ui.images import ImageView

if TYPE_CHECKING:
    from flopshot.ui.app import AppOptions

log = logging.getLogger(__name__)

CAMERAS = ("a", "b")
#: How frequently the page takes the new frames and the results of its threads.
TICK_MS = 50
#: The time limit of one read of a camera: a thread sees the stop mark after this time.
READ_S = 0.2
#: After this time the page tells the user what to do when a camera does not close.
SLOW_CLOSE_S = 10.0
#: How long ``release_cameras`` waits (the end of the event loop, not the normal close).
RELEASE_WAIT_S = 30.0

AUTOMATIC_TEXT = "automatic (the sequence of the devices)"
AUTOMATIC_NOTE = (
    "Automatic: this sequence can change after a restart. Then A and B can change places."
)
NO_PORT_TEXT = "(select the serial port)"
STREAM_TEXT = "Stream: for the shots, the tee watcher and the session calibration"
TRIGGER_TEXT = "Trigger: the controller triggers the cameras (no session calibration)"
SAFE_TEXT = "The strobe stays disarmed. The app never arms at the start."
#: The longest text of the status line of the cameras: the page fits a small screen. The tooltip
#: has all of the text.
STATUS_CHARS = 120
NO_LIST_TEXT = "The system did not give the list of the cameras:"
LIVE_OFF_TEXT = "live image off"
FIXED_TEXT = "from the option {option}"
NO_EXCHANGE_TEXT = "The exchange is off while --camera-a or --camera-b is given."
NOT_KNOWN_TEXT = "The identity of the cameras is not known at this time."
NO_CAMERAS_TEXT = "The cameras are off: from the option --no-cameras"
SLOW_CLOSE_TEXT = (
    "A camera does not close. Disconnect the USB cable of the cameras. The page closes when "
    "the cameras are closed."
)

ListPorts = Callable[[], Sequence[PortInfo]]
ListCameras = Callable[[], CameraList]
#: The camera layers of the live images for the selection of camera A and of camera B. The call
#: opens no camera.
MakeLayers = Callable[[CameraSelection], Mapping[str, CameraLayer]]


class RealCameras:
    """The real sources of the page: the list of the cameras, and their layers.
    ``stream_focus``, ``backend``: ``--camera-stream-focus`` and the camera backend, for the
    layers as in the session (``real_cameras`` of ui/app.py)."""

    def __init__(self, stream_focus: str | None = None, backend: str | None = None) -> None:
        self._stream_focus = stream_focus
        self._backend = backend
        self._finder: DeviceFinder | None = None

    def devices(self) -> CameraList:
        """Runs in a thread. A new finder for each list: it asks the system again."""
        finder = DeviceFinder()
        found = list_cameras(finder)
        self._finder = finder  # the layers use it: PowerShell does not start again
        return found

    def layers(self, selection: CameraSelection) -> dict[str, CameraLayer]:
        from flopshot.cameras.backend import DEFAULT_BACKEND, make_layers

        locators = make_locators(selection, self._finder)
        # The live image is always in stream mode, with the format of a session in stream mode:
        # two cameras that the USB controller cannot serve together show it here already.
        return make_layers(
            {c: locators[c] for c in CAMERAS},
            "stream",
            backend=self._backend or DEFAULT_BACKEND,
            stream_focus=self._stream_focus,
        )


# ----- The live images (no Qt) ------------------------------------------------------------------


class LiveCamera:
    """The thread of one live image: it opens the camera, reads it in stream mode and closes
    it. All the calls of the layer are in this thread."""

    def __init__(self, camera: str, layer: CameraLayer, earlier: Sequence[LiveCamera]) -> None:
        self.camera = camera
        self._layer = layer
        self._earlier = list(earlier)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._frame: RawFrame | None = None
        self.error: str | None = None
        self._thread = threading.Thread(target=self._run, name=f"live-image-{camera}", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def request_stop(self) -> None:
        self._stop.set()

    @property
    def running(self) -> bool:
        return self._thread.is_alive()

    def join(self, timeout_s: float) -> bool:
        """Wait for the end of the thread. True if it ended: then the camera is closed."""
        self._thread.join(max(timeout_s, 0.0))
        return not self._thread.is_alive()

    def take(self) -> RawFrame | None:
        """The newest frame that the page did not take, or None."""
        with self._lock:
            frame, self._frame = self._frame, None
        return frame

    def _run(self) -> None:
        # An earlier thread can still have the device of this camera open.
        while any(t.running for t in self._earlier):
            if self._stop.wait(0.02):
                return
        self._earlier.clear()
        if self._stop.is_set():
            return
        try:
            self._layer.open()
            self._layer.set_mode("stream")
            while not self._stop.is_set():
                frame = self._layer.read(READ_S)
                if frame is not None:
                    with self._lock:
                        self._frame = frame
        except Exception as exc:
            log.warning("live image of camera %s: %s", self.camera.upper(), exc)
            self.error = str(exc) or type(exc).__name__
        finally:
            try:
                self._layer.close()  # sets the stream mode again if it is necessary
            except Exception as exc:
                log.exception("live image of camera %s: the close failed", self.camera.upper())
                self.error = f"the close failed: {exc}"


class LiveImages:
    """The live images of camera A and camera B: ``start`` replaces the earlier ones."""

    def __init__(self) -> None:
        self.current: dict[str, LiveCamera] = {}
        self._all: list[LiveCamera] = []

    def start(self, layers: Mapping[str, CameraLayer]) -> None:
        self.request_stop()
        self._all = earlier = [t for t in self._all if t.running]
        self.current = {c: LiveCamera(c, layer, earlier) for c, layer in layers.items()}
        self._all = [*earlier, *self.current.values()]
        for thread in self.current.values():
            thread.start()

    def request_stop(self) -> None:
        """Tell each thread to close its camera. Does not wait."""
        for thread in self._all:
            thread.request_stop()
        self.current = {}

    @property
    def running(self) -> bool:
        """A camera is possibly open."""
        return any(t.running for t in self._all)

    def wait(self, timeout_s: float) -> bool:
        """Wait until all the cameras are closed. False after ``timeout_s``."""
        deadline = time.monotonic() + timeout_s
        return all([t.join(deadline - time.monotonic()) for t in self._all])


# ----- The page ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class _CameraEntry:
    label: str
    identity: CameraIdentity | None
    enabled: bool = True


def _what(identity: CameraIdentity) -> str:
    return f"{'serial number' if identity.kind == 'usb-serial' else 'path'} {identity.value}"


def _identities(devices: Sequence[CameraDevice]) -> list[CameraIdentity | None]:
    """The identity of each device. Two devices with the same serial number get their paths:
    the serial number does not tell which one it is."""
    first = [camera_identity(identity_of(d)) for d in devices]
    count = Counter((i.kind, i.value.casefold()) for i in first if i is not None)
    return [
        camera_identity(replace(identity_of(d), serial=None))
        if i is not None and i.kind == "usb-serial" and count[i.kind, i.value.casefold()] > 1
        else i
        for d, i in zip(devices, first, strict=True)
    ]


def _list_text(result: CameraList) -> str:
    """The text of the status line for the list of the cameras, with its errors."""
    errors = "; ".join(result.errors)
    if result.failed:
        return f"{NO_LIST_TEXT} {errors}"
    count = len(result.devices)
    parts = [{0: "No camera found.", 1: "1 camera found."}.get(count, f"{count} cameras found.")]
    if not result.identities_known:
        parts.append(NOT_KNOWN_TEXT)
    if errors:
        parts.append(f"Error: {errors}")
    return " ".join(parts)


def _port_label(info: PortInfo) -> str:
    text = info.description.replace(f"({info.device})", "").strip()
    if text.casefold() in ("n/a", info.device.casefold()):
        text = ""
    return "  ".join(t for t in (info.device, text, f"({info.usb_id})" if info.usb_id else "") if t)


def _note_label(text: str = "", colour: str = style.MUTED) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {colour};")
    return label


def _wide_combo(name: str) -> QComboBox:
    """A list that does not make the dialog wider than the screen for a long path."""
    combo = QComboBox()
    combo.setAccessibleName(name)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(24)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return combo


def _button(text: str) -> QPushButton:
    button = QPushButton(text)
    button.setAutoDefault(False)  # Enter is always Connect
    return button


class ConnectionPage(QDialog):
    """The dialog. After ``exec``, ``connection`` has the selection, or None."""

    def __init__(
        self,
        stored: Connection | None = None,
        options: AppOptions | None = None,
        *,
        ports: ListPorts = list_ports,
        cameras: ListCameras | None = None,
        layers: MakeLayers | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if options is None:
            from flopshot.ui.app import AppOptions  # ui/app.py loads this module

            options = AppOptions()
        real = RealCameras(options.camera_stream_focus, options.camera_backend)
        self._no_cameras = options.no_cameras
        #: The cameras that a command option fixes: the text of the option ("": automatic).
        self._fixed = {
            c: text.strip()
            for c, text in (("a", options.camera_a), ("b", options.camera_b))
            if text is not None
        }
        self.fixed_notes: dict[str, QLabel] = {}  # "a", "b", "mode"
        self._fixed_mode = options.camera_mode if options.camera_mode_given else None
        self._list_ports = ports
        self._list_cameras = cameras or real.devices
        self._make_layers = layers or real.layers
        self.connection: Connection | None = None
        self._stored = stored
        #: The ports of the list; None: no port is selected.
        self._ports: list[PortInfo | None] = []
        self._found_ports: list[PortInfo] = []
        self._devices: list[CameraDevice] = []
        #: The selection of the page. For a fixed camera: the stored value, which stays stored.
        self._selected = {
            "a": stored.camera_a if stored else None,
            "b": stored.camera_b if stored else None,
        }
        self._identities_known = True  # False: the list has an error (``CameraList``)
        self._entries: dict[str, list[_CameraEntry]] = {}
        self._search = 0  # the number of the newest search: an older result is not used
        self.searching = False
        self._results: queue.Queue[tuple[int, CameraList | Exception]] = queue.Queue()
        self.live = LiveImages()
        self._closing: int | None = None  # the result of the dialog, while the cameras close
        self._closing_since = 0.0
        #: Ctrl+C in the console (``ask_connection``): ``_tick`` then closes the page.
        self.interrupted = threading.Event()

        self.setWindowTitle("FlopShot: connection")
        self.setMinimumWidth(860)
        self._build()
        self._select_stored()
        self._connect_signals()
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self.refresh_ports()
        self.refresh_cameras()

    # ------------------------------------------------------------------ the widgets

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        self.content = QWidget()
        content = QVBoxLayout(self.content)
        content.setContentsMargins(0, 0, 0, 0)
        content.addWidget(self._controller_box())
        content.addWidget(self._cameras_box())
        content.addWidget(self._mode_box())
        layout.addWidget(self.content)
        self.message = _note_label(colour=style.LEVEL_COLOURS["error"])
        self.message.setVisible(False)
        layout.addWidget(self.message)
        buttons = QHBoxLayout()
        buttons.addWidget(_note_label(SAFE_TEXT, style.TEXT), 1)
        self.close_button = _button("Close")
        self.connect_button = QPushButton("Connect")
        self.connect_button.setDefault(True)
        buttons.addWidget(self.close_button)
        buttons.addWidget(self.connect_button)
        layout.addLayout(buttons)

    def _controller_box(self) -> QGroupBox:
        box = QGroupBox("Controller")
        grid = QGridLayout(box)
        grid.setVerticalSpacing(4)
        self.serial_radio = QRadioButton("Serial port")
        self.sim_radio = QRadioButton("Simulator")
        self.tcp_radio = QRadioButton("TCP")
        self.port_combo = _wide_combo("Serial port")
        self.port_refresh = _button("Refresh")
        self.tcp_edit = QLineEdit()
        self.tcp_edit.setAccessibleName("TCP address")
        self.tcp_edit.setPlaceholderText("HOST:PORT, for example 127.0.0.1:5555")
        self.port_warning = _note_label(colour=style.WARNING)
        self.port_warning.setVisible(False)
        grid.addWidget(self.serial_radio, 0, 0)
        grid.addWidget(self.port_combo, 0, 1)
        grid.addWidget(self.port_refresh, 0, 2)
        grid.addWidget(self.port_warning, 1, 1, 1, 2)
        grid.addWidget(self.sim_radio, 2, 0)
        grid.addWidget(_note_label("not the firmware, test cameras"), 2, 1)
        grid.addWidget(self.tcp_radio, 3, 0)
        grid.addWidget(self.tcp_edit, 3, 1)
        grid.setColumnStretch(1, 1)
        return box

    def _cameras_box(self) -> QGroupBox:
        self.cameras_box = box = QGroupBox("Cameras")
        grid = QGridLayout(box)
        grid.setVerticalSpacing(4)
        self.camera_status = _note_label()
        self.camera_refresh = _button("Refresh")
        self.camera_combos = {c: _wide_combo(f"Camera {c.upper()}") for c in CAMERAS}
        for row, c in enumerate(CAMERAS):
            grid.addWidget(QLabel(f"Camera {c.upper()}"), row, 0)
            grid.addWidget(self.camera_combos[c], row, 1)
            if c in self._fixed:
                self.camera_combos[c].setEnabled(False)
                grid.addWidget(self._fixed_note(c), row, 2)
        grid.addWidget(self.camera_refresh, 0, 3)
        grid.addWidget(_note_label(AUTOMATIC_NOTE), 2, 1, 1, 3)
        images = QHBoxLayout()
        self.views = {c: ImageView(f"Camera {c.upper()}") for c in CAMERAS}
        self.exchange_button = _button("<-->\nExchange\nA and B")
        if self._fixed:  # the device of a fixed camera cannot go to the other camera
            self.exchange_button.setEnabled(False)
            self.exchange_button.setToolTip(NO_EXCHANGE_TEXT)
        for view in self.views.values():
            view.setFixedHeight(140)  # the page fits a 1366 x 768 screen
        images.addWidget(self.views["a"], 1)
        images.addWidget(self.exchange_button)
        images.addWidget(self.views["b"], 1)
        grid.addLayout(images, 3, 0, 1, 4)
        self.live_check = QCheckBox("Show the live images (opens the cameras)")
        below = QHBoxLayout()
        below.addWidget(self.live_check)
        below.addWidget(self.camera_status, 1)
        self.camera_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addLayout(below, 4, 0, 1, 4)
        grid.setColumnStretch(1, 1)
        return box

    def _fixed_note(self, name: str) -> QLabel:
        note = _note_label(FIXED_TEXT.format(option=f"--camera-{name}"), style.WARNING)
        note.setWordWrap(False)
        self.fixed_notes[name] = note
        return note

    def _mode_box(self) -> QGroupBox:
        self.mode_box = box = QGroupBox("Camera mode")
        layout = QGridLayout(box)
        layout.setVerticalSpacing(4)
        self.stream_radio = QRadioButton(STREAM_TEXT)
        self.trigger_radio = QRadioButton(TRIGGER_TEXT)
        layout.addWidget(self.stream_radio, 0, 0)
        layout.addWidget(self.trigger_radio, 1, 0)
        layout.setColumnStretch(0, 1)
        if self._fixed_mode is not None:
            self.stream_radio.setEnabled(False)
            self.trigger_radio.setEnabled(False)
            layout.addWidget(self._fixed_note("mode"), 0, 1)
        return box

    def _select_stored(self) -> None:
        stored = self._stored
        controller = stored.controller if stored else "serial"
        radios = {"serial": self.serial_radio, "sim": self.sim_radio, "tcp": self.tcp_radio}
        radios[controller].setChecked(True)
        self.tcp_edit.setText((stored.tcp or "") if stored else "")
        mode = self._fixed_mode or (stored.camera_mode if stored else "stream")
        (self.trigger_radio if mode == "trigger" else self.stream_radio).setChecked(True)
        if stored is not None and stored.port:
            self._ports = [PortInfo(stored.port, "", stored.port_usb_id)]
            self.port_combo.addItem(stored.port)
        for view in self.views.values():
            view.show_text(f"{view.title}: {LIVE_OFF_TEXT}")
        self._controller_changed()

    def _connect_signals(self) -> None:
        for radio in (self.serial_radio, self.sim_radio, self.tcp_radio):
            radio.toggled.connect(self._controller_changed)
        self.port_combo.currentIndexChanged.connect(self._show_port_warning)
        self.port_refresh.clicked.connect(self.refresh_ports)
        self.camera_refresh.clicked.connect(self.refresh_cameras)
        for c in CAMERAS:
            self.camera_combos[c].currentIndexChanged.connect(
                lambda index, camera=c: self._camera_selected(camera, index)
            )
        self.exchange_button.clicked.connect(self.exchange_cameras)
        self.live_check.toggled.connect(self._live_toggled)
        self.close_button.clicked.connect(self.reject)
        self.connect_button.clicked.connect(self._on_connect)

    # ------------------------------------------------------------------ the controller

    def controller(self) -> str:
        if self.sim_radio.isChecked():
            return "sim"
        return "tcp" if self.tcp_radio.isChecked() else "serial"

    def _controller_changed(self) -> None:
        controller = self.controller()
        self.port_combo.setEnabled(controller == "serial")
        self.port_refresh.setEnabled(controller == "serial")
        self.tcp_edit.setEnabled(controller == "tcp")
        real = controller != "sim"
        if not real:
            self.live_check.setChecked(False)  # the page closes the cameras
        self.cameras_box.setEnabled(real and not self._no_cameras)
        self.mode_box.setEnabled(real)  # the test cameras are always in trigger mode
        self._show_port_warning()

    def _port(self) -> PortInfo | None:
        index = self.port_combo.currentIndex()
        return self._ports[index] if 0 <= index < len(self._ports) else None

    def refresh_ports(self) -> None:
        """Read the list of the ports again. The selected port stays selected, also if it is
        not in the list."""
        selected = self._port()
        self._found_ports = list(self._list_ports())
        entries: list[tuple[str, PortInfo | None]] = [
            (_port_label(p), p) for p in self._found_ports
        ]
        index = 0
        if selected is None:
            entries.insert(0, (NO_PORT_TEXT, None))
        else:
            same = [
                i for i, p in enumerate(self._found_ports) if _same_port(p.device, selected.device)
            ]
            if same:
                index = same[0]
            else:
                entries.insert(0, (f"{selected.device} (not connected)", selected))
        self._ports = [port for _label, port in entries]
        self.port_combo.blockSignals(True)
        self.port_combo.clear()
        self.port_combo.addItems([label for label, _port in entries])
        self.port_combo.setCurrentIndex(index)
        self.port_combo.blockSignals(False)
        self._show_port_warning()

    def _show_port_warning(self) -> None:
        text = None
        port, stored = self._port(), self._stored
        if (
            self.controller() == "serial"
            and port is not None
            and stored is not None
            and stored.port
            and _same_port(port.device, stored.port)
        ):
            text = port_changed_text(replace(stored, controller="serial"), self._found_ports)
        self.port_warning.setText(text or "")
        self.port_warning.setVisible(text is not None)
        self._fit_height()

    # ------------------------------------------------------------------ the cameras

    def refresh_cameras(self) -> None:
        """Read the list of the cameras again, in a thread. Not with ``--no-cameras``."""
        if self._no_cameras:
            self.camera_status.setText(NO_CAMERAS_TEXT)
            self._fill_cameras()
            return
        self._search += 1
        self.searching = True
        self.camera_refresh.setEnabled(False)
        self.camera_status.setText("Searching for the cameras...")
        threading.Thread(
            target=self._search_cameras, args=(self._search,), name="camera-list", daemon=True
        ).start()
        self._fill_cameras()

    def _search_cameras(self, number: int) -> None:
        try:
            self._results.put((number, self._list_cameras()))
        except Exception as exc:
            log.exception("the list of the cameras")
            self._results.put((number, exc))

    def _cameras_found(self, result: CameraList | Exception) -> None:
        self.searching = False
        self.camera_refresh.setEnabled(True)
        if isinstance(result, Exception):
            self._devices = []
            self._identities_known = False
            text = f"{NO_LIST_TEXT} {result}"
        else:
            self._devices = result.devices
            self._identities_known = result.identities_known
            text = _list_text(result)
        self.camera_status.setText(textwrap.shorten(text, STATUS_CHARS, placeholder=" ..."))
        self.camera_status.setToolTip(text)  # all of a long text
        self._fill_cameras()
        self._fit_height()
        self._start_live()  # a camera that was not there before gets its live image

    def _fill_cameras(self) -> None:
        identities = _identities(self._devices)
        for c in CAMERAS:
            if c in self._fixed:
                self._show_entries(c, [_CameraEntry(self._fixed_label(self._fixed[c]), None)], 0)
                continue
            selected = self._selected[c]
            entries = [_CameraEntry(AUTOMATIC_TEXT, None)]
            index = 0
            for device, identity in zip(self._devices, identities, strict=True):
                if identity is None:
                    entries.append(_CameraEntry(camera_option(device).label, None, False))
                    continue
                entries.append(_CameraEntry(f"{device.name} ({_what(identity)})", identity))
                # The rule of the session (assignment.py): exactly one device agrees.
                if selected is not None and matches(device, selected.value):
                    index = len(entries) - 1 if index == 0 else -1
            if selected is not None and index <= 0:
                entries.append(_CameraEntry(f"{self._state()}{_what(selected)}", selected))
                index = len(entries) - 1
            self._selected[c] = entries[index].identity
            self._show_entries(c, entries, index)

    def _state(self) -> str:
        """The text before a selected camera that is not in the list."""
        if self._no_cameras:
            return ""  # the page did not look for it
        if self.searching:
            return "searching: "
        # Without the identities the page does not know if the camera is connected.
        return "not connected: " if self._identities_known else "not known if connected: "

    def _fixed_label(self, text: str) -> str:
        """The text for the camera that a command option selects."""
        if not text:
            return AUTOMATIC_TEXT
        found = [d for d in self._devices if matches(d, text)]
        if len(found) == 1:  # the rule of the session (assignment.py)
            return f"{found[0].name} ({text})"
        return f"{self._state()}{text}"

    def _show_entries(self, camera: str, entries: list[_CameraEntry], index: int) -> None:
        self._entries[camera] = entries
        combo = self.camera_combos[camera]
        combo.blockSignals(True)
        combo.clear()
        model = combo.model()
        assert isinstance(model, QStandardItemModel)
        for row, entry in enumerate(entries):
            combo.addItem(entry.label)
            combo.setItemData(row, entry.label, Qt.ItemDataRole.ToolTipRole)
            model.item(row).setEnabled(entry.enabled)
        combo.setCurrentIndex(index)
        combo.setToolTip(entries[index].label)
        combo.blockSignals(False)

    def _used_text(self, camera: str) -> str | None:
        """The selection text that the session will use: the option, else the selection."""
        identity = self._selected[camera]
        return self._fixed.get(camera, identity.value if identity else None) or None

    def _camera_selected(self, camera: str, index: int) -> None:
        if index < 0:
            return
        entry = self._entries[camera][index]
        self._selected[camera] = entry.identity
        self.camera_combos[camera].setToolTip(entry.label)
        self._show_message("")
        self._start_live()

    def exchange_cameras(self) -> None:
        """Camera A gets the device of camera B, and B the device of A. With "automatic" the
        exchange selects the devices that the sequence gives now. The button is off while a
        command option fixes a camera."""
        a, b = self._selected["a"], self._selected["b"]
        now = assign(self._devices, CameraSelection(a.value if a else None, b.value if b else None))
        by_device = dict(
            zip((id(d) for d in self._devices), _identities(self._devices), strict=True)
        )
        a = a or by_device.get(id(now["a"]))
        b = b or by_device.get(id(now["b"]))
        if a is None or b is None:
            self._show_message(
                "The exchange is not possible: camera A or camera B has no device with a serial "
                "number or a path."
            )
            return
        self._show_message("")
        self._selected = {"a": b, "b": a}
        self._fill_cameras()
        self._start_live()

    # ------------------------------------------------------------------ the live images

    def _live_toggled(self, on: bool) -> None:
        if on:
            self._start_live()
            return
        self.live.request_stop()
        for view in self.views.values():
            view.show_text(f"{view.title}: {LIVE_OFF_TEXT}")

    def _start_live(self) -> None:
        """Open the selected cameras, after the close of the cameras that are open now. Does
        nothing if the live images are off."""
        if not self.live_check.isChecked() or self._closing is not None:
            return
        self.live.request_stop()
        try:
            selection = CameraSelection(self._used_text("a"), self._used_text("b"))
            layers = self._make_layers(selection)
        except Exception as exc:
            log.exception("the camera layers of the live images")
            for view in self.views.values():
                self._show_view_text(view, str(exc))
            return
        for view in self.views.values():
            view.show_text(f"{view.title}: the camera opens...")
        self.live.start(layers)

    def _show_view_text(self, view: ImageView, text: str) -> None:
        """A text in place of the image. The tooltip has all of a long text."""
        short = textwrap.shorten(f"{view.title}: {text}", 200, placeholder=" ...")
        view.show_text(textwrap.fill(short, 44))
        view.setToolTip(text)

    def _show_frames(self) -> None:
        for c, camera in self.live.current.items():
            view = self.views[c]
            if camera.error is not None:
                if view.toolTip() != camera.error:
                    self._show_view_text(view, camera.error)
                continue
            frame = camera.take()
            if frame is not None:
                view.show_image(frame.payload, f"Camera {c.upper()}")

    def _tick(self) -> None:
        if self.interrupted.is_set() and self._closing != QDialog.DialogCode.Rejected:
            self.reject()  # as the button Close
            return
        while True:
            try:
                number, result = self._results.get_nowait()
            except queue.Empty:
                break
            if number == self._search and self._closing is None:
                self._cameras_found(result)
        if self._closing is not None:
            self._finish_close()
            return
        self._show_frames()

    # ------------------------------------------------------------------ the result

    def _fit_height(self) -> None:
        """Make the dialog higher if its texts need more lines. Qt does not do this for a text
        with a line break that depends on the width: the widgets would cover each other."""
        layout = self.layout()
        if layout is None or not self.isVisible():
            return
        for inner in (self.cameras_box.layout(), self.content.layout()):
            if inner is not None:
                inner.activate()  # else its height is that of the earlier text
        layout.activate()
        height = layout.totalHeightForWidth(self.width())
        if height > self.height():
            self.resize(self.width(), height)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt name)
        super().showEvent(event)
        self._fit_height()

    def _show_message(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))
        self._fit_height()

    def selected_connection(self) -> Connection:
        """The selection of the user. Raises ``ValueError`` with a text for the user."""
        from flopshot.ui.app import tcp_error  # ui/app.py loads this module

        controller = self.controller()
        tcp = self.tcp_edit.text().strip() or None
        if controller == "tcp" and tcp is not None:
            error = tcp_error(tcp)
            if error is not None:
                raise ValueError(error)
        port = self._port()
        if controller != "sim" and self._fixed and not self._no_cameras:
            self._check_fixed_cameras()
        a, b = self._selected["a"], self._selected["b"]
        if len(self._fixed) == 1 and a and b and same_camera(a.value, b.value, self._devices):
            # The user selected the stored device of the fixed camera for the other camera.
            # The user cannot see or change the stored value: it becomes "automatic".
            if "a" in self._fixed:
                a = None
            else:
                b = None
        elif controller == "sim" and a is not None and b is not None and a.same_device(b):
            # The user cannot change the cameras now, and the simulator does not use them.
            b = None
        return Connection(
            controller,
            port=port.device if port else None,
            port_usb_id=port.usb_id if port else None,
            tcp=tcp,
            camera_a=a,
            camera_b=b,
            camera_mode=self._selected_mode(),
        )

    def _check_fixed_cameras(self) -> None:
        """Raises ``ValueError`` if the session would get the same device two times."""
        if same_camera(self._used_text("a"), self._used_text("b"), self._devices):
            names = " and ".join(f"--camera-{c}" for c in self._fixed)
            raise ValueError(f"{SAME_CAMERA_TEXT} (from the command line: {names})")

    def _selected_mode(self) -> str:
        if self._fixed_mode is not None:  # the stored mode stays stored
            return self._stored.camera_mode if self._stored else "stream"
        return "trigger" if self.trigger_radio.isChecked() else "stream"

    def _on_connect(self) -> None:
        try:
            self.connection = self.selected_connection()
        except ValueError as exc:
            text = str(exc)
            self._show_message(text[:1].upper() + text[1:])
            return
        self.accept()

    def done(self, result: int) -> None:
        """Each close of the dialog comes here (Connect, Close, Esc, the close button of the
        window). The dialog closes only after the cameras are closed. If the user closes the
        window while Connect waits for the cameras, the result is None."""
        if self._closing is None:
            self._closing_since = time.monotonic()
            self.live.request_stop()
            self.content.setEnabled(False)
            self.close_button.setEnabled(False)
            self.connect_button.setEnabled(False)
        self._closing = result
        self._finish_close()

    def _finish_close(self) -> None:
        if self.live.running:
            slow = time.monotonic() - self._closing_since > SLOW_CLOSE_S
            self._show_message(SLOW_CLOSE_TEXT if slow else "The cameras close...")
            return
        assert self._closing is not None
        self._timer.stop()
        if self._closing != QDialog.DialogCode.Accepted:
            self.connection = None
        super().done(self._closing)

    def release_cameras(self, timeout_s: float = RELEASE_WAIT_S) -> bool:
        """Close the cameras and wait. For an end of the event loop without ``done`` (for
        example the end of the program). True if all the cameras are closed."""
        self._timer.stop()
        self.live.request_stop()
        closed = self.live.wait(timeout_s)
        if not closed:
            log.error("a camera of the live images did not close in %g s", timeout_s)
        return closed


def ask_connection(stored: Connection | None, options: AppOptions) -> Connection | None:
    """Show the page with the stored connection selected and with the fields that ``options``
    (the command line) fix. Returns the selection of the user, or None if the user closed the
    page. Ctrl+C in the console closes the page. All the cameras are closed at the return."""
    from flopshot.ui.app import restore_console_interrupt, set_console_interrupt

    page = ConnectionPage(stored, options)
    # The handler only sets the mark: the timer of the page does the work in a normal slot.
    old_handler = set_console_interrupt(page.interrupted.set)
    try:
        accepted = page.exec() == QDialog.DialogCode.Accepted
        # Ctrl+C in the last moment of the page also stops the start.
        return page.connection if accepted and not page.interrupted.is_set() else None
    finally:
        restore_console_interrupt(old_handler)
        page.release_cameras()
        page.deleteLater()
