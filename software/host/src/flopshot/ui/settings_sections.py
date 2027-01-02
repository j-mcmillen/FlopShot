"""The parts of the page "Settings" that have values (design 10.2, issue #599).

Each part keeps its changes until the user pushes Apply of the page (``ui/settings_page.py``):

- ``ControllerValues``: the settings of the controller, from ``get`` with their ranges
  (controller-link 7.3). Apply sends one ``ChangeSetting`` for each changed value, in the order of
  the controller.
- ``CameraBox``: the controls of one camera (``SetCameraControls`` with the changed controls) and
  its rotation (``SetCameraRotation`` during a session; the preference store keeps it for the next
  one). The step page "Camera pictures" shows the same object: one value, one Apply rule.
- ``ArmTime``: ``SetArmTime``, and the preference store.
- ``OffsetLearningBox``: ``SetOffsetLearning``, the preference store and the learned distance.
- ``TeeWatchBox``: ``SetTeeWatch`` through ``tee_settings.apply_options``.
- ``ReferenceValues``: ``SetReferenceSettings``, and the preference store.

The switches of the OpenGolfSim output are in ``ui/opengolfsim_panel.py``.

The functions of each part: ``changes()`` (what is not applied, with the time when it takes
effect), ``apply()`` (sends what is possible now), ``discard()``, ``show_state()`` (the state of the
session changed) and the signal ``changed``. A value that the core has not answered yet is not in
``changes()``. If the core refuses it, the value is a change again, and its row shows the reason.
A part that waits for answers also has ``waiting()`` (how many) and ``give_up()`` (the page waited
long enough: the values are changes again).
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import replace
from typing import Any, Protocol

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from flopshot.cameras.opencv_layer import SETTABLE_CONTROLS
from flopshot.cameras.rotation import (
    ROTATIONS,
    load_rotation,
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
from flopshot.storage.reference import ReferenceSettings
from flopshot.ui import settings_catalog as cat
from flopshot.ui import style
from flopshot.ui import tee_settings as tee
from flopshot.ui.page_names import page_names
from flopshot.ui.preferences import (
    load_arm_time,
    load_learn_offset,
    save_arm_time,
    save_learn_offset,
)
from flopshot.ui.reference_settings import ReferenceSettingsForm
from flopshot.ui.rotation_notes import rotations_differ
from flopshot.ui.setting_editors import (
    RANGE_NOT_KNOWN,
    MoreBox,
    OnOff,
    Range,
    SettingEditor,
    SettingRow,
    is_number,
    number_text,
    parse_range,
    prepare_editor,
    range_text,
    set_bold,
    set_css,
    text_label,
    value_text,
)
from flopshot.ui.settings_catalog import (
    Applies,
    Change,
    SectionKey,
    SettingsState,
    When,
)

log = logging.getLogger(__name__)

CAMERAS: tuple[str, ...] = ("a", "b")

# The arm time setting (design 9, contract SetArmTime).
ARM_TIME_MIN_S = 10
ARM_TIME_MAX_S = 600
ARM_TIME_DEFAULT_S = 300

WAITS_TEXT = "Sent. The app waits for the answer."
BY_APP_TEXT = "The app sets this value for the tee watcher before each arm: read only."
STREAM_TEXT = "set by the app for the cameras in stream mode"
OUT_OF_RANGE_TEXT = "the controller value {value} is outside the range"
NOT_READ_BACK_TEXT = "The settings were not read after the change. Push Read again."
#: No answer to ``set``: the controller possibly has the value. The read that follows tells it.
NO_ANSWER_START = "no answer to 'set'"
NO_ANSWER_NOT_READ_TEXT = f"The controller did not answer. {NOT_READ_BACK_TEXT}"
OTHER_VALUE_TEXT = "Not changed. The controller did not answer, and it has another value."
#: The core did not answer ``SetCameraRotation`` in this time (s): the choice operates again. An
#: answer that comes later still counts.
ROTATION_LIMIT_S = 5.0
GIVE_UP_TEXT = "There was no answer in the time limit. Push Read again."
GIVE_UP_ARM_TIME_TEXT = "There was no answer in the time limit. Push Apply again."

# Camera values that are shown as information.
CAMERA_INFO_FIELDS: tuple[tuple[str, str], ...] = (
    ("size", "Size"),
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
ROTATION_INFO = "Default 0 degrees"
NO_STORE_TEXT = "No preference store: the rotation cannot be changed here."
ROTATION_HELP = (
    "Turn the frames of this camera by 180 degrees if the camera is mounted upside down. "
    "The pictures, the records and the analysis get the turned frames."
)
#: The parts of a ``CameraBox`` that the step page "Camera pictures" shows and applies.
ROTATION, EXPOSURE = "rotation", "exposure"
STEP_VALUES = frozenset({ROTATION, EXPOSURE})
# The controls in this order first. Exposure and gain are always shown.
FIRST_CONTROLS: tuple[str, ...] = ("exposure", "gain")
# A control without a known range.
CONTROL_LIMIT = 1_000_000.0
MIN_EXPOSURE_UNKNOWN_TEXT = "Minimum for the flash sequence: controller settings not known."

ARM_TIME_HELP = (
    "The strobe disarms at the end of the arm time. While the strobe is armed, each key and each "
    "button of the main window other than Stop starts the arm time again (firmware 0.7.0 or "
    "later). With older firmware, only R and the Ready button start it again. Only R and the "
    "Ready button start a normal arm."
)
CLUB_LIST_TEXT = "Edit the club list in the start-session window."
TEE_FLASH_TEXT = (
    "While the strobe is armed and no ball is ready, the strobe gives a short "
    "flash at each 2nd watch frame (10 flashes each second or fewer). Without them the "
    "cameras can see nothing through the 850 nm filter."
)


class Page(Protocol):
    """The part of the page that its parts use."""

    proxy: Any
    store: Any

    @property
    def state(self) -> SettingsState: ...

    def send(self, command: object) -> bool:
        """The user activity one time for each click, then the command. False: no session."""
        ...

    def report(self, level: str, text: str) -> None: ...

    def rotation_effects(self, camera: str, now: int, new: int) -> str:
        """What the change of a rotation makes necessary again, or an empty text."""
        ...


def gone_text(value: str) -> str:
    """The line at a row whose change does not fit any more."""
    return f"Your change ({value}) is removed: the range is different now. Enter the value again."


def change_note(old: str, when: When) -> str:
    """The line below a value that is not applied."""
    return f"Not applied. Now: {old}. {when.text}"


# ----- controller -----------------------------------------------------------------------------


_SETTING_MESSAGE = re.compile(r"^setting (\w+):? (.*)$", re.DOTALL)


class ControllerValues(QObject):
    """The settings of the controller. ``place(section, more, row)`` puts a row into a section."""

    changed = Signal()

    def __init__(
        self, page: Page, place: Callable[[SectionKey, bool, QWidget], None], parent: QObject
    ) -> None:
        super().__init__(parent)
        self.page = page
        self._place = place
        self.editors: dict[str, SettingEditor] = {}
        self.rows: dict[str, SettingRow] = {}
        self.app_settings: dict[str, AppSetting] = {}
        #: The names in the order of the controller: Apply sends them in this order.
        self.order: list[str] = []
        #: The values that the core got and did not answer.
        self.sent: dict[str, object] = {}
        #: The values that the controller possibly has: no answer to ``set``, or no read after it.
        #: The next read tells it.
        self.unknown: dict[str, object] = {}
        #: The rows whose red text stays while they have no change (a warning, a removed change).
        self.notes: set[str] = set()
        self._failed = ""  # the setting of the last error: its missing read is not a new problem

    # ---- the values of the controller

    def show_settings(
        self,
        values: Mapping[str, object],
        ranges: Mapping[str, object],
        app_settings: Mapping[str, AppSetting] | None = None,
        text: str = "",
    ) -> None:
        """The answer of ``get``. An edit that is not applied stays, and the value becomes its new
        baseline. ``text``: the answer to a ``set`` (it starts with the name of the setting if the
        controller took the value)."""
        self.app_settings = dict(app_settings or {})
        self.order = list(values)
        self._failed = ""
        answered = text.split(maxsplit=1)[0] if text.strip() else ""
        for name in [n for n in self.editors if n not in values]:
            self._remove(name)
        known = list(cat.CONTROLLER_TEXTS)
        for name in sorted(values, key=lambda n: known.index(n) if n in known else len(known)):
            value = values[name]
            rng = parse_range(ranges.get(name), value)
            editor = self.editors.get(name)
            if editor is None or editor.range != rng:
                self._add(name, value, rng)  # a new range: the edit is dropped
            elif name in self.sent:
                waits = self._waits(name)  # False: the user edited it after the click
                if name == answered or value == self.sent[name]:
                    del self.sent[name]
                    self.rows[name].set_problem("")
                    if waits:
                        editor.set_value(value)
                    else:
                        editor.rebase(value)
                else:
                    editor.rebase(value)
            elif editor.changed():
                editor.rebase(value)
            else:
                editor.set_value(value)
            if not self.editors[name].changed():
                if name not in self.notes:
                    self.rows[name].set_problem("")  # the controller has the value of the field
            elif name in self.unknown:
                self.rows[name].set_problem(OTHER_VALUE_TEXT)
            self.unknown.pop(name, None)
        if answered in self.rows and "Warning:" in text:  # the controller took the value
            self._note(answered, f"Applied. {text[text.index('Warning:') :].strip()}")
        self.show_state()

    def _note(self, name: str, text: str) -> None:
        self.notes.add(name)
        self.rows[name].set_problem(text)

    def _add(self, name: str, value: object, rng: Range | None) -> None:
        before = self.editors.get(name)
        removed = "" if before is None or self._waits(name) else before.text()
        if before is not None and not before.changed():
            removed = ""
        self.sent.pop(name, None)
        self.unknown.pop(name, None)
        words = cat.controller_text(name)
        editor = SettingEditor(name, value, rng, self._widget_parent(), words.labels)
        editor.on_change = self._edited
        old = self.rows.get(name)
        if old is not None:  # another range: the new editor takes the place of the old one
            old.editor_box.replaceWidget(self.editors[name].widget, editor.widget)
            self.editors[name].widget.deleteLater()
            self.notes.discard(name)
            old.set_problem("")  # it was about the old change
            if removed and removed != editor.text():
                self._note(name, gone_text(removed))
        else:
            self.rows[name] = SettingRow(
                words.title,
                [editor.widget],
                unit=cat.unit_of(name),
                help_text=words.help,
                code=name if words.title != name else "",
            )
            self._place(words.section, words.more, self.rows[name])
        self.editors[name] = editor

    def _widget_parent(self) -> QWidget:
        parent = self.parent()
        assert isinstance(parent, QWidget)
        return parent

    def _remove(self, name: str) -> None:
        """This controller does not have the setting (another firmware)."""
        self.sent.pop(name, None)
        self.unknown.pop(name, None)
        self.notes.discard(name)
        self.editors.pop(name)
        row = self.rows.pop(name)
        row.hide()
        row.setParent(None)
        row.deleteLater()

    def on_message(self, message: Any) -> None:
        """The core tells a refusal as a message "setting <name>: <reason>"."""
        if message.level == "warning" and "settings were not read after 'set'" in message.text:
            self._not_read_back()
            self.show_state()
            return
        found = _SETTING_MESSAGE.match(message.text)
        if message.level != "error" or found is None or found[1] not in self.sent:
            return
        name, reason = found[1], f"{found[2][:1].upper()}{found[2][1:]}"
        self._failed = name
        if found[2].startswith(NO_ANSWER_START):
            self._not_known(name, reason)
        else:
            self.sent.pop(name)
            same = reason.startswith("Not changed")
            self.rows[name].set_problem(reason if same else f"Not changed. {reason}")
        self.show_state()

    def _not_read_back(self) -> None:
        """No values after ``set``. The core does the changes one after the other, thus this is for
        the setting of the last error, else for the first one that waits."""
        name, self._failed = self._failed, ""
        if name in self.unknown:
            self.rows[name].set_problem(NO_ANSWER_NOT_READ_TEXT)
        elif not name and self.sent:
            self._not_known(next(iter(self.sent)), NOT_READ_BACK_TEXT)

    def _not_known(self, name: str, text: str) -> None:
        """The controller possibly has the value. It is a change until the next read tells it."""
        self.unknown[name] = self.sent.pop(name)
        if self.editors[name].changed():
            self.rows[name].set_problem(text)

    def waiting(self) -> int:
        return len(self.sent)

    def give_up(self) -> None:
        for name in list(self.sent):
            self._not_known(name, GIVE_UP_TEXT)
        self.show_state()

    def link_lost(self) -> None:
        """No answer comes any more: a value that waits is a change again."""
        self.sent.clear()

    def session_ended(self) -> None:
        """The values belong to the session. Only the changes that are not sent stay."""
        for name in [n for n in self.sent if self._waits(n)]:
            self.editors[name].set_value(self.editors[name].present)
        for name in self.unknown:
            self.rows[name].set_problem("")  # "Push Read again" is not possible any more
        self.sent.clear()
        self.unknown.clear()
        for name in [n for n, e in self.editors.items() if not e.changed()]:
            self._remove(name)
        self.show_state()

    # ---- the changes of the user

    def _edited(self, editor: SettingEditor) -> None:
        self.notes.discard(editor.name)
        self.unknown.pop(editor.name, None)
        self.rows[editor.name].set_problem("")
        self.show_state()

    def _waits(self, name: str) -> bool:
        """The core has this value and did not answer yet."""
        try:
            return name in self.sent and self.editors[name].value() == self.sent[name]
        except ValueError:
            return False

    def when(self, name: str) -> When:
        editor = self.editors[name]
        try:
            editor.value()
        except ValueError:
            kind = "whole number" if editor.kind is int else "number"
            return When(f"Not possible: the value is not a {kind}.", blocked=True)
        return cat.controller_when(cat.controller_applies(name, self.page.state), self.page.state)

    def changes(self) -> list[Change]:
        out = []
        for name in self.order_of_all():
            editor = self.editors[name]
            if editor.changed() and not self._waits(name):
                words = cat.controller_text(name)
                old = value_text(editor.present, words.labels)
                out.append(Change(words.section, words.title, old, editor.text(), self.when(name)))
        return out

    def order_of_all(self) -> list[str]:
        """The order of the controller, then a change that stayed from an earlier session."""
        first = [n for n in self.order if n in self.editors]
        return first + [n for n in self.editors if n not in first]

    def apply(self) -> bool:
        """One ``ChangeSetting`` for each change. False: not sent (no session): stop."""
        for name in self.order_of_all():
            editor = self.editors[name]
            if not editor.changed() or self._waits(name) or self.when(name).blocked:
                continue
            value = editor.value()
            self.rows[name].set_problem("")
            if not self.page.send(cmd.ChangeSetting(name=name, value=value)):  # type: ignore[arg-type]
                return False
            self.notes.discard(name)
            self.unknown.pop(name, None)
            self.sent.pop(name, None)  # the last place: the core answers in the order of the sends
            self.sent[name] = value
        self.show_state()
        return True

    def discard(self) -> None:
        for name, editor in self.editors.items():
            if editor.changed() and not self._waits(name):
                editor.set_value(editor.present)
            self.rows[name].set_problem("")
        self.unknown.clear()
        self.notes.clear()
        self.show_state()

    def show_state(self) -> None:
        for name, editor in self.editors.items():
            self._show_row(name, editor)
        self.changed.emit()

    def _show_row(self, name: str, editor: SettingEditor) -> None:
        words, row = cat.controller_text(name), self.rows[name]
        own = self.app_settings.get(name)
        by_app = words.applies is Applies.BY_APP
        editor.widget.setEnabled(own is None and not by_app)
        if own is not None:
            row.set_info(f"{value_text(own.value)}: {STREAM_TEXT}. {own.reason}")
        elif by_app:
            row.set_info(BY_APP_TEXT)
        else:
            row.set_info(self._range_info(name, editor))
        if self._waits(name):
            row.set_change(True, WAITS_TEXT)
        elif editor.changed() and name in self.unknown:
            row.set_change(True)  # one text: the red one tells that the value is not known
        elif editor.changed():
            when = self.when(name)
            old = value_text(editor.present, words.labels)
            row.set_change(True, change_note(old, when), blocked=when.blocked)
        else:
            row.set_change(False)

    def _range_info(self, name: str, editor: SettingEditor) -> str:
        words, rng = cat.controller_text(name), editor.range
        default = cat.default_of(name)
        shown = None if default is None else value_text(default, words.labels)
        if editor.labels and isinstance(editor.widget, QComboBox):
            text = "" if shown is None else f"Default {shown}"
        else:
            text = range_text(rng.text() if rng else RANGE_NOT_KNOWN, shown, cat.unit_of(name))
        if editor.out_of_range:
            text += f" ({OUT_OF_RANGE_TEXT.format(value=value_text(editor.present))})"
        return text


# ----- cameras --------------------------------------------------------------------------------


class CameraBox(QGroupBox):
    """The controls, the rotation and the image format of one camera."""

    changed = Signal()

    def __init__(self, page: Page, camera: str, parent: QWidget | None = None) -> None:
        super().__init__(f"Camera {camera.upper()}", parent)
        self.page = page
        self.camera = camera
        self.editors: dict[str, QDoubleSpinBox] = {}
        self.rows: dict[str, SettingRow] = {}
        self.baselines: dict[str, float] = {}
        self.info: dict[str, QLabel] = {}
        self.not_read: set[str] = set()
        self.connected = True
        #: The controls and values of the last Apply: at the next refresh, a control whose
        #: field still has the sent value shows the read value (review A4 of #384).
        self.sent_values: dict[str, float] = {}
        #: The controls that the core keeps until the camera connects, and the value of the camera
        #: before them ("" if it is not known).
        self.kept_values: dict[str, float] = {}
        self.values_before: dict[str, str] = {}
        #: The controls without an answer in the time limit.
        self.no_answer: set[str] = set()
        #: The last known range of each control (a read without a range, for example while
        #: the camera is disconnected, does not change it): an edit is kept only while the
        #: range does not change (review A3 of #384).
        self.read_ranges: dict[str, Range] = {}
        self._controller_settings: Mapping[str, object] | None = None
        self._has_camera_settings = False
        self._exposure_base_range = (-CONTROL_LIMIT, CONTROL_LIMIT)
        self._exposure_unit: object = None
        self._exposure_readback: float | None = None
        self._exposure_user_edited = False

        self.min_exposure_label = text_label(
            MIN_EXPOSURE_UNKNOWN_TEXT, name=f"camera_{camera}_min_exposure"
        )
        self.status = text_label(name=f"camera_{camera}_status")
        # The rotation of the frames (cameras/rotation.py). During a session: the rotation of the
        # open camera, and a change goes to the core. The store has the value for the next start.
        self.rotation = QComboBox()
        self.rotation.setObjectName(f"camera_{camera}_rotation")
        for value in ROTATIONS:
            self.rotation.addItem(f"{value} degrees", value)
        prepare_editor(self.rotation)
        self.rotation.setCurrentIndex(ROTATIONS.index(load_rotation(page.store, camera)))
        self.rotation.setEnabled(page.store is not None)
        self.stored_rotation = int(self.rotation.currentData())
        #: The rotation that the camera of this session uses, or None (no session, not known).
        self.open_rotation: int | None = None
        #: The rotation of the last Apply that the core did not answer yet.
        #: Until the answer or ``ROTATION_LIMIT_S`` the choice is locked: the answer would replace
        #: an edit of that time.
        self.sent_rotation: int | None = None
        self.rotation_limit = QTimer(self)
        self.rotation_limit.setSingleShot(True)
        self.rotation_limit.setInterval(round(ROTATION_LIMIT_S * 1000))
        self.rotation_limit.timeout.connect(self._give_up_rotation)
        self.rotation.currentIndexChanged.connect(self._rotation_edited)
        self.rotation_row = SettingRow(
            "Rotation",
            [self.rotation],
            info=ROTATION_INFO if page.store is not None else NO_STORE_TEXT,
            help_text=ROTATION_HELP,
        )
        self.controls = QVBoxLayout()
        self.controls.setSpacing(4)
        self.more = MoreBox(f"More of camera {camera.upper()}")
        self.info_box = QWidget()
        self.info_form = QFormLayout(self.info_box)
        self.info_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for key, title in CAMERA_INFO_FIELDS:
            label = text_label()
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.info[key] = label
            self.info_form.addRow(title, label)
        layout = QVBoxLayout(self)
        layout.setSpacing(4)
        layout.addLayout(self.controls)
        layout.addWidget(self.min_exposure_label)
        layout.addWidget(self.rotation_row)
        layout.addWidget(self.status)
        layout.addWidget(self.more)
        self.more.add(self.info_box)
        self.refresh()

    # ---- the values of the camera

    def refresh(self) -> None:
        """Read camera_settings() and show the values. The read values become the baseline.
        An edit that is not applied stays (issue #366): its field keeps the value of the user, and
        the read value becomes its new baseline. A control of the last Apply whose field still has
        the sent value shows the read value; an edit made after the Apply stays (review A4 of
        #384). An edit is dropped when the range of its control changes (review A3 of #384)."""
        sent, self.sent_values = self.sent_values, {}
        if self.connected:
            self.kept_values.clear()  # the camera gets them now
        else:
            for name in sent:
                if name not in self.kept_values:
                    known = name not in self.not_read
                    self.values_before[name] = self._old_text(name) if known else ""
            self.kept_values.update(sent)
        kept = {
            name: spin.value()
            for name, spin in self.editors.items()
            if spin.value() != self.baselines.get(name) and sent.get(name) != spin.value()
        }
        try:
            settings = dict(self.page.proxy.camera_settings(self.camera) or {})
        except Exception as exc:
            self.status.setText(f"The camera settings are not known: {exc}")
            settings = {}
        else:
            self.status.setText("" if settings else "The camera settings are not known.")
        self._take_rotation(settings.get("rotation"))
        self._has_camera_settings = bool(settings)
        self._exposure_unit = settings.get("exposure_unit")
        ranges = settings.get("ranges") if isinstance(settings.get("ranges"), Mapping) else {}
        removed: dict[str, str] = {}
        # The device controls (DirectShow) are whole numbers (cameras/opencv_layer.py).
        integers = settings.get("controls_source") == "device"
        for name in control_names(settings):
            rng = parse_range((ranges or {}).get(name), control_value(settings, name))
            if rng is not None and self.read_ranges.get(name, rng) != rng:
                old = kept.pop(name, None)  # a new range: the edit of the user is dropped
                if old is not None:
                    removed[name] = self._value_text(name, old)
        self._exposure_user_edited = "exposure" in kept
        for name in control_names(settings):
            value = control_value(settings, name)
            rng = parse_range((ranges or {}).get(name), value)
            if rng is not None:
                self.read_ranges[name] = rng
            spin = self.editors.get(name) or self._add(name)
            lo, hi = -CONTROL_LIMIT, CONTROL_LIMIT
            if rng is not None and rng.minimum is not None and rng.maximum is not None:
                lo, hi = rng.minimum, rng.maximum
            whole = integers or isinstance(value, int)
            finite = is_number(value) and math.isfinite(float(value))  # type: ignore[arg-type]
            spin.blockSignals(True)
            spin.setDecimals(0 if whole else 2)
            spin.setSingleStep(1.0 if whole else 0.1)
            spin.setRange(lo, hi)
            spin.setValue(float(value) if finite else max(lo, min(hi, 0.0)))  # type: ignore[arg-type]
            if name in self.kept_values:  # the value that the core keeps is the value in use
                spin.setValue(self.kept_values[name])
                value, finite = self.kept_values[name], True
            read_value = spin.value()
            if name in kept:
                spin.setValue(kept[name])  # the edit of the user stays (in the new range)
            spin.blockSignals(False)
            shown = rng.text() if rng is not None else RANGE_NOT_KNOWN
            self.rows[name].set_info(range_text(shown, None))
            if name == "exposure":
                self._exposure_base_range = (lo, hi)
                self._exposure_readback = float(value) if finite else None  # type: ignore[arg-type]
            self.baselines[name] = read_value
            if finite:
                self.not_read.discard(name)
            else:
                self.not_read.add(name)
            answered = name in self.no_answer and spin.value() == read_value
            if answered or (name in sent and name not in kept):
                self.no_answer.discard(name)
                self.rows[name].set_problem("")
            if name in removed:
                self.rows[name].set_problem(gone_text(removed[name]))
        self._apply_exposure_limit()
        width, height = settings.get("width"), settings.get("height")
        settings["size"] = f"{width} x {height}" if width and height else None
        for key, label in self.info.items():
            label.setText(_info_text(settings.get(key)))
        self.show_state()

    def rotation_in_use(self) -> int:
        """The value that a change starts from: the rotation of the open camera, else the stored
        one."""
        return self.stored_rotation if self.open_rotation is None else self.open_rotation

    def _take_rotation(self, value: object) -> None:
        """The rotation that the camera reports, or None. An edit of the user stays."""
        running = self.page.state.running
        known = running and isinstance(value, int) and value in ROTATIONS
        self._set_rotations(value if known else None, load_rotation(self.page.store, self.camera))  # type: ignore[arg-type]

    def _set_rotations(self, in_use: int | None, stored: int) -> None:
        edited = self.selected_rotation() != self.rotation_in_use()
        self.open_rotation, self.stored_rotation = in_use, stored
        if not edited:
            self._select_rotation(self.rotation_in_use())

    def _select_rotation(self, value: int) -> None:
        self.rotation.blockSignals(True)
        self.rotation.setCurrentIndex(ROTATIONS.index(value))
        self.rotation.blockSignals(False)

    def on_rotation_changed(self, event: Any) -> None:
        """The answer of the core to ``SetCameraRotation``. An answer after the time limit of the
        page counts too: the camera turned."""
        rotation = event.rotation
        waited = self.sent_rotation == rotation
        if waited:
            self.sent_rotation = None
        if event.ok and rotation in ROTATIONS:
            self._set_rotations(rotation, self.stored_rotation)
            self._store_rotation(rotation)
        elif not event.ok and self.selected_rotation() == rotation != self.rotation_in_use():
            self.rotation_row.set_problem(f"Not changed. {event.reason}")
        self.show_state()

    def _store_rotation(self, rotation: int) -> bool:
        try:
            save_rotation(self.page.store, self.camera, rotation)
        except Exception as exc:
            log.exception("the rotation was not stored")
            self.rotation_row.set_problem(f"The rotation was not stored: {exc}")
            return False
        self.stored_rotation = rotation
        self.rotation_row.set_problem("")
        return True

    def _add(self, name: str) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setObjectName(f"camera_{self.camera}_{name}")
        prepare_editor(spin)
        words = cat.camera_text(name)
        row = SettingRow(words.title, [spin], help_text=words.help, code=name)
        self.editors[name], self.rows[name] = spin, row
        if words.more:
            self.more.add(row)
        else:
            self.controls.addWidget(row)
        spin.valueChanged.connect(lambda _v, n=name: self._edited(n))
        return spin

    def on_status(self, status: Any) -> None:
        self.connected = bool(status.connected)
        self.refresh()
        if status.text:
            self.status.setText(status.text)

    def on_message(self, message: Any) -> None:
        """An error of this camera while the app waits for an answer: the controls stay changes."""
        if message.level != "error" or message.source != f"camera_{self.camera}":
            return
        sent, self.sent_values = self.sent_values, {}
        for name in sent:
            self.rows[name].set_problem(f"Not changed. {message.text}")
        self.show_state()

    def waiting(self) -> int:
        return len(self.sent_values) + (self.sent_rotation is not None)

    def give_up(self) -> None:
        sent, self.sent_values = self.sent_values, {}
        for name in sent:
            self.no_answer.add(name)
            self.rows[name].set_problem(GIVE_UP_TEXT)
        self._give_up_rotation()

    def _give_up_rotation(self) -> None:
        if self.sent_rotation is not None:
            self.sent_rotation = None
            self.rotation_row.set_problem(GIVE_UP_ARM_TIME_TEXT)
        self.show_state()

    def session_ended(self) -> None:
        self.kept_values.clear()  # the core kept them only for the session
        self.sent_values.clear()
        self.sent_rotation = None
        self.refresh()

    def set_controller_settings(self, values: Mapping[str, object] | None) -> None:
        """Update the minimum exposure required by the controller flash settings."""
        self._controller_settings = dict(values) if values is not None else None
        self._apply_exposure_limit()
        self.show_state()

    def _apply_exposure_limit(self) -> None:
        text, colour, minimum = self._exposure_limit()
        set_css(self.min_exposure_label, f"color: {colour};" if colour else "")
        self.min_exposure_label.setText(text)
        spin = self.editors.get("exposure")
        if spin is None:
            return
        lo, hi = self._exposure_base_range
        spin.blockSignals(True)
        spin.setRange(lo if minimum is None else minimum, hi)
        if not self._exposure_user_edited:
            target = self._exposure_readback if self._exposure_readback is not None else 0.0
            spin.setValue(max(spin.minimum(), min(hi, target)))
            self.baselines["exposure"] = spin.value()
        spin.blockSignals(False)

    def _exposure_limit(self) -> tuple[str, str, float | None]:
        """The text about the minimum exposure, its colour, and the minimum of the editor."""
        lo, hi = self._exposure_base_range
        seq = flash_sequence(self._controller_settings)
        if seq is None:
            return MIN_EXPOSURE_UNKNOWN_TEXT, "", None
        minimum = f"Minimum for the flash sequence: {format_us(seq.min_exposure_us)}"
        unit = self._exposure_unit
        if self._has_camera_settings and not is_log2_s_unit(unit):
            unit_text = repr(unit) if unit is not None else "missing"
            text = (
                f"{minimum} (exposure unit {unit_text} is not log2 s; minimum not enforced here)."
            )
            return text, style.WARNING, None
        if seq.min_log2 > hi:
            text = f"{minimum} (requires exposure >= {seq.min_log2}; camera maximum is {hi:g})."
            return text, style.WARNING, None
        low = max(lo, float(seq.min_log2))
        target = format_us(exposure_us_from_log2(seq.min_log2))
        text = f"{minimum} (exposure >= {seq.min_log2}, at least {target})."
        read = self._exposure_readback
        if read is not None and read < low:
            text = (
                f"Camera reports exposure {number_text(read)} "
                f"(below minimum {number_text(low)}). {text}"
            )
            return text, style.WARNING, low
        return text, "", low

    # ---- the changes of the user

    def _edited(self, name: str) -> None:
        if name == "exposure":
            self._exposure_user_edited = True
        self.no_answer.discard(name)
        self.rows[name].set_problem("")
        self.show_state()

    def _rotation_edited(self, _index: int) -> None:
        self.rotation_row.set_problem("")
        self.show_state()

    def selected_rotation(self) -> int:
        return int(self.rotation.currentData())

    def _value_text(self, name: str, value: float) -> str:
        """The exposure is a power of 2: its time is easier to understand."""
        if name == "exposure" and is_log2_s_unit(self._exposure_unit):
            return f"{number_text(value)} ({format_us(exposure_us_from_log2(value))})"
        return number_text(value)

    def controls_to_send(self) -> dict[str, float]:
        """The changed controls that the core does not have yet."""
        return {
            name: float(spin.value())
            for name, spin in self.editors.items()
            if spin.value() != self.baselines.get(name)
            and self.sent_values.get(name) != spin.value()
        }

    def _when(self) -> When:
        return cat.camera_when(self.page.state, self.connected)

    def _rotation_when(self) -> When:
        when = cat.rotation_when(self.page.state, self.connected)
        now, new = self.rotation_in_use(), self.selected_rotation()
        effects = self.page.rotation_effects(self.camera, now, new)
        return replace(when, text=f"{when.text} {effects}".rstrip())

    def _rotation_changed(self) -> bool:
        new = self.selected_rotation()
        return new != self.rotation_in_use() and new != self.sent_rotation

    def _old_text(self, name: str) -> str:
        if name in self.not_read:
            return "not read"
        text = self._value_text(name, self.baselines.get(name, 0.0))
        return f"{text}, it waits for the camera" if name in self.kept_values else text

    def _kept_note(self, name: str) -> str:
        """The note of a control that the core keeps for the camera, and how to take it back: the
        core has no command for it, but a new value replaces the one that waits."""
        before = self.values_before.get(name)
        value = f"the value from before ({before})" if before else "another value"
        return (
            f"Waits for the camera: {self._value_text(name, self.kept_values[name])}. To take it "
            f"back, enter {value} and push Apply."
        )

    def changes(self, only: Collection[str] | None = None) -> list[Change]:
        """``only``: the names of the controls (and ``ROTATION``) that count, or None: all."""
        before = f"Camera {self.camera.upper()}: "
        out = [
            Change(
                SectionKey.CAMERAS,
                before + cat.camera_text(name).title.lower(),
                self._old_text(name),
                self._value_text(name, value),
                self._when(),
            )
            for name, value in self.controls_to_send().items()
            if only is None or name in only
        ]
        if self._rotation_changed() and (only is None or ROTATION in only):
            old, new = f"{self.rotation_in_use()} degrees", f"{self.selected_rotation()} degrees"
            when = self._rotation_when()
            out.append(Change(SectionKey.CAMERAS, f"{before}rotation", old, new, when))
        return out

    def apply(self, only: Collection[str] | None = None) -> bool:
        if (only is None or ROTATION in only) and not self._apply_rotation():
            self.show_state()
            return False
        controls = {
            name: value
            for name, value in self.controls_to_send().items()
            if only is None or name in only
        }
        if controls and not self._when().blocked:
            if not self.page.send(cmd.SetCameraControls(camera=self.camera, controls=controls)):  # type: ignore[arg-type]
                self.show_state()
                return False
            self.sent_values.update(controls)
            for name in controls:
                self.rows[name].set_problem("")
            self.no_answer -= set(controls)
        self.show_state()
        return True

    def _apply_rotation(self) -> bool:
        """During a session the core turns the camera, and its answer stores the value. Without a
        session the value is only stored. False: the session is gone."""
        if not self._rotation_changed() or self._rotation_when().blocked:
            return True
        rotation = self.selected_rotation()
        if not self.page.state.running:
            self._store_rotation(rotation)
            return True
        if not self.page.send(cmd.SetCameraRotation(self.camera, rotation)):  # type: ignore[arg-type]
            return False
        self.sent_rotation = rotation
        self.rotation_limit.start()
        self.rotation_row.set_problem("")
        return True

    def discard(self, only: Collection[str] | None = None) -> None:
        for name in self.controls_to_send():
            if only is not None and name not in only:
                continue
            spin = self.editors[name]
            spin.blockSignals(True)
            spin.setValue(self.baselines.get(name, 0.0))
            spin.blockSignals(False)
        rows = {**self.rows, ROTATION: self.rotation_row}
        for name in rows if only is None else only & rows.keys():
            rows[name].set_problem("")
            self.no_answer.discard(name)
        if EXPOSURE not in self.sent_values:
            self._exposure_user_edited = False
        if self._rotation_changed():
            sent = self.sent_rotation
            self._select_rotation(self.rotation_in_use() if sent is None else sent)
        self._apply_exposure_limit()
        self.show_state()

    def show_state(self) -> None:
        to_send, when = self.controls_to_send(), self._when()
        for name, row in self.rows.items():
            title = cat.camera_text(name).title
            changed = name in to_send
            waits = not changed and self.editors[name].value() != self.baselines.get(name)
            unread = name in self.not_read and not changed and not waits
            row.name_label.setText(f"{title} (not read)" if unread else title)
            if changed:
                row.set_change(True, change_note(self._old_text(name), when), blocked=when.blocked)
            else:
                kept = name in self.kept_values and not waits
                row.set_change(
                    waits, WAITS_TEXT if waits else self._kept_note(name) if kept else ""
                )
            if name == "exposure":
                log2 = is_log2_s_unit(self._exposure_unit)
                value = self.editors[name].value()
                row.unit_label.setText(
                    f"= {format_us(exposure_us_from_log2(value))}" if log2 else ""
                )
                row.unit_label.setVisible(log2)
        self._show_rotation_row()
        self.changed.emit()

    def _show_rotation_row(self) -> None:
        row, used = self.rotation_row, self.rotation_in_use()
        waits = self.sent_rotation is not None
        if not waits:
            self.rotation_limit.stop()
        self.rotation.setEnabled(self.page.store is not None and not waits)
        if self._rotation_changed():
            when = self._rotation_when()
            row.set_change(True, change_note(f"{used} degrees", when), blocked=when.blocked)
        elif waits:
            row.set_change(True, WAITS_TEXT)
        else:  # for example after a change of the unit profile during the session
            other = used != self.stored_rotation
            row.set_change(
                False, f"The next session starts with {self.stored_rotation} degrees." * other
            )


def control_names(settings: Mapping[str, object]) -> list[str]:
    """Exposure and gain, then the other settable controls that have a number."""
    names = list(FIRST_CONTROLS)
    for name in SETTABLE_CONTROLS:
        if name not in names and is_number(control_value(settings, name)):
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


class CamerasBox(QWidget):
    """Camera A, camera B, and a warning when their rotations differ (review F6)."""

    changed = Signal()

    def __init__(self, page: Page, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.boxes = {camera: CameraBox(page, camera) for camera in CAMERAS}
        self.rotation_warning = text_label(colour=style.WARNING, name="rotation_warning")
        set_bold(self.rotation_warning, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.rotation_warning)
        for box in self.boxes.values():
            layout.addWidget(box)
            box.changed.connect(self._on_change)
        self._on_change()

    def _on_change(self) -> None:
        a, b = (box.selected_rotation() for box in self.boxes.values())
        pending = any(b.selected_rotation() != b.rotation_in_use() for b in self.boxes.values())
        self.rotation_warning.setText(rotations_differ(a, b, pending))
        self.rotation_warning.setVisible(a != b)
        self.changed.emit()

    def set_controller_settings(self, values: Mapping[str, object] | None) -> None:
        for box in self.boxes.values():
            box.set_controller_settings(values)

    def refresh(self) -> None:
        for box in self.boxes.values():
            box.refresh()

    def changes(self, only: Collection[str] | None = None) -> list[Change]:
        return [change for box in self.boxes.values() for change in box.changes(only)]

    def apply(self, only: Collection[str] | None = None) -> bool:
        return all([box.apply(only) for box in self.boxes.values()])

    def discard(self, only: Collection[str] | None = None) -> None:
        for box in self.boxes.values():
            box.discard(only)

    def show_state(self) -> None:
        for box in self.boxes.values():
            box.show_state()


# ----- session --------------------------------------------------------------------------------


class ArmTime(QWidget):
    """The arm time of the session, and the folders (read only)."""

    changed = Signal()

    def __init__(self, page: Page, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.page = page
        self.arm_time = QSpinBox()
        self.arm_time.setObjectName("arm_time")
        self.arm_time.setRange(ARM_TIME_MIN_S, ARM_TIME_MAX_S)
        prepare_editor(self.arm_time)
        #: The value of the core, or (without a session) the value for the next session.
        self.present = self._kept()
        self._sent: int | None = None
        self._no_answer = False
        self.arm_time.setValue(self.present)
        self.arm_time.valueChanged.connect(self._edited)
        self.row = SettingRow(
            "Arm time",
            [self.arm_time],
            unit="s",
            info=range_text(f"{ARM_TIME_MIN_S} to {ARM_TIME_MAX_S}", str(ARM_TIME_DEFAULT_S), "s"),
            help_text=ARM_TIME_HELP,
        )
        self.core_arm_time = text_label("Arm time of the session: not known.", name="core_arm_time")
        self.data_root, self.session_folder = QLineEdit(), QLineEdit()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.row)
        layout.addWidget(self.core_arm_time)
        folders = QFormLayout()
        folders.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for title, field in (
            ("Data root", self.data_root),
            ("Session folder", self.session_folder),
        ):
            field.setReadOnly(True)
            folders.addRow(title, field)
        layout.addLayout(folders)
        layout.addWidget(text_label(CLUB_LIST_TEXT))
        self.refresh()

    def _kept(self) -> int:
        kept = load_arm_time(self.page.store)
        return kept if kept is not None and self._in_range(kept) else ARM_TIME_DEFAULT_S

    @staticmethod
    def _in_range(seconds: int) -> bool:
        return ARM_TIME_MIN_S <= seconds <= ARM_TIME_MAX_S

    def refresh(self) -> None:
        root, folder = data_root_texts(self.page.proxy)
        for field, text in ((self.data_root, root), (self.session_folder, folder)):
            field.setText(text)
            field.setCursorPosition(0)

    def on_arm_state(self, state: Any) -> None:
        """Show the arm time of the core. The editor follows it unless the user changed it."""
        seconds = getattr(state, "arm_time_s", None)
        if not isinstance(seconds, int) or isinstance(seconds, bool):
            return
        self.core_arm_time.setText(f"Arm time of the session: {seconds} s.")
        waits = self._sent is not None and self.arm_time.value() == self._sent
        if seconds == self._sent:
            self._sent = None
        self._set_present(seconds, follow=not self._edit_open() or (waits and self._sent is None))

    def _set_present(self, seconds: int, *, follow: bool) -> None:
        self.present = seconds
        if follow:
            self.arm_time.blockSignals(True)
            self.arm_time.setValue(seconds)
            self.arm_time.blockSignals(False)
        if self._no_answer and not self._edit_open():
            self._no_answer = False
            self.row.set_problem("")
        self.show_state()

    def waiting(self) -> int:
        return int(self._sent is not None)

    def give_up(self) -> None:
        if self._sent is not None:
            self._sent, self._no_answer = None, True
            self.row.set_problem(GIVE_UP_ARM_TIME_TEXT)
            self.show_state()

    def session_ended(self) -> None:
        self._sent = None
        self.core_arm_time.setText("Arm time of the session: not known.")
        self._set_present(self._kept(), follow=not self._edit_open())

    def _edited(self, _value: int) -> None:
        self._no_answer = False
        self.row.set_problem("")
        self.show_state()

    def _edit_open(self) -> bool:
        return self.arm_time.value() != self.present

    def _waits(self) -> bool:
        return self._sent is not None and self.arm_time.value() == self._sent

    def changes(self) -> list[Change]:
        if not self._edit_open() or self._waits():
            return []
        when = cat.arm_time_when(self.page.state)
        old, new = f"{self.present} s", f"{self.arm_time.value()} s"
        return [Change(SectionKey.SESSION, "Arm time", old, new, when)]

    def apply(self) -> bool:
        changes = self.changes()
        if not changes or changes[0].when.blocked:
            return True
        seconds = int(self.arm_time.value())
        if not self.page.send(cmd.SetArmTime(seconds=seconds)):
            return False
        self._sent = seconds
        try:
            save_arm_time(self.page.store, seconds)  # for the next sessions (issue #555)
        except Exception as exc:
            log.exception("the arm time was not stored")
            self.row.set_problem(f"The arm time was sent. It was not stored: {exc}")
        self.show_state()
        return True

    def discard(self) -> None:
        self.row.set_problem("")
        if not self._waits():
            self._set_present(self.present, follow=True)

    def show_state(self) -> None:
        if self._waits():
            self.row.set_change(True, WAITS_TEXT)
        elif self._edit_open():
            when = cat.arm_time_when(self.page.state)
            note = change_note(f"{self.present} s", when)
            self.row.set_change(True, note, blocked=when.blocked)
        else:
            self.row.set_change(False)
        self.changed.emit()


OFFSET_TITLE = "Club: learn the distance from the shots"
OFFSET_HELP = (
    "The app compares the time of each shot with the time at which the club passed the radar. It "
    "moves the distance step by step to the value of your setup, between two shots (firmware "
    "0.14.0: only while the strobe is not armed). A new session calibration starts "
    "the learning again."
)
OFFSET_NO_SESSION_TEXT = "Learned distance: not known without a session."


def offset_text(event: Any) -> str:
    """The state of the learning (``ImpactOffsetStatus``) in words."""
    if event is None:
        return OFFSET_NO_SESSION_TEXT
    if not event.in_use:
        return str(event.text)
    shots = f"{event.shots} good shot{'' if event.shots == 1 else 's'}"
    if event.learned_mm is None:
        first = f"Learned distance: none yet ({shots})."
    else:
        first = f"Learned distance: {event.learned_mm} mm ({shots}, start {event.start_mm} mm)."
    return f"{first} {event.text}".strip()


class OffsetLearningBox(QWidget):
    """The switch of the learned distance (issue #546), the distance and the number of the shots."""

    changed = Signal()

    def __init__(self, page: Page, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.page = page
        self.switch = OnOff()
        self.switch.setObjectName("learn_impact_offset")
        prepare_editor(self.switch)
        #: The switch of the core, or (without a session) of the next session.
        self.present = load_learn_offset(page.store)
        self.switch.setChecked(self.present)
        self.switch.toggled.connect(self._edited)
        self.row = SettingRow(OFFSET_TITLE, [self.switch], help_text=OFFSET_HELP)
        self.state_label = text_label(OFFSET_NO_SESSION_TEXT, name="impact_offset_state")
        self.row.add_line(self.state_label)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.row)

    def on_status(self, event: Any) -> None:
        self.state_label.setText(offset_text(event))
        # An edit of the user stays. After Apply, the value of the core is the value of the switch.
        self._set_present(bool(event.enabled), follow=not self._edit_open())

    def session_ended(self) -> None:
        self.state_label.setText(OFFSET_NO_SESSION_TEXT)
        self._set_present(load_learn_offset(self.page.store), follow=not self._edit_open())

    def _set_present(self, on: bool, *, follow: bool) -> None:
        self.present = on
        if follow:
            self.switch.setChecked(on)
        self.show_state()

    def _edited(self, _on: bool) -> None:
        self.row.set_problem("")
        self.show_state()

    def _edit_open(self) -> bool:
        return self.switch.isChecked() != self.present

    def changes(self) -> list[Change]:
        if not self._edit_open():
            return []
        old, new = ("On", "Off") if self.present else ("Off", "On")
        when = cat.offset_learning_when(self.page.state)
        return [Change(SectionKey.FLASHES, OFFSET_TITLE, old, new, when)]

    def apply(self) -> bool:
        changes = self.changes()
        if not changes or changes[0].when.blocked:
            return True
        on = self.switch.isChecked()
        if not self.page.send(cmd.SetOffsetLearning(on)):
            return False
        self.present = on  # the core accepts it always
        try:
            save_learn_offset(self.page.store, on)
        except Exception as exc:
            log.exception("the switch of the learned distance was not stored")
            self.row.set_problem(f"The change was sent. It was not stored: {exc}")
        self.show_state()
        return True

    def discard(self) -> None:
        self.row.set_problem("")
        self._set_present(self.present, follow=True)

    def show_state(self) -> None:
        if self._edit_open():
            when = cat.offset_learning_when(self.page.state)
            note = change_note("On" if self.present else "Off", when)
            self.row.set_change(True, note, blocked=when.blocked)
        else:
            self.row.set_change(False)
        self.changed.emit()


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


# ----- tee watcher ----------------------------------------------------------------------------


def tee_state_text(event: Any) -> str:
    """The tee watcher state of the core (``TeeEvent``) in words."""
    if event is None:
        return "Tee watcher of the session: not known."
    if not event.enabled:
        reason = f" {page_names(event.reason)}" if event.reason else ""
        return f"Tee watcher of the session: not used.{reason}"
    if event.flash_ok is False:
        return f"Tee watcher of the session: problem. {page_names(event.reason)}".rstrip()
    return "Tee watcher of the session: on."


class TeeWatchBox(QWidget):
    """The tee watcher settings of the session: on/off, watch flashes, still time. Apply
    sends ``SetTeeWatch`` with the zones of the base (ui/tee_settings.py).

    The box refuses "Tee watcher on" with zones of an earlier session (review finding m3):
    the user must check them on the page Tee zones. With such zones and the tee watcher off,
    Apply sends nothing (the core does not have these zones) and keeps the values for the next
    Save of the zones and for the next session. The box shows again the settings of the session
    when they change (the page Tee zones saved zones, or the core reports other settings); a change
    that is not applied stays."""

    changed = Signal()

    def __init__(self, page: Page, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.page = page
        self.enabled = OnOff()
        self.enabled.setObjectName("tee_enabled")
        self.lit = OnOff()
        self.lit.setObjectName("tee_lit")
        self.still = QDoubleSpinBox()
        self.still.setObjectName("tee_still")
        self.still.setDecimals(1)
        self.still.setSingleStep(0.1)
        self.still.setRange(tee.STILL_MIN_S, tee.STILL_MAX_S)
        prepare_editor(self.still)
        self.enabled_row = SettingRow(
            "Tee watcher on",
            [self.enabled],
            info="Default Off",
            help_text="It needs a tee zone of this session. The page Setup has the same switch.",
        )
        self.lit_row = SettingRow(
            "Watch flashes", [self.lit], info="Default On", help_text=TEE_FLASH_TEXT
        )
        default = f"{tee.STILL_DEFAULT_S:g}"
        self.still_row = SettingRow(
            "Still time",
            [self.still],
            unit="s",
            info=range_text(f"{tee.STILL_MIN_S:g} to {tee.STILL_MAX_S:g}", default, "s"),
            help_text="The ball must be still for this time before the state is TEE READY.",
        )
        self.zones = text_label(name="tee_zones")
        self.state_label = text_label(tee_state_text(None), name="tee_state")
        self.status = text_label(name="tee_status")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        for widget in (
            self.state_label,
            self.enabled_row,
            self.lit_row,
            self.still_row,
            self.zones,
            self.status,
        ):
            layout.addWidget(widget)
        #: The settings in use: on, watch flashes, still time.
        self.present = (False, True, tee.STILL_DEFAULT_S)
        self._loaded: tuple[object, str, str] | None = None
        self.load(keep=False)
        self.enabled.toggled.connect(self._edited)
        self.lit.toggled.connect(self._edited)
        self.still.valueChanged.connect(self._edited)

    def values(self) -> tuple[bool, bool, float]:
        return self.enabled.isChecked(), self.lit.isChecked(), round(self.still.value(), 1)

    def _set_values(self, enabled: bool, lit: bool, still_s: float) -> None:
        for widget in (self.enabled, self.lit, self.still):
            widget.blockSignals(True)
        self.enabled.setChecked(enabled)
        self.lit.setChecked(lit)
        self.still.setValue(still_s)
        for box in (self.enabled, self.lit):
            box.setText("On" if box.isChecked() else "Off")
        for widget in (self.enabled, self.lit, self.still):
            widget.blockSignals(False)

    def load(self, *, keep: bool = True) -> None:
        """The settings in use (this session, else the last session). ``keep``: a change that is
        not applied stays."""
        proxy = self.page.proxy
        base, source = tee.base_tee_watch(proxy)
        unused = tee.unused_zones_text(proxy)
        self._loaded = (base, source, unused)
        old, edits = self.present, self.values()
        self.present = (
            base.enabled and source in ("session", "kept"),
            base.config.lit,
            round(base.config.still_s, 1),
        )
        enabled, lit, still = (
            edit if keep and edit != before else now
            for edit, before, now in zip(edits, old, self.present, strict=True)
        )
        self._set_values(bool(enabled), bool(lit), float(still))
        text = tee.zones_text(base.config)
        if source == "remembered":
            text += " (Zones of an earlier session. They are not sent in this session yet.)"
        elif source == "kept" and base.config.zones:
            text += " (Kept from the last session: check the circle in the pictures.)"
        elif not base.config.zones:
            text = "No zones. Set them on the page Tee zones (menu Tools)."
        if base.config.zones and unused:
            text += f" {unused}"
        self.zones.setText(f"Tee zones: {text}")
        self.show_state()

    def _edited(self, *_args: object) -> None:
        self.enabled_row.set_problem("")
        self.status.setText("")
        self.show_state()

    def whens(self) -> tuple[When, When, When]:
        """When a change of each value takes effect: on or off, watch flashes, still time."""
        state, (on, _lit, _still) = self.page.state, self.values()
        base, source = tee.base_tee_watch(self.page.proxy)
        if on and not base.config.zones:
            return (When(tee.NO_ZONE_TEXT, blocked=True),) * 3
        if source == "remembered" and base.config.zones:
            text = tee.REMEMBERED_ON_TEXT if on else tee.REMEMBERED_KEPT_TEXT
            return (When(text, blocked=on),) * 3
        if not state.running:
            return (When(cat.NO_SESSION_TEXT, blocked=True),) * 3
        next_arm = When(cat.APPLIES_TEXTS[Applies.NEXT_ARM])
        switch = next_arm
        if not on and tee.arm_uses_tee_watcher(
            getattr(self.page.proxy, "arm_state", None), getattr(self.page.proxy, "tee_event", None)
        ):
            switch = (
                When(tee.STOPS_TEXT, stops=True) if state.connected else When(tee.CANNOT_STOP_TEXT)
            )
        still = When(tee.STILL_NOW_TEXT if on else tee.STILL_LATER_TEXT)
        return switch, next_arm, still

    def _rows(self) -> tuple[tuple[SettingRow, str], ...]:
        return (
            (self.enabled_row, "Tee watcher"),
            (self.lit_row, "Watch flashes"),
            (self.still_row, "Still time"),
        )

    def _changed_values(self) -> list[tuple[SettingRow, str, str, str, When]]:
        out = []
        for (row, title), new, old, when in zip(
            self._rows(), self.values(), self.present, self.whens(), strict=True
        ):
            if new != old:
                out.append((row, title, _tee_text(old), _tee_text(new), when))
        return out

    def changes(self) -> list[Change]:
        return [
            Change(SectionKey.TEE, title, old, new, when)
            for _row, title, old, new, when in self._changed_values()
        ]

    def apply(self) -> bool:
        """One ``SetTeeWatch`` for all the values: the core has only this command."""
        changes = self.changes()
        if not changes or any(change.when.blocked for change in changes):
            return True
        state = self.page.state
        enabled, lit, still = self.values()
        result = tee.apply_options(
            self.page.proxy,
            self.page.store,
            self.page.send,
            enabled,
            lit,
            still,
            armed=state.armed or state.unconfirmed,
        )
        self.status.setText(result.text if result.done else "")
        if result.done:
            self.load(keep=False)
            return True
        self.enabled_row.set_problem(result.text)
        return False

    def discard(self) -> None:
        self.enabled_row.set_problem("")
        self.load(keep=False)

    def show_state(self) -> None:
        changed = {id(row): (old, when) for row, _t, old, _n, when in self._changed_values()}
        for row, _title in self._rows():
            old, when = changed.get(id(row), ("", None))
            if when is None:
                row.set_change(False)
            else:
                blocked = when.blocked or when.stops
                row.set_change(True, change_note(old, when), blocked=blocked)
        self.changed.emit()

    def on_tee_event(self, event: Any) -> None:
        self.state_label.setText(tee_state_text(event))
        proxy = self.page.proxy
        if (*tee.base_tee_watch(proxy), tee.unused_zones_text(proxy)) != self._loaded:
            self.load()  # the core reports other settings of the session (review m5)
        elif self.values() != self.present:
            # The rows tell when their change operates. Without a change there is nothing to tell,
            # and these events come up to 10 times each second (issue #675).
            self.show_state()

    def session_ended(self) -> None:
        self.state_label.setText(tee_state_text(None))
        self.status.setText("")
        self.load()


def _tee_text(value: bool | float) -> str:
    if isinstance(value, bool):
        return "On" if value else "Off"
    return f"{value:g} s"


# ----- reference device -----------------------------------------------------------------------


class ReferenceValues(QWidget):
    """The settings of the reference data (issue #140): the form of the start-session window, with
    one row for each field. ``read`` gives the settings in use, ``keep`` stores the changed fields
    (their keys) for the next sessions."""

    changed = Signal()

    def __init__(
        self,
        page: Page,
        read: Callable[[], ReferenceSettings],
        keep: Callable[[ReferenceSettings, Collection[str]], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.page, self._read, self._keep = page, read, keep
        self.form = ReferenceSettingsForm(read(), self)
        self.form.hide()  # its fields are in the rows
        self.form.auto_open_box.setText("")  # the row has the same words as its title
        self.problem_label = text_label(
            colour=style.LEVEL_COLOURS["error"], name="reference_problem"
        )
        self.rows: dict[str, SettingRow] = {}
        self.more = MoreBox()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.problem_label)
        layout.addWidget(self.more)
        for field in self.form.rows():
            prepare_editor(field.widget)
            row = SettingRow(field.title, [field.widget], unit=field.unit, help_text=field.help)
            row.set_info(field.info)
            self.rows[field.key] = row
            if field.more:
                self.more.add(row)
            else:
                layout.insertWidget(layout.count() - 2, row)
        self.form.edited.connect(self.show_state)
        self.show_state()

    def refresh(self) -> None:
        """The settings in use changed. A change that is not applied stays."""
        self.form.load(self._read())
        self.show_state()

    def session_ended(self) -> None:
        self.refresh()

    def _when(self) -> When:
        problem = self.form.problem()
        return When(problem, blocked=True) if problem else cat.reference_when(self.page.state)

    def changes(self) -> list[Change]:
        when = self._when()
        return [
            Change(SectionKey.REFERENCE, field.title, old or "empty", new or "empty", when)
            for field, old, new in self.form.edits()
        ]

    def apply(self) -> bool:
        if not self.form.edits() or self._when().blocked:
            return True
        settings = self.form.settings()
        changed = {field.key for field, _old, _new in self.form.edits()}
        if not self.page.send(cmd.SetReferenceSettings(settings)):
            return False
        try:
            self._keep(settings, changed)
        except Exception as exc:
            log.exception("the reference settings were not stored")
            self.page.report("warning", f"The reference settings were not stored: {exc}")
        self.form.load(settings, keep=False)
        self.show_state()
        return True

    def discard(self) -> None:
        self.form.load(self._read(), keep=False)
        self.show_state()

    def show_state(self) -> None:
        when = self._when()
        problem = self.form.problem()
        self.problem_label.setText(problem or "")
        self.problem_label.setVisible(bool(problem))
        edits = {field.key: old for field, old, _new in self.form.edits()}
        for key, row in self.rows.items():
            if key in edits:
                note = change_note(edits[key] or "empty", when)
                row.set_change(True, note, blocked=when.blocked)
            else:
                row.set_change(False)
        self.changed.emit()


def read_button(on_click: Callable[[], object], tip: str) -> QPushButton:
    button = QPushButton("Read again")
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.setToolTip(tip)
    button.clicked.connect(lambda: on_click())
    return button
