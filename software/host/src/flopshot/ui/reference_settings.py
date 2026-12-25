"""The settings of the reference data in the UI (design section 10.2; issue #140).

``ReferenceSettingsForm`` is a part of the start-session window and of the window "Reference
data settings" (menu Session). It gives ``storage.reference.ReferenceSettings``: the reference
device, its position, the units, the sequence of the fields and the automatic open.
"""

from __future__ import annotations

import dataclasses
import json
import math
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from flopshot.dataset.reference_entry import number_text
from flopshot.storage import reference as ref
from flopshot.storage.reference import FIELD_KEYS, FIELDS, UNITS, ReferenceSettings
from flopshot.ui import style

#: The ball types of the reference device: (text, value in the file).
BALL_CHOICES: tuple[tuple[str, str | None], ...] = (
    ("Not known", None),
    ("RPT ball", ref.RPT_BALL),
    ("Other ball", "other"),
)
UNIT_TITLES = {"speed": "Speed unit", "distance": "Distance unit", "apex": "Apex unit"}


def settings_to_text(settings: ReferenceSettings) -> str:
    """For the preference store (one text)."""
    return json.dumps(ref.reference_settings_to_json(settings))


def settings_from_text(text: str) -> ReferenceSettings:
    """A text that is not correct gives the default values."""
    try:
        return ref.reference_settings_from_json(json.loads(text))[0]
    except (TypeError, ValueError):
        return ReferenceSettings()


def _metres(title: str, text: str) -> float | None:
    """A distance, or None for an empty text. ``ValueError`` with a text for the user."""
    text = text.strip().replace(",", ".")
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise ValueError(f"{title}: type a number of metres, for example 2.3.")
    return value


def parse_fields(text: str) -> tuple[str, ...]:
    """The field keys of the text. An empty text gives all the fields. ``ValueError`` for a
    wrong key."""
    keys = [part.strip().lower() for part in text.replace("\n", ",").split(",") if part.strip()]
    for index, key in enumerate(keys):
        if key not in FIELDS:
            raise ValueError(
                f"Fields: {key!r} is not a field. The fields: {', '.join(FIELD_KEYS)}."
            )
        if key in keys[:index]:
            raise ValueError(f"Fields: {key!r} is there two times.")
    return tuple(keys) or FIELD_KEYS


class ReferenceSettingsForm(QGroupBox):
    def __init__(self, settings: ReferenceSettings, parent: QWidget | None = None) -> None:
        super().__init__("Reference device", parent)
        self._base = settings  # the fields that the form does not show stay
        device = settings.device
        self.ball_combo = QComboBox()
        for text, value in BALL_CHOICES:
            self.ball_combo.addItem(text, value)
        if self.ball_combo.findData(settings.ball) < 0:  # a value of another program
            self.ball_combo.addItem(str(settings.ball), settings.ball)
        self.ball_combo.setCurrentIndex(self.ball_combo.findData(settings.ball))
        self.ball_combo.setToolTip(
            "The ball type for the reference device. It measures the spin only with an RPT ball."
        )
        self.serial_edit = QLineEdit(device.serial or "")
        self.app_edit = QLineEdit(device.app_version or "")
        self.firmware_edit = QLineEdit(device.firmware_version or "")
        self.behind_edit = QLineEdit(_number_text(settings.behind_ball_m))
        self.offset_edit = QLineEdit(_number_text(settings.offset_right_m))
        self.offset_edit.setToolTip(
            "The offset of the device from the target line (metres), seen from behind the ball. "
            "To the right: a number more than 0. To the "
            "left: a number less than 0."
        )
        for edit in (self.behind_edit, self.offset_edit):
            edit.setPlaceholderText("not known")
        self.unit_combos: dict[str, QComboBox] = {}
        for group in UNIT_TITLES:
            combo = QComboBox()
            combo.addItems(list(UNITS[group]))
            combo.setCurrentText(settings.units.get(group, UNITS[group][0]))
            combo.setToolTip(f"The unit that you type ({group})")
            self.unit_combos[group] = combo
        fields = "" if settings.fields == FIELD_KEYS else ", ".join(settings.fields)
        self.fields_edit = QLineEdit(fields)
        self.fields_edit.setPlaceholderText("all the fields")
        self.fields_edit.setToolTip(
            "The fields that you type, in the sequence of the screen of the device, separated by "
            f"commas. Empty: all the fields.\n{', '.join(FIELD_KEYS)}"
        )
        # Short texts: the window fits a small screen also with very wide characters.
        self.auto_open_box = QCheckBox("Open the panel automatically")
        self.auto_open_box.setToolTip("Open the reference panel after each record")
        self.auto_open_box.setChecked(settings.auto_open)
        form = QFormLayout(self)
        form.addRow("Ball type (device)", self.ball_combo)
        form.addRow("Serial number", self.serial_edit)
        form.addRow("App version", self.app_edit)
        form.addRow("Firmware version", self.firmware_edit)
        form.addRow("Behind the ball (m)", self.behind_edit)
        form.addRow("Right of the line (m)", self.offset_edit)
        for group, title in UNIT_TITLES.items():
            form.addRow(title, self.unit_combos[group])
        form.addRow("Fields", self.fields_edit)
        form.addRow(self.auto_open_box)

    def settings(self) -> ReferenceSettings:
        """The settings of the form. ``ValueError`` with a text for the user."""
        behind = _metres("Behind the ball", self.behind_edit.text())
        if behind is not None and behind < 0:
            raise ValueError("Behind the ball: the distance cannot be less than 0.")
        return dataclasses.replace(
            self._base,
            device=dataclasses.replace(
                self._base.device,
                serial=self.serial_edit.text().strip() or None,
                app_version=self.app_edit.text().strip() or None,
                firmware_version=self.firmware_edit.text().strip() or None,
            ),
            ball=self.ball_combo.currentData(),
            behind_ball_m=behind,
            offset_right_m=_metres("Right of the target line", self.offset_edit.text()),
            units={group: combo.currentText() for group, combo in self.unit_combos.items()},
            fields=parse_fields(self.fields_edit.text()),
            auto_open=self.auto_open_box.isChecked(),
        )

    def problem(self) -> str | None:
        """The problem in words, or None."""
        try:
            self.settings()
        except ValueError as exc:
            return str(exc)
        return None


def _number_text(value: float | None) -> str:
    return "" if value is None else number_text(value)


#: The smallest width of the window.
MIN_WIDTH_PX = 640


class ReferenceSettingsDialog(QDialog):
    """The window "Reference data settings" for the running session. It is not modal: the Stop
    button of the main window stays usable. Esc sends Stop through the main window, then the
    window closes without a change."""

    applied = Signal(object)  # ReferenceSettings

    def __init__(self, settings: ReferenceSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("FlopShot: reference data settings")
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        layout.addStrut(MIN_WIDTH_PX)  # not setMinimumWidth: the texts can need more
        self.form = ReferenceSettingsForm(settings)
        layout.addWidget(self.form)
        note = QLabel("The settings apply to the next entries. The stored values do not change.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(f"color: {style.LEVEL_COLOURS['error']};")
        layout.addWidget(self.error_label)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_save(self) -> None:
        try:
            settings: Any = self.form.settings()
        except ValueError as exc:
            self.error_label.setText(str(exc))
            return
        self.applied.emit(settings)
        self.accept()
