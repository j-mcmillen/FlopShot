"""The editor of the reference data in the shot browser (issue #140; design section 10.2).

It is the side tab "Reference" of the record tab. It shows the values of ``reference.json`` of
the selected record in the fields of the reference panel (``ReferenceFields``: the same keys and
the same parse rules) and changes them: Enter or "Save" (all the values), "No reading",
"Clear" and "Undo". Esc in a field is Stop: the event filter of the browser window takes it.

Below the editor, a table compares each stored value with the FlopShot value that the report
``flopshot-compare-reference`` uses (issue #144; ``dataset.reference_view`` gives the values and the
texts). The panel reads the analysis results of the selected record itself: the check of the report
is stricter than the check of the index. The table takes no focus and no key.

The files are read and written only in a worker lane of the browser, through
``dataset.reference_edit.ReferenceEditor``. While a write waits, the buttons do not operate.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from flopshot.dataset import reference_edit as edit
from flopshot.dataset.reference_edit import ReferenceData, ReferenceEditor
from flopshot.dataset.reference_entry import SHORT_TITLES, reading_text
from flopshot.dataset.reference_view import (
    ReferenceRow,
    entry_text,
    reference_rows,
    report_shot_data,
)
from flopshot.dataset.shotdata import ShotData, no_shot_data
from flopshot.storage import reference as ref
from flopshot.storage.reference import Command
from flopshot.ui import style
from flopshot.ui.browser_edit import record_identity
from flopshot.ui.fit import ElidedLabel
from flopshot.ui.reference_panel import ReferenceFields

#: The worker lane of the reads and the writes (as the labelling view): a write that waits for
#: the running session does not stop the index.
LANE = "detail"
NOTHING_TYPED_TEXT = "Nothing typed: nothing saved. Push Clear to remove the data."


COMPARE_COLUMNS = ("Value", "Device", "Kind", "FlopShot", "Diff.")
COMPARE_TIPS = (
    "The value of the reference device",
    "The value as the device showed it",
    "Measured or calculated by the device, from the published data of the manufacturer",
    "The value of the best analysis result of FlopShot that agrees with the format",
    "FlopShot minus reference, with the sign of FlopShot. Grey: it does not count in the report, "
    "because one of the two values is not measured, or because the record has the report false "
    "trigger or bad capture. The sign rules of the device are not "
    "confirmed on the device.",
)
#: The smallest height of the table: the header and two rows.
COMPARE_MIN_HEIGHT = 72


class CompareTable(QTableWidget):
    """The reference data and the FlopShot values of one record (no focus, no selection)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, len(COMPARE_COLUMNS), parent)
        self.setHorizontalHeaderLabels(list(COMPARE_COLUMNS))
        for column, tip in enumerate(COMPARE_TIPS):
            self.horizontalHeaderItem(column).setToolTip(tip)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(20)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().setMinimumSectionSize(20)
        self.setMinimumHeight(COMPARE_MIN_HEIGHT)
        style.set_font(self, 9)
        style.set_font(self.horizontalHeader(), 9)

    def show_rows(self, rows: list[ReferenceRow]) -> None:
        self.setRowCount(len(rows))
        for row, r in enumerate(rows):
            title = SHORT_TITLES.get(r.key, r.title)
            kind = {ref.MEASURED: "meas.", ref.CALCULATED: "calc."}.get(r.kind, r.kind)
            for column, text in enumerate((title, r.device, kind, r.flopshot, r.difference)):
                item = QTableWidgetItem(text)
                item.setToolTip(r.tip)
                if column == COMPARE_COLUMNS.index("Diff.") and not r.counts:
                    item.setForeground(QBrush(QColor(style.MUTED)))
                self.setItem(row, column, item)


class ReferenceEditPanel(QGroupBox):
    """``submit``: ``JobRunner.submit`` (the window sets it). ``changed``: a write ended (the
    session folder, the message, True for an error): the index must read the session again."""

    changed = Signal(object, str, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Reference data", parent)
        self.submit: Callable[..., bool] | None = None
        self.running: Any = None  # the RunningSession of the browser, or None
        self.summary: Any = None
        self.data: ReferenceData | None = None
        self.shot_data: ShotData = no_shot_data()  # of the report, for the comparison table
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
        self.origin = ElidedLabel()  # how the data came
        self.origin.setStyleSheet(f"color: {style.MUTED};")
        layout.addWidget(self.origin)
        self.compare = CompareTable()
        layout.addWidget(self.compare, 1)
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
            self._show_compare()  # the reports can be new
            self._read_shot_data()  # the analysis result can be new
            return
        self._generation += 1
        self.data = None
        self.shot_data = no_shot_data()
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

        def done(result: tuple[ReferenceData, ShotData]) -> None:
            if generation != self._generation:
                return
            first = self.data is None
            data, self.shot_data = result
            self.data = data
            if data.problems:
                self.show_message("; ".join(data.problems), error=True)
            self._show(keep=not (first or replace))

        def failed(exc: BaseException) -> None:
            if generation == self._generation:
                self.data = None
                self._show()
                self.show_message(f"The reference data cannot be read: {exc}", error=True)

        def job() -> tuple[ReferenceData, ShotData]:
            return editor.read(session, folder), report_shot_data(folder)

        self.submit(LANE, job, done, failed)

    def _read_shot_data(self) -> None:
        """Read the analysis results of the same record again (worker lane)."""
        if self.submit is None:
            return
        generation, folder = self._generation, Path(self.summary.folder)

        def done(shot_data: ShotData) -> None:
            if generation == self._generation:
                self.shot_data = shot_data
                self._show_compare()

        self.submit(LANE, lambda: report_shot_data(folder), done)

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
        self._show_compare()
        self._enable()

    def _show_compare(self) -> None:
        state = ref.NO_DATA if self.data is None else self.data.reference.state
        self.origin.setText(entry_text(state))
        summary = self.summary
        reported = summary is not None and (summary.false_trigger or summary.bad_capture)
        self.compare.show_rows(reference_rows(state, self.shot_data, reported=reported))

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
            if result.errors:
                text = result.errors[0].text
            elif result.submitted:
                text = f"#{number:04d}: the change waits for the record."
            else:
                text = f"#{number:04d}: {what}. {warnings}".strip()
            if generation != self._generation:
                self._enable()
                self.changed.emit(session, text, bool(result.errors))
                return
            self.show_message(text, error=bool(result.errors))
            self._enable()
            self.changed.emit(session, text, bool(result.errors))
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
