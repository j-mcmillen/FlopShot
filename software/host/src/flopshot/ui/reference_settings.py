"""The settings of the reference data in the UI (design section 10.2; issue #140).

``ReferenceSettingsForm`` is a part of the start-session window. The page "Settings" shows its
fields in rows (section "Reference device", ui/settings_sections.py). It gives
``storage.reference.ReferenceSettings``: the reference device, its position, the units, the sequence
of the fields and the automatic open.
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Collection
from dataclasses import dataclass

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QLineEdit,
    QWidget,
)

from flopshot.dataset.reference_entry import number_text
from flopshot.storage import reference as ref
from flopshot.storage.reference import DEFAULT_FIELDS, FIELD_KEYS, FIELDS, UNITS, ReferenceSettings

#: The ball types of the reference device: (text, value in the file).
BALL_CHOICES: tuple[tuple[str, str | None], ...] = (
    ("Not known", None),
    ("RPT ball", ref.RPT_BALL),
    ("Other ball", "other"),
)
#: The text of ``fields`` for all the fields.
ALL_FIELDS = "all"
#: The switch ``auto_open`` (issue #691).
ASK_TITLE = "Ask for the reference data after each shot"
ASK_TIP = (
    "Capture mode: the reference panel opens after each record. It closes when the tee watcher "
    "finds the next ball and opens the ball gate: the app then saves the values that are correct, "
    "and a message names each other text"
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
    """The field keys of the text. An empty text gives the default fields, "all" gives all the
    fields. ``ValueError`` for a wrong key."""
    keys = [part.strip().lower() for part in text.replace("\n", ",").split(",") if part.strip()]
    if keys == [ALL_FIELDS]:
        return FIELD_KEYS
    for index, key in enumerate(keys):
        if key not in FIELDS:
            raise ValueError(
                f"Fields: {key!r} is not a field. The fields: {', '.join(FIELD_KEYS)}."
            )
        if key in keys[:index]:
            raise ValueError(f"Fields: {key!r} is there two times.")
    return tuple(keys) or DEFAULT_FIELDS


def fields_text(fields: tuple[str, ...]) -> str:
    """The text for ``parse_fields``."""
    if fields == DEFAULT_FIELDS:
        return ""
    return ALL_FIELDS if fields == FIELD_KEYS else ", ".join(fields)


def with_changes(
    base: ReferenceSettings, new: ReferenceSettings, keys: Collection[str]
) -> ReferenceSettings:
    """``base`` with the values of ``new`` for the fields ``keys`` of the form (``FormField.key``).
    The stored settings get only what the user changed: the settings of a continued session can be
    old ones."""
    device = {
        name: getattr(new.device, name)
        for key, name in (
            ("serial", "serial"),
            ("app", "app_version"),
            ("firmware", "firmware_version"),
        )
        if key in keys
    }
    names = (
        ("ball", "ball"),
        ("behind", "behind_ball_m"),
        ("offset", "offset_right_m"),
        ("fields", "fields"),
        ("auto_open", "auto_open"),
    )
    units = {group: new.units[group] for group in UNIT_TITLES if f"unit_{group}" in keys}
    return dataclasses.replace(
        base,
        device=dataclasses.replace(base.device, **device),
        units={**base.units, **units},
        **{name: getattr(new, name) for key, name in names if key in keys},
    )


@dataclass(frozen=True, slots=True)
class FormField:
    """One field of the form for a page that shows its own rows."""

    key: str
    title: str
    widget: QWidget
    unit: str = ""
    info: str = ""
    help: str = ""
    more: bool = False


class ReferenceSettingsForm(QGroupBox):
    edited = Signal()

    def __init__(self, settings: ReferenceSettings, parent: QWidget | None = None) -> None:
        super().__init__("Reference device", parent)
        self._loading = True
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
        self.fields_edit = QLineEdit(fields_text(settings.fields))
        self.fields_edit.setPlaceholderText(", ".join(DEFAULT_FIELDS))
        self.fields_edit.setToolTip(
            "The fields that you type, in the sequence of the device, with commas between them. "
            "Empty: the default. The word all: each field.\n"
            f"{', '.join(FIELD_KEYS)}"
        )
        # Short texts: the window fits a small screen also with very wide characters.
        self.auto_open_box = QCheckBox("Ask after each shot")
        self.auto_open_box.setToolTip(f"{ASK_TITLE}. {ASK_TIP}")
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
        self._fields = self._make_fields()
        self._loaded = self._texts()
        for combo in (self.ball_combo, *self.unit_combos.values()):
            combo.currentIndexChanged.connect(self._on_edit)
        for edit in self.findChildren(QLineEdit):
            edit.textEdited.connect(self._on_edit)
        self.auto_open_box.toggled.connect(self._on_edit)
        self._loading = False

    def _on_edit(self, *_args: object) -> None:
        if not self._loading:
            self.edited.emit()

    def _make_fields(self) -> tuple[FormField, ...]:
        units = [
            FormField(
                f"unit_{group}",
                title,
                self.unit_combos[group],
                info=f"Default {UNITS[group][0]}",
                help=f"The unit that you type ({group}).",
            )
            for group, title in UNIT_TITLES.items()
        ]
        device = "Only for the record: the app writes it with the session."
        return (
            FormField(
                "auto_open", ASK_TITLE, self.auto_open_box, info="Default off", help=f"{ASK_TIP}."
            ),
            FormField(
                "ball",
                "Ball type (device)",
                self.ball_combo,
                info="Default Not known",
                help=self.ball_combo.toolTip(),
            ),
            FormField(
                "behind",
                "Behind the ball",
                self.behind_edit,
                "m",
                "Range 0 or more, default not known",
                "The distance of the device behind the ball.",
            ),
            FormField(
                "offset",
                "Right of the line",
                self.offset_edit,
                "m",
                "Default not known",
                self.offset_edit.toolTip(),
            ),
            *units,
            FormField(
                "fields",
                "Fields",
                self.fields_edit,
                info="Default: 7 fields of the MLM2PRO",
                help=self.fields_edit.toolTip().replace("\n", " All: ") + ".",
            ),
            FormField("serial", "Serial number", self.serial_edit, help=device, more=True),
            FormField("app", "App version", self.app_edit, help=device, more=True),
            FormField("firmware", "Firmware version", self.firmware_edit, help=device, more=True),
        )

    def rows(self) -> tuple[FormField, ...]:
        return self._fields

    def _texts(self) -> dict[str, str]:
        """The value of each field in words."""
        return {f.key: _widget_text(f.widget) for f in self._fields}

    def edits(self) -> list[tuple[FormField, str, str]]:
        """The fields with another value than the loaded settings: the field, the old text and the
        new text."""
        now = self._texts()
        return [
            (f, self._loaded[f.key], now[f.key])
            for f in self._fields
            if now[f.key] != self._loaded[f.key]
        ]

    def load(self, settings: ReferenceSettings, *, keep: bool = True) -> None:
        """Show these settings. ``keep``: a field that the user edited keeps its text."""
        kept = {f.key: new for f, _old, new in self.edits()} if keep else {}
        self._loading = True
        try:
            self._show(settings)
            self._loaded = self._texts()
            for field in self._fields:
                if field.key in kept:
                    _set_widget_text(field.widget, kept[field.key])
        finally:
            self._loading = False

    def _show(self, settings: ReferenceSettings) -> None:
        self._base, device = settings, settings.device
        if self.ball_combo.findData(settings.ball) < 0:
            self.ball_combo.addItem(str(settings.ball), settings.ball)
        self.ball_combo.setCurrentIndex(self.ball_combo.findData(settings.ball))
        self.serial_edit.setText(device.serial or "")
        self.app_edit.setText(device.app_version or "")
        self.firmware_edit.setText(device.firmware_version or "")
        self.behind_edit.setText(_number_text(settings.behind_ball_m))
        self.offset_edit.setText(_number_text(settings.offset_right_m))
        for group, combo in self.unit_combos.items():
            combo.setCurrentText(settings.units.get(group, UNITS[group][0]))
        self.fields_edit.setText(fields_text(settings.fields))
        self.auto_open_box.setChecked(settings.auto_open)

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


def _widget_text(widget: QWidget) -> str:
    if isinstance(widget, QComboBox):
        return widget.currentText()
    if isinstance(widget, QCheckBox):
        return "on" if widget.isChecked() else "off"
    assert isinstance(widget, QLineEdit)
    return widget.text().strip()


def _set_widget_text(widget: QWidget, text: str) -> None:
    if isinstance(widget, QComboBox):
        widget.setCurrentText(text)
    elif isinstance(widget, QCheckBox):
        widget.setChecked(text == "on")
    else:
        assert isinstance(widget, QLineEdit)
        widget.setText(text)
