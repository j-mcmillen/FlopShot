"""The export window of the shot browser (owner decisions of milestone 6).

The export takes the records that the browser filter shows. The window shows the filter and
the number of records, and asks: "Manifest only" (the manifest gives the paths of the original
files) or "Manifest and a copy of the files" (a copy of the record folders into the export
folder). The export folder must be a new folder. ``flopshot.dataset.export.export_manifest``
does the work in the file lane of the browser (a worker thread); the window shows the progress
and the result. The window does not close while the export runs.

Image labels (task V9-T5): the check box "Image labels (COCO JSON)" adds the file
``image_labels_coco.json`` (dataset export, section 7). The user selects the sources and if
the file has only the current labels. The default: the current labels of a person, in the
frames that a person examined.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from flopshot.ui import style
from flopshot.ui.browser_api import DatasetApi, description_keyword
from flopshot.ui.browser_jobs import JobRunner

MANIFEST_ONLY_TEXT = "Manifest only (the manifest gives the paths of the original files)"
COPY_TEXT = "Manifest and a copy of the files (into the new export folder)"
IMAGE_LABELS_TEXT = "Image labels (COCO JSON file, for the training of a detector)"
SOURCE_TEXTS = (("human", "a person"), ("finder", "the detectors"), ("vlm", "the VLM"))
CURRENT_ONLY_TEXT = "Current labels only (else also the replaced and removed labels)"


def accepts_keyword(function: Callable[..., Any], name: str) -> bool:
    """True if ``function`` has a parameter ``name`` (an older export function has not)."""
    try:
        return name in inspect.signature(function).parameters
    except (TypeError, ValueError):
        return False


def default_export_folder(data_root: Path, now: datetime | None = None) -> Path:
    """``<data root>/exports/<date>_<time>_export`` (outside the session folders)."""
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    return Path(data_root) / "exports" / f"{stamp}_export"


def result_text(result: Any, records: int, dest: Path) -> str:
    """The text of an ``ExportResult`` (the fields that it has)."""
    count = getattr(result, "count", None)
    if not isinstance(count, int):
        count = records
    folder = getattr(result, "dest", None) or getattr(result, "folder", None) or dest
    text = f"Export complete: {count} records in {folder}."
    with_analysis = getattr(result, "with_analysis", None)
    if isinstance(with_analysis, int) and not isinstance(with_analysis, bool):
        text += f" Shot data: {with_analysis} of {count} records."
    with_reference = getattr(result, "with_reference", 0)
    if with_reference:
        text += f" Reference data: {with_reference} of {count} records."
    if getattr(result, "image_labels_file", None) is not None:
        images = getattr(result, "image_label_images", 0)
        boxes = getattr(result, "image_label_annotations", 0)
        text += f" Image labels: {boxes} labels in {images} frames."
    for name in ("problems", "warnings", "errors", "skipped"):
        value = getattr(result, name, None)
        if value:
            number = value if isinstance(value, int) else len(value)
            text += f" {name.capitalize()}: {number}."
    return text


class ExportDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        runner: JobRunner,
        api: DatasetApi,
        records: Sequence[Any],
        description: str,
        default_dest: Path,
    ) -> None:
        super().__init__(parent)
        self.runner = runner
        self.api = api
        self.records = list(records)
        self.description = description
        self.running = False
        self.result: Any = None
        self.setWindowTitle("FlopShot: export the shown records")
        # Not modal: a modal window would block the main window (its Stop button) too.
        self.setModal(False)
        self.resize(720, 360)
        layout = QVBoxLayout(self)
        self.filter_label = QLabel(f"Filter: {description}")
        self.filter_label.setWordWrap(True)
        self.count_label = QLabel(f"{len(self.records)} records")
        layout.addWidget(self.filter_label)
        layout.addWidget(self.count_label)
        self.manifest_only = QRadioButton(MANIFEST_ONLY_TEXT)
        self.copy_files = QRadioButton(COPY_TEXT)
        self.manifest_only.setChecked(True)
        layout.addWidget(self.manifest_only)
        layout.addWidget(self.copy_files)
        self.image_labels = QCheckBox(IMAGE_LABELS_TEXT)
        self.image_labels.setChecked(False)
        layout.addWidget(self.image_labels)
        label_row = QHBoxLayout()
        label_row.addWidget(QLabel("Labels of:"))
        self.label_sources: dict[str, QCheckBox] = {}
        for source, text in SOURCE_TEXTS:
            box = QCheckBox(text)
            box.setChecked(source == "human")
            self.label_sources[source] = box
            label_row.addWidget(box)
        label_row.addStretch(1)
        layout.addLayout(label_row)
        self.current_only = QCheckBox(CURRENT_ONLY_TEXT)
        self.current_only.setChecked(True)
        layout.addWidget(self.current_only)
        self.image_labels.toggled.connect(self._label_inputs)
        self.image_labels.setEnabled(accepts_keyword(api.export_manifest, "image_labels"))
        self._label_inputs(False)
        dest_row = QHBoxLayout()
        dest_row.addWidget(QLabel("New folder"))
        self.dest = QLineEdit(str(default_dest))
        self.browse = QPushButton("Browse...")
        self.browse.clicked.connect(self.choose_folder)
        dest_row.addWidget(self.dest, 1)
        dest_row.addWidget(self.browse)
        layout.addLayout(dest_row)
        self.progress = QProgressBar()
        self.progress.setRange(0, max(1, len(self.records)))
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        layout.addWidget(self.message, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.export_button = QPushButton("Export")
        self.export_button.clicked.connect(self.start)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        buttons.addWidget(self.export_button)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)
        self.export_button.setEnabled(bool(self.records))
        if not self.records:
            self.show_message("No record is shown: nothing to export.", error=True)

    # ----- user -----------------------------------------------------------------------------

    def ask_folder(self, start: str, done: Callable[[str], None]) -> None:
        """A parent folder for the export: ``done(folder)`` after the user selects it. The
        dialog is not modal (the Stop button of the main window stays usable); Esc in it
        stops (design 11). Tests replace this method."""
        dialog = QFileDialog(self, "Folder for the export", start)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly)
        dialog.setWindowModality(Qt.WindowModality.NonModal)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.fileSelected.connect(lambda folder: done(folder) if folder else None)
        dialog.show()
        dialog.raise_()

    def choose_folder(self) -> None:
        current = Path(self.dest.text().strip() or ".")

        def done(parent: str) -> None:
            if not self.running:
                self.dest.setText(str(Path(parent) / current.name))

        self.ask_folder(str(current.parent), done)

    def show_message(self, text: str, error: bool = False) -> None:
        self.message.setStyleSheet(f"color: {style.LEVEL_COLOURS['error']};" if error else "")
        self.message.setText(text)

    def start(self) -> bool:
        """Start the export in the file lane. False if a value is not correct."""
        if self.running or not self.records:
            return False
        text = self.dest.text().strip()
        if not text:
            self.show_message("Type the path of a new folder.", error=True)
            return False
        dest = Path(text)
        if dest.exists():
            self.show_message(
                f"The folder {dest} exists. Give the path of a new folder.", error=True
            )
            return False
        copy = self.copy_files.isChecked()
        records = list(self.records)
        function = self.api.export_manifest
        extra: dict[str, Any] = {}
        keyword = description_keyword(function)
        if keyword is not None:
            extra[keyword] = self.description
        options = self.label_options()
        if options is not None:
            if not options["sources"]:
                self.show_message("Select a source of the image labels.", error=True)
                return False
            extra["image_labels"] = options
        post = self.runner.post

        def progress(done: int, total: int) -> None:  # worker thread: no Qt here
            post(lambda: self.on_progress(done, total))

        def job() -> Any:
            return function(records, dest, copy_files=copy, progress=progress, **extra)

        self.running = True
        self._set_inputs_enabled(False)
        what = "the manifest and a copy of the files" if copy else "the manifest"
        self.show_message(f"Export of {what} to {dest}: wait.")
        self.runner.submit("files", job, lambda result: self.on_done(result, dest), self.on_error)
        return True

    def label_options(self) -> dict[str, Any] | None:
        """The options of the image labels (``label_export.ImageLabelOptions`` fields), or None
        if the user did not select the image labels."""
        if not (self.image_labels.isEnabled() and self.image_labels.isChecked()):
            return None
        sources = [s for s, box in self.label_sources.items() if box.isChecked()]
        return {
            "sources": sources,
            "states": "current" if self.current_only.isChecked() else "all",
        }

    def _label_inputs(self, enabled: bool) -> None:
        on = bool(enabled) and self.image_labels.isChecked()
        for widget in (*self.label_sources.values(), self.current_only):
            widget.setEnabled(on)

    def _set_inputs_enabled(self, enabled: bool) -> None:
        for widget in (
            self.manifest_only,
            self.copy_files,
            self.dest,
            self.browse,
            self.export_button,
            self.close_button,
        ):
            widget.setEnabled(enabled)
        self.image_labels.setEnabled(
            enabled and accepts_keyword(self.api.export_manifest, "image_labels")
        )
        self._label_inputs(enabled)

    # ----- results (UI thread) ----------------------------------------------------------------

    def on_progress(self, done: int, total: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(min(done, max(1, total)))

    def on_done(self, result: Any, dest: Path) -> None:
        self.running = False
        self.result = result
        self.progress.setValue(self.progress.maximum())
        self.show_message(result_text(result, len(self.records), dest))
        self.close_button.setEnabled(True)

    def on_error(self, exc: BaseException) -> None:
        self.running = False
        self.show_message(f"The export failed: {exc}", error=True)
        self._set_inputs_enabled(True)

    def reject(self) -> None:
        if self.running:
            self.show_message("The export runs. Wait until it is complete.")
            return
        super().reject()
