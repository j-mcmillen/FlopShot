"""Settings window (design 10.2, issue #35).

A non-modal dialog with six tabs:

- Controller: the controller settings from ``get`` with their ranges (controller-link 7.3).
  Apply sends ``ChangeSetting`` for each value that the user changed. Each
  ``ControllerSettings`` from the core sets the editors to the controller values again.
- Cameras: exposure, gain and the other numeric controls of camera A and camera B. Apply
  sends ``SetCameraControls`` with the changed controls. A new read of the camera settings
  (each ``CameraStatus``) keeps an edit that was not sent (issue #366). The image format is
  read-only.
  The rotation of each camera (0 or 180 degrees, cameras/rotation.py) is stored in the
  preference store at once; it applies when the cameras open at the next session start.
- Session: the arm time (10 s to 600 s; the value of the core from ``ArmState.arm_time_s``),
  the tee watcher (on/off, watch flashes, still time; ``SetTeeWatch``, issues #53 and #54)
  and the data root (read-only).
- Strobe: the bench arm for the first-power procedure (design 9), with the warning. Only the
  "Yes" answer of the confirmation dialog sends ``BenchArm(seconds, confirmed=True)``. No key
  starts the bench arm: the answers have no mnemonic ("Yes", not "&Yes"), the default answer
  is "No", and the window checks the state again after the answer.
- OpenGolfSim (issue #61, only with the control of the main window): connect and disconnect
  the OpenGolfSim output, its host, port and switches, its status and the test shot
  (ui/opengolfsim_panel.py).
- Firmware (issue #195, only with the control of the main window): the firmware of the
  controller, the check of a firmware file and the update (ui/firmware_panel.py). While an
  update runs, the window does not close and the bench arm does not operate.

The window only sends commands to the core through the app proxy. It never sends link
commands. Esc in this window sends ``Stop()`` (the Stop rule of the main window) and does not
close it; the Close button closes the window. The window starts from the last ``ArmState`` of
the proxy (``arm_state``): the bench arm button stays disabled until an ``ArmState`` says
that the core can arm and the strobe is in IDLE.

A command that the proxy does not send (no session) gives "No session: not sent." The
window reads the controller settings again at the first ``ArmState`` after such a refusal
(the start of a session).
"""

from __future__ import annotations

import contextlib
import logging
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

import shiboken6
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from flopshot.cameras.opencv_layer import SETTABLE_CONTROLS
from flopshot.cameras.rotation import (
    ROTATIONS,
    load_rotation,
    rotations_differ_text,
    save_rotation,
)
from flopshot.core import commands as cmd
from flopshot.core.exposure import (
    exposure_us_from_log2,
    flash_sequence,
    format_us,
    is_log2_s_unit,
)
from flopshot.core.outputs import AppSetting
from flopshot.ui import firmware_view
from flopshot.ui import tee_settings as tee
from flopshot.ui.firmware_panel import FirmwareTab, FirmwareUpdateControl
from flopshot.ui.opengolfsim_panel import OpenGolfSimControl, OpenGolfSimTab
from flopshot.ui.preferences import save_arm_time
from flopshot.ui.status import can_be_armed
from flopshot.ui.stop_path import StopRoute, is_stop_key, send_stop, stop_route

if TYPE_CHECKING:
    from flopshot.core.outputs import ArmState, CameraStatus, Message

CAMERAS: tuple[str, ...] = ("a", "b")

# The arm time setting (design 9, contract SetArmTime).
ARM_TIME_MIN_S = 10
ARM_TIME_MAX_S = 600
ARM_TIME_DEFAULT_S = 300

# Bench arm limits: firmware README rule R5 (each arm 600 s maximum). The firmware default
# arm time (30 s) is the first value of the field.
BENCH_MIN_S = 1
BENCH_MAX_S = 600
BENCH_DEFAULT_S = 30
# After a bench arm is sent, the button stays disabled until the arm state changes, or for
# this time (the ack time-out of the core is 0.5 s).
BENCH_RESEND_BLOCK_MS = 3000

NOT_SENT_TEXT = "No session: not sent."

SAFETY_DOCUMENT = "docs/safety.md"
WARNING_TEXT = (
    "WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ THE SAFETY "
    f"DOCUMENT ({SAFETY_DOCUMENT}) BEFORE YOU OPERATE THE STROBE FROM THE APP."
)
# docs/safety.md section 2.
EYE_TEXT = (
    "DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER. Keep a distance of 100 mm or more "
    "between the emitters and the eyes of persons and animals."
)
BENCH_INFO_TEXT = (
    "Use the bench arm only for the first-power procedure. The bank voltage can be 15.8 V or "
    "less. The bench arm has no extension. Keep the eyes of persons and animals away from the "
    "emitters. Push Stop (or Esc) to disarm the strobe immediately."
)

# Camera controls that are not set through SetCameraControls but are shown as information.
CAMERA_INFO_FIELDS: tuple[tuple[str, str], ...] = (
    ("mode", "Mode"),
    ("format", "Format"),
    ("encoding", "Encoding"),
    ("pixels", "Pixels"),
    ("fps", "Frames per second"),
    ("exposure_unit", "Exposure unit"),
    ("exposure_auto", "Exposure automatic"),
    ("backend", "Backend"),
    ("controls_source", "Controls read from"),
    ("rotation", "Rotation of the open camera"),
    ("stream_focus", "Focus flag of the stream mode"),
)
ROTATION_TEXT = "Stored for this computer. It applies at the start of the next session."
NO_STORE_TEXT = "No preference store: the rotation cannot be changed here."
ROTATION_TOOLTIP = (
    "Turn the frames of this camera by 180 degrees if the camera is mounted upside down. "
    "The preview, the records and the analysis get the turned frames. Set the tee zones "
    "again after a change."
)
# The controls in this order first. Exposure and gain are always shown.
FIRST_CONTROLS: tuple[str, ...] = ("exposure", "gain")
# A control without a known range.
CONTROL_LIMIT = 1_000_000.0
RANGE_NOT_KNOWN = "range not known"
MIN_EXPOSURE_UNKNOWN_TEXT = "Minimum for the flash sequence: controller settings not known."

log = logging.getLogger(__name__)

INT_LIMIT = 2_147_483_647  # QSpinBox

_last_arm_time_s = ARM_TIME_DEFAULT_S


class SettingsEvents(Protocol):
    """The signals of the UI event hub (ui/bridge.py UiEvents) that this window uses.

    Each signal carries the core output object (Signal(object)).
    """

    controller_settings: Any  # ControllerSettings
    arm_state: Any  # ArmState
    camera_status: Any  # CameraStatus
    message: Any  # Message
    session_ended: Any  # SessionEnded


class SettingsProxy(Protocol):
    """The part of the app proxy (ui/bridge.py) that this window uses.

    The window also reads these attributes if the proxy has them: ``params`` and ``session``
    (CaptureApp, read only) for the data root display, ``arm_state`` (the last ``ArmState``)
    and ``now_ns`` (the app clock of ``ArmState.arm_end_ns``).
    """

    events: SettingsEvents

    def command(self, command: object) -> object: ...

    def camera_settings(self, camera: str) -> dict[str, Any]: ...


# ----- ranges (no Qt) -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Range:
    """The range of one setting: numbers from minimum to maximum, or a list of choices."""

    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[object, ...] | None = None
    is_float: bool = False

    def text(self) -> str:
        if self.choices is not None:
            return ", ".join(str(c) for c in self.choices)
        if self.minimum is None or self.maximum is None:
            return "range not known"
        return f"{_number_text(self.minimum)} to {_number_text(self.maximum)}"


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _number_text(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def parse_range(raw: object, value: object = None) -> Range | None:
    """The range of a setting from ControllerSettings.ranges.

    Controller-link 7.3 gives ``[minimum, maximum]`` for a number and the list of the
    permitted values for a choice. A dict with ``min``/``max`` (or ``minimum``/``maximum``)
    or ``choices``/``values`` is also accepted. Returns None if the range is not usable.
    """
    lo: object = None
    hi: object = None
    choices: object = None
    if isinstance(raw, Mapping):
        lo = raw.get("min", raw.get("minimum"))
        hi = raw.get("max", raw.get("maximum"))
        choices = raw.get("choices", raw.get("values"))
    elif isinstance(raw, list | tuple):
        if len(raw) == 2 and _is_number(raw[0]) and _is_number(raw[1]):
            lo, hi = raw
        elif raw:
            choices = raw
    if choices is not None:
        if isinstance(choices, list | tuple) and choices:
            return Range(choices=tuple(choices))
        return None
    if _is_number(lo) and _is_number(hi):
        assert isinstance(lo, int | float) and isinstance(hi, int | float)
        if lo > hi:
            return None
        is_float = any(isinstance(v, float) for v in (lo, hi, value))
        return Range(minimum=float(lo), maximum=float(hi), is_float=is_float)
    return None


# ----- editors --------------------------------------------------------------------------------


class SettingEditor:
    """One editor widget for one value: a spin box, a float spin box, a choice or a text."""

    def __init__(self, name: str, value: object, rng: Range | None, parent: QWidget) -> None:
        self.name = name
        self.range = rng
        self.kind: type = type(value) if value is not None else str
        self._setting = True  # no change reports while the widget is built
        self.baseline: object = None
        self.on_change: Callable[[SettingEditor], None] | None = None
        self.out_of_range = False
        self._choices: list[object] = []
        self.widget: QWidget
        if rng is not None and rng.choices is not None:
            combo = QComboBox(parent)
            self._choices = list(rng.choices)
            combo.addItems([str(c) for c in self._choices])
            combo.currentIndexChanged.connect(self._changed)
            self.widget = combo
        elif rng is not None and rng.is_float:
            spin = QDoubleSpinBox(parent)
            spin.setDecimals(3)
            assert rng.minimum is not None and rng.maximum is not None
            spin.setRange(rng.minimum, rng.maximum)
            spin.setSingleStep(_step(rng.minimum, rng.maximum))
            spin.valueChanged.connect(self._changed)
            self.widget = spin
        elif rng is not None:
            ispin = QSpinBox(parent)
            assert rng.minimum is not None and rng.maximum is not None
            ispin.setRange(max(-INT_LIMIT, int(rng.minimum)), min(INT_LIMIT, int(rng.maximum)))
            ispin.valueChanged.connect(self._changed)
            self.widget = ispin
        else:
            edit = QLineEdit(parent)
            edit.textEdited.connect(self._changed)
            self.widget = edit
        self.widget.setObjectName(f"setting_{name}")
        self.set_value(value)

    def _changed(self, *_args: object) -> None:
        if not self._setting and self.on_change is not None:
            self.on_change(self)

    def set_value(self, value: object) -> None:
        """Show the controller value. This value becomes the baseline (not changed)."""
        self._setting = True
        try:
            w = self.widget
            self.out_of_range = False
            if isinstance(w, QComboBox):
                index = self._choice_index(value)
                self.out_of_range = index < 0
                w.setCurrentIndex(max(index, 0))
            elif isinstance(w, QDoubleSpinBox | QSpinBox):
                number = float(value) if _is_number(value) else w.minimum()
                self.out_of_range = not (w.minimum() <= number <= w.maximum())
                if isinstance(w, QSpinBox):
                    w.setValue(round(number))
                else:
                    w.setValue(number)
            elif isinstance(w, QLineEdit):
                w.setText("" if value is None else str(value))
            if value is not None:
                self.kind = type(value)
            self.baseline = self.value()
        finally:
            self._setting = False

    def rebase(self, value: object) -> None:
        """A new controller value while the user has an edit that is not sent: the value
        becomes the baseline, and the editor keeps the edit of the user."""
        w = self.widget
        if isinstance(w, QComboBox):
            keep: object = w.currentIndex()
        elif isinstance(w, QDoubleSpinBox | QSpinBox):
            keep = w.value()
        else:
            assert isinstance(w, QLineEdit)
            keep = w.text()
        self.set_value(value)
        self._setting = True
        try:
            if isinstance(w, QComboBox):
                assert isinstance(keep, int)
                w.setCurrentIndex(keep)
            elif isinstance(w, QSpinBox):
                assert isinstance(keep, int)
                w.setValue(keep)
            elif isinstance(w, QDoubleSpinBox):
                assert isinstance(keep, float)
                w.setValue(keep)
            else:
                assert isinstance(w, QLineEdit) and isinstance(keep, str)
                w.setText(keep)
        finally:
            self._setting = False

    def _choice_index(self, value: object) -> int:
        for i, choice in enumerate(self._choices):
            if choice == value or str(choice) == str(value):
                return i
        return -1

    def value(self) -> object:
        """The value in the editor (int, float or the choice as the controller gave it).

        Raises ValueError if a text cannot be converted to the type of the controller value.
        """
        w = self.widget
        if isinstance(w, QComboBox):
            index = w.currentIndex()
            return self._choices[index] if 0 <= index < len(self._choices) else None
        if isinstance(w, QSpinBox):
            return int(w.value())
        if isinstance(w, QDoubleSpinBox):
            return round(float(w.value()), w.decimals())
        assert isinstance(w, QLineEdit)
        text = w.text().strip()
        if self.kind is int:
            return int(text)
        if self.kind is float:
            return float(text)
        return text

    def changed(self) -> bool:
        try:
            return self.value() != self.baseline
        except ValueError:
            return True


def _step(lo: float, hi: float) -> float:
    span = hi - lo
    if span <= 10:
        return 0.1
    if span <= 1000:
        return 0.5
    return 1.0


def _mark(label: QLabel, changed: bool) -> None:
    font = label.font()
    font.setBold(changed)
    label.setFont(font)


def _no_auto_default(widget: QWidget) -> None:
    """No button of the window reacts to Enter: only a click operates a button."""
    for button in widget.findChildren(QPushButton):
        button.setAutoDefault(False)
        button.setDefault(False)


# ----- tabs -----------------------------------------------------------------------------------


class ControllerTab(QWidget):
    def __init__(self, window: SettingsWindow) -> None:
        super().__init__(window)
        self.window_ = window
        self.editors: dict[str, SettingEditor] = {}
        self.labels: dict[str, QLabel] = {}
        self.range_labels: dict[str, QLabel] = {}
        self.ranges: dict[str, object] = {}
        # The names of the last Apply: the next ControllerSettings replaces these editors.
        self.sent_names: set[str] = set()

        self.status = QLabel("Waiting for the controller settings.", self)
        self.status.setWordWrap(True)
        self.grid_host = QWidget(self)
        self.grid = QGridLayout(self.grid_host)
        self.grid.addWidget(QLabel("<b>Setting</b>"), 0, 0)
        self.grid.addWidget(QLabel("<b>Value</b>"), 0, 1)
        self.grid.addWidget(QLabel("<b>Range</b>"), 0, 2)
        self.grid.setColumnStretch(3, 1)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.grid_host)

        self.read_button = QPushButton("Read again", self)
        self.read_button.clicked.connect(self.read)
        self.apply_button = QPushButton("Apply", self)
        self.apply_button.clicked.connect(self.apply)
        buttons = QHBoxLayout()
        buttons.addWidget(self.read_button)
        buttons.addStretch(1)
        buttons.addWidget(self.apply_button)

        layout = QVBoxLayout(self)
        layout.addWidget(scroll, 1)
        layout.addWidget(self.status)
        layout.addLayout(buttons)

    def read(self) -> bool:
        """Send ReadSettings. False if the proxy did not send it (no session)."""
        if not self.window_.send(cmd.ReadSettings()):
            self.status.setText(f"{NOT_SENT_TEXT} The window reads the settings at the start.")
            return False
        self.status.setText("Waiting for the controller settings.")
        return True

    def show_settings(
        self,
        values: Mapping[str, object],
        ranges: Mapping[str, object],
        app_settings: Mapping[str, AppSetting] | None = None,
    ) -> None:
        """Show the controller values. The app sets the ``app_settings`` itself for the session: the
        user can read them and the reason, but not change them. An edit that the user did not send
        stays (the value
        becomes its new baseline); the values of the last Apply come from the controller."""
        self.ranges = dict(ranges)
        sent, self.sent_names = self.sent_names, set()
        for name, value in values.items():
            editor = self.editors.get(name)
            rng = parse_range(ranges.get(name), value)
            if editor is None or editor.range != rng:
                self._add_row(name, value, rng)
            elif editor.changed() and name not in sent:
                editor.rebase(value)
            else:
                editor.set_value(value)
            own = (app_settings or {}).get(name)
            reason = "" if own is None else own.reason
            self.editors[name].widget.setEnabled(not reason)
            self.labels[name].setToolTip(reason)
            self.range_labels[name].setToolTip(reason)
            self._update_row(name)
            if reason:
                self.range_labels[name].setText("set by the app for the cameras in stream mode")

    def _add_row(self, name: str, value: object, rng: Range | None) -> None:
        old = self.editors.pop(name, None)
        if old is not None:
            row = self._row_of(name)
            self.grid.removeWidget(old.widget)
            old.widget.deleteLater()
        else:
            row = self.grid.rowCount()
            label = QLabel(name, self.grid_host)
            self.labels[name] = label
            self.range_labels[name] = QLabel("", self.grid_host)
            self.grid.addWidget(label, row, 0)
            self.grid.addWidget(self.range_labels[name], row, 2)
        editor = SettingEditor(name, value, rng, self.grid_host)
        editor.on_change = lambda e: self._update_row(e.name)
        self.editors[name] = editor
        self.grid.addWidget(editor.widget, row, 1)
        self.range_labels[name].setText(rng.text() if rng else "range not known")

    def _row_of(self, name: str) -> int:
        index = self.grid.indexOf(self.labels[name])
        row, _col, _rs, _cs = self.grid.getItemPosition(index)
        return row

    def _update_row(self, name: str) -> None:
        editor = self.editors[name]
        _mark(self.labels[name], editor.changed())
        rng = editor.range
        text = rng.text() if rng else "range not known"
        if editor.out_of_range:
            text += " (the controller value is outside the range)"
        self.range_labels[name].setText(text)

    def changes(self) -> dict[str, object]:
        """The changed values. Raises ValueError with a text for a value that is not valid."""
        out: dict[str, object] = {}
        for name, editor in self.editors.items():
            try:
                value = editor.value()
            except ValueError:
                raise ValueError(f"{name}: the value is not a {editor.kind.__name__}") from None
            if value != editor.baseline:
                out[name] = value
        return out

    def apply(self) -> None:
        try:
            changes = self.changes()
        except ValueError as exc:
            self.status.setText(f"Not sent: {exc}")
            return
        if not changes:
            self.status.setText("No value is changed.")
            return
        for name, value in changes.items():
            if not self.window_.send(cmd.ChangeSetting(name=name, value=value)):
                self.status.setText(NOT_SENT_TEXT)
                return
            self.sent_names.add(name)
        names = ", ".join(changes)
        self.status.setText(f"Sent: {names}. Waiting for the controller.")


class CameraBox(QGroupBox):
    """The controls and the image format of one camera."""

    def __init__(self, window: SettingsWindow, camera: str, parent: QWidget) -> None:
        super().__init__(f"Camera {camera.upper()}", parent)
        self.window_ = window
        self.camera = camera
        self.editors: dict[str, QDoubleSpinBox] = {}
        self.baselines: dict[str, float] = {}
        self.labels: dict[str, QLabel] = {}
        self.range_labels: dict[str, QLabel] = {}
        self.info: dict[str, QLabel] = {}
        self.not_read: set[str] = set()
        #: The controls and values of the last Apply: at the next refresh, a control whose
        #: field still has the sent value shows the read value (review A4 of #384).
        self.sent_values: dict[str, float] = {}
        #: The last known range of each control (a read without a range, for example while
        #: the camera is disconnected, does not change it): an edit is kept only while the
        #: range does not change (review A3 of #384, as ``ControllerTab``).
        self.read_ranges: dict[str, Range] = {}
        self._controller_settings: Mapping[str, object] | None = None
        self._has_camera_settings: bool = False
        self._exposure_base_range: tuple[float, float] = (-CONTROL_LIMIT, CONTROL_LIMIT)
        self._exposure_range_text: str = RANGE_NOT_KNOWN
        self._exposure_unit: object = None
        self._exposure_readback: float | None = None
        self._exposure_user_edited: bool = False

        self.form = QFormLayout()
        self.min_exposure_label = QLabel(MIN_EXPOSURE_UNKNOWN_TEXT, self)
        self.min_exposure_label.setObjectName(f"camera_{camera}_min_exposure")
        self.min_exposure_label.setWordWrap(True)
        self.info_form = QFormLayout()
        self.status = QLabel("", self)
        self.status.setWordWrap(True)
        # The rotation of the frames (cameras/rotation.py): a stored setting of the app. It
        # applies when the cameras open (the next session start), not to an open camera.
        self.rotation = QComboBox(self)
        self.rotation.setObjectName(f"camera_{camera}_rotation")
        for value in ROTATIONS:
            self.rotation.addItem(f"{value} degrees", value)
        self.rotation.setToolTip(ROTATION_TOOLTIP)
        store = window.store
        self.rotation.setCurrentIndex(ROTATIONS.index(load_rotation(store, camera)))
        self.rotation.setEnabled(store is not None)
        self.rotation.currentIndexChanged.connect(self._rotation_changed)
        rotation_row = QHBoxLayout()
        rotation_row.addWidget(self.rotation)
        rotation_note = QLabel(ROTATION_TEXT if store is not None else NO_STORE_TEXT, self)
        rotation_note.setWordWrap(True)
        rotation_row.addWidget(rotation_note, 1)
        self.read_button = QPushButton("Read again", self)
        self.read_button.clicked.connect(self.refresh)
        self.apply_button = QPushButton("Apply", self)
        self.apply_button.clicked.connect(self.apply)
        buttons = QHBoxLayout()
        buttons.addWidget(self.read_button)
        buttons.addStretch(1)
        buttons.addWidget(self.apply_button)
        layout = QVBoxLayout(self)
        layout.addLayout(self.form)
        layout.addWidget(self.min_exposure_label)
        layout.addWidget(QLabel("<b>Image</b>", self))
        rotation_form = QFormLayout()
        rotation_form.addRow("Rotation", rotation_row)
        layout.addLayout(rotation_form)
        layout.addLayout(self.info_form)
        layout.addStretch(1)
        layout.addWidget(self.status)
        layout.addLayout(buttons)

    def _rotation_changed(self, _index: int) -> None:
        """Store the rotation at once. It applies at the next start of a session."""
        value = int(self.rotation.currentData())
        try:
            save_rotation(self.window_.store, self.camera, value)
        except Exception as exc:
            self.status.setText(f"The rotation was not stored: {exc}")
            return
        self.status.setText(
            f"Rotation {value} degrees stored. It applies when the cameras open at the start of "
            "the next session."
        )

    def refresh(self) -> None:
        """Read camera_settings() and show the values. The read values become the baseline.
        An edit that the user did not send stays (issue #366, as ``ControllerTab``): its field
        keeps the value of the user, and the read value becomes its new baseline. A control of
        the last Apply whose field still has the sent value shows the read value; an edit made
        after the Apply stays (review A4 of #384). An edit is dropped when the range of its
        control changes (review A3 of #384)."""
        sent, self.sent_values = self.sent_values, {}
        kept = {
            name: spin.value()
            for name, spin in self.editors.items()
            if spin.value() != self.baselines.get(name) and sent.get(name) != spin.value()
        }
        try:
            settings = dict(self.window_.proxy.camera_settings(self.camera) or {})
        except Exception as exc:
            self.status.setText(f"The camera settings are not known: {exc}")
            settings = {}
        else:
            self.status.setText("" if settings else "The camera settings are not known.")
        self._has_camera_settings = bool(settings)
        self._exposure_unit = settings.get("exposure_unit")
        ranges = settings.get("ranges") if isinstance(settings.get("ranges"), Mapping) else {}
        # The device controls (DirectShow) are whole numbers (cameras/opencv_layer.py).
        integers = settings.get("controls_source") == "device"
        for name in control_names(settings):
            rng = parse_range((ranges or {}).get(name), control_value(settings, name))
            if rng is not None and self.read_ranges.get(name, rng) != rng:
                kept.pop(name, None)  # a new range: the edit of the user is dropped
        self._exposure_user_edited = "exposure" in kept
        for name in control_names(settings):
            value = control_value(settings, name)
            rng = parse_range((ranges or {}).get(name), value)
            if rng is not None:
                self.read_ranges[name] = rng
            spin = self.editors.get(name)
            if spin is None:
                spin = QDoubleSpinBox(self)
                spin.setObjectName(f"camera_{self.camera}_{name}")
                label = QLabel(name, self)
                range_label = QLabel("", self)
                self.labels[name] = label
                self.range_labels[name] = range_label
                self.editors[name] = spin
                row = QHBoxLayout()
                row.addWidget(spin)
                row.addWidget(range_label)
                row.addStretch(1)
                self.form.addRow(label, row)
                spin.valueChanged.connect(lambda _v, n=name: self._on_editor_changed(n))
            lo, hi = -CONTROL_LIMIT, CONTROL_LIMIT
            known = rng is not None and rng.minimum is not None and rng.maximum is not None
            if known:
                assert rng is not None and rng.minimum is not None and rng.maximum is not None
                lo, hi = rng.minimum, rng.maximum
            whole = integers or isinstance(value, int)
            finite = _is_number(value) and math.isfinite(float(value))
            spin.blockSignals(True)
            spin.setDecimals(0 if whole else 2)
            spin.setSingleStep(1.0 if whole else 0.1)
            spin.setRange(lo, hi)
            spin.setValue(float(value) if finite else max(lo, min(hi, 0.0)))
            read_value = spin.value()
            if name in kept:
                spin.setValue(kept[name])  # the edit of the user stays (in the new range)
            spin.blockSignals(False)
            range_text = rng.text() if rng is not None else RANGE_NOT_KNOWN
            self.range_labels[name].setText(range_text)
            spin.setToolTip(f"Range: {range_text}")
            if name == "exposure":
                self._exposure_base_range = (lo, hi)
                self._exposure_range_text = range_text
                self._exposure_readback = float(value) if finite else None
            self.baselines[name] = read_value
            if finite:
                self.not_read.discard(name)
            else:
                self.not_read.add(name)
            self._mark(name)
        self._apply_exposure_limit()
        for key, title in CAMERA_INFO_FIELDS:
            label = self.info.get(key)
            if label is None:
                label = QLabel("", self)
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                self.info[key] = label
                self.info_form.addRow(title, label)
            label.setText(_info_text(settings.get(key)))
        size = self.info.get("size")
        if size is None:
            size = QLabel("", self)
            self.info["size"] = size
            self.info_form.insertRow(0, "Size", size)
        width, height = settings.get("width"), settings.get("height")
        size.setText(f"{width} x {height}" if width and height else "not known")

    def set_controller_settings(self, values: Mapping[str, object] | None) -> None:
        """Update the minimum exposure required by the controller flash settings."""
        self._controller_settings = dict(values) if values is not None else None
        self._apply_exposure_limit()

    def _apply_exposure_limit(self) -> None:
        spin = self.editors.get("exposure")
        lo, hi = self._exposure_base_range
        seq = flash_sequence(self._controller_settings)
        if seq is None:
            self.min_exposure_label.setStyleSheet("")
            self.min_exposure_label.setText(MIN_EXPOSURE_UNKNOWN_TEXT)
            if spin is not None:
                self._set_exposure_range(spin, lo, hi, f"Range: {self._exposure_range_text}")
            return
        min_us_text = format_us(seq.min_exposure_us)
        target_us_text = format_us(exposure_us_from_log2(seq.min_log2))
        unit = self._exposure_unit
        if self._has_camera_settings and not is_log2_s_unit(unit):
            unit_text = repr(unit) if unit is not None else "missing"
            self.min_exposure_label.setStyleSheet("color: #b06000;")
            self.min_exposure_label.setText(
                f"Minimum for the flash sequence: {min_us_text} "
                f"(exposure unit {unit_text} is not log2 s; minimum not enforced here)."
            )
            if spin is not None:
                self._set_exposure_range(spin, lo, hi, f"Range: {self._exposure_range_text}")
            return
        if seq.min_log2 > hi:
            self.min_exposure_label.setStyleSheet("color: #b06000; font-weight: bold;")
            self.min_exposure_label.setText(
                f"Minimum for the flash sequence: {min_us_text} "
                f"(requires exposure >= {seq.min_log2}; camera maximum is {hi:g})."
            )
            if spin is not None:
                self._set_exposure_range(spin, lo, hi, f"Range: {self._exposure_range_text}")
            return
        effective_lo = max(lo, float(seq.min_log2))
        readback = self._exposure_readback
        if readback is not None and readback < effective_lo:
            self.min_exposure_label.setStyleSheet("color: #b06000;")
            self.min_exposure_label.setText(
                f"Camera reports exposure {_number_text(readback)} "
                f"(below minimum {_number_text(effective_lo)}). "
                f"Minimum for the flash sequence: {min_us_text} "
                f"(exposure >= {seq.min_log2}, at least {target_us_text})."
            )
        else:
            self.min_exposure_label.setStyleSheet("")
            self.min_exposure_label.setText(
                f"Minimum for the flash sequence: {min_us_text} "
                f"(exposure >= {seq.min_log2}, at least {target_us_text})."
            )
        if spin is not None:
            self._set_exposure_range(
                spin,
                effective_lo,
                hi,
                f"Range: {self._exposure_range_text}\n"
                f"Minimum for flash sequence: {seq.min_log2} ({min_us_text})",
            )

    def _on_editor_changed(self, name: str) -> None:
        if name == "exposure":
            self._exposure_user_edited = True
        self._mark(name)

    def _set_exposure_range(self, spin: QDoubleSpinBox, lo: float, hi: float, tooltip: str) -> None:
        spin.blockSignals(True)
        spin.setRange(lo, hi)
        if not self._exposure_user_edited:
            target = self._exposure_readback if self._exposure_readback is not None else 0.0
            spin.setValue(max(lo, min(hi, target)))
        spin.blockSignals(False)
        spin.setToolTip(tooltip)
        if not self._exposure_user_edited:
            self.baselines["exposure"] = spin.value()
        self._mark("exposure")

    def _mark(self, name: str) -> None:
        label = self.labels[name]
        changed = self.editors[name].value() != self.baselines.get(name)
        _mark(label, changed)
        label.setText(f"{name} (not read)" if name in self.not_read and not changed else name)

    def changes(self) -> dict[str, float]:
        return {
            name: float(spin.value())
            for name, spin in self.editors.items()
            if spin.value() != self.baselines.get(name)
        }

    def apply(self) -> None:
        controls = self.changes()
        if not controls:
            self.status.setText("No control is changed.")
            return
        if not self.window_.send(cmd.SetCameraControls(camera=self.camera, controls=controls)):
            self.status.setText(NOT_SENT_TEXT)
            return
        self.sent_values.update(controls)
        self.status.setText(f"Sent: {', '.join(controls)}. Waiting for the camera.")


def control_names(settings: Mapping[str, object]) -> list[str]:
    """Exposure and gain, then the other settable controls that have a number."""
    names = list(FIRST_CONTROLS)
    for name in SETTABLE_CONTROLS:
        if name not in names and _is_number(control_value(settings, name)):
            names.append(name)
    return names


def control_value(settings: Mapping[str, object], name: str) -> object:
    """The value of a control. The device names (DirectShow) are also accepted."""
    if name in settings:
        return settings[name]
    return settings.get(SETTABLE_CONTROLS.get(name, name))


def _info_text(value: object) -> str:
    if value is None:
        return "not known"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


class CamerasTab(QWidget):
    def __init__(self, window: SettingsWindow) -> None:
        super().__init__(window)
        self.boxes = {c: CameraBox(window, c, self) for c in CAMERAS}
        boxes = QHBoxLayout()
        for c in CAMERAS:
            boxes.addWidget(self.boxes[c], 1)
            self.boxes[c].rotation.currentIndexChanged.connect(self.check_rotations)
        # Review F6: a warning when the stored rotations of camera A and camera B differ.
        self.rotation_warning = QLabel("", self)
        self.rotation_warning.setObjectName("rotation_warning")
        self.rotation_warning.setWordWrap(True)
        self.rotation_warning.setStyleSheet("font-weight: bold; color: #b06000;")
        layout = QVBoxLayout(self)
        layout.addLayout(boxes, 1)
        layout.addWidget(self.rotation_warning)
        self.check_rotations()

    def check_rotations(self, _index: int = 0) -> None:
        a = int(self.boxes["a"].rotation.currentData())
        b = int(self.boxes["b"].rotation.currentData())
        self.rotation_warning.setText("" if a == b else rotations_differ_text(a, b))
        self.rotation_warning.setVisible(a != b)

    def set_controller_settings(self, values: Mapping[str, object] | None) -> None:
        for box in self.boxes.values():
            box.set_controller_settings(values)


TEE_FLASH_TEXT = (
    "Watch flashes: while the strobe is armed and no ball is ready, the strobe gives a short "
    "flash at each 2nd watch frame (10 flashes each second or fewer). Without them the "
    "cameras can see nothing through the 850 nm filter."
)
TEE_INFO_TEXT = (
    "The tee watcher finds the ball in the tee zone. The controller starts a shot only when "
    "the ball is in the zone and still for the still time. Set the zones in the setup "
    "preview. The tee watcher needs controller firmware 0.5.0 or later."
)


def tee_state_text(event: Any) -> str:
    """The tee watcher state of the core (``TeeEvent``) in words."""
    if event is None:
        return "Tee watcher of the session: not known."
    if not event.enabled:
        reason = f" {event.reason}" if event.reason else ""
        return f"Tee watcher of the session: not used.{reason}"
    if event.flash_ok is False:
        return f"Tee watcher of the session: problem. {event.reason}".rstrip()
    return "Tee watcher of the session: on."


TEE_REMEMBERED_ON_TEXT = (
    "The tee zones are from an earlier session. Check them in the setup preview and push "
    "Save tee zones. Then turn the tee watcher on. Nothing is sent."
)
TEE_REMEMBERED_KEPT_TEXT = (
    "Kept for the next Save of the tee zones in the setup preview. The tee watcher stays off."
)


class TeeWatchBox(QGroupBox):
    """The tee watcher settings of the session: on/off, watch flashes, still time. Apply
    sends ``SetTeeWatch`` with the zones of the base (ui/tee_settings.py).

    The box refuses "Tee watcher on" with zones of an earlier session (review finding m3):
    the user must check them in the setup preview. With such zones and the tee watcher off,
    Apply sends nothing (the core does not have these zones) and keeps the values for the next
    Save of the zones and for the next session. The box shows again the settings of the session
    when they change (the setup preview saved zones, or the core reports other settings)."""

    def __init__(self, window: SettingsWindow, parent: QWidget) -> None:
        super().__init__("Tee watcher", parent)
        self.window_ = window
        self.arm_state: Any = None
        self.enabled = QCheckBox("Tee watcher on", self)
        self.enabled.setObjectName("tee_enabled")
        self.lit = QCheckBox("Watch flashes", self)
        self.lit.setObjectName("tee_lit")
        self.lit.setToolTip(TEE_FLASH_TEXT)
        self.still = QDoubleSpinBox(self)
        self.still.setObjectName("tee_still")
        self.still.setDecimals(1)
        self.still.setSingleStep(0.1)
        self.still.setRange(tee.STILL_MIN_S, tee.STILL_MAX_S)
        self.still.setSuffix(" s")
        self.zones = QLabel("", self)
        self.zones.setObjectName("tee_zones")
        self.zones.setWordWrap(True)
        self.state = QLabel(tee_state_text(None), self)
        self.state.setObjectName("tee_state")
        self.state.setWordWrap(True)
        self.apply_button = QPushButton("Apply", self)
        self.apply_button.setObjectName("tee_apply")
        self.apply_button.clicked.connect(self.apply)
        self.status = QLabel("", self)
        self.status.setObjectName("tee_status")
        self.status.setWordWrap(True)
        flash_info = QLabel(TEE_FLASH_TEXT, self)
        flash_info.setWordWrap(True)
        info = QLabel(TEE_INFO_TEXT, self)
        info.setWordWrap(True)
        still_row = QHBoxLayout()
        still_row.addWidget(self.still)
        still_row.addWidget(
            QLabel(
                f"{tee.STILL_MIN_S:g} s to {tee.STILL_MAX_S:g} s (default "
                f"{tee.STILL_DEFAULT_S:g} s)",
                self,
            )
        )
        still_row.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.apply_button)
        form = QFormLayout(self)
        form.addRow("", info)
        form.addRow("", self.enabled)
        form.addRow("", self.lit)
        form.addRow("", flash_info)
        form.addRow("Still time", still_row)
        form.addRow("Tee zones", self.zones)
        form.addRow("", self.state)
        form.addRow("", self.status)
        form.addRow("", buttons)
        self._loaded: tuple[object, str, str] | None = None
        self.load()

    def load(self) -> None:
        """Set the editors to the base settings (this session, else the last session)."""
        base, source = tee.base_tee_watch(self.window_.proxy)
        unused = tee.unused_zones_text(self.window_.proxy)
        self._loaded = (base, source, unused)
        self.enabled.setChecked(base.enabled and source in ("session", "kept"))
        self.lit.setChecked(base.config.lit)
        self.still.setValue(base.config.still_s)
        text = tee.zones_text(base.config)
        if source == "remembered":
            text += " (Zones of an earlier session. They are not sent in this session yet.)"
        elif source == "kept" and base.config.zones:
            text += " (Kept from the last session: check the circle in the pictures.)"
        elif not base.config.zones:
            text = "No zones. Set them in the setup preview (menu Tools)."
        if base.config.zones and unused:
            text += f" {unused}"
        self.zones.setText(text)

    def apply(self) -> None:
        proxy = self.window_.proxy
        base, source = tee.base_tee_watch(proxy)
        enabled = self.enabled.isChecked()
        if enabled and not base.config.zones:
            self.status.setText("Set a tee zone in the setup preview first. Nothing is sent.")
            return
        if source == "remembered" and base.config.zones:
            if enabled:
                self.status.setText(TEE_REMEMBERED_ON_TEXT)
                return
            kept = tee.with_options(proxy, False, self.lit.isChecked(), self.still.value())
            proxy.remembered_tee_watch = kept
            self.status.setText(TEE_REMEMBERED_KEPT_TEXT)
            try:
                tee.save_remembered(self.window_.store, kept)  # the next session starts with it
            except Exception as exc:
                log.exception("the tee watcher settings were not stored")
                self.status.setText(f"{TEE_REMEMBERED_KEPT_TEXT} They were not stored: {exc}")
            self.load()
            return
        command = tee.with_options(
            self.window_.proxy, enabled, self.lit.isChecked(), self.still.value()
        )
        if not self.window_.send(command):
            self.status.setText(NOT_SENT_TEXT)
            return
        text = "Sent: tee watcher " + ("on." if command.enabled else "off.")
        if can_be_armed(self.arm_state):
            text += f" {tee.NEXT_ARM_TEXT}"
        self.status.setText(text)
        self.load()

    def on_arm_state(self, state: Any) -> None:
        self.arm_state = state

    def on_tee_event(self, event: Any) -> None:
        self.state.setText(tee_state_text(event))
        proxy = self.window_.proxy
        if (*tee.base_tee_watch(proxy), tee.unused_zones_text(proxy)) != self._loaded:
            self.load()  # the core reports other settings of the session (review m5)


class SessionTab(QWidget):
    def __init__(self, window: SettingsWindow) -> None:
        super().__init__(window)
        self.window_ = window
        self.arm_time = QSpinBox(self)
        self.arm_time.setObjectName("arm_time")
        self.arm_time.setRange(ARM_TIME_MIN_S, ARM_TIME_MAX_S)
        self.arm_time.setSuffix(" s")
        self.arm_time.setValue(_last_arm_time_s)
        self._core_arm_time_s: int | None = None
        self.core_arm_time = QLabel("Arm time of the session: not known.", self)
        self.core_arm_time.setObjectName("core_arm_time")
        self.arm_apply = QPushButton("Apply", self)
        self.arm_apply.clicked.connect(self.apply_arm_time)
        row = QHBoxLayout()
        row.addWidget(self.arm_time)
        row.addWidget(self.arm_apply)
        row.addStretch(1)
        self.data_root = QLineEdit(self)
        self.data_root.setReadOnly(True)
        self.session_folder = QLineEdit(self)
        self.session_folder.setReadOnly(True)
        self.status = QLabel("", self)
        self.status.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Arm time", row)
        form.addRow("", self.core_arm_time)
        form.addRow(
            "",
            QLabel(
                f"The strobe disarms at the end of the arm time ({ARM_TIME_MIN_S} s to "
                f"{ARM_TIME_MAX_S} s). While the strobe is armed, each key and each button of\n"
                "the main window other than Stop starts the arm time again (firmware 0.7.0 or "
                "later).\nWith older firmware, only R and the Ready button start it again. "
                "Only R and the Ready button start a normal arm.",
                self,
            ),
        )
        form.addRow("Data root", self.data_root)
        form.addRow("Session folder", self.session_folder)
        form.addRow("", QLabel("Edit the club list in the start-session window.", self))
        self.tee_box = TeeWatchBox(window, self)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.status)
        layout.addWidget(self.tee_box)
        layout.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        root, folder = data_root_texts(self.window_.proxy)
        self.data_root.setText(root)
        self.session_folder.setText(folder)

    def apply_arm_time(self) -> None:
        global _last_arm_time_s
        seconds = int(self.arm_time.value())
        if not ARM_TIME_MIN_S <= seconds <= ARM_TIME_MAX_S:  # the spin box prevents this
            self.status.setText(f"The arm time must be {ARM_TIME_MIN_S} s to {ARM_TIME_MAX_S} s.")
            return
        if not self.window_.send(cmd.SetArmTime(seconds=seconds)):
            self.status.setText(NOT_SENT_TEXT)
            return
        _last_arm_time_s = seconds
        self.status.setText(f"Arm time sent: {seconds} s.")
        try:
            save_arm_time(self.window_.store, seconds)  # for the next sessions (issue #555)
        except Exception as exc:
            log.exception("the arm time was not stored")
            self.status.setText(f"Arm time sent: {seconds} s. It was not stored: {exc}")

    def on_arm_state(self, state: ArmState) -> None:
        """Show the arm time of the core. The editor follows it unless the user changed it."""
        self.tee_box.on_arm_state(state)
        seconds = getattr(state, "arm_time_s", None)
        if not isinstance(seconds, int) or isinstance(seconds, bool):
            return
        edited = self._core_arm_time_s is not None and self.arm_time.value() != (
            self._core_arm_time_s
        )
        self._core_arm_time_s = seconds
        self.core_arm_time.setText(f"Arm time of the session: {seconds} s.")
        if not edited:
            self.arm_time.setValue(seconds)


def data_root_texts(proxy: object) -> tuple[str, str]:
    """The data root and the session folder, from the proxy's ``session`` or ``params``."""
    session = getattr(proxy, "session", None)
    folder = getattr(session, "folder", None)
    if folder is not None:
        return str(folder.parent), str(folder)
    params = getattr(proxy, "params", None)
    root = getattr(params, "data_root", None)
    if root is not None:
        return str(root), "no session"
    try:
        from flopshot.storage import default_data_root

        return f"{default_data_root()} (default)", "no session"
    except Exception:  # pragma: no cover - only if the storage package changes
        return "not known", "no session"


class StrobeTab(QWidget):
    """The bench arm (first-power procedure) and the Stop button."""

    def __init__(self, window: SettingsWindow, clock: Callable[[], int]) -> None:
        super().__init__(window)
        self.window_ = window
        self._clock = clock
        self.arm_state: ArmState | None = None

        warning = QLabel(WARNING_TEXT, self)
        warning.setObjectName("bench_warning")
        warning.setWordWrap(True)
        warning.setStyleSheet("color: #d00000; font-weight: bold; font-size: 14pt;")
        eyes = QLabel(EYE_TEXT, self)
        eyes.setObjectName("bench_eye_warning")
        eyes.setWordWrap(True)
        eyes.setStyleSheet("color: #d00000; font-weight: bold;")
        info = QLabel(BENCH_INFO_TEXT, self)
        info.setWordWrap(True)

        self.seconds = QSpinBox(self)
        self.seconds.setObjectName("bench_seconds")
        self.seconds.setSuffix(" s")
        self.set_limits(BENCH_MIN_S, BENCH_MAX_S)
        self.seconds.setValue(BENCH_DEFAULT_S)
        self.limits_label = QLabel("", self)
        self._show_limits()

        self.bench_button = QPushButton("Start the bench arm...", self)
        self.bench_button.setObjectName("bench_button")
        self.bench_button.setStyleSheet("color: #d00000; font-weight: bold;")
        # A click only: no shortcut, and no keyboard focus (Space cannot push it).
        self.bench_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.bench_button.clicked.connect(self.ask_bench_arm)
        self.bench_button.setEnabled(False)  # until an ArmState says IDLE and can arm
        self.stop_button = QPushButton("Stop (Esc)", self)
        self.stop_button.setObjectName("stop_button")
        self.stop_button.setStyleSheet("font-weight: bold;")
        self.stop_button.clicked.connect(window.stop)

        self.state_label = QLabel("Strobe state: not known.", self)
        self.state_label.setWordWrap(True)

        group = QGroupBox("Strobe: bench arm for the first-power procedure", self)
        form = QFormLayout()
        seconds_row = QHBoxLayout()
        seconds_row.addWidget(self.seconds)
        seconds_row.addWidget(self.limits_label)
        seconds_row.addStretch(1)
        form.addRow("Arm time", seconds_row)
        buttons = QHBoxLayout()
        buttons.addWidget(self.bench_button)
        buttons.addStretch(1)
        buttons.addWidget(self.stop_button)
        g = QVBoxLayout(group)
        g.addWidget(warning)
        g.addWidget(eyes)
        g.addWidget(info)
        g.addLayout(form)
        g.addWidget(self.state_label)
        g.addLayout(buttons)
        layout = QVBoxLayout(self)
        layout.addWidget(group)
        layout.addStretch(1)

        self.countdown = QTimer(self)
        self.countdown.setInterval(500)
        self.countdown.timeout.connect(self._show_state)
        # After a bench arm is sent: no second one until the arm state changes.
        self._sent_state: str | None = None
        self.resend_block = QTimer(self)
        self.resend_block.setSingleShot(True)
        self.resend_block.setInterval(BENCH_RESEND_BLOCK_MS)
        self.resend_block.timeout.connect(self._end_resend_block)

    def set_limits(self, lo: int, hi: int) -> None:
        self.seconds.setRange(lo, hi)

    def _show_limits(self) -> None:
        self.limits_label.setText(f"{self.seconds.minimum()} s to {self.seconds.maximum()} s")

    def confirm_box(self, seconds: int) -> QMessageBox:
        """The confirmation window: on the heap (a child of this tab), default answer "No",
        and the answers without a mnemonic, thus no key gives "Yes"."""
        box = QMessageBox(
            QMessageBox.Icon.Warning,
            "Confirm the bench arm",
            f"{WARNING_TEXT}\n\n{EYE_TEXT}\n\nThe strobe will be armed for {seconds} s in "
            "bench arm.\n\nAre the eyes of all persons and animals away from the emitters?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            self,
        )
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.setEscapeButton(QMessageBox.StandardButton.No)
        for button, text in (
            (QMessageBox.StandardButton.Yes, "Yes"),
            (QMessageBox.StandardButton.No, "No"),
        ):
            widget = box.button(button)
            if widget is not None:
                widget.setText(text)
        return box

    def ask_bench_arm(self) -> None:
        if not self.bench_button.isEnabled():
            return
        if self.window_.firmware_busy():
            self.window_.show_message("warning", firmware_view.BUSY_ARM_TEXT)
            return
        seconds = int(self.seconds.value())
        lo, hi = self.seconds.minimum(), self.seconds.maximum()
        if not lo <= seconds <= hi:  # the spin box prevents this
            return
        box = self.confirm_box(seconds)
        yes = run_confirm_box(box)
        # The window can be closed or deleted while the box was open (for example the end of
        # the session): then send nothing and touch nothing.
        if not shiboken6.isValid(self) or self.window_.closed:
            return
        if shiboken6.isValid(box):
            box.deleteLater()
        if not yes:
            self.window_.show_message("info", "The bench arm is cancelled. Nothing is sent.")
            return
        if not self.bench_button.isEnabled():  # the state changed while the box was open
            self.window_.show_message(
                "warning", "The arm state changed. The bench arm is cancelled. Nothing is sent."
            )
            return
        if self.window_.firmware_busy():  # an update started while the box was open
            self.window_.show_message("warning", firmware_view.BUSY_ARM_TEXT)
            return
        if not self.window_.send(cmd.BenchArm(seconds=seconds, confirmed=True)):
            self.window_.show_message("info", NOT_SENT_TEXT)
            return
        self.window_.show_message("info", f"Sent: bench arm for {seconds} s.")
        self._sent_state = self.arm_state.state if self.arm_state is not None else "idle"
        self.bench_button.setEnabled(False)
        self.resend_block.start()

    def _end_resend_block(self) -> None:
        self._sent_state = None
        self._show_state()

    def on_arm_state(self, state: ArmState) -> None:
        self.arm_state = state
        if self._sent_state is not None and state.state != self._sent_state:
            self._sent_state = None  # the arm state changed: the normal rule applies again
            self.resend_block.stop()
        self._show_state()

    def _show_state(self) -> None:
        state = self.arm_state
        if state is None:
            return
        name = state.state or ("armed" if state.armed else "idle")
        text = f"Strobe state: {name.upper()}."
        left = None
        if state.arm_end_ns is not None and name in ("armed", "bench"):
            left = max(0.0, (state.arm_end_ns - self._clock()) / 1e9)
            text += f" Disarms in {left:.0f} s."
        if not state.can_arm and state.reason:
            text += f" Cannot arm: {state.reason}"
        self.state_label.setText(text)
        armed = name in ("armed", "bench") or state.armed
        self.state_label.setStyleSheet("color: #d00000; font-weight: bold;" if armed else "")
        # The firmware accepts the bench arm only in IDLE; the core checks it again.
        enabled = bool(state.can_arm) and name == "idle" and not state.armed
        self.bench_button.setEnabled(enabled and self._sent_state is None)
        if left is not None and left > 0:
            if not self.countdown.isActive():
                self.countdown.start()
        else:
            self.countdown.stop()


def run_confirm_box(box: QMessageBox) -> bool:
    """Show the confirmation window and wait. True only for a click on "Yes" (Enter, Space
    and Esc give "No"). The tests replace this function."""
    box.exec()
    if not shiboken6.isValid(box):
        return False
    yes = box.button(QMessageBox.StandardButton.Yes)
    return yes is not None and box.clickedButton() is yes


# ----- window ---------------------------------------------------------------------------------


class SettingsWindow(QDialog):
    """The settings window. Use open_settings() to open it."""

    #: This window sends ``Stop()`` for Esc itself: the main window sends no second one.
    SENDS_STOP_ON_ESC = True

    def __init__(
        self,
        parent: QWidget | None,
        proxy: SettingsProxy,
        *,
        clock: Callable[[], int] | None = None,
        opengolfsim: OpenGolfSimControl | None = None,
        store: Any = None,
        firmware: FirmwareUpdateControl | None = None,
    ) -> None:
        super().__init__(parent)
        if clock is None:
            clock = getattr(proxy, "now_ns", None) or time.perf_counter_ns
        self.proxy = proxy
        #: The preference store (QSettings) for the rotation of the cameras: the argument,
        #: else the store of the parent (the main window), else None (no rotation control).
        self.store = store if store is not None else getattr(parent, "store", None)
        self._closed = False
        self._read_at_next_arm_state = False
        self.setWindowTitle("FlopShot: settings")
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(820, 640)

        self.tabs = QTabWidget(self)
        self.controller_tab = ControllerTab(self)
        self.cameras_tab = CamerasTab(self)
        self.session_tab = SessionTab(self)
        self.strobe_tab = StrobeTab(self, clock)
        self.tabs.addTab(self.controller_tab, "Controller")
        self.tabs.addTab(self.cameras_tab, "Cameras")
        self.tabs.addTab(self.session_tab, "Session")
        self.tabs.addTab(self.strobe_tab, "Strobe")
        #: The OpenGolfSim output (issue #61): with the control of the main window only.
        self.opengolfsim_tab: OpenGolfSimTab | None = None
        if opengolfsim is not None:
            self.opengolfsim_tab = OpenGolfSimTab(opengolfsim, self)
            self.tabs.addTab(self.opengolfsim_tab, "OpenGolfSim")
        #: The firmware update (issue #195): with the control of the main window only.
        self.firmware = firmware
        self.firmware_tab: FirmwareTab | None = None
        if firmware is not None:
            self.firmware_tab = FirmwareTab(firmware, self)
            self.tabs.addTab(self.firmware_tab, "Firmware")

        self.message_label = QLabel("", self)
        self.message_label.setObjectName("message_label")
        self.message_label.setWordWrap(True)
        self.close_button = QPushButton("Close", self)
        self.close_button.clicked.connect(self.close)
        bottom = QHBoxLayout()
        bottom.addWidget(self.message_label, 1)
        bottom.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs, 1)
        layout.addLayout(bottom)
        _no_auto_default(self)

        events = proxy.events
        self._connections: list[tuple[Any, Callable[..., None]]] = [
            (events.controller_settings, self.on_controller_settings),
            (events.arm_state, self.on_arm_state),
            (events.camera_status, self.on_camera_status),
            (events.message, self.on_message),
            (events.session_ended, self.on_session_ended),
        ]
        # Tee watcher (optional signals: a proxy without them has no tee watcher).
        for name, slot in (
            ("tee_event", self.session_tab.tee_box.on_tee_event),
            ("tee_watch_sent", self.on_tee_watch_sent),
        ):
            signal = getattr(events, name, None)
            if signal is not None:
                self._connections.append((signal, slot))
        for signal, slot in self._connections:
            signal.connect(slot)
        # Esc is Stop in each widget of this window (design 11, stop_path.py).
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        last_tee = getattr(proxy, "tee_event", None)
        if last_tee is not None:
            self.session_tab.tee_box.on_tee_event(last_tee)

        for box in self.cameras_tab.boxes.values():
            box.refresh()
        last = getattr(proxy, "arm_state", None)
        if last is not None:
            self.on_arm_state(last)
        self.controller_tab.read()

    # ----- commands -------------------------------------------------------------------------

    def send(self, command: object) -> bool:
        """Give a command to the proxy. False if the proxy did not send it (no session)."""
        sent = self.proxy.command(command) is not False
        if not sent:
            self.show_message("info", NOT_SENT_TEXT)
            self._read_at_next_arm_state = True
        return sent

    def stop(self) -> None:
        """Esc and the Stop button: only ``Stop()`` (stop_path.py). Never raises."""
        result = send_stop(self.proxy)
        self.show_message(result.level, result.text)

    # ----- events ---------------------------------------------------------------------------

    def on_controller_settings(self, event: Any) -> None:
        values = dict(getattr(event, "values", {}) or {})
        ranges = dict(getattr(event, "ranges", {}) or {})
        self.controller_tab.show_settings(values, ranges, getattr(event, "app_settings", None))
        self.cameras_tab.set_controller_settings(values)
        text = getattr(event, "text", "") or ""
        self.controller_tab.status.setText(text or "Values from the controller.")
        _no_auto_default(self)

    def on_arm_state(self, state: ArmState) -> None:
        self.strobe_tab.on_arm_state(state)
        self.session_tab.on_arm_state(state)
        if self._read_at_next_arm_state:
            # A session started after a command that was not sent: read the settings now.
            self._read_at_next_arm_state = False
            self.controller_tab.read()
            self.session_tab.refresh()
            self.session_tab.tee_box.load()
            for box in self.cameras_tab.boxes.values():
                box.refresh()

    def on_tee_watch_sent(self, _command: object) -> None:
        """A window (this one or the setup preview) sent ``SetTeeWatch``."""
        self.session_tab.tee_box.load()

    def on_camera_status(self, status: CameraStatus) -> None:
        box = self.cameras_tab.boxes.get(status.camera)
        if box is not None:
            box.refresh()
            if status.text:
                box.status.setText(status.text)

    def on_message(self, message: Message) -> None:
        source = f"{message.source}: " if message.source else ""
        self.show_message(message.level, f"{source}{message.text}")

    def on_session_ended(self, _event: object) -> None:
        self.close()

    def show_message(self, level: str, text: str) -> None:
        colour = {"error": "#d00000", "warning": "#b06000"}.get(level, "")
        self.message_label.setStyleSheet(f"color: {colour};" if colour else "")
        self.message_label.setText(text)

    # ----- keys and close -------------------------------------------------------------------

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        """Esc in this window sends ``Stop()`` (the one Stop path, stop_path.py), also when a
        widget of the window has the focus. It does not close this window."""
        if self._closed:
            return False
        route = stop_route(self, obj, event)
        if route is StopRoute.OWN:
            self.stop()
            return True  # no widget gets the key
        if route is StopRoute.DIALOG:
            self.stop()  # a dialog of this window (without a parent window): it gets the key
        return False

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        if is_stop_key(event):
            # The event filter sent Stop. Esc does not close this window (no reject).
            event.accept()
            return
        super().keyPressEvent(event)

    def firmware_busy(self) -> bool:
        """A firmware update runs (issue #195)."""
        return self.firmware is not None and self.firmware.busy

    def _refuse_close(self) -> bool:
        """True (and a message) if the window must stay open: a firmware update runs."""
        if not self.firmware_busy():
            return False
        self.show_message("warning", firmware_view.BUSY_CLOSE_TEXT)
        if self.firmware_tab is not None:
            self.tabs.setCurrentWidget(self.firmware_tab)
        return True

    def _disconnect(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.strobe_tab.countdown.stop()
        if self.opengolfsim_tab is not None:
            self.opengolfsim_tab.detach()
        if self.firmware_tab is not None:
            self.firmware_tab.detach()
        for signal, slot in self._connections:
            with contextlib.suppress(RuntimeError, TypeError):
                signal.disconnect(slot)
        self._connections.clear()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        _open_windows.discard(self)

    @property
    def closed(self) -> bool:
        return self._closed

    def done(self, result: int) -> None:
        if self._refuse_close():
            return
        self._disconnect()
        super().done(result)

    def closeEvent(self, event: Any) -> None:  # noqa: N802 (Qt name)
        if self._refuse_close():
            event.ignore()
            return
        self._disconnect()
        super().closeEvent(event)


_open_windows: set[SettingsWindow] = set()


def find_settings(parent: QWidget | None) -> SettingsWindow | None:
    candidates: list[SettingsWindow] = list(_open_windows)
    if parent is not None:
        candidates += parent.findChildren(SettingsWindow)
    for window in candidates:
        if not window.closed:
            return window
    return None


def open_settings(
    parent: QWidget | None,
    app_proxy: SettingsProxy,
    *,
    opengolfsim: OpenGolfSimControl | None = None,
    firmware: FirmwareUpdateControl | None = None,
    tab: str | None = None,
) -> SettingsWindow:
    """Open the settings window, or bring the open one to the front (one window only).
    ``opengolfsim`` and ``firmware``: the controls of the OpenGolfSim and Firmware tabs (the
    main window gives them). ``tab``: the title of the tab to show (for example
    "OpenGolfSim")."""
    window = find_settings(parent)
    if window is None:
        window = SettingsWindow(parent, app_proxy, opengolfsim=opengolfsim, firmware=firmware)
        if parent is None:
            _open_windows.add(window)
    if tab is not None:
        for index in range(window.tabs.count()):
            if window.tabs.tabText(index) == tab:
                window.tabs.setCurrentIndex(index)
    window.show()
    window.raise_()
    window.activateWindow()
    return window
