"""The editor of the reference data in the shot browser (issue #140; design section 10.2).

It is the side tab "Reference" of the record tab. It shows the values of ``reference.json`` of
the selected record in the fields of the reference panel (``ReferenceFields``: the same keys and
the same parse rules) and changes them: Enter or "Save" (all the values), "No reading",
"Clear" and "Undo". Esc in a field is Stop: the event filter of the browser window takes it.

The files are read and written only in a worker lane of the browser, through
``dataset.reference_edit.ReferenceEditor``. While a write waits, the buttons do not operate.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from flopshot.dataset import reference_edit as edit
from flopshot.dataset.reference_edit import ReferenceData, ReferenceEditor
from flopshot.dataset.reference_entry import reading_text
from flopshot.storage import reference as ref
from flopshot.storage.reference import Command
from flopshot.ui import style
from flopshot.ui.browser_edit import record_identity
from flopshot.ui.reference_panel import ReferenceFields

#: The worker lane of the reads and the writes (as the labelling view): a write that waits for
#: the running session does not stop the index.
LANE = "detail"
NOTHING_TYPED_TEXT = "Nothing typed: nothing saved. Push Clear to remove the data."


class ReferenceEditPanel(QGroupBox):
    """``submit``: ``JobRunner.submit`` (the window sets it)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Reference data", parent)
        self.submit: Callable[..., bool] | None = None
        self.running: Any = None  # the RunningSession of the browser, or None
        self.summary: Any = None
        self.data: ReferenceData | None = None
        self.pending = 0  # writes that wait or run
        self._generation = 0
        self.title = QLabel("No record selected")
        self.title.setWordWrap(True)
        self.reading = QLabel("")
        self.reading.setWordWrap(True)
        self.fields = ReferenceFields(columns=3)
        self.save_button = QPushButton("Save")
        self.save_button.setToolTip("Save all the values (Enter in a field)")
        self.no_reading_button = QPushButton("No reading")
        self.no_reading_button.setToolTip("The device did not read the shot (Ctrl+D in a field)")
        self.clear_button = QPushButton("Clear")
        self.clear_button.setToolTip("Remove the reference data of the record")
        self.undo_button = QPushButton("Undo")
        self.undo_button.setToolTip("Undo the last change (Ctrl+Z in a field). Again: redo.")
        self.message = QLabel("")
        self.message.setWordWrap(True)
        buttons = QGridLayout()
        for index, button in enumerate(self.buttons()):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            buttons.addWidget(button, index // 2, index % 2)
        layout = QVBoxLayout(self)
        layout.addWidget(self.title)
        layout.addWidget(self.reading)
        layout.addWidget(self.fields)
        layout.addLayout(buttons)
        layout.addWidget(self.message)
        layout.addStretch(1)
        self.fields.save_requested.connect(self.save)
        self.fields.no_reading_requested.connect(self.no_reading)
        self.fields.undo_requested.connect(self.undo)
        self.save_button.clicked.connect(lambda: self.save())
        self.no_reading_button.clicked.connect(lambda: self.no_reading())
        self.clear_button.clicked.connect(lambda: self.clear())
        self.undo_button.clicked.connect(lambda: self.undo())
        self._show()

    def buttons(self) -> tuple[QPushButton, ...]:
        return (self.save_button, self.no_reading_button, self.clear_button, self.undo_button)

    @property
    def busy(self) -> bool:
        """A change is not written yet."""
        return self.pending > 0

    # ------------------------------------------------------------------ the record

    def show_record(self, summary: Any) -> None:
        """The selected record, or None (no record, or more than one)."""
        same = (
            summary is not None
            and self.summary is not None
            and record_identity(summary) == record_identity(self.summary)
        )
        self.summary = summary
        if same:
            return
        self._generation += 1
        self.data = None
        self.show_message("")
        self._show()
        self.read_again()

    def read_again(self, *, replace: bool = False) -> None:
        """Read the file (worker lane). ``replace``: a text that the user typed goes too (after
        a write, and after a conflict)."""
        summary = self.summary
        if summary is None or self.submit is None:
            return
        generation = self._generation
        editor = ReferenceEditor(self.running)
        session, folder = Path(summary.session_folder), Path(summary.folder)

        def done(data: ReferenceData) -> None:
            if generation != self._generation:
                return
            first = self.data is None
            self.data = data
            if data.problems:
                self.show_message("; ".join(data.problems), error=True)
            self._show(keep=not (first or replace))

        def failed(exc: BaseException) -> None:
            if generation == self._generation:
                self.data = None
                self._show()
                self.show_message(f"The reference data cannot be read: {exc}", error=True)

        self.submit(LANE, lambda: editor.read(session, folder), done, failed)

    def _show(self, *, keep: bool = False) -> None:
        """The stored values. ``keep``: the texts that the user typed stay."""
        data, summary = self.data, self.summary
        self.title.setText(
            "Select one record"
            if summary is None
            else f"{summary.session_name}  #{summary.number:04d}"
        )
        state = None if data is None else data.reference.state
        settings = self.fields.settings if data is None else data.settings
        has_data = data is not None and ref.has_data(data.reference)
        ball = state.ball if state is not None and has_data else None
        self.fields.load(state, settings, ball=ball, keep_changed=keep)
        self.reading.setText("" if data is None else reading_text(state, limit=2))
        self._enable()

    def _enable(self) -> None:
        data = self.data
        on = data is not None and not self.busy
        self.fields.setEnabled(data is not None)
        self.save_button.setEnabled(on)
        self.no_reading_button.setEnabled(on)
        self.clear_button.setEnabled(on and data is not None and ref.has_data(data.reference))
        self.undo_button.setEnabled(on and data is not None and ref.can_undo(data.reference))

    def show_message(self, text: str, error: bool = False) -> None:
        self.message.setStyleSheet(f"color: {style.LEVEL_COLOURS['error']};" if error else "")
        self.message.setText(text)

    # ------------------------------------------------------------------ changes

    def save(self) -> None:
        if self.data is None or self.busy:
            return
        result = self.fields.collect()
        if result.errors:
            key, text = next(iter(result.errors.items()))
            self.show_message(f"Not saved. {text}", error=True)
            self.fields.focus_field(key)
            return
        if not result.typed:
            self.show_message(NOTHING_TYPED_TEXT)
            return
        warnings = " ".join(result.warnings.values())
        self._change(lambda data: edit.set_values(data, result.values), "saved", warnings)

    def no_reading(self) -> None:
        self._change(edit.set_no_reading, "no reading")

    def clear(self) -> None:
        self._change(edit.clear, "removed")

    def undo(self) -> None:
        self._change(edit.undo, "undone")

    def _change(
        self, make: Callable[[ReferenceData], Command], what: str, warnings: str = ""
    ) -> None:
        data, summary = self.data, self.summary
        if data is None or summary is None or self.submit is None or self.busy:
            return
        try:
            command = make(data)
        except (ValueError, LookupError, ref.ConflictError) as exc:
            self.show_message(str(exc), error=True)
            return
        editor = ReferenceEditor(self.running)
        session, folder = Path(summary.session_folder), Path(summary.folder)
        number, kind = summary.number, summary.kind
        generation = self._generation

        def job() -> Any:
            return editor.submit(session, number, kind, folder, command)

        def done(result: Any) -> None:
            self.pending -= 1
            if generation != self._generation:
                self._enable()
                return
            if result.errors:
                self.show_message(result.errors[0].text, error=True)
            elif result.submitted:
                self.show_message(f"#{number:04d}: the change waits for the record.")
            else:
                self.show_message(f"#{number:04d}: {what}. {warnings}".strip())
            self._enable()
            # The new data only after a write and after a conflict. Else the typed texts stay:
            # the user can push Save again.
            conflict = any(
                e.text == edit.CONFLICT_TEXT.format(number=number) for e in result.errors
            )
            self.read_again(replace=bool(result.written) or conflict)

        def failed(exc: BaseException) -> None:
            self.pending -= 1
            self._enable()
            if generation == self._generation:
                self.show_message(f"Not written: {exc}", error=True)

        self.pending += 1
        self._enable()
        self.show_message("Wait.")
        if not self.submit(LANE, job, done, failed):
            self.pending -= 1

    # ------------------------------------------------------------------ core events

    def on_reference_changed(self, number: int, folder: Path) -> None:
        """The reference data of a record of the running session changed (the reference panel of
        the main window)."""
        summary = self.summary
        if summary is None or summary.number != number or self.busy:
            return  # a change of this editor reads the file again itself
        if edit.same_folder(Path(summary.session_folder), folder):
            self.read_again()
