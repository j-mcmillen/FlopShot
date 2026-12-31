"""The editors and the rows of the page "Settings" (design 10.2, issue #599).

``SettingEditor`` is the editor of one value: a choice, a number or a text. ``SettingRow`` shows one
setting: its name in words, the editor with the unit, the range and the default value, the name in
the controller or the camera (for the documents and the logs), and a help text. While the value is
not applied, the row has a blue bar and one line: the old value, and when the change takes effect.
``MoreBox`` hides the settings that a user does not change usually.

The mouse wheel never changes a value: a scroll of the page must not make a change. The buttons
take no keyboard focus: Space and Enter push none of them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from flopshot.ui import style

INT_LIMIT = 2_147_483_647  # QSpinBox
RANGE_NOT_KNOWN = "range not known"
#: The colour of a change that is not applied.
CHANGED = "#4f8cf0"
#: The smallest width of an editor (letters).
EDITOR_LETTERS = 9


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
            return RANGE_NOT_KNOWN
        return f"{number_text(self.minimum)} to {number_text(self.maximum)}"


def is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def number_text(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def value_text(value: object, labels: Mapping[object, str] | None = None) -> str:
    if labels and value in labels:
        return labels[value]
    if value is None:
        return "not known"
    if isinstance(value, int | float) and not isinstance(value, bool):
        return number_text(value)
    return str(value) or "empty"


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
        if len(raw) == 2 and is_number(raw[0]) and is_number(raw[1]):
            lo, hi = raw
        elif raw:
            choices = raw
    if choices is not None:
        if isinstance(choices, list | tuple) and choices:
            return Range(choices=tuple(choices))
        return None
    if is_number(lo) and is_number(hi):
        assert isinstance(lo, int | float) and isinstance(hi, int | float)
        if lo > hi:
            return None
        is_float = any(isinstance(v, float) for v in (lo, hi, value))
        return Range(minimum=float(lo), maximum=float(hi), is_float=is_float)
    return None


# ----- editors --------------------------------------------------------------------------------


class _NoWheel(QObject):
    """The event filter of an editor: the wheel scrolls the page and changes no value."""

    def eventFilter(self, _obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        if event.type() == QEvent.Type.Wheel:
            event.ignore()  # the event goes to the parent: the page scrolls
            return True
        return False


def prepare_editor(widget: QWidget) -> None:
    """No change by the wheel, and a combo box that a narrow page can make narrow."""
    widget.installEventFilter(_NoWheel(widget))
    if isinstance(widget, QComboBox):
        widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        longest = max((len(widget.itemText(i)) for i in range(widget.count())), default=0)
        widget.setMinimumContentsLength(max(EDITOR_LETTERS, longest))


class SettingEditor:
    """One editor widget for one value: a spin box, a float spin box, a choice or a text.
    ``labels``: the words of the values. A whole number whose range has only values with a label is
    a choice too."""

    def __init__(
        self,
        name: str,
        value: object,
        rng: Range | None,
        parent: QWidget,
        labels: Mapping[object, str] | None = None,
    ) -> None:
        self.name = name
        self.range = rng
        self.labels = dict(labels or {})
        self.kind: type = type(value) if value is not None else str
        self._setting = True  # no change reports while the widget is built
        self.baseline: object = None
        #: The value that the controller has. It is not ``baseline`` if it is out of the range.
        self.present: object = None
        self.on_change: Callable[[SettingEditor], None] | None = None
        self.out_of_range = False
        self._choices = _choices(rng, self.labels)
        self.widget: QWidget
        if self._choices:
            combo = QComboBox(parent)
            combo.addItems([value_text(c, self.labels) for c in self._choices])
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
        prepare_editor(self.widget)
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
            self.present = value
            if isinstance(w, QComboBox):
                index = self._choice_index(value)
                self.out_of_range = index < 0
                w.setCurrentIndex(max(index, 0))
            elif isinstance(w, QDoubleSpinBox | QSpinBox):
                number = float(value) if is_number(value) else w.minimum()  # type: ignore[arg-type]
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
        """A new controller value while the user has an edit that is not applied: the value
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

    def text(self) -> str:
        """The value of the editor in words."""
        try:
            return value_text(self.value(), self.labels)
        except ValueError:
            assert isinstance(self.widget, QLineEdit)
            return self.widget.text().strip() or "empty"

    def changed(self) -> bool:
        try:
            return self.value() != self.baseline
        except ValueError:
            return True


def _choices(rng: Range | None, labels: Mapping[object, str]) -> list[object]:
    if rng is None:
        return []
    if rng.choices is not None:
        return list(rng.choices)
    if not labels or rng.is_float or rng.minimum is None or rng.maximum is None:
        return []
    if rng.maximum - rng.minimum >= len(labels):
        return []  # a value without a label: a number
    values: list[object] = list(range(int(rng.minimum), int(rng.maximum) + 1))
    return values if all(v in labels for v in values) else []


def _step(lo: float, hi: float) -> float:
    span = hi - lo
    if span <= 10:
        return 0.1
    if span <= 1000:
        return 0.5
    return 1.0


# ----- rows -----------------------------------------------------------------------------------


def set_bold(widget: QWidget, bold: bool) -> None:
    """Only the weight: the size of the letters stays that of the page."""
    font = QFont()
    font.setBold(bold)
    widget.setFont(font)


def set_css(widget: QWidget, css: str) -> None:
    """Set a style only when it changes: Qt calculates it again each time, and the page has many
    rows. An event of the core must not hold the UI thread, because Esc comes there too."""
    if widget.styleSheet() != css:
        widget.setStyleSheet(css)


def text_label(text: str = "", colour: str = "", *, name: str = "") -> QLabel:
    """A label that wraps its words and takes no HTML."""
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setObjectName(name)
    if colour:
        label.setStyleSheet(f"color: {colour};")
    return label


def range_text(rng: str, default: str | None, unit: str = "") -> str:
    """The line "Range 0 to 5000 ms, default 500 ms"."""
    after = f" {unit}" if unit else ""
    text = f"Range {rng}{after}" if rng != RANGE_NOT_KNOWN else "Range not known"
    return text if default is None else f"{text}, default {default}{after}"


class SettingRow(QFrame):
    """One setting (see the module)."""

    def __init__(
        self,
        title: str,
        editors: Sequence[QWidget] = (),
        *,
        unit: str = "",
        info: str = "",
        help_text: str = "",
        code: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("settingRow")
        self.changed = self.blocked = False
        self.code = code
        self.name_label = text_label(title)
        set_bold(self.name_label, True)
        #: The range, the default value and the name in the controller.
        self.info_label = text_label(colour=style.MUTED)
        self.help_label = text_label(help_text, "#c3c7ce")
        self.unit_label = QLabel(unit)
        #: While the value is not applied: when it takes effect. After a refusal: the reason.
        self.note_label = text_label()
        self.problem_label = text_label(colour=style.LEVEL_COLOURS["error"])
        # Only hide here: a label without a parent that shows is a window for a moment.
        for label in (self.note_label, self.problem_label):
            label.hide()
        if not help_text:
            self.help_label.hide()
        if not unit:
            self.unit_label.hide()
        self.editor_box = QHBoxLayout()
        self.editor_box.setContentsMargins(0, 0, 0, 0)
        for widget in editors:
            self.editor_box.addWidget(widget)
        self.editor_box.addWidget(self.unit_label)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        head.addWidget(self.name_label, 1)
        head.addLayout(self.editor_box)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 4, 8, 4)
        layout.setSpacing(1)
        layout.addLayout(head)
        layout.addWidget(self.help_label)
        layout.addWidget(self.info_label)
        layout.addWidget(self.note_label)
        layout.addWidget(self.problem_label)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.set_info(info)
        self._show_border()

    def add_line(self, label: QLabel) -> None:
        """One more line of the setting, below its text (for example a value that the app has)."""
        layout = self.layout()
        assert isinstance(layout, QVBoxLayout)
        layout.insertWidget(layout.indexOf(self.info_label), label)

    def set_info(self, info: str) -> None:
        parts = [part for part in (info, self.code) if part]
        self.info_label.setText(" · ".join(parts))
        self.info_label.setVisible(bool(parts))

    def set_change(self, changed: bool, note: str = "", *, blocked: bool = False) -> None:
        """``changed``: the value is not applied. ``note``: one line below the setting."""
        self.changed, self.blocked = changed, blocked
        self.note_label.setText(note)
        self.note_label.setVisible(bool(note))
        set_css(self.note_label, f"color: {style.WARNING if blocked else '#9dc0ff'};")
        self._show_border()

    def set_problem(self, text: str) -> None:
        """The reason of a refusal."""
        self.problem_label.setText(text)
        self.problem_label.setVisible(bool(text))
        self._show_border()

    def _show_border(self) -> None:
        colour = CHANGED if self.changed else "transparent"
        background = "#2a3346" if self.changed else style.PANEL
        set_css(
            self,
            f"#settingRow {{ background-color: {background}; border: none; "
            f"border-left: 4px solid {colour}; border-radius: 4px; }}",
        )


class OnOff(QCheckBox):
    """A switch. Its text tells the state."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Off", parent)
        self.toggled.connect(lambda on: self.setText("On" if on else "Off"))


class MoreBox(QWidget):
    """The settings of a section that a user does not change usually: hidden until "More" is
    pushed. The box is not there without a setting."""

    toggled = Signal(bool)

    def __init__(self, title: str = "More settings", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.title = title
        self.button = QPushButton()
        self.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.button.clicked.connect(lambda: self.set_open(not self.open))
        self.content = QWidget()
        self.rows = QVBoxLayout(self.content)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(4)
        self.open = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.button)
        layout.addWidget(self.content)
        self.set_open(False)
        self.hide()

    def add(self, widget: QWidget) -> None:
        self.rows.addWidget(widget)
        self.show()
        self._show_text()

    def set_open(self, on: bool) -> None:
        self.open = on
        self.content.setVisible(on)
        self._show_text()
        self.toggled.emit(on)

    def _show_text(self) -> None:
        self.button.setText(f"{'▾' if self.open else '▸'} {self.title} ({self.rows.count()})")
