"""The reference panel of the main window (design sections 10.1 and 10.3; issue #140).

The user types the values of the second launch monitor (the reference device) after a shot, in
the sequence of the screen of the device (``settings.reference.fields``). The panel is a row of
the main window, not a dialog: thus Esc in a field is Stop at the first widget that gets the key
(``stop_path.py``).

- ``ReferenceField``: one text field. Enter, Ctrl+D and Ctrl+Z are keys of the entry, not of the
  text. A held key gives its action one time. Tab stays in the fields of the entry.
- ``ReferenceFields``: the fields of one record, with the marks of errors (red) and of range
  warnings (orange). The editor of the shot browser uses it too.
- ``ReferencePanel``: the row. It never sends a command: the main window does it, with the
  record number that the title shows.

The parse rules are in ``flopshot.dataset.reference_entry``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.dataset import reference_entry as entry
from flopshot.storage.reference import FIELDS, NO_READING, ReferenceSettings, State
from flopshot.ui import style
from flopshot.ui.fit import ElidedButton, ElidedLabel

_ENTER = (Qt.Key.Key_Return.value, Qt.Key.Key_Enter.value)
#: The narrowest field: four characters of the font of the fields.
FIELD_MIN_PX = 34
#: The colour of the frame while the panel has the focus.
FOCUS_COLOUR = "#4a90ff"

NOTHING_TYPED_TEXT = "Nothing typed: nothing saved."


class ReferenceField(QLineEdit):
    """One value of the reference device."""

    save_requested = Signal()
    no_reading_requested = Signal()
    undo_requested = Signal()
    focus_changed = Signal(bool)  # True: the field got the focus

    def __init__(self, key: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        #: The key that opened the panel can still be down (key D): its repeats are not text.
        self.skip_repeats = False
        self.step: Callable[[ReferenceField, bool], None] | None = None
        self.setMinimumWidth(FIELD_MIN_PX)
        self.setAccessibleName(FIELDS[key].title)

    def focusNextPrevChild(self, next: bool) -> bool:  # noqa: N802, A002 (Qt name)
        """Tab and Shift+Tab: the next or the previous field of the same entry."""
        if self.step is None:
            return super().focusNextPrevChild(next)
        self.step(self, next)
        return True

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        signal = self._signal_of(event)
        if self.skip_repeats and event.isAutoRepeat():
            event.accept()
            return
        self.skip_repeats = False
        if signal is None:
            super().keyPressEvent(event)
            return
        event.accept()
        if not event.isAutoRepeat():  # a held key gives its action one time
            signal.emit()

    def _signal_of(self, event: QKeyEvent) -> Signal | None:  # type: ignore[valid-type]
        if event.key() in _ENTER:
            return self.save_requested
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_D.value:
                return self.no_reading_requested
            if event.key() == Qt.Key.Key_Z.value:
                return self.undo_requested  # not the text undo of the field
        return None

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 (Qt name)
        super().focusInEvent(event)
        self.focus_changed.emit(True)

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802 (Qt name)
        super().focusOutEvent(event)
        self.focus_changed.emit(False)


class ReferenceFields(QWidget):
    """The fields of one entry. ``columns`` 0: all the fields in one row."""

    save_requested = Signal()
    no_reading_requested = Signal()
    undo_requested = Signal()
    edited = Signal()
    focus_changed = Signal(bool)

    def __init__(self, parent: QWidget | None = None, *, columns: int = 0) -> None:
        super().__init__(parent)
        self._columns = columns
        self.settings = ReferenceSettings()
        self.state: State | None = None
        #: The ball type for the kind of a new value (None: the ball type of the settings).
        self.ball: str | None = None
        self.edits: dict[str, ReferenceField] = {}
        self.titles: dict[str, ElidedLabel] = {}
        self._starts: dict[str, entry.EntryField] = {}
        self._sent: dict[str, str] = {}  # the texts of the last save, until its result
        self.marks: dict[str, str] = {}  # field key -> "error" or "warning"
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(4)
        self._grid.setVerticalSpacing(1)
        self._make_fields(self.settings.fields)

    def _make_fields(self, keys: Sequence[str]) -> None:
        for widget in (*self.titles.values(), *self.edits.values()):
            self._grid.removeWidget(widget)
            widget.hide()
            widget.deleteLater()
        self.titles, self.edits, self.marks = {}, {}, {}
        columns = self._columns or max(1, len(keys))
        for index, key in enumerate(keys):
            row, column = divmod(index, columns)
            title = ElidedLabel(min_text="")
            style.set_font(title, 9)
            edit = ReferenceField(key)
            style.set_font(edit, 12)
            edit.step = self._step
            edit.save_requested.connect(self.save_requested)
            edit.no_reading_requested.connect(self.no_reading_requested)
            edit.undo_requested.connect(self.undo_requested)
            edit.focus_changed.connect(lambda on, k=key: self._on_focus(k, on))
            edit.textEdited.connect(lambda _t, k=key: self._on_edited(k))
            self._grid.addWidget(title, 2 * row, column)
            self._grid.addWidget(edit, 2 * row + 1, column)
            self.titles[key], self.edits[key] = title, edit

    def _step(self, field: ReferenceField, forward: bool) -> None:
        keys = list(self.edits)
        reason = Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason
        index = (keys.index(field.key) + (1 if forward else -1)) % len(keys)
        target = self.edits[keys[index]]
        target.setFocus(reason)
        target.selectAll()

    # ------------------------------------------------------------------ values

    def load(
        self,
        state: State | None,
        settings: ReferenceSettings,
        *,
        ball: str | None = None,
        keep_changed: bool = False,
        keep_all: bool = False,
    ) -> None:
        """Show the stored values. ``keep_changed``: a text that the user changed stays.
        ``keep_all``: each text stays (a write failed: the texts are not stored)."""
        keys = list(self.edits) if keep_all else self.changed_keys() if keep_changed else []
        kept = {k: self.edits[k].text() for k in keys}
        if tuple(self.edits) != tuple(settings.fields):
            self._make_fields(settings.fields)
        self.state, self.settings, self.ball = state, settings, ball
        self._sent = {}
        self._starts = {
            key: entry.entry_field(key, state, settings.units) for key in settings.fields
        }
        for key, start in self._starts.items():
            edit, text = self.edits[key], kept.get(key, start.text)
            if edit.text() != text:
                edit.setText(text)
                edit.setCursorPosition(0)
                if edit.hasFocus():
                    edit.selectAll()  # the next typed text replaces the new value
            self.titles[key].setText(entry.field_title(key, start.unit))
            self._check(key)

    def texts(self) -> dict[str, str]:
        return {key: edit.text() for key, edit in self.edits.items()}

    def changed_keys(self) -> list[str]:
        return [
            key
            for key, start in self._starts.items()
            if self.edits[key].text() not in (start.text, self._sent.get(key))
        ]

    def mark_sent(self) -> None:
        """The texts went to the core: they are not a change of the user any more."""
        self._sent = self.texts()

    @property
    def changed(self) -> bool:
        """The user typed something that is not stored."""
        return bool(self.changed_keys())

    def collect(self) -> entry.EntryResult:
        """Parse all the fields and mark them."""
        result = entry.collect(self._starts, self.texts(), self.state, self.settings, self.ball)
        for key in self.edits:
            self._mark(key, result.errors.get(key, ""), result.warnings.get(key, ""))
        return result

    # ------------------------------------------------------------------ marks and focus

    def _mark(self, key: str, error: str = "", warning: str = "") -> None:
        """Red for a text that is not a value, orange for a value out of the usual range."""
        edit = self.edits[key]
        edit.setToolTip(error or warning or FIELDS[key].title)
        self.titles[key].setToolTip(FIELDS[key].title)
        mark = "error" if error else "warning" if warning else ""
        if mark == self.marks.get(key, ""):
            return
        self.marks[key] = mark
        colour = {"error": style.FAIL, "warning": style.WARNING}.get(mark)
        edit.setStyleSheet(f"border: 2px solid {colour};" if colour else "")

    def mark_text(self, key: str) -> str:
        """The error or the warning of a field, or ``""``."""
        return self.edits[key].toolTip() if self.marks.get(key) else ""

    def _on_edited(self, key: str) -> None:
        self._mark(key)  # the check comes when the user leaves the field, or saves
        self.edited.emit()

    def _on_focus(self, key: str, on: bool) -> None:
        if not on and key in self._starts:
            self._check(key)
        self.focus_changed.emit(on)

    def _check(self, key: str) -> None:
        """Mark one field from its text (or from its stored value)."""
        ball = self.settings.ball if self.ball is None else self.ball
        text = self.edits[key].text()
        result = entry.parse_entry_field(self._starts[key], text, self.settings.units, ball)
        warning = None if result.value is None else entry.range_warning(key, result.value)
        self._mark(key, result.error or "", warning or "")

    def has_entry_focus(self) -> bool:
        """A field is the focus widget of its window (also while the window is not active)."""
        focus = self.window().focusWidget()
        return isinstance(focus, ReferenceField) and focus in self.edits.values()

    def focus_field(self, key: str | None = None) -> None:
        """Put the focus in a field (default: the first one)."""
        if not self.edits:
            return
        for field in self.edits.values():
            field.skip_repeats = True
        edit = self.edits.get(key or "") or next(iter(self.edits.values()))
        edit.setFocus(Qt.FocusReason.OtherFocusReason)
        edit.selectAll()


class ReferencePanel(QFrame):
    """The row of the main window. ``number``: the record of the title and of the fields."""

    #: The number of the record, and its values for ``EnterReference``.
    save_requested = Signal(int, object)
    no_reading_requested = Signal(int)
    undo_requested = Signal()
    #: Enter with all the fields empty: leave the panel.
    leave_requested = Signal()
    #: The user clicked a field of a panel that did not have the focus (the field key).
    clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("reference_panel")
        self.number: int | None = None
        self._opening = False
        self._was_active = False
        self.fields = ReferenceFields()
        self.title_label = ElidedLabel(min_text="Reference")
        style.set_font(self.title_label, 11, bold=True)
        self.status_label = ElidedLabel(min_text="")
        style.set_font(self.status_label, 10)
        self.no_reading_button = ElidedButton("Ctrl+D  No reading", min_text="No")
        self.no_reading_button.setToolTip(
            "The reference device did not read the shot of this record (Ctrl+D)"
        )
        self.undo_button = ElidedButton("Undo reference", min_text="Undo")
        self.undo_button.setToolTip(
            "Undo the last change of the reference data (Ctrl+Z in a field of this row). "
            "Again: redo."
        )
        for button in (self.no_reading_button, self.undo_button):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space never pushes a button
            style.set_font(button, 9)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(self.title_label)
        texts.addWidget(self.status_label)
        buttons = QVBoxLayout()
        buttons.setSpacing(1)
        buttons.addWidget(self.no_reading_button)
        buttons.addWidget(self.undo_button)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 1, 6, 1)
        layout.setSpacing(6)
        layout.addLayout(texts, 3)
        layout.addWidget(self.fields, 9)
        layout.addLayout(buttons)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.fields.save_requested.connect(self._on_enter)
        self.fields.no_reading_requested.connect(self._on_no_reading)
        self.no_reading_button.clicked.connect(self._on_no_reading)
        self.fields.undo_requested.connect(self.undo_requested)
        self.undo_button.clicked.connect(lambda: self.undo_requested.emit())
        self.fields.focus_changed.connect(lambda _on: self._on_focus())
        self.fields.edited.connect(lambda: self.set_status(""))
        self._show_active()

    # ------------------------------------------------------------------ state

    @property
    def active(self) -> bool:
        """A field of the panel has the focus: the letter keys of the main window go there."""
        return self.fields.has_entry_focus()

    @property
    def busy(self) -> bool:
        """The user types now: another record does not take the panel."""
        return self.active and self.fields.changed

    def show_record(self, number: int, state: State | None, settings: ReferenceSettings) -> None:
        """Show a record. The texts of another record go; a text that the user typed for the
        same record and did not save stays."""
        self.fields.load(state, settings, keep_changed=number == self.number)
        if number != self.number:
            no_reading = state is not None and state.reading == NO_READING
            self.set_status(f"#{number:04d}: no reading" if no_reading else "")
        self.number = number
        self._show_active()

    def open(self, key: str | None = None) -> None:
        """Put the focus in the first field (or in the field ``key``)."""
        self.show()
        self._opening = True
        try:
            self.fields.focus_field(key)
        finally:
            self._opening = False
        self._on_focus()

    def reset_texts(self) -> None:
        """Show the stored values: the texts that the user typed go."""
        self.fields.load(self.fields.state, self.fields.settings)

    def warnings(self) -> str:
        """The range warnings of the shown values."""
        marks = self.fields.marks
        return " ".join(self.fields.mark_text(k) for k, m in marks.items() if m == "warning")

    def reset(self) -> None:
        """No session, or not in capture mode."""
        self.number = None
        self.fields.load(None, self.fields.settings)
        self.set_status("")
        self.hide()

    def set_status(self, text: str, level: str = "info") -> None:
        self.status_label.setText(text)
        self.status_label.setToolTip(text)
        self.status_label.setStyleSheet(f"color: {style.LEVEL_COLOURS[level]};")

    # ------------------------------------------------------------------ user actions

    def _on_enter(self) -> None:
        if self.number is None:
            return
        result = self.fields.collect()
        if result.errors:
            key, text = next(iter(result.errors.items()))
            self.set_status(f"Not saved. {text}", "error")
            self.fields.focus_field(key)
            return
        if not result.typed:
            self.leave_requested.emit()
            return
        self.set_status(" ".join(result.warnings.values()), "warning")
        self.save_requested.emit(self.number, result.values)

    def _on_no_reading(self) -> None:
        if self.number is not None:
            self.no_reading_requested.emit(self.number)

    # ------------------------------------------------------------------ display

    def _on_focus(self) -> None:
        active = self.active
        if active and not self._was_active and not self._opening:
            focus = self.window().focusWidget()
            self._was_active = True
            if isinstance(focus, ReferenceField):
                self.clicked.emit(focus.key)
        self._was_active = active
        self._show_active()
        marked = [k for k, mark in self.fields.marks.items() if mark]
        if active and marked and not self.status_label.text():
            level = self.fields.marks[marked[0]]
            self.set_status(self.fields.mark_text(marked[0]), level)

    def _show_active(self) -> None:
        name = "-" if self.number is None else f"#{self.number:04d}"
        if self.active:
            self.title_label.setText(f"Reference entry for {name}: Enter saves")
            css = f"border: 2px solid {FOCUS_COLOUR};"
        else:
            self.title_label.setText(f"Reference {name}: D opens")
            css = f"border: 2px solid {style.NEUTRAL};"
        self.setStyleSheet(f"QFrame#reference_panel {{ {css} border-radius: 4px; }}")

    def texts(self) -> Mapping[str, str]:
        return self.fields.texts()
