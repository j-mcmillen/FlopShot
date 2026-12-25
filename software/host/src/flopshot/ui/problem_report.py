"""The window "Save a problem report" (menu Help; issue #423; capture app design, section 12.2).

The window shows the content of the report before the save: the session, the records, each file
of the zip with its size, and the text of a file as the zip gets it (without the personal data).
``flopshot.problemreport`` makes the list and the zip. All the file work is in worker threads
(``JobRunner``). The window is not modal: the main window and its Stop button stay usable, also
while a session records. The window sends nothing over the network.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from flopshot import problemreport
from flopshot.problemreport import ReportEntry, ReportOptions
from flopshot.ui import style
from flopshot.ui.browser_jobs import JobRunner

TITLE = "FlopShot: save a problem report"
ABOUT_TEXT = (
    "The report is one zip file on this computer. The app never uploads it: you decide who gets "
    "it. The app replaces the user name, the user folder, the computer name and the player "
    "names. Your notes stay in the report. Look at the files below before you send the report."
)
IMAGES_TEXT = "Images and radar data of the records"
IMAGES_WARNING = "The images can show persons. The app copies them without a change."
NO_SESSION_TEXT = "(no session)"
SAVING_TEXT = "The app writes the report. Wait."
CLOSE_TEXT = "Problem report: the app writes the zip file. Wait, then close again."


def _nothing() -> list[Any]:
    return []


@dataclass
class ReportSources:
    """The functions that give the data of the app to the report. The window calls them in the
    UI thread when it opens. It calls ``log_files`` again in a worker thread at the save: the log
    can rotate while the window is open. The defaults give nothing."""

    log_files: Callable[[], Sequence[Path]] = _nothing
    settings: Callable[[], Mapping[str, object]] = dict
    cameras: Callable[[], Sequence[Mapping[str, object]]] = _nothing


def size_text(size: int) -> str:
    if size < 1000:
        return f"{size} B"
    if size < 1_000_000:
        return f"{size / 1000:.0f} kB"
    return f"{size / 1_000_000:.1f} MB"


class ProblemReportDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        data_root: Path,
        *,
        session_dir: Path | None = None,
        sources: ReportSources | None = None,
    ) -> None:
        """``session_dir``: the session that runs now (the default selection)."""
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.data_root = Path(data_root)
        self.running_session = session_dir
        sources = sources or ReportSources()
        self._read_log_files = sources.log_files
        self._log_files = list(sources.log_files())
        self._settings = dict(sources.settings())
        self._cameras = list(sources.cameras())
        self.entries: list[ReportEntry] = []
        self.saving = False
        self.closed = False
        self._plan_number = 0  # an answer for an older selection is dropped
        self._ready = False  # ``entries`` agree with the selection
        self.runner = JobRunner(self)
        self._build()
        self.runner.submit(
            "index", lambda: problemreport.sessions(self.data_root), self._show_sessions
        )

    # ------------------------------------------------------------------ layout

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        about = QLabel(ABOUT_TEXT)
        about.setWordWrap(True)
        layout.addWidget(about)

        self.session_combo = QComboBox()
        self.session_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.session_combo.setMinimumContentsLength(20)
        self.records_list = QListWidget()
        self.images_check = QCheckBox(IMAGES_TEXT)
        self.images_check.setChecked(True)
        warning = QLabel(IMAGES_WARNING)
        warning.setWordWrap(True)
        warning.setStyleSheet(f"color: {style.WARNING};")
        left = QWidget()
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(QLabel("Session"))
        column.addWidget(self.session_combo)
        column.addWidget(QLabel("Records"))
        column.addWidget(self.records_list, 1)
        column.addWidget(self.images_check)
        column.addWidget(warning)

        self.entry_list = QTreeWidget()
        self.entry_list.setHeaderLabels(["File in the report", "Size", "Content"])
        self.entry_list.setRootIsDecorated(False)
        self.entry_list.setUniformRowHeights(True)
        self.text_view = QPlainTextEdit()
        self.text_view.setReadOnly(True)
        self.text_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(self.entry_list)
        right.addWidget(self.text_view)
        both = QSplitter(Qt.Orientation.Horizontal)
        both.addWidget(left)
        both.addWidget(right)
        both.setStretchFactor(0, 1)
        both.setStretchFactor(1, 3)
        layout.addWidget(both, 1)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.message)
        row = QHBoxLayout()
        self.total_label = QLabel()
        self.save_button = QPushButton("Save...")
        self.save_button.setEnabled(False)
        self.close_button = QPushButton("Close")
        for button in (self.save_button, self.close_button):
            button.setAutoDefault(False)
        row.addWidget(self.total_label, 1)
        row.addWidget(self.save_button)
        row.addWidget(self.close_button)
        layout.addLayout(row)

        self.session_combo.currentIndexChanged.connect(lambda _i: self._session_changed())
        self.records_list.itemChanged.connect(lambda _item: self.update_plan())
        self.images_check.toggled.connect(lambda _on: self.update_plan())
        self.entry_list.currentItemChanged.connect(lambda _new, _old: self._show_entry())
        self.save_button.clicked.connect(self.choose_target)
        self.close_button.clicked.connect(self.reject)
        self.resize(1000, 640)
        screen = self.screen()
        if screen is not None:
            self.resize(self.size().boundedTo(screen.availableGeometry().size()))

    def show_message(self, text: str, error: bool = False) -> None:
        self.message.setStyleSheet(f"color: {style.LEVEL_COLOURS['error']};" if error else "")
        self.message.setText(text)

    def _failed(self, exc: BaseException) -> None:
        self.show_message(f"The report has an error: {type(exc).__name__}: {exc}", error=True)

    # ------------------------------------------------------------------ session and records

    def _show_sessions(self, found: list[Path]) -> None:
        running = self.running_session
        if running is not None:
            found = [running, *(p for p in found if p != running)]
        self.session_combo.blockSignals(True)
        for folder in found:
            text = f"{folder.name} (runs now)" if folder == running else folder.name
            self.session_combo.addItem(text, folder)
        self.session_combo.addItem(NO_SESSION_TEXT, None)
        self.session_combo.setCurrentIndex(0)
        self.session_combo.blockSignals(False)
        self._session_changed()

    def session_dir(self) -> Path | None:
        return self.session_combo.currentData()

    def _session_changed(self) -> None:
        folder = self.session_dir()
        self._not_ready()
        if folder is None:
            self._show_records([])
            return

        def show(found: list[str]) -> None:
            if folder == self.session_dir():
                self._show_records(found)

        self.runner.submit(
            "index", lambda: problemreport.session_records(folder), show, self._failed
        )

    def _show_records(self, found: Sequence[str]) -> None:
        self.records_list.blockSignals(True)
        self.records_list.clear()
        for index, name in enumerate(found):
            item = QListWidgetItem(name)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            on = index < problemreport.DEFAULT_RECORDS
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            self.records_list.addItem(item)
        self.records_list.blockSignals(False)
        self.update_plan()

    def records(self) -> list[str]:
        items = [self.records_list.item(i) for i in range(self.records_list.count())]
        return [i.text() for i in items if i.checkState() == Qt.CheckState.Checked]

    # ------------------------------------------------------------------ the list of the files

    def options(self) -> ReportOptions:
        return ReportOptions(
            session_dir=self.session_dir(),
            records=self.records(),
            images=self.images_check.isChecked(),
            log_files=self._log_files,
            settings=self._settings,
            cameras=self._cameras,
        )

    def _not_ready(self) -> None:
        self._ready = False
        self._plan_number += 1
        self.save_button.setEnabled(False)

    def update_plan(self) -> None:
        self._not_ready()
        number, options = self._plan_number, self.options()

        def show(entries: list[ReportEntry]) -> None:
            if number == self._plan_number:
                self._show_plan(entries)

        self.runner.submit("index", lambda: problemreport.plan(options), show, self._failed)

    def _show_plan(self, entries: list[ReportEntry]) -> None:
        old = self.entry_list.currentItem()
        selected = old.text(0) if old is not None else problemreport.REPORT_JSON
        self.entries = entries
        self.entry_list.blockSignals(True)
        self.entry_list.clear()
        current = None
        for entry in entries:
            size = size_text(entry.size) if entry.included else "-"
            item = QTreeWidgetItem([entry.name, size, entry.note])
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.entry_list.addTopLevelItem(item)
            if entry.name == selected:
                current = item
        self.entry_list.setCurrentItem(current or self.entry_list.topLevelItem(0))
        self.entry_list.blockSignals(False)
        for column in (0, 1):
            self.entry_list.resizeColumnToContents(column)
        included = [e for e in entries if e.included]
        total = size_text(sum(e.size for e in included))
        self.total_label.setText(f"{len(included)} files, {total} before the compression")
        self._ready = True
        self.save_button.setEnabled(not self.saving)
        self._show_entry()

    def _show_entry(self) -> None:
        index = self.entry_list.indexOfTopLevelItem(self.entry_list.currentItem())
        if not 0 <= index < len(self.entries):
            self.text_view.clear()
            return
        entry = self.entries[index]

        def show(text: str) -> None:
            now = self.entry_list.indexOfTopLevelItem(self.entry_list.currentItem())
            if 0 <= now < len(self.entries) and self.entries[now] is entry:
                self.text_view.setPlainText(text)

        self.runner.submit("detail", lambda: problemreport.preview_text(entry), show, self._failed)

    # ------------------------------------------------------------------ save

    def default_target(self) -> Path:
        place = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        return Path(place or Path.home()) / problemreport.default_file_name()

    def ask_save_path(self, default: Path, done: Callable[[Path], None]) -> None:
        """``done(path)`` after the user selects the file. The dialog is not modal and not the
        native one: Esc in it stops the strobe (design 11). Tests replace this method."""
        dialog = QFileDialog(self, "Save the problem report", str(default), "Zip files (*.zip)")
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.setDefaultSuffix("zip")
        dialog.selectFile(str(default))
        dialog.setWindowModality(Qt.WindowModality.NonModal)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.fileSelected.connect(lambda path: done(Path(path)) if path else None)
        dialog.show()
        dialog.raise_()

    def choose_target(self) -> None:
        if self._ready and not self.saving:
            self.ask_save_path(self.default_target(), self.save_to)

    def save_to(self, target: Path) -> None:
        if self.saving or self.closed:
            return
        if not self._ready:  # the selection changed while the file dialog was open
            self.show_message("The list of the files changes. Push Save again.", error=True)
            return
        entries, options, number = list(self.entries), self.options(), self._plan_number
        read_log_files = self._read_log_files

        def progress(done: int, count: int) -> None:
            self.runner.post(lambda: self._show_progress(done, count))

        def job() -> tuple[Path, list[ReportEntry]]:
            problem = problemreport.target_problem(target, self.data_root)
            if problem:
                raise ValueError(problem)
            now, logs = entries, list(read_log_files())
            if logs:  # empty: the folder cannot be read now
                now = problemreport.with_new_logs(entries, options, logs)
            return problemreport.write(now, target, progress=progress), now

        def saved(result: tuple[Path, list[ReportEntry]]) -> None:
            path, now = result
            if number == self._plan_number and [e.name for e in now] != [e.name for e in entries]:
                self._show_plan(now)  # the list shows the files that are in the zip
            self._saved(path)

        self._set_saving(True)
        self.show_message(SAVING_TEXT)
        self.runner.submit("files", job, saved, self._not_saved)

    def _show_progress(self, done: int, count: int) -> None:
        self.progress.setRange(0, max(1, count))
        self.progress.setValue(done)

    def _set_saving(self, on: bool) -> None:
        self.saving = on
        self.progress.setVisible(on)
        self.save_button.setEnabled(not on and self._ready)
        self.close_button.setEnabled(not on)

    def _saved(self, path: Path) -> None:
        self._set_saving(False)
        self.show_message(f"The report is saved: {path}")

    def _not_saved(self, exc: BaseException) -> None:
        self._set_saving(False)
        self.show_message(f"The report was not saved: {exc}", error=True)

    # ------------------------------------------------------------------ close

    def done(self, result: int) -> None:
        """Each close comes here (Close, Esc, the close button of the window)."""
        if self.saving:
            self.show_message(SAVING_TEXT)
            return
        if not self.closed:
            self.closed = True
            self.runner.close()
        super().done(result)
        self.deleteLater()


def saving_report(parent: QWidget) -> ProblemReportDialog | None:
    """The window that writes a zip now, or None. The main window does not close then."""
    return next((d for d in parent.findChildren(ProblemReportDialog) if d.saving), None)


def open_problem_report(
    parent: QWidget,
    data_root: Path,
    *,
    session_dir: Path | None = None,
    sources: ReportSources | None = None,
) -> ProblemReportDialog:
    """Open the window, or bring the open one to the front (one window only)."""
    for dialog in parent.findChildren(ProblemReportDialog):
        if not dialog.closed:
            break
    else:
        dialog = ProblemReportDialog(parent, data_root, session_dir=session_dir, sources=sources)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog
