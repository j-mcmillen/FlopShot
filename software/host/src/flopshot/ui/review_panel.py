"""The review queue in the shot browser: tab "Review queue" (task V9-T4, issue #109).

The tab lists the frames that a person must look at (``flopshot.labelling.review``) for the
records that the filter shows. A double click (or Enter) on a row shows that frame in the
labelling view (tab "Labels"). In the labelling view, the key N shows the next frame of the
queue.

The queue is made in a worker of the browser (the "files" lane): it reads ``shot.json`` and
``annotations.json`` of each record. It is a picture of the files at that time: "Make the
queue" makes it again.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from flopshot.labelling import review

Job = Callable[[], Any]
COLUMNS = ("Record", "Session", "Frame", "Reasons", "Details")


class ReviewTable(QTableWidget):
    """Enter opens the selected row (as a double click)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, len(COLUMNS), parent)
        self.on_enter: Callable[[], None] = lambda: None

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.on_enter()
            event.accept()
            return
        super().keyPressEvent(event)


class ReviewPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        #: The browser runs the jobs (``JobRunner.submit``). None: in this thread (tests).
        self.submit: Callable[..., Any] | None = None
        #: The records that the filter shows (the browser table).
        self.records: Callable[[], list[Any]] = lambda: []
        #: Show an entry in the labelling view.
        self.open_entry: Callable[[review.Entry], None] = lambda _entry: None
        self.entries: list[review.Entry] = []
        self.queue: review.Queue | None = None
        self.stop: threading.Event | None = None
        self.generation = 0
        self.last_row = -1  # the row that the view showed last
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.build_button = QPushButton("Make the queue")
        self.build_button.setToolTip(
            "Read the image labels of the records that the filter shows and list the frames to "
            "look at"
        )
        self.build_button.clicked.connect(lambda *_: self.build())
        top.addWidget(self.build_button)
        self.reason_boxes: dict[review.Reason, QCheckBox] = {}
        for reason in review.Reason:
            box = QCheckBox(review.REASON_TEXT[reason])
            box.setChecked(True)
            box.toggled.connect(lambda *_: self._show())
            self.reason_boxes[reason] = box
            top.addWidget(box)
        top.addStretch(1)
        layout.addLayout(top)
        self.summary = QLabel('Push "Make the queue".')
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.table = ReviewTable()
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((70, 200, 110, 260)):
            self.table.setColumnWidth(column, width)
        self.table.cellDoubleClicked.connect(lambda row, _column: self.open_row(row))
        self.table.on_enter = lambda: self.open_row(self.table.currentRow())
        layout.addWidget(self.table, 1)

    # ------------------------------------------------------------------ queue

    @property
    def busy(self) -> bool:
        return self.stop is not None

    def wanted(self) -> set[review.Reason]:
        return {r for r, box in self.reason_boxes.items() if box.isChecked()}

    def build(self) -> None:
        """Make the queue of the shown records (a second click while it runs stops it)."""
        if self.stop is not None:
            self.stop.set()
            return
        records = [r for r in self.records() if getattr(r, "kind", "shot") == "shot"]
        self.generation += 1
        generation = self.generation
        stop = self.stop = threading.Event()
        self.build_button.setText("Stop")
        self.summary.setText(f"Reading the image labels of {len(records)} records ...")

        def job() -> review.Queue:
            return review.build_queue(records, stop=stop)

        def done(queue: review.Queue) -> None:
            self._end()
            if generation != self.generation:
                return
            self.queue = queue
            self._show()

        def failed(exc: BaseException) -> None:
            self._end()
            self.summary.setText(f"The queue was not made: {exc}")

        if self.submit is None:
            try:
                result = job()
            except Exception as exc:
                failed(exc)
                return
            done(result)
        else:
            self.submit("files", job, done, failed)

    def _end(self) -> None:
        self.stop = None
        self.build_button.setText("Make the queue")

    def _show(self) -> None:
        queue = self.queue
        if queue is None:
            return
        wanted = self.wanted()
        self.entries = [e for e in queue.entries if wanted.intersection(e.reasons)]
        self.table.setRowCount(len(self.entries))
        for row, entry in enumerate(self.entries):
            values = (
                f"#{entry.number:04d}",
                entry.session_name or entry.session_folder.name,
                f"camera {entry.camera.upper()}, {entry.frame}",
                entry.text,
                entry.detail,
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.last_row = -1
        text = queue.text
        if len(self.entries) != len(queue.entries):
            text += f" {len(self.entries)} shown."
        if queue.problems:
            text += f" {len(queue.problems)} problems: " + "; ".join(queue.problems[:3])
        self.summary.setText(text)

    # ------------------------------------------------------------------ open

    def open_row(self, row: int) -> None:
        if 0 <= row < len(self.entries):
            self.table.selectRow(row)
            self.last_row = row
            self.open_entry(self.entries[row])

    def next_after(self, folder: Path | None, key: tuple[str, int] | None) -> bool:
        """Open the entry after the frame (folder, key) in the list. If that frame is not in
        the list: the entry after the row that was opened last. False: no next entry."""
        if not self.entries:
            return False
        row = self.last_row + 1
        for n, entry in enumerate(self.entries):
            if (
                folder is not None
                and Path(entry.folder) == Path(folder)
                and (
                    entry.camera,
                    entry.frame,
                )
                == key
            ):
                row = n + 1
                break
        if row >= len(self.entries):
            return False
        self.open_row(row)
        return True
