"""The labelling view of the shot browser: tab "Labels" (task V9-T2, issue #107).

A person marks the ball images and the club head images in the frames of the records
(``annotations.json``, shot record format section 5.9). The keyboard is the primary input
(``keys.label_action_for_key``, ``keys.LABEL_KEY_HELP``); the mouse adds, moves and resizes
items (``label_canvas``). The first target of the milestone: 100 frames in 20 minutes.

Reads and writes: only through ``AnnotationEditor`` (``flopshot.dataset.annotation_edit``),
in a worker lane of the browser (``JobRunner``). The UI thread does not read or write a file.

Each change is one command of the image label store. The panel applies the command to its
copy of the file at once (``apply_command``), so that the next key starts from the new state,
and puts the write into the lane. The writes of one record run in order. When all writes are
done, the panel reads the file again. If a write fails or the store refuses it (a different
program changed the file, section 5.9.9), the panel reads the file again, shows the items of
the file and tells the person (section 5.9.6, "Completion fails").

A record of the session that this app records: the editor gives the command to the core (the
storage writer writes it). The panel then reads the file again after ``SUBMITTED_READ_MS``.
"""

from __future__ import annotations

import html
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from flopshot.storage import annotations as store
from flopshot.storage.annotations import Annotations, Command, ConflictError, NewBall
from flopshot.storage.events import utc_now
from flopshot.ui import label_model as lm
from flopshot.ui import style
from flopshot.ui.keys import LABEL_KEY_HELP, LabelAction, LabelKey, label_action_for_key
from flopshot.ui.label_canvas import LabelCanvas

log = logging.getLogger(__name__)

#: The lane of the browser jobs for the reads and the writes of annotations.json (in order
#: with the read of the record).
LANE = "detail"
CONFLICT_TEXT = (
    "A different program changed the image labels of this record. The view shows the file "
    "again: look at the items, then do the change again."
)
#: The wait before the view reads a record of the running session after a write (the storage
#: writer of the core writes the command).
SUBMITTED_READ_MS = 500
NO_SELECTION_TEXT = "Select an item first (Tab or a click)."
NO_FRAMES_TEXT = "This record has no frame with an image."

Job = Callable[[], Any]


def default_editor(running: Any) -> Any:
    """The editor of the contract (task V9-T1). Imported when the first record shows."""
    from flopshot.dataset.annotation_edit import AnnotationEditor

    return AnnotationEditor(running)


class LabelPanel(QWidget):
    def __init__(
        self,
        parent: QWidget | None = None,
        editor_factory: Callable[[Any], Any] | None = None,
    ) -> None:
        super().__init__(parent)
        self._editor_factory = editor_factory
        self._editor: Any = None
        self.running: Any = None  # RunningSession of the contract, or None
        #: The browser runs the jobs (``JobRunner.submit``). None: in this thread (tests).
        self.submit: (
            Callable[[str, Job, Callable[[Any], None], Callable[[BaseException], None]], Any] | None
        ) = None
        #: Call a function in the UI thread (``JobRunner.post``). None: at once (tests).
        self.post: Callable[[Callable[[], None]], Any] | None = None
        #: The records that the table selects (for the finder labels of several records).
        self.selected_records: Callable[[], list[Any]] = lambda: []
        #: Show the next frame of the review queue (V9-T4). False: no next frame.
        self.next_review: Callable[[], bool] = lambda: False
        #: The frame to show when the next record shows (the review queue), or None.
        self.target_frame: tuple[str, int] | None = None
        #: Go to the next (+1) or the previous (-1) record of the table. False: no record.
        self.step_record: Callable[[int], bool] = lambda _step: False
        self.summary: Any = None
        self.record: Any = None
        self.finder_stop: threading.Event | None = None  # the batch of the finder runs
        #: The VLM batch run (V10-T2): the stop event while it runs.
        self.vlm_stop: threading.Event | None = None
        #: The preference store of the app (QSettings) for the VLM settings. None: the
        #: settings are not kept (tests).
        self.settings_store: Any = None
        #: Asks the person before a VLM run: (settings, number of records) -> the settings
        #: to use, or None (cancelled). The default shows ``vlm_dialog.VlmRunDialog``.
        self.ask_vlm: Callable[[Any, int], Any] | None = None
        #: Makes the labeller from the settings (default ``flopshot.vlm.make_labeller``).
        self.labeller_factory: Callable[[Any], Any] | None = None
        self.record_dir: Path | None = None
        self.frames: list[lm.FrameRef] = []
        self.images: dict[tuple[str, int], Any] = {}
        self.index = 0
        self.annotations = Annotations()
        self.drafts: dict[int, lm.Draft] = {}
        self.selected: int | None = None
        self.pending = 0  # writes that are not done
        self.failures = 0  # writes that failed (count)
        self.generation = 0
        self.loaded = False
        self.problems: tuple[str, ...] = ()
        self._enter_at_end = False
        self._build()
        self.show_none("No record selected")

    # ================================================================== layout

    def _build(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        left = QVBoxLayout()
        self.title = QLabel("")
        style.set_font(self.title, 12, bold=True)
        left.addWidget(self.title)
        self.canvas = LabelCanvas()
        self.canvas.on_key = self.on_key
        self.canvas.on_select = self.select
        self.canvas.on_drag = self.drag
        self.canvas.on_add = self.add
        left.addWidget(self.canvas, 1)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        left.addWidget(self.message)
        layout.addLayout(left, 1)
        side = QVBoxLayout()
        self.state_label = QLabel("")
        self.state_label.setWordWrap(True)
        side.addWidget(self.state_label)
        self.item_list = QListWidget()
        self.item_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.item_list.itemClicked.connect(self._on_list_click)
        side.addWidget(self.item_list, 1)
        self.tags_label = QLabel("")
        self.tags_label.setWordWrap(True)
        side.addWidget(self.tags_label)
        self.mode_label = QLabel("")
        side.addWidget(self.mode_label)
        buttons = QHBoxLayout()
        self.previous_button = self._button("< Frame", "Previous frame (PgUp or ,)", -1)
        self.complete_button = self._button("Complete", "Complete the frame (Enter)", 0)
        self.next_button = self._button("Frame >", "Next frame (PgDn or .)", 1)
        for button in (self.previous_button, self.complete_button, self.next_button):
            buttons.addWidget(button)
        side.addLayout(buttons)
        self.undo_button = QPushButton("Undo (Ctrl+Z)")
        self.undo_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.undo_button.clicked.connect(lambda *_: self.undo())
        side.addWidget(self.undo_button)
        finder = QHBoxLayout()
        self.finder_frame_button = QPushButton("Finder: frame (R)")
        self.finder_frame_button.setToolTip(
            "Run the first detector on this frame and write its items as finder labels"
        )
        self.finder_frame_button.clicked.connect(lambda *_: self.finder_frame())
        self.finder_records_button = QPushButton("Finder: selected records")
        self.finder_records_button.setToolTip(
            "Run the first detector on each frame of the selected records. A frame that this "
            "detector version labelled before is skipped."
        )
        self.finder_records_button.clicked.connect(lambda *_: self.finder_records())
        for button in (self.finder_frame_button, self.finder_records_button):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            finder.addWidget(button)
        side.addLayout(finder)
        self.vlm_records_button = QPushButton("VLM: selected records")
        self.vlm_records_button.setToolTip(
            "Send each frame of the selected records to a vision language model and write its "
            "labels (source 'vlm'). The images go out of this computer: a message asks first. "
            "A frame that the same model and prompt version labelled before is skipped."
        )
        self.vlm_records_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.vlm_records_button.clicked.connect(lambda *_: self.vlm_records())
        side.addWidget(self.vlm_records_button)
        self.help = QLabel(help_html())
        self.help.setWordWrap(True)
        self.help.setTextFormat(Qt.TextFormat.RichText)
        self.help.setStyleSheet(f"color: {style.MUTED};")
        side.addWidget(self.help)
        holder = QWidget()
        holder.setLayout(side)
        holder.setFixedWidth(340)
        layout.addWidget(holder)

    def _button(self, text: str, tip: str, step: int) -> QPushButton:
        button = QPushButton(text)
        button.setToolTip(tip)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if step:
            button.clicked.connect(lambda *_: self.go_frame(step))
        else:
            button.clicked.connect(lambda *_: self.complete(lm.KINDS_ALL))
        return button

    def activate(self) -> None:
        """The tab is shown: the image takes the keyboard focus."""
        self.canvas.setFocus()

    # ================================================================== record

    def show_none(self, text: str) -> None:
        self.flush()
        self.generation += 1
        self.summary, self.record_dir, self.record = None, None, None
        self.frames, self.images = [], {}
        self.annotations, self.drafts, self.selected = Annotations(), {}, None
        self.loaded = False
        self.title.setText(text)
        self.canvas.show_frame(None, None, text)
        self.canvas.show_items([], {}, None)
        self._refresh()

    def show_record(self, summary: Any, record: Any) -> None:
        """A record with its images (read by the browser). Reads its annotations.json."""
        self.flush()
        self.generation += 1
        self.summary = summary
        self.record = record
        self.record_dir = Path(summary.folder)
        self.frames = lm.frames_of(record) if getattr(summary, "kind", "shot") == "shot" else []
        self.images = {}
        for camera, data in (getattr(record, "cameras", None) or {}).items():
            for frame in getattr(data, "frames", []) or []:
                self.images[(camera, frame.frame)] = frame.image
        self.index = len(self.frames) - 1 if self._enter_at_end and self.frames else 0
        self._enter_at_end = False
        keys = [f.key for f in self.frames]
        if self.target_frame in keys:
            self.index = keys.index(self.target_frame)
        self.target_frame = None
        self.annotations, self.drafts, self.selected = Annotations(), {}, None
        self.loaded = False
        self.problems = ()
        self._show_frame()
        if self.frames:
            self.read_again()

    def editor(self) -> Any:
        if self._editor is None:
            make = self._editor_factory or default_editor
            self._editor = make(self.running)
        return self._editor

    def set_running(self, running: Any) -> None:
        """The session that this app records changed: a new editor."""
        if running is not self.running:
            self.running = running
            self._editor = None

    def _run(
        self,
        job: Job,
        done: Callable[[Any], None],
        failed: Callable[[BaseException], None],
        *,
        lane: str = LANE,
    ) -> None:
        if self.submit is None:
            try:
                result = job()
            except Exception as exc:
                failed(exc)
                return
            done(result)
            return
        self.submit(lane, job, done, failed)

    def read_again(self) -> None:
        """Read annotations.json (worker lane); the result replaces the copy of the panel if no
        write waits."""
        if self.record_dir is None:
            return
        generation, record_dir, editor = self.generation, self.record_dir, self.editor()

        def done(result: Any) -> None:
            if generation != self.generation or self.pending:
                return
            self.loaded = True
            self._set_annotations(result.annotations)
            self.problems = tuple(result.problems)
            if self.problems:
                self.show_message("; ".join(self.problems), error=True)

        def failed(exc: BaseException) -> None:
            if generation == self.generation:
                self.show_message(f"The image labels cannot be read: {exc}", error=True)

        self._run(lambda: editor.read(record_dir), done, failed)

    def read_later(self, submitted: bool) -> None:
        """Read the file after the writes. A command that went to the core (the running
        session) is in the file a short time later: read after ``SUBMITTED_READ_MS``."""
        if not submitted or self.submit is None:
            self.read_again()
            return
        generation = self.generation

        def read() -> None:
            if generation == self.generation and not self.pending:
                self.read_again()

        QTimer.singleShot(SUBMITTED_READ_MS, self, read)

    def _set_annotations(self, annotations: Annotations) -> None:
        self.annotations = annotations
        current = {i.id for i in self.items()}
        self.drafts = {k: d for k, d in self.drafts.items() if k in current}
        if self.selected not in current:
            self.selected = None
        self._refresh()

    # ================================================================== writes

    def write(
        self,
        command: Command,
        text: str = "",
        check: Callable[[Annotations], list[int]] | None = None,
        frame_key: tuple[str, int] | None = None,
    ) -> bool:
        """Apply the command to the copy and write it (worker lane). False if the copy refuses
        it (the view then reads the file again). ``check``: the job reads the file first and
        does not write if ``check`` gives item ids (a different program added them).
        ``frame_key``: if the write fails, show this frame again (a completion)."""
        if self.record_dir is None or self.summary is None:
            return False
        try:
            annotations = store.apply_command(self.annotations, command)
        except ConflictError:
            self.conflict()
            return False
        self.annotations = annotations
        self.pending += 1
        generation, editor = self.generation, self.editor()
        summary, record_dir = self.summary, self.record_dir
        session = Path(summary.session_folder)

        def job() -> Any:
            if check is not None:
                new = check(editor.read(record_dir).annotations)
                if new:
                    raise ConflictError(f"new items {new}")
            return editor.submit(session, summary.number, summary.kind, record_dir, command)

        def done(result: Any) -> None:
            self.pending -= 1
            if generation != self.generation:
                return
            errors = tuple(getattr(result, "errors", ()) or ())
            if errors:
                self._show_key(frame_key)
                self.show_message(
                    "Not written: " + "; ".join(str(getattr(e, "text", e)) for e in errors),
                    error=True,
                )
                self._read_after_failure()
                return
            if not self.pending:
                self.read_later(bool(getattr(result, "submitted", ())))

        def failed(exc: BaseException) -> None:
            self.pending -= 1
            if generation != self.generation:
                return
            self._show_key(frame_key)
            if isinstance(exc, ConflictError):
                self.conflict()
                return
            log.warning("annotations write failed: %s", exc)
            self.show_message(f"Not written: {exc}", error=True)
            self._read_after_failure()

        if text:
            self.show_message(text)
        self._refresh()
        self._run(job, done, failed)
        return True

    def show_key(self, key: tuple[str, int]) -> bool:
        """Show this frame of the shown record. False if the record has no such frame."""
        self.flush()
        keys = [f.key for f in self.frames]
        if key not in keys:
            return False
        index = keys.index(key)
        if index != self.index:
            self._go_to_index(index)
        return True

    def _go_to_index(self, index: int) -> None:
        self.index = index
        self.selected = None
        self.drafts.clear()
        self._show_frame()

    def _show_key(self, key: tuple[str, int] | None) -> None:
        self.failures += 1
        keys = [f.key for f in self.frames]
        if key is None or key not in keys or keys.index(key) == self.index:
            return
        self._go_to_index(keys.index(key))

    def _read_after_failure(self) -> None:
        self.drafts.clear()
        if not self.pending:
            self.read_again()

    def conflict(self) -> None:
        self.show_message(CONFLICT_TEXT, error=True)
        self._read_after_failure()

    def flush(self) -> None:
        """Write the draft of the selected item (before the view leaves it)."""
        if self.selected is not None and self.selected in self.drafts:
            self.commit(self.selected, advance=False)

    def commit(self, item_id: int, advance: bool) -> None:
        """Space: confirm the item, or write its change. ``advance``: then select the next
        item."""
        item = self.annotations.item(item_id)
        if item is None or not item.current:
            return
        draft = self.drafts.pop(item_id, None)
        order = [i.id for i in self.items()]
        try:
            command = lm.item_command(self.annotations, item, draft, utc_now())
        except ConflictError:
            self.conflict()
            return
        if command is None:
            self.show_message(f"Item {item_id} is a label of a person. Nothing to write.")
            if advance:
                self._select_after(order, item_id)
            return
        before = self.annotations
        verb = "changed" if draft is not None and draft.changes_shape(item) else "confirmed"
        if not self.write(command, f"Item {item_id} {verb}."):
            return
        new = lm.new_item_ids(before, self.annotations)
        if advance:
            self._select_after(order, item_id)
        elif self.selected == item_id:
            self.selected = new[0] if new else None
        self._refresh()

    def _select_after(self, order: list[int], item_id: int) -> None:
        """Select the item that was after ``item_id`` in the order, if it is still current."""
        current = {i.id for i in self.items()}
        after = order[order.index(item_id) + 1 :] if item_id in order else order
        self.selected = next((i for i in after if i in current), None)
        self._refresh()

    # ================================================================== actions

    def frame(self) -> lm.FrameRef | None:
        return self.frames[self.index] if 0 <= self.index < len(self.frames) else None

    def items(self) -> list[Any]:
        frame = self.frame()
        if frame is None:
            return []
        return lm.frame_items(self.annotations, frame.camera, frame.frame)

    def select(self, item_id: int | None) -> None:
        if item_id == self.selected:
            return
        self.flush()
        self.selected = item_id
        self._refresh()

    def drag(self, item_id: int, geometry: lm.Geometry) -> None:
        if item_id != self.selected:
            self.select(item_id)
        self.drafts[item_id] = lm.Draft(item_id, geometry)
        self._refresh()

    def add(self, geometry: lm.Geometry) -> None:
        frame = self.frame()
        if frame is None or not self.loaded:
            return
        self.flush()
        before = self.annotations
        kind = "ball" if isinstance(geometry, NewBall) else "club"
        if self.write(lm.add_command(self.annotations, frame, geometry, utc_now()), f"New {kind}."):
            new = lm.new_item_ids(before, self.annotations)
            self.selected = new[0] if new else self.selected
            self._refresh()

    def go_frame(self, step: int) -> None:
        self.flush()
        target = self.index + step
        if 0 <= target < len(self.frames):
            self._go_to_index(target)
            return
        self._enter_at_end = step < 0
        if not self.step_record(step):
            self._enter_at_end = False
            self.show_message("No next record." if step > 0 else "No previous record.")

    def complete(self, kinds: tuple[store.Kind, ...]) -> None:
        frame = self.frame()
        if frame is None or not self.loaded:
            return
        # The drafts of human items are corrections of their own (complete_frame resolves
        # only the items of different sources).
        for item in self.items():
            if item.source == "human" and item.id in self.drafts:
                self.commit(item.id, advance=False)
        current_ids = {i.id for i in self.items()}
        drafts = {k: d for k, d in self.drafts.items() if k in current_ids}
        try:
            resolutions = lm.complete_resolutions(
                self.annotations, frame.camera, frame.frame, kinds, drafts
            )
            command = store.complete_frame(
                self.annotations, frame.camera, frame.frame, kinds, resolutions, utc_now()
            )
        except ConflictError:
            self.conflict()
            return
        self.drafts.clear()
        self.selected = None
        if not resolutions and all(
            lm.frame_done(self.annotations, frame.camera, frame.frame, kind) for kind in kinds
        ):
            # A person completed the frame before and nothing changed: no second examination.
            self.show_message(f"{frame.name}: complete before.")
            self.go_frame(1)
            return
        text = f"{frame.name}: complete for {' and '.join(kinds)}."

        def check(annotations: Annotations) -> list[int]:
            return lm.unresolved(annotations, frame.camera, frame.frame, kinds, command)

        failures = self.failures
        if self.write(command, text, check, frame.key) and self.failures == failures:
            self.go_frame(1)

    def remove_selected(self) -> None:
        item = self._selected_item()
        if item is None:
            return
        order = [i.id for i in self.items()]
        group = lm.object_of(item, self.items())
        self.drafts.pop(item.id, None)
        try:
            command = store.remove(self.annotations, [i.id for i in group], utc_now())
        except ConflictError:
            self.conflict()
            return
        if self.write(command, f"Item {item.id} removed."):
            self._select_after(order, item.id)

    def undo(self) -> None:
        if self.record_dir is None or not self.loaded:
            return
        self.drafts.clear()
        try:
            command = store.undo(self.annotations, utc_now())
        except LookupError:
            self.show_message("No change of a person to undo in this record.")
            return
        except ConflictError as exc:
            self.show_message(f"Undo is not possible: {exc}", error=True)
            return
        self.write(command, "Undo done (Ctrl+Z again: redo).")
        self._refresh()

    def _selected_item(self) -> Any:
        item = None if self.selected is None else self.annotations.item(self.selected)
        if item is None or not item.current:
            self.show_message(NO_SELECTION_TEXT)
            return None
        return item

    def _change_selected(self, change: Callable[[lm.Geometry], lm.Geometry]) -> None:
        item = self._selected_item()
        if item is None:
            return
        old = self.drafts.get(item.id)
        geometry = change(old.geometry if old is not None else lm.geometry_of(item))
        self.drafts[item.id] = lm.Draft(item.id, geometry)
        self._refresh()

    def cycle(self, step: int) -> None:
        order = [i.id for i in self.items()]
        if not order:
            self.select(None)
            return
        if self.selected not in order:
            target = order[0] if step > 0 else order[-1]
        else:
            target = order[(order.index(self.selected) + step) % len(order)]
        self.select(target)

    # ================================================================== finder labels (V9-T3)

    @property
    def busy(self) -> bool:
        """True while a write, the finder or the VLM run runs (the browser does not close)."""
        return bool(self.pending) or self.finder_stop is not None or self.vlm_stop is not None

    def finder_frame(self) -> None:
        """The detector on the shown frame; its result replaces the older items of the same
        detector version in the frame (format section 5.9.6)."""
        frame = self.frame()
        if frame is None or not self.loaded or self.summary is None:
            self.show_message(NO_FRAMES_TEXT if self.summary is not None else "No record.")
            return
        from flopshot.labelling import finder_labels

        self.flush()
        self.pending += 1  # no read replaces the copy before the finder is done
        generation, editor, summary, record = (
            self.generation,
            self.editor(),
            self.summary,
            self.record,
        )

        def job() -> Any:
            return finder_labels.label_record(
                editor, summary, record=record, frames=[frame.key], again=True
            )

        def done(outcome: Any) -> None:
            self.pending -= 1
            if generation != self.generation:
                return
            self.show_message(f"Finder: {outcome.text}", error=bool(outcome.error))
            self.drafts.clear()
            if not self.pending:
                self.read_later(outcome.submitted)

        def failed(exc: BaseException) -> None:
            self.pending -= 1
            if generation == self.generation:
                self.show_message(f"Finder: {exc}", error=True)
                self._read_after_failure()

        self.show_message(f"Finder: {frame.name} ...")
        self._run(job, done, failed)

    def _selected_shot_records(self, label: str) -> list[Any]:
        records = [r for r in self.selected_records() if getattr(r, "kind", "shot") == "shot"]
        if not records:
            self.show_message(f"{label}: select one or more shot records in the table.")
        return records

    def _post_progress(self, folder: Any, message: str) -> None:
        def show() -> None:
            self.show_message(message)
            shown = self.record_dir
            if shown is not None and Path(folder) == shown and not self.pending:
                self.read_again()

        self._post(show)

    def _start_batch(
        self,
        *,
        label: str,
        records: list[Any],
        stop_attr: str,
        button: QPushButton,
        stop_text: str,
        idle_text: str,
        run: Callable[[Any, threading.Event], Any],
        on_done: Callable[[Any], tuple[str, bool]],
    ) -> None:
        self.flush()
        stop = threading.Event()
        setattr(self, stop_attr, stop)
        editor = self.editor()
        button.setText(stop_text)

        def finish() -> None:
            setattr(self, stop_attr, None)
            button.setText(idle_text)

        def done(batch: Any) -> None:
            finish()
            text, error = on_done(batch)
            self.show_message(text, error=error)

        def failed(exc: BaseException) -> None:
            finish()
            self.show_message(f"{label}: {exc}", error=True)

        self.show_message(f"{label}: {len(records)} records ...")
        self._run(lambda: run(editor, stop), done, failed, lane="files")

    def finder_records(self) -> None:
        """The detector on each frame of the selected records (a worker of the browser: the
        "files" lane, so that the record tab still reads). A second click stops it."""
        if self.finder_stop is not None:
            self.finder_stop.set()
            self.show_message("Finder: stops after this record.")
            return
        records = self._selected_shot_records("Finder")
        if not records:
            return
        from flopshot.labelling import finder_labels

        def progress(n: int, total: int, outcome: Any) -> None:
            self._post_progress(outcome.folder, f"Finder: record {n} of {total}. {outcome.text}")

        self._start_batch(
            label="Finder",
            records=records,
            stop_attr="finder_stop",
            button=self.finder_records_button,
            stop_text="Stop the finder",
            idle_text="Finder: selected records",
            run=lambda editor, stop: finder_labels.label_records(
                editor, records, stop=stop, progress=progress
            ),
            on_done=lambda batch: (batch.text, any(r.error for r in batch.records)),
        )

    # ================================================================== VLM labels (V10-T2)

    def vlm_records(self) -> None:
        """The VLM labeller on each frame of the selected records (``vlm_batch.run_batch``),
        in the file worker of the browser. A message asks the person first: the images go
        out of the computer. A second click stops the run after the frame that runs."""
        if self.vlm_stop is not None:
            self.vlm_stop.set()
            self.show_message("VLM: stops after this frame.")
            return
        records = self._selected_shot_records("VLM")
        if not records:
            return
        from flopshot.labelling import vlm_batch

        settings = vlm_batch.load_settings(self.settings_store)
        ask = self.ask_vlm or self._ask_vlm_dialog
        chosen = ask(settings, len(records))
        if chosen is None or not chosen.enabled:
            self.show_message("VLM: not started. No image was sent.")
            return
        vlm_batch.save_settings(self.settings_store, chosen)
        known = vlm_batch.load_served_names(self.settings_store, chosen)
        factory = self.labeller_factory
        if factory is None:
            from flopshot.vlm import make_labeller as factory
        try:
            labeller = factory(chosen)
        except Exception as exc:  # LabellerUnavailable, a bad value: no image was sent
            self.show_message(f"VLM: {exc}", error=True)
            return

        def progress(n: int, total: int, text: str, outcome: Any) -> None:
            self._post_progress(outcome.folder, f"VLM: frame {n} of {total}. {text}")

        def on_done(batch: Any) -> tuple[str, bool]:
            vlm_batch.save_served_names(self.settings_store, chosen, batch.served)
            error = bool(batch.aborted or batch.failed or any(r.error for r in batch.records))
            return batch.text, error

        self._start_batch(
            label="VLM",
            records=records,
            stop_attr="vlm_stop",
            button=self.vlm_records_button,
            stop_text="Stop the VLM",
            idle_text="VLM: selected records",
            run=lambda editor, stop: vlm_batch.run_batch(
                editor, labeller, records, stop=stop, progress=progress, known=known
            ),
            on_done=on_done,
        )

    def _ask_vlm_dialog(self, settings: Any, records: int) -> Any:
        from flopshot.ui.vlm_dialog import ask_vlm_run

        return ask_vlm_run(self, settings, records)

    def _post(self, function: Callable[[], None]) -> None:
        if self.post is None:
            function()
        else:
            self.post(function)

    # ================================================================== keys

    def on_key(self, event: QKeyEvent) -> bool:
        key = label_action_for_key(event.key(), event.modifiers())
        if key is None:
            return False
        self.do(key)
        return True

    def do(self, key: LabelKey) -> None:  # noqa: C901 (one branch for each action)
        """One action of the keys (also for the tests)."""
        action = key.action
        frame = self.frame()
        if action is LabelAction.HELP:
            self.help.setVisible(not self.help.isVisible())
        elif action is LabelAction.NEXT_REVIEW:
            self.flush()
            if not self.next_review():
                self.show_message(
                    'No next frame in the review queue (tab "Review queue", "Make the queue").'
                )
        elif action is LabelAction.FINDER:
            self.finder_frame()
        elif action is LabelAction.FIT:
            self.canvas.fit()
        elif action is LabelAction.NEXT_FRAME:
            self.go_frame(1)
        elif action is LabelAction.PREVIOUS_FRAME:
            self.go_frame(-1)
        elif action is LabelAction.ADD_BALL or action is LabelAction.ADD_CLUB:
            self.canvas.add_kind = "ball" if action is LabelAction.ADD_BALL else "club"
            self._refresh()
        elif frame is None or not self.loaded:
            self.show_message(NO_FRAMES_TEXT if self.summary is not None else "No record.")
        elif action is LabelAction.NEXT_ITEM:
            self.cycle(1)
        elif action is LabelAction.PREVIOUS_ITEM:
            self.cycle(-1)
        elif action is LabelAction.COMPLETE:
            self.complete(lm.KINDS_ALL)
        elif action is LabelAction.COMPLETE_BALL:
            self.complete(lm.KINDS_BALL)
        elif action is LabelAction.UNDO:
            self.undo()
        elif action is LabelAction.CONFIRM:
            item = self._selected_item()
            if item is not None:
                self.commit(item.id, advance=True)
        elif action is LabelAction.REMOVE:
            self.remove_selected()
        elif action is LabelAction.MOVE:
            self._change_selected(lambda g: lm.move(g, key.dx, key.dy, frame))
        elif action is LabelAction.MOVE_POINT:
            self._change_selected(lambda g: lm.move_point(g, key.dx, key.dy))
        elif action is LabelAction.SIZE:
            self._change_selected(lambda g: lm.resize(g, key.step, frame))
        elif action is LabelAction.FLASH:
            if key.value is not None and frame.flashes and key.value >= frame.flashes:
                self.show_message(
                    f"The frame has {frame.flashes} flashes: 0 to {frame.flashes - 1}."
                )
                return
            self._change_selected(lambda g: lm.with_attributes(g, flash=key.value))
        elif action is LabelAction.AT_REST:
            self._change_selected(
                lambda g: (
                    lm.with_attributes(g, at_rest=not g.at_rest) if isinstance(g, NewBall) else g
                )
            )
        elif action is LabelAction.PARTIAL:
            self._change_selected(lambda g: lm.with_attributes(g, partial=not g.partial))
        elif action is LabelAction.TAG:
            try:
                command, text = lm.tag_command(
                    self.annotations, frame.camera, frame.frame, key.tag, utc_now()
                )
            except ConflictError:
                self.conflict()
                return
            self.write(command, text)

    # ================================================================== display

    def show_message(self, text: str, error: bool = False) -> None:
        self.message.setStyleSheet(f"color: {style.LEVEL_COLOURS['error']};" if error else "")
        self.message.setText(text)

    def _on_list_click(self, entry: QListWidgetItem) -> None:
        item_id = entry.data(Qt.ItemDataRole.UserRole)
        self.select(item_id)
        self.canvas.setFocus()

    def _show_frame(self) -> None:
        frame = self.frame()
        if self.summary is None:
            return
        if frame is None:
            self.canvas.show_frame(None, None, NO_FRAMES_TEXT)
        else:
            payload = self.images.get(frame.key)
            self.canvas.show_frame(payload, frame, f"{frame.width}x{frame.height}")
        self._refresh()

    def _refresh(self) -> None:
        frame = self.frame()
        items = self.items()
        self.canvas.show_items(items, self.drafts, self.selected)
        self.item_list.clear()
        for item in items:
            entry = QListWidgetItem(lm.item_text(item, self.drafts.get(item.id)))
            entry.setData(Qt.ItemDataRole.UserRole, item.id)
            self.item_list.addItem(entry)
            if item.id == self.selected:
                entry.setSelected(True)
        if self.summary is not None:
            number = f"#{self.summary.number:04d} {self.summary.session_name}"
            where = f"   {frame.name} ({self.index + 1} of {len(self.frames)})" if frame else ""
            self.title.setText(number + where)
        if frame is not None and self.loaded:
            self.state_label.setText(
                lm.frame_state_text(self.annotations, frame.camera, frame.frame)
            )
            tags = lm.frame_tags(self.annotations, frame.camera, frame.frame)
            self.tags_label.setText(
                "Tags: " + (", ".join(lm.tag_text(t) for t in tags) if tags else "none")
            )
        else:
            self.state_label.setText("" if frame is None else "Reading the image labels...")
            self.tags_label.setText("")
        mode = "ball circle (B)" if self.canvas.add_kind == "ball" else "club box (K)"
        self.mode_label.setText(f"Mouse drag adds: {mode}")
        can_undo = self.loaded and _can_undo(self.annotations)
        self.undo_button.setEnabled(can_undo)
        self.complete_button.setEnabled(frame is not None and self.loaded)


def _can_undo(annotations: Annotations) -> bool:
    try:
        return store.can_undo(annotations)
    except NotImplementedError:  # the store of the contract without its bodies
        return False


def help_html() -> str:
    rows = "".join(
        f"<tr><td><b>{html.escape(k)}</b>&nbsp;</td><td>{html.escape(t)}</td></tr>"
        for k, t in LABEL_KEY_HELP
    )
    return f"<table cellspacing='0' cellpadding='1'>{rows}</table>"
