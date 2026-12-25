"""The shot browser window (issues #39 and #40, milestone 6).

``open_browser(parent, app_proxy, data_root)`` opens one non-modal window. The main window
opens it from the menu "Tools", "Shot browser", also without a session and while a session
records.

- Left: the sessions (several at a time) and the filters, with the count of the records.
- Middle: the records table (sortable, several rows at a time).
- Bottom, tab "Record": the selected record with the widgets of the last-shot view (images,
  checks, radar plot), read from the disk in a worker thread, the label editor, and the editor
  of the reference data (issue #140, ``browser_reference``).
- Bottom, tab "Labels": the labelling view (task V9-T2, ``label_panel``): the frames of the
  selected record with their image labels (annotations.json). It gets the record that the
  record tab read, only while the tab is shown.
- Bottom, tab "Review queue": the frames to look at (task V9-T4, ``review_panel``). A row
  shows its frame in the tab "Labels".
- Bottom, tab "Statistics": the statistics of the selected sessions, "Save CSV" and "Save
  report".
- "Export...": the export window for the records that the filter shows.

The data work runs in worker threads (``browser_jobs``): the index, the edits, the statistics,
the record files, the export. The capture never waits for the browser. Qt objects stay in the
UI thread. The records of the session that this app records go to the core as
``EditRecordLabels`` (contract RULE, ``browser_api.ProxyRunningSession``). The window reads
that session again after ``record_written``, ``labels_changed``, ``reference_changed`` and
``analysis_written`` (the
live analysis wrote the result of a record: the record tab and the statistics show the new
shot data, issue #92). "Read again" reads the selected sessions again: it finds the records
and the analysis results that another program wrote (for example the replay tool).

Keys (design 11): the keys of the main window do not operate in this window. Esc is Stop, as
in the other windows of the app: the window sends ``Stop()`` and stays open.
"""

from __future__ import annotations

import contextlib
import dataclasses
import inspect
import logging
import os
import time
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, QObject, Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from flopshot.storage import labels as lab
from flopshot.ui import style
from flopshot.ui.browser_api import DatasetApi, ProxyRunningSession, load_api
from flopshot.ui.browser_detail import DetailPanel, read_detail
from flopshot.ui.browser_edit import EditPanel
from flopshot.ui.browser_export import ExportDialog, default_export_folder
from flopshot.ui.browser_filters import FilterPanel, describe_filter
from flopshot.ui.browser_jobs import JobRunner
from flopshot.ui.browser_model import (
    COL_TIME,
    COL_VERDICT,
    RecordKey,
    RecordsModel,
    VerdictDelegate,
    is_synthetic,
    record_key,
    session_text,
    session_title,
)
from flopshot.ui.browser_reference import ReferenceEditPanel
from flopshot.ui.browser_stats import StatsPanel
from flopshot.ui.keys import DEFAULT_CLUBS
from flopshot.ui.label_panel import LabelPanel
from flopshot.ui.review_panel import ReviewPanel
from flopshot.ui.stop_path import StopRoute, send_stop, stop_route

log = logging.getLogger(__name__)

TITLE = "FlopShot: shot browser"
DEFAULT_SIZE = (1360, 840)
#: Wait after a record or a label change of the running session before the index reads it
#: again (several events in a row give one read; the writer completes the file first).
REFRESH_DELAY_MS = 400
#: The longest time from the first event to the read: a steady flow of events (a record each
#: 300 ms) must not hold the read back for ever.
REFRESH_MAX_WAIT_MS = 2000
#: Wait after a label change of the running session before the table shows it: the core
#: sends one ``LabelsChanged`` for each record of a bulk change, and the table is drawn once.
PATCH_DELAY_MS = 50
#: The longest wait for the answer of the core (``LabelEditResult``) after the last command or
#: answer. The core answers in its thread at once; the storage writer is not involved.
ANSWER_TIMEOUT_MS = 5000
NO_ANSWER_TEXT = "No answer from the session for {n} label changes. Look at the labels."
CLOSE_EDIT_TEXT = "Label changes are not complete. Wait, then close."
CLOSE_EXPORT_TEXT = "The export runs. Wait until it is complete, then close."
CLOSE_LABELS_TEXT = "Image labels are not written yet. Wait, then close."
CLOSE_REFERENCE_TEXT = "Reference data is not written yet. Wait, then close."
#: The history sources that undo can revert: a change of the user, and the automatic
#: false-trigger report of the tee watcher (source "auto").
USER_SOURCES = lab.CHANGE_SOURCES
IN_USE_HINT = "The session is in use by another FlopShot app. Close that app, then try again."
#: Read threads of the index (data-read F3: 1 thread on a slow disk 6.7 s, 4 threads 1.8 s for
#: 5000 records). Measure on the capture computer with tests/bench_dataset_index.py.
READ_THREADS = 4


def edit_result_text(result: Any, what: str) -> tuple[str, bool]:
    """(text, error) of an ``EditResult`` (the fields that it has)."""
    errors = getattr(result, "errors", None) or ()
    if isinstance(errors, str):
        errors = (errors,)
    ok = getattr(result, "ok", None)
    error = bool(errors) or ok is False
    text = getattr(result, "text", None)
    if isinstance(text, str) and text:
        return f"{what}: {text}", error  # the text of the result tells the errors too
    changed = None
    for name in ("changed", "written", "count", "records"):
        value = getattr(result, name, None)
        if isinstance(value, int) and not isinstance(value, bool):
            changed = value
            break
        if isinstance(value, Sequence) and not isinstance(value, str):
            changed = len(value)
            break
    text = f"{what}: done" if changed is None else f"{what}: {changed} records changed"
    if errors:
        text += ". " + " ".join(str(getattr(e, "text", e)) for e in errors)
    return text, error


def error_text(exc: BaseException) -> str:
    text = str(exc) or type(exc).__name__
    if type(exc).__name__ == "SessionInUseError" or "in use" in text:
        return f"{text} ({IN_USE_HINT})" if IN_USE_HINT not in text else text
    return text


def default_report_path(data_root: Path, sessions: Sequence[Any], suffix: str) -> Path:
    """``<data root>/reports/<date>_<name><suffix>``: the date and the name of the session,
    or today and the number of the sessions."""
    if len(sessions) == 1:
        folder = Path(sessions[0].folder).name
        date = folder[:10] if len(folder) >= 10 else datetime.now().strftime("%Y-%m-%d")
        name = sessions[0].name
    else:
        date = datetime.now().strftime("%Y-%m-%d")
        name = f"{len(sessions)}-sessions"
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in str(name)) or "sessions"
    return Path(data_root) / "reports" / f"{date}_{safe}{suffix}"


def _parameters(function: Any) -> set[str]:
    try:
        return set(inspect.signature(function).parameters)
    except (TypeError, ValueError):
        return set()


def folder_key(path: Any) -> str:
    """A key that compares two paths of one folder as equal (Windows: no case)."""
    return os.path.normcase(os.path.abspath(path))


def labels_match(record: Any, labels: Any) -> bool:
    """True if the summary shows these labels."""
    return (
        record.club == labels.club
        and record.ball == labels.ball
        and record.player == labels.player
        and (record.note or "") == (labels.note or "")
        and bool(record.false_trigger) == bool(labels.false_trigger)
        and bool(record.bad_capture) == bool(labels.bad_capture)
    )


def with_labels(record: Any, labels: Any) -> Any:
    """The summary with these labels (the record unchanged if it cannot take them)."""
    values: dict[str, Any] = {
        "club": labels.club,
        "ball": labels.ball,
        "player": labels.player,
        "note": labels.note,
        "false_trigger": bool(labels.false_trigger),
        "bad_capture": bool(labels.bad_capture),
    }
    if hasattr(record, "can_undo"):
        values["can_undo"] = lab.can_undo(labels)
    try:
        return dataclasses.replace(record, **values)
    except (TypeError, ValueError):
        return record


def overlay_labels(
    records: list[Any], folder: Path | None, known: dict[int, Any]
) -> tuple[list[Any], bool]:
    """The records with the labels that the core announced (``LabelsChanged``) for the
    records of the running session ``folder``. The storage writer writes labels.json after
    the event, so the index can read the old labels for a short time. Returns (records,
    changed); the same list if nothing changed."""
    if folder is None or not known:
        return records, False
    own = folder_key(folder)
    out: list[Any] | None = None
    for row, record in enumerate(records):
        labels = known.get(record.number)
        if labels is None or labels_match(record, labels):
            continue
        if folder_key(record.session_folder) != own:
            continue
        if out is None:
            out = list(records)
        out[row] = with_labels(record, labels)
    return (records, False) if out is None else (out, True)


def row_ranges(rows: Iterable[int]) -> list[tuple[int, int]]:
    """(first, last) of each run of consecutive rows (sorted)."""
    ranges: list[tuple[int, int]] = []
    for row in sorted(rows):
        if ranges and ranges[-1][1] == row - 1:
            ranges[-1] = (ranges[-1][0], row)
        else:
            ranges.append((row, row))
    return ranges


#: The cache key of the total in the statistics cache.
_TOTAL = ""


def stats_job(
    sessions: Sequence[Any],
    records: Sequence[Any],
    stats_of: Callable[[Any], Any],
    cache: dict[str, tuple[tuple[Any, ...], Any]],
) -> tuple[list[tuple[Any, Any]], Any]:
    """Worker thread: (session summary, statistics) of each session, and the total.

    One pass groups the records by session. ``cache`` (session folder -> (records,
    statistics)) keeps the statistics of a session whose records did not change: equal
    tuples of the same summary objects compare by identity, so the test is cheap. The total
    is calculated again only if a session changed."""
    groups: dict[str, list[Any]] = {}
    for r in records:
        groups.setdefault(str(Path(r.session_folder)), []).append(r)
    fresh: dict[str, tuple[tuple[Any, ...], Any]] = {}
    per_session: list[tuple[Any, Any]] = []
    changed = False
    for session in sessions:
        key = str(Path(session.folder))
        own = tuple(groups.get(key, ()))
        hit = cache.get(key)
        if hit is not None and hit[0] == own:
            stats = hit[1]
        else:
            stats, changed = stats_of(own), True
        fresh[key] = (own, stats)
        per_session.append((session, stats))
    keys = tuple(str(Path(s.folder)) for s in sessions)
    hit = cache.get(_TOTAL)
    if len(per_session) == 1:
        total = per_session[0][1]
    elif not changed and hit is not None and hit[0] == keys:
        total = hit[1]
    else:
        total = stats_of(records)
    fresh[_TOTAL] = (keys, total)
    cache.clear()
    cache.update(fresh)
    return per_session, total


class BrowserWindow(QWidget):
    """The shot browser. Use ``open_browser``."""

    #: This window sends ``Stop()`` for Esc itself: the main window sends no second one.
    SENDS_STOP_ON_ESC = True

    def __init__(
        self,
        parent: QWidget | None,
        app_proxy: Any,
        data_root: Path,
        api: DatasetApi | None = None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.proxy = app_proxy
        self.data_root = Path(data_root)
        self.api = api or load_api()
        self.setWindowTitle(TITLE)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.runner = JobRunner(self)
        self._closed = False
        self.index: Any = None  # the DataIndex; used only in the index lane
        self.sessions: list[Any] = []
        self.selected_sessions: list[Path] = []
        self.all_records: list[Any] = []
        self.stats: list[tuple[Any, Any]] = []  # (SessionSummary, SessionStats)
        self.stats_total: Any = None
        self._stats_cache: dict[str, tuple[tuple[Any, ...], Any]] = {}  # index lane only
        self.own_folder: Path | None = self._running_folder()
        self._session_proxy: ProxyRunningSession | None = None  # made in _set_own_folder
        self.export_dialog: ExportDialog | None = None
        self._question: QMessageBox | None = None
        self._not_sent: list[str] = []
        # Edits (each one a job of the index lane). An edit with records of the running
        # session waits until the core answered all commands of the edit before it (it starts
        # from the labels of their LabelsChanged): ``_deferred``.
        self._edit_jobs = 0
        self._running_job = False
        self._deferred: list[tuple[str, list[Any], Callable[[Any], Any], tuple[str, ...]]] = []
        self._pending: dict[int, int] = {}  # request -> record number
        self._edit_fields: tuple[str, ...] = ()  # the fields of the running-session edit
        self._edit_keys: frozenset[RecordKey] = frozenset()  # and its records
        self._batch: dict[str, Any] | None = None  # the running-session edit that waits
        # The fields to show from the records after the next read (a change that was refused
        # or failed), with the records of the change: only if the editor still shows them.
        self._reset_after_read: dict[str, frozenset[RecordKey]] = {}
        self._problems_shown: tuple[str, ...] = ()
        self._records_generation = 0
        self._detail_generation = 0
        self._detail_key: RecordKey | None = None
        self._detail_state = ""
        self._detail_shown: tuple[Any, Any] | None = None  # (summary, Detail) of the record tab
        self._sessions_loaded = False
        self._selection: list[Any] | None = None  # the selected records (cache)
        self._build()
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(REFRESH_DELAY_MS)
        self._refresh_timer.timeout.connect(self.refresh_running)
        self._refresh_since = 0.0
        self._patch_timer = QTimer(self)
        self._patch_timer.setSingleShot(True)
        self._patch_timer.setInterval(PATCH_DELAY_MS)
        self._patch_timer.timeout.connect(self._show_live_labels)
        self._answer_timer = QTimer(self)
        self._answer_timer.setSingleShot(True)
        self._answer_timer.setInterval(ANSWER_TIMEOUT_MS)
        self._answer_timer.timeout.connect(self.on_no_answer)
        self._set_own_folder(self.own_folder)
        self._connections: list[tuple[Any, Callable[..., None]]] = []
        events = getattr(app_proxy, "events", None)
        for name, slot in (
            ("record_written", self.on_record_written),
            ("labels_changed", self.on_labels_changed),
            # The signal of the event ``AnalysisWritten`` (issue #91 adds it to ``UiEvents``).
            # An events object without the signal gives no connection and no error.
            ("analysis_written", self.on_analysis_written),
            ("label_edit_result", self.on_label_edit_result),
            ("labels_not_written", self.on_labels_not_written),
            ("reference_changed", self.on_reference_changed),
            ("app_started", self.on_app_started),
            ("app_ended", self.on_app_ended),
        ):
            signal = getattr(events, name, None)
            if signal is not None:
                signal.connect(slot)
                self._connections.append((signal, slot))
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self._fit_to_screen()
        self.load_sessions()

    # ================================================================== layout

    def _fit_to_screen(self) -> None:
        width, height = DEFAULT_SIZE
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            width, height = min(width, area.width()), min(height, area.height())
        self.resize(width, height)

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        main = QSplitter(Qt.Orientation.Horizontal)
        main.addWidget(self._build_left())
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(self._build_table())
        self.tabs = QTabWidget()
        record_tab = QWidget()
        record_layout = QHBoxLayout(record_tab)
        record_layout.setContentsMargins(0, 0, 0, 0)
        self.detail = DetailPanel()
        self.edit_panel = EditPanel()
        self.edit_panel.ask = self.ask
        self.edit_panel.edit_requested.connect(self.on_edit_requested)
        self.edit_panel.undo_requested.connect(self.on_undo_requested)
        self.edit_panel.mark_requested.connect(self.on_mark_requested)
        record_layout.addWidget(self.detail, 1)
        # The editor of the reference data (issue #140) is next to the label editor.
        self.reference_panel = ReferenceEditPanel()
        self.reference_panel.submit = self.runner.submit
        self.reference_panel.changed.connect(self.on_reference_written)
        self.side_tabs = QTabWidget()
        self.side_tabs.setFixedWidth(330)
        self.side_tabs.addTab(self.edit_panel, "Labels")
        self.side_tabs.addTab(self.reference_panel, "Reference")
        record_layout.addWidget(self.side_tabs)
        self.stats_panel = StatsPanel()
        self.stats_panel.save_csv_requested.connect(self.save_csv)
        self.stats_panel.save_report_requested.connect(self.save_report)
        self.tabs.addTab(record_tab, "Record")
        self.label_panel = LabelPanel()
        self.label_panel.submit = self.runner.submit
        self.label_panel.step_record = self.step_record
        self.label_panel.post = self.runner.post
        self.label_panel.selected_records = self.selected_records
        # The VLM settings (V10-T2) are in the preference store of the main window. Without a
        # main window (tests) they are not kept.
        self.label_panel.settings_store = getattr(self.parentWidget(), "store", None)
        self.tabs.addTab(self.label_panel, "Labels")
        self.review_panel = ReviewPanel()
        self.review_panel.submit = self.runner.submit
        self.review_panel.records = lambda: list(self.model.records)
        self.review_panel.open_entry = self.open_review_entry
        self.label_panel.next_review = self.next_review
        self.tabs.addTab(self.review_panel, "Review queue")
        self.tabs.addTab(self.stats_panel, "Statistics")
        self.tabs.currentChanged.connect(lambda *_: self._show_labels())
        right.addWidget(self.tabs)
        right.setStretchFactor(0, 2)
        right.setStretchFactor(1, 3)
        right.setSizes([250, 510])
        main.addWidget(right)
        main.setStretchFactor(0, 0)
        main.setStretchFactor(1, 1)
        main.setSizes([350, 1010])
        layout.addWidget(main, 1)
        bottom = QHBoxLayout()
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.stop_hint = QLabel("Esc: Stop")
        self.stop_hint.setToolTip("Esc sends stop to the controller, as in all windows of the app")
        bottom.addWidget(self.message, 1)
        bottom.addWidget(self.stop_hint)
        layout.addLayout(bottom)
        self._set_edit_lists()

    def _build_left(self) -> QWidget:
        left = QWidget()
        layout = QVBoxLayout(left)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        header.addWidget(QLabel("Sessions"))
        self.reload_button = QPushButton("Read again")
        self.reload_button.setToolTip(
            "Read the sessions in the data root again, and the records and the shot data of "
            "the selected sessions"
        )
        self.reload_button.clicked.connect(lambda *_: self.read_again())
        header.addStretch(1)
        header.addWidget(self.reload_button)
        layout.addLayout(header)
        self.session_find = QLineEdit()
        self.session_find.setPlaceholderText("Find a session by name")
        self.session_find.setClearButtonEnabled(True)
        self.session_find.textChanged.connect(self._filter_session_list)
        layout.addWidget(self.session_find)
        self.session_list = QListWidget()
        self.session_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.session_list.itemSelectionChanged.connect(self.on_sessions_selected)
        self.session_list.setMinimumHeight(80)
        layout.addWidget(self.session_list, 1)
        self.filters = FilterPanel()
        self.filters.changed.connect(self.apply_filter)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.filters)
        layout.addWidget(scroll, 3)
        layout.addWidget(self.filters.footer)
        self.export_button = QPushButton("Export the shown records...")
        self.export_button.clicked.connect(self.open_export)
        layout.addWidget(self.export_button)
        left.setMinimumWidth(320)
        return left

    def _build_table(self) -> QWidget:
        self.model = RecordsModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(24)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setSortIndicator(COL_TIME, Qt.SortOrder.DescendingOrder)
        self.table.setItemDelegateForColumn(COL_VERDICT, VerdictDelegate(self.table))
        self.table.setSortingEnabled(True)
        for column, width in enumerate((140, 50, 150, 80, 70, 60, 70, 90, 80, 150, 170)):
            self.table.setColumnWidth(column, width)
        selection = self.table.selectionModel()
        selection.selectionChanged.connect(self.on_table_selection)
        self.model.layoutChanged.connect(self._forget_selection)
        selection.currentRowChanged.connect(lambda *_: self.load_detail())
        return self.table

    def _set_edit_lists(self) -> None:
        """The club and player choices: the lists of the main window and the loaded values."""
        prefs = getattr(self.parentWidget(), "prefs", None)
        clubs = list(getattr(prefs, "clubs", None) or DEFAULT_CLUBS)
        players = list(getattr(prefs, "players", None) or [])
        clubs += sorted({r.club for r in self.all_records if r.club} - set(clubs))
        players += sorted({r.player for r in self.all_records if r.player} - set(players))
        self.edit_panel.set_lists(clubs, players)

    # ================================================================== messages and keys

    def show_message(self, text: str, error: bool = False) -> None:
        self.message.setStyleSheet(f"color: {style.LEVEL_COLOURS['error']};" if error else "")
        self.message.setText(text)
        self.message.setToolTip("")

    def ask(self, text: str, answer: Callable[[bool], None]) -> None:
        """A yes/no question that is not modal: the Stop button of the main window and Esc
        stay usable. ``answer(yes)`` follows when the user clicks (No for Esc and the close
        button). One question at a time: a second one gets No. Tests replace this method."""
        if self._question is not None:
            self._question.raise_()
            answer(False)
            return
        buttons = QMessageBox.StandardButton
        box = QMessageBox(QMessageBox.Icon.Question, "FlopShot", text, buttons.Yes | buttons.No)
        box.setParent(self, Qt.WindowType.Dialog)
        box.setWindowModality(Qt.WindowModality.NonModal)
        box.setDefaultButton(buttons.No)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._question = box

        def finished(result: int) -> None:
            self._question = None
            if not self._closed:
                answer(result == buttons.Yes.value)

        box.finished.connect(finished)
        box.show()
        box.raise_()

    def stop(self) -> None:
        """Esc: only ``Stop()`` (design 11; stop_path.py). Never raises. A Stop that was not
        sent is shown as an error."""
        result = send_stop(self.proxy)
        self.show_message(result.text, error=not result.sent)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        """Esc in this window sends ``Stop()`` (the one Stop path, stop_path.py). The other
        keys of the main window do nothing here (the main window takes only the keys of its
        own window)."""
        if self._closed:
            return False
        route = stop_route(self, obj, event)
        if route is StopRoute.OWN:
            self.stop()
            return True  # the window stays open; no widget gets the key
        if route is StopRoute.DIALOG:
            self.stop()  # a dialog of this window: it gets the key too (for example to close)
        return False

    # ================================================================== sessions

    def _running_folder(self) -> Path | None:
        if getattr(self.proxy, "state", "none") not in ("running", "ending"):
            return None
        session = getattr(self.proxy, "session", None)
        folder = getattr(session, "folder", session)
        return None if folder is None else Path(folder)

    def _index(self) -> Any:
        """Index lane: the DataIndex (made at the first job), with ``READ_THREADS``."""
        if self.index is None:
            make = self.api.DataIndex
            if "read_threads" in _parameters(make):
                self.index = make(self.data_root, read_threads=READ_THREADS)
            else:  # the contract signature only
                self.index = make(self.data_root)
        return self.index

    def load_sessions(self, refresh: Iterable[Path] = ()) -> None:
        """Read the list of the sessions (index lane). ``refresh``: read these sessions again
        first."""
        folders = list(refresh)

        def job() -> tuple[list[Any], Any]:
            index = self._index()
            for folder in folders:
                index.refresh(folder)
            return list(index.sessions()), getattr(index, "problems", None)

        self.runner.submit("index", job, self.on_sessions, self.on_index_error)

    def read_again(self) -> None:
        """The button "Read again": the list of the sessions, and the records of the selected
        sessions (new records, label changes and analysis results of another program)."""
        folders = list(self.selected_sessions)
        self.load_sessions(folders)
        if folders:
            self.load_records()
        self.reference_panel.read_again()

    def on_index_error(self, exc: BaseException) -> None:
        self.show_message(f"The data root cannot be read: {error_text(exc)}", error=True)

    def on_sessions(self, result: tuple[list[Any], Any]) -> None:
        sessions, problems = result
        self.sessions = sorted(sessions, key=lambda s: str(s.start_utc or ""), reverse=True)
        keep = set(self.selected_sessions)
        if not self._sessions_loaded:
            self._sessions_loaded = True
            keep = self._default_selection()
        self.session_list.blockSignals(True)
        self.session_list.clear()
        for session in self.sessions:
            item = QListWidgetItem(session_text(session, self.own_folder))
            item.setData(Qt.ItemDataRole.UserRole, str(session.folder))
            item.setToolTip(str(session.folder))
            self.session_list.addItem(item)
            item.setSelected(Path(session.folder) in keep)
        self.session_list.blockSignals(False)
        self._apply_find(self.session_find.text())
        if not self.sessions:
            self.show_message(f"No session in {self.data_root}.")
        self.on_sessions_selected()

    def _default_selection(self) -> set[Path]:
        """The running session, else the newest real session, else the newest session. A
        synthetic session is not selected first: the user selects it (shot record format,
        section 6.1)."""
        if self.own_folder is not None:
            return {self.own_folder}
        real = [s for s in self.sessions if not is_synthetic(s)]
        first = real[0] if real else (self.sessions[0] if self.sessions else None)
        return {Path(first.folder)} if first is not None else set()

    def _filter_session_list(self, text: str) -> None:
        """The Find box: show only the sessions with the text. A session that the box hides
        is not selected (its records leave the table, the statistics and the export); it
        is selected again when the box shows it again."""
        self._apply_find(text)
        if self._sessions_loaded:
            self.on_sessions_selected()

    def _apply_find(self, text: str) -> None:
        text = text.strip().lower()
        for row in range(self.session_list.count()):
            item = self.session_list.item(row)
            item.setHidden(bool(text) and text not in item.text().lower())

    def selected_session_summaries(self) -> list[Any]:
        chosen = set(self.selected_sessions)
        return [s for s in self.sessions if Path(s.folder) in chosen]

    def select_sessions(self, folders: Iterable[Path]) -> None:
        """Select these sessions in the list (as the user)."""
        wanted = {Path(f) for f in folders}
        self.session_list.blockSignals(True)
        for row in range(self.session_list.count()):
            item = self.session_list.item(row)
            item.setSelected(Path(item.data(Qt.ItemDataRole.UserRole)) in wanted)
        self.session_list.blockSignals(False)
        self.on_sessions_selected()

    def on_sessions_selected(self) -> None:
        folders = [
            Path(item.data(Qt.ItemDataRole.UserRole))
            for item in self.session_list.selectedItems()
            if not item.isHidden()
        ]
        if folders == self.selected_sessions and self.all_records:
            return
        self.selected_sessions = folders
        self.load_records()

    # ================================================================== records

    def load_records(self) -> None:
        """Read the records of the selected sessions (index lane), then the statistics."""
        self._records_generation += 1
        generation = self._records_generation
        folders = list(self.selected_sessions)
        if not folders:
            self._set_records(generation, [])
            return

        def job() -> tuple[list[Any], Any]:
            index = self._index()
            records = list(index.records(folders))
            return records, getattr(index, "problems", None)

        def done(result: tuple[list[Any], Any]) -> None:
            records, problems = result
            if generation == self._records_generation:
                self._show_problems(folders, problems)
            self._set_records(generation, records)

        self.runner.submit("index", job, done, self.on_index_error)

    def _show_problems(self, folders: Sequence[Path], problems: Any) -> None:
        """The damaged records of the selected sessions (once for each new set): the number
        and the paths in the message line, each path and its reason in the tooltip."""
        if isinstance(problems, int):
            found = [f"{problems} records"] if problems else []
        else:
            chosen = {str(Path(f)) for f in folders}
            found = []
            for p in problems or ():
                where = getattr(p, "path", None)
                if where is None:  # only a text: it cannot be given to a session
                    found.append(str(p))
                    continue
                path = Path(where)
                if any(str(parent) in chosen for parent in path.parents) or str(path) in chosen:
                    found.append(f"{path}: {getattr(p, 'text', '')}".rstrip(": "))
        key = tuple(found)
        if not found or key == self._problems_shown:
            self._problems_shown = key if found else ()
            return
        self._problems_shown = key
        names = ", ".join(Path(f.split(": ")[0]).name for f in found[:3])
        more = f" and {len(found) - 3} more" if len(found) > 3 else ""
        self.show_message(
            f"{len(found)} damaged records were skipped: {names}{more}. "
            "Hold the pointer on this text for the paths.",
            True,
        )
        self.message.setToolTip("\n".join(found))

    def _set_records(self, generation: int, records: list[Any]) -> None:
        if generation != self._records_generation:
            return  # an older read: a newer one follows
        records, _changed = overlay_labels(records, self.own_folder, self._known_labels())
        self.all_records = records
        self.filters.set_values(records)
        self._set_edit_lists()
        self.apply_filter()
        if self._reset_after_read:
            shown = {record_key(r) for r in self.edit_panel.records}
            names = [n for n, keys in self._reset_after_read.items() if shown and shown <= keys]
            self.edit_panel.reset_fields(sorted(names))
            self._reset_after_read.clear()
        self.load_stats(generation)

    def current_filter(self) -> Any:
        return self.api.Filter(sessions=set(self.selected_sessions), **self.filters.filter_fields())

    def filter_description(self) -> str:
        names = [s.name for s in self.selected_session_summaries()]
        return describe_filter(self.filters.filter_fields(), names)

    def apply_filter(self) -> None:
        """Show the records that the filter lets through; keep the selection."""
        keys = {record_key(r) for r in self.selected_records()}
        current = self.current_record()
        current_key = None if current is None else record_key(current)
        shown = self.api.apply(self.all_records, self.current_filter()) if self.all_records else []
        self.model.set_records(shown)
        self.filters.set_count(len(shown), len(self.all_records))
        self.export_button.setEnabled(bool(shown))
        self._select_keys(keys, current_key)
        self._selection = None
        if not self.selected_sessions:
            self.detail.show_none("Select one or more sessions")
        self.on_table_selection()

    def _select_keys(self, keys: set[RecordKey], current: RecordKey | None) -> None:
        selection_model = self.table.selectionModel()
        selection = QItemSelection()
        last = self.model.columnCount() - 1
        for first, end in row_ranges(self.model.rows_of(keys)):  # one range for each run
            selection.select(self.model.index(first, 0), self.model.index(end, last))
        selection_model.blockSignals(True)
        flags = QItemSelectionModel.SelectionFlag
        selection_model.select(selection, flags.ClearAndSelect | flags.Rows)
        row = None if current is None else self.model.row_of(current)
        if row is not None:
            selection_model.setCurrentIndex(self.model.index(row, 0), flags.NoUpdate)
        else:
            selection_model.clearCurrentIndex()
        selection_model.blockSignals(False)
        self.table.viewport().update()

    def selected_records(self) -> list[Any]:
        """The selected records, in the order of the rows. Read from the selection model once
        for each change of the selection or of the rows."""
        if self._selection is None:
            rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
            self._selection = [
                r for r in (self.model.record_at(row) for row in rows) if r is not None
            ]
        return list(self._selection)

    def _forget_selection(self, *_args: Any) -> None:
        self._selection = None

    def current_record(self) -> Any:
        index = self.table.selectionModel().currentIndex()
        record = self.model.record_at(index.row()) if index.isValid() else None
        selected = self.selected_records()
        if record is not None and any(r is record for r in selected):
            return record
        return selected[0] if len(selected) == 1 else None  # never a record not selected

    def select_rows(self, rows: Iterable[int]) -> None:
        """Select these rows of the table (as the user); the first one is the current row."""
        rows = list(rows)
        selection_model = self.table.selectionModel()
        flags = QItemSelectionModel.SelectionFlag
        selection_model.clearSelection()
        for n, row in enumerate(rows):
            index = self.model.index(row, 0)
            if n == 0:
                selection_model.setCurrentIndex(index, flags.Select | flags.Rows)
            else:
                selection_model.select(index, flags.Select | flags.Rows)

    def on_table_selection(self, *_args: Any) -> None:
        self._selection = None
        self.edit_panel.show_records(self.selected_records())
        self._show_reference()
        self.load_detail()

    # ================================================================== detail

    def load_detail(self) -> None:
        """Read the shown record from the disk (detail lane). Only the newest request counts.
        The files of a record do not change (format section 3), except labels.json, and an
        analysis result can arrive after the record: for the record that the panel shows
        already, only the labels and the shot data (from the index) change."""
        summary = self.current_record()
        if summary is None:
            self._detail_generation += 1
            self._detail_key = None
            selected = len(self.selected_records())
            text = f"{selected} records selected" if selected else "No record selected"
            self.detail.show_none(text)
            self._detail_shown = None
            self._show_labels(text)
            return
        key = record_key(summary)
        self.detail.live_labels = self._live_labels(summary)
        if key == self._detail_key and self._detail_state in ("loading", "shown"):
            self.detail.update_summary(summary)
            return
        self._detail_generation += 1
        generation = self._detail_generation
        self._detail_key, self._detail_state = key, "loading"
        self._detail_shown = None
        self.detail.show_loading(summary)
        self._show_labels("Loading")
        folder = Path(summary.folder)

        def done(detail: Any) -> None:
            if generation == self._detail_generation:
                self._detail_state = "shown"
                self.detail.show_record(self.detail.summary or summary, detail)
                self._detail_shown = (summary, detail)
                self._show_labels()

        def failed(exc: BaseException) -> None:
            if generation == self._detail_generation:
                self._detail_state = "error"
                self.detail.show_error(self.detail.summary or summary, error_text(exc))
                self._show_labels(f"The record cannot be read: {error_text(exc)}")

        self.runner.submit("detail", lambda: read_detail(folder), done, failed)

    def _show_reference(self) -> None:
        """Give the selected record to the editor of the reference data (one record only)."""
        selected = self.selected_records()
        self.reference_panel.running = self._running()
        self.reference_panel.show_record(selected[0] if len(selected) == 1 else None)

    def on_reference_changed(self, event: Any) -> None:
        """The core wrote reference data of the running session (also of the main window)."""
        number, own = getattr(event, "number", None), self.own_folder
        if own is None or number is None or event.queued or not event.ok:
            return
        self.reference_panel.on_reference_changed(number, own)
        self._schedule_refresh()  # the table and the filters

    def on_reference_written(self, folder: Path, text: str, error: bool) -> None:
        """The editor of the reference data wrote a file: the index reads the session again. The
        record can leave the table (filter), thus the message shows in the window too."""
        self.show_message(text, error)
        if self._closed:
            return
        self.load_sessions([folder])
        self.load_records()

    # ================================================================== labelling view

    def _show_labels(self, text: str = "No record selected") -> None:
        """Give the record of the record tab to the labelling view, if its tab is shown."""
        panel = self.label_panel
        if self.tabs.currentWidget() is not panel:
            return
        panel.set_running(self._running())
        shown = self._detail_shown
        if shown is None:
            if panel.summary is not None or panel.title.text() != text:
                panel.show_none(text)
        elif panel.summary is None or record_key(panel.summary) != record_key(shown[0]):
            panel.show_record(shown[0], shown[1].record)
        panel.activate()

    def step_record(self, step: int) -> bool:
        """The labelling view goes to the next (+1) or previous (-1) row of the table."""
        index = self.table.selectionModel().currentIndex()
        row = (index.row() if index.isValid() else -1) + step
        if not 0 <= row < self.model.rowCount():
            return False
        self.select_rows([row])
        self.table.scrollTo(self.model.index(row, 0))
        return True

    def open_review_entry(self, entry: Any) -> None:
        """Show a frame of the review queue in the labelling view."""
        panel = self.label_panel
        rows = [
            row
            for row, record in enumerate(self.model.records)
            if folder_key(record.folder) == folder_key(entry.folder)
        ]
        if not rows:
            self.show_message(f"Record #{entry.number:04d} is not in the table (filter).", True)
            return
        key = (entry.camera, entry.frame)
        shown = panel.summary is not None and folder_key(panel.summary.folder) == folder_key(
            entry.folder
        )
        if shown:
            panel.show_key(key)
        else:
            panel.target_frame = key
        self.tabs.setCurrentWidget(panel)
        if not shown:
            self.select_rows([rows[0]])
            self.table.scrollTo(self.model.index(rows[0], 0))
        panel.activate()

    def next_review(self) -> bool:
        panel = self.label_panel
        frame = panel.frame()
        folder = None if panel.summary is None else Path(panel.summary.folder)
        return self.review_panel.next_after(folder, None if frame is None else frame.key)

    # ================================================================== edits

    def _set_own_folder(self, folder: Path | None) -> None:
        """The session that this app records (None: no session). One ``ProxyRunningSession``
        for each session: it keeps the labels that the core announced."""
        self.own_folder = folder
        proxy = self._session_proxy
        if folder is None:
            self._session_proxy = None
        elif proxy is None or proxy.folder != folder:
            self._session_proxy = ProxyRunningSession(
                folder, self.runner.post, self.proxy.command, self.on_not_sent, self.on_sent
            )

    def _running(self) -> ProxyRunningSession | None:
        return self._session_proxy if self.own_folder is not None else None

    def _live_labels(self, summary: Any) -> Any:
        """The labels that the core announced for this record of the running session, or
        None."""
        own = self.own_folder
        if own is None or folder_key(summary.session_folder) != folder_key(own):
            return None
        return self._known_labels().get(summary.number)

    def _known_labels(self) -> dict[int, Any]:
        proxy = self._running()
        return {} if proxy is None else proxy.known()

    def on_sent(self, request: int, number: int) -> None:
        """UI thread: the core got a command; its answer follows."""
        if self._closed:
            return  # sent at the close: the core has it; no answer is needed
        self._pending[request] = number
        if self._batch is not None:
            self._batch["sent"] += 1
        self._answer_timer.start()

    def on_not_sent(self, number: int, why: str) -> None:
        """UI thread: the core did not get the change of a record of the running session."""
        if self._closed:
            return
        text = f"The label change of record #{number:04d} was not sent. {why}"
        self._not_sent.append(text)
        self._reset_fields(self._edit_fields, self._edit_keys)
        self.show_message(text, True)

    def _reset_fields(self, fields: Sequence[str], records: Iterable[Any]) -> None:
        """Show these fields from the records after the next read (see ``_set_records``)."""
        keys = frozenset(r if isinstance(r, tuple) else record_key(r) for r in records)
        for name in fields:
            self._reset_after_read[name] = self._reset_after_read.get(name, frozenset()) | keys

    def edit_busy(self) -> bool:
        """An edit job waits or runs, or an edit waits for the answer to an edit before it."""
        return bool(self._edit_jobs or self._deferred)

    def _touches_running(self, records: Sequence[Any]) -> bool:
        running = self._running()
        if running is None:
            return False
        own = folder_key(running.folder)
        return any(folder_key(r.session_folder) == own for r in records)

    def _edit(
        self,
        what: str,
        records: Sequence[Any],
        work: Callable[[Any], Any],
        fields: Sequence[str] = (),
    ) -> None:
        """Run an edit in the index lane, then read the changed sessions again. An edit with
        records of the running session waits for the answers to the edit before it."""
        if not records:
            return
        records = list(records)
        if self._touches_running(records) and (self._running_job or self._pending):
            self._deferred.append((what, records, work, tuple(fields)))
            self.show_message(f"{what}: waits for the answer to the change before it.")
            return
        self._start_edit(what, records, work, tuple(fields))

    def _start_edit(
        self, what: str, records: list[Any], work: Callable[[Any], Any], fields: tuple[str, ...]
    ) -> None:
        running = self._running()
        touches = self._touches_running(records)
        folders = list(dict.fromkeys(Path(r.session_folder) for r in records))
        if touches:
            self._running_job = True
            self._edit_fields = fields
            self._edit_keys = frozenset(record_key(r) for r in records)
            self._batch = {"what": what, "sent": 0, "refused": [], "text": ""}

        def job() -> Any:
            index = self._index()
            editor = self.api.Editor(index, running)
            try:
                return work(editor)
            finally:
                for folder in folders:
                    index.refresh(folder)

        def finish() -> None:
            self._edit_jobs -= 1
            if touches:
                self._running_job = False

        def done(result: Any) -> None:
            # The commands to the core of this edit went before this result (one queue).
            finish()
            text, error = edit_result_text(result, what)
            if error:
                self._reset_fields(fields, records)
            if self._not_sent:
                text, error = " ".join([text + ".", *self._not_sent]), True
                self._not_sent.clear()
            batch = self._batch if touches else None
            if batch is None:
                self.show_message(text, error)
            else:
                batch["text"], batch["error"] = text, error
                if self._pending:
                    self.show_message(f"{text}. Wait for the answer of the session.", error)
                else:
                    self._finish_batch()
            self.load_sessions()
            self.load_records()
            self._next_edit()

        def failed(exc: BaseException) -> None:
            finish()
            if touches and not self._pending:
                self._batch = None
            self._reset_fields(fields, records)
            self.show_message(f"{what}: not done. {error_text(exc)}", error=True)
            self.load_records()
            self._next_edit()

        self._edit_jobs += 1
        self.show_message(f"{what}: wait.")
        self.runner.submit("index", job, done, failed)

    def _next_edit(self) -> None:
        """Start the edits that waited, while no edit of the running session waits for an
        answer."""
        while self._deferred and not self._closed:
            what, records, work, fields = self._deferred[0]
            if self._touches_running(records) and (self._running_job or self._pending):
                return
            self._deferred.pop(0)
            self._start_edit(what, records, work, fields)

    def on_label_edit_result(self, event: Any) -> None:
        """The answer of the core to one ``EditRecordLabels`` of this window."""
        request = getattr(event, "request", None)
        if request not in self._pending:
            return
        del self._pending[request]
        batch = self._batch
        if not getattr(event, "ok", True):
            text = str(getattr(event, "text", "") or "")
            self._reset_fields(self._edit_fields, self._edit_keys)
            if batch is not None:
                batch["refused"].append(text)
            else:
                self.show_message(text, True)
        if self._pending:
            self._answer_timer.start()
            return
        self._answer_timer.stop()
        self._answers_complete()

    def _answers_complete(self) -> None:
        if self._batch is not None and not self._running_job:
            self._finish_batch()  # else the job is not done: its result shows the text
        if self._reset_after_read:
            self.load_records()
        self._next_edit()

    def _finish_batch(self) -> None:
        """All answers of the running-session edit are in, and its job is done: the text."""
        batch, self._batch = self._batch, None
        if batch is None:
            return
        refused: list[str] = batch["refused"]
        text = batch["text"] or batch["what"]
        if refused:
            text = (
                f"{text}. The session refused {len(refused)} of {batch['sent']} changes: "
                f"{refused[0]}"
            )
        elif batch["sent"]:
            text = f"{text}. The session took the changes."
        self.show_message(text, bool(refused) or bool(batch.get("error")))

    def on_no_answer(self) -> None:
        """No answer of the core for ``ANSWER_TIMEOUT_MS``: show it; do not wait more."""
        if not self._pending or self._closed:
            return
        count = len(self._pending)
        self._pending.clear()
        self._batch = None
        self._reset_fields(self._edit_fields, self._edit_keys)
        self.show_message(NO_ANSWER_TEXT.format(n=count), True)
        self.load_records()
        self._next_edit()

    def on_labels_not_written(self, event: Any) -> None:
        """labels.json of a record of the running session was not written."""
        number = getattr(event, "number", None)
        proxy = self._running()
        if proxy is None or number is None:
            return
        if getattr(event, "forgotten", True):
            proxy.forget(number)  # the disk has the labels; read them again
        self.show_message(
            f"labels.json of record #{number:04d} was not written: {getattr(event, 'text', '')}",
            True,
        )
        self._schedule_refresh()

    def on_edit_requested(self, name: str, value: Any, records: Any = None) -> None:
        records = self.selected_records() if records is None else list(records)
        edit = self.api.LabelEdit(name, value)
        what = f"{name} = {'-' if value is None else value}"
        if len(records) > 1:
            what += f" for {len(records)} records"
        self._edit(what, records, lambda editor: editor.apply(records, edit), (name,))

    def on_undo_requested(self, records: Any = None) -> None:
        records = self.selected_records() if records is None else list(records)
        if len(records) != 1:
            return
        record = records[0]
        self._edit(
            f"Undo #{record.number:04d}",
            records,
            lambda editor: editor.undo(record),
            ("club", "ball", "player", "note", "reports.false_trigger", "reports.bad_capture"),
        )

    def on_mark_requested(self, bad: bool, records: Any = None) -> None:
        records = self.selected_records() if records is None else list(records)
        what = f"Mark {'bad' if bad else 'good'} ({len(records)} records)"
        self._edit(
            what,
            records,
            lambda editor: editor.mark_bad(records, bad),
            ("reports.bad_capture",),
        )

    # ================================================================== statistics

    def load_stats(self, generation: int) -> None:
        """The statistics of the selected sessions (index lane).

        The job groups the records by session in one pass. A session whose records did not
        change keeps its statistics (cache of the index lane): after a record of the running
        session, only that session and the total are calculated again."""
        sessions = self.selected_session_summaries()
        records = list(self.all_records)
        if not sessions:
            self.stats, self.stats_total = [], None
            self.stats_panel.show_text("Select one or more sessions.")
            return
        stats_of = self.api.session_stats
        cache = self._stats_cache

        def job() -> tuple[list[tuple[Any, Any]], Any]:
            return stats_job(sessions, records, stats_of, cache)

        def done(result: tuple[list[tuple[Any, Any]], Any]) -> None:
            if generation != self._records_generation:
                return
            self.stats, self.stats_total = result
            columns = [(session_title(s), st) for s, st in self.stats]
            self.stats_panel.show_stats(columns, self.stats_total)

        def failed(exc: BaseException) -> None:
            self.stats_panel.show_text(f"No statistics: {error_text(exc)}")

        if not self.stats:
            self.stats_panel.show_text("Statistics: wait.")
        self.runner.submit("index", job, done, failed)

    def ask_save_path(
        self, title: str, default: Path, pattern: str, done: Callable[[Path], None]
    ) -> None:
        """A file name to write: ``done(path)`` after the user selects it (nothing if the
        user cancels). The Qt dialog is not modal (the Stop button of the main window stays
        usable), and Esc in it stops (design 11); a native dialog would not give the key to
        the app. Tests replace this method."""
        dialog = QFileDialog(self, title, str(default), pattern)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.selectFile(str(default))
        dialog.setWindowModality(Qt.WindowModality.NonModal)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.fileSelected.connect(lambda path: done(Path(path)) if path else None)
        dialog.show()
        dialog.raise_()

    def _save(self, what: str, default: Path, pattern: str, write: Callable[[Path], Any]) -> None:
        if not self.stats:
            return
        self.ask_save_path(
            f"Save the {what}", default, pattern, lambda path: self._write_file(what, path, write)
        )

    def _write_file(self, what: str, path: Path, write: Callable[[Path], Any]) -> None:
        if self._closed:
            return

        def job() -> Any:
            path.parent.mkdir(parents=True, exist_ok=True)
            return write(path)

        def done(result: Any) -> None:
            written = result if isinstance(result, str | Path) else path
            self.stats_panel.show_result(f"The {what} is saved: {written}")

        def failed(exc: BaseException) -> None:
            self.stats_panel.show_result(f"The {what} was not saved: {error_text(exc)}", True)

        self.stats_panel.show_result(f"The {what} is written: wait.")
        self.runner.submit("files", job, done, failed)

    def save_csv(self) -> None:
        stats = [st for _s, st in self.stats]
        default = default_report_path(self.data_root, [s for s, _ in self.stats], ".csv")
        write_csv = self.api.write_csv
        self._save("CSV file", default, "CSV files (*.csv)", lambda p: write_csv(stats, p))

    def save_report(self) -> None:
        stats = [st for _s, st in self.stats]
        records = list(self.all_records)
        default = default_report_path(self.data_root, [s for s, _ in self.stats], ".html")
        write_report = self.api.write_report
        self._save(
            "report", default, "HTML pages (*.html)", lambda p: write_report(stats, records, p)
        )

    # ================================================================== export

    def open_export(self) -> ExportDialog | None:
        dialog = self.export_dialog
        if dialog is not None and dialog.running:
            dialog.show()
            dialog.raise_()
            return dialog
        records = list(self.model.records)
        dialog = ExportDialog(
            self,
            self.runner,
            self.api,
            records,
            self.filter_description(),
            default_export_folder(self.data_root),
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.export_dialog = dialog
        dialog.destroyed.connect(lambda *_: self._forget_export(dialog))
        dialog.show()
        dialog.raise_()
        return dialog

    def _forget_export(self, dialog: ExportDialog) -> None:
        if self.export_dialog is dialog:
            self.export_dialog = None

    # ================================================================== core events

    def on_app_started(self, event: Any) -> None:
        self._set_own_folder(self._running_folder())
        if self.own_folder is not None and not self.selected_sessions:
            self._sessions_loaded = False  # select the new session
        self.load_sessions()

    def on_app_ended(self, _event: Any) -> None:
        ended = self.own_folder
        self._set_own_folder(None)
        if self._pending:  # the core answered all commands before its end; this is a guard
            self.show_message(NO_ANSWER_TEXT.format(n=len(self._pending)), True)
            self._pending.clear()
        self._batch = None
        self._answer_timer.stop()
        self._refresh_timer.stop()
        self.load_sessions([ended] if ended is not None else [])
        if ended is not None and ended in self.selected_sessions:
            self.load_records()
        self._next_edit()  # the edits that waited: the browser writes them itself now

    def on_record_written(self, event: Any) -> None:
        if getattr(event, "number", None) is not None and self.own_folder is not None:
            self._schedule_refresh()

    def on_analysis_written(self, event: Any) -> None:
        """The live analysis wrote the result file of a record of the session that this app
        records (event ``AnalysisWritten``, with ``number``). The index reads the session
        again: it reads only the records whose result files changed. Then the record tab and
        the statistics show the new shot data. The read is the same one as after a new
        record, thus a record and its result that come close together give one read."""
        if getattr(event, "ok", True) is False:
            return  # no file was written: the record has no new result
        if getattr(event, "number", None) is not None and self.own_folder is not None:
            self._schedule_refresh()

    def _schedule_refresh(self) -> None:
        """Read the running session ``REFRESH_DELAY_MS`` after the last event, but not later
        than ``REFRESH_MAX_WAIT_MS`` after the first one."""
        now = time.monotonic()
        if not self._refresh_timer.isActive():
            self._refresh_since = now
            self._refresh_timer.start(REFRESH_DELAY_MS)
            return
        left_ms = int((self._refresh_since - now) * 1000) + REFRESH_MAX_WAIT_MS
        self._refresh_timer.start(max(0, min(REFRESH_DELAY_MS, left_ms)))

    def on_labels_changed(self, event: Any) -> None:
        """Keep the new labels; show them a little later in one update of the table (a bulk
        change gives one event for each record), and read the session again later (the
        writer writes labels.json after this event)."""
        if self.own_folder is None:
            return
        labels = getattr(event, "labels", None)
        number = getattr(event, "number", None)
        proxy = self._running()
        if labels is not None and number is not None and proxy is not None:
            proxy.remember(number, labels)
            if not self._patch_timer.isActive():
                self._patch_timer.start()
        self._schedule_refresh()

    def _show_live_labels(self) -> None:
        if self._closed:
            return
        records, changed = overlay_labels(self.all_records, self.own_folder, self._known_labels())
        if changed:
            self.all_records = records
            self.apply_filter()

    def refresh_running(self) -> None:
        """Read the running session again (index lane), then the shown records."""
        folder = self.own_folder
        if folder is None or self._closed:
            return
        self.load_sessions([folder])
        if folder in self.selected_sessions:
            self.load_records()

    # ================================================================== close

    def close_refusal(self) -> str | None:
        """The reason why the window cannot close now, or None. The export must complete,
        and no label change may be lost (an edit job that waits or runs). A draft of the
        labelling view is written first; the close then waits for that write."""
        self.label_panel.flush()
        dialog = self.export_dialog
        if dialog is not None and dialog.running:
            return CLOSE_EXPORT_TEXT
        if self.edit_busy():
            return CLOSE_EDIT_TEXT
        if self.label_panel.busy or self.review_panel.busy:
            return CLOSE_LABELS_TEXT
        if self.reference_panel.busy:
            return CLOSE_REFERENCE_TEXT
        return None

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt name)
        reason = self.close_refusal()
        if reason is not None:
            self.show_message(reason, True)
            event.ignore()
            return
        self._shutdown()
        super().closeEvent(event)

    def _shutdown(self) -> None:
        if self._closed:
            return
        # The commands to the core that the edits posted go now (the runner calls them also
        # after it closed). The answers are not needed: the core has the commands.
        self.runner.drain()
        self._closed = True
        self._refresh_timer.stop()
        self._patch_timer.stop()
        self._answer_timer.stop()
        self._pending.clear()
        for signal, slot in self._connections:
            with contextlib.suppress(RuntimeError, TypeError):
                signal.disconnect(slot)
        self._connections.clear()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self.runner.close()
        _open_windows.discard(self)

    @property
    def closed(self) -> bool:
        """True after the close (also for a window whose construction failed)."""
        return getattr(self, "_closed", True)


# Windows without a parent stay referenced here until they close.
_open_windows: set[BrowserWindow] = set()


def find_browser(parent: QWidget | None) -> BrowserWindow | None:
    candidates: list[BrowserWindow] = list(_open_windows)
    if parent is not None:
        candidates += parent.findChildren(BrowserWindow)
    for window in candidates:
        if not window.closed:
            return window
    return None


def open_browser(
    parent: QWidget | None, app_proxy: Any, data_root: Path, *, api: DatasetApi | None = None
) -> None:
    """Open the shot browser, or bring the open one to the front (one window only).

    ``api``: the dataset functions (default: ``flopshot.dataset``; tests give a fake)."""
    window = find_browser(parent)
    if window is None:
        window = BrowserWindow(parent, app_proxy, Path(data_root), api)
        if parent is None:
            _open_windows.add(window)
    window.show()
    window.raise_()
    window.activateWindow()
