"""The image label options of the export window (task V9-T5; dataset export section 7)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from typing import Any

import pytest
from ui_rig import qapp

from flopshot.ui.browser_export import ExportDialog, accepts_keyword, result_text

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture(autouse=True)
def app() -> None:
    qapp()


class Runner:
    """Runs a job at once (the file lane of the browser in a test)."""

    def post(self, fn: Any, keep: bool = False) -> None:
        fn()

    def submit(self, lane: str, job: Any, done: Any, failed: Any) -> None:
        try:
            value = job()
        except Exception as exc:
            failed(exc)
        else:
            done(value)


class Api:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def export_manifest(
        self,
        records: Any,
        dest: Path,
        copy_files: bool,
        progress: Any = None,
        *,
        description: str = "",
        image_labels: Any = None,
    ) -> Any:
        self.calls.append({"dest": dest, "copy": copy_files, "image_labels": image_labels})

        class Result:
            count = 1
            image_labels_file = None if image_labels is None else dest / "x.json"
            image_label_images = 3
            image_label_annotations = 7

        return Result()


def test_the_image_labels_are_off_by_default_and_go_to_the_export(tmp_path: Path) -> None:
    api = Api()
    dialog = ExportDialog(None, Runner(), api, ["record"], "all records", tmp_path / "e1")  # type: ignore[arg-type]
    assert dialog.image_labels.isEnabled() and not dialog.image_labels.isChecked()
    assert not dialog.current_only.isEnabled()
    assert dialog.label_options() is None
    assert dialog.start()
    assert api.calls[-1]["image_labels"] is None
    dialog.close()

    dialog = ExportDialog(None, Runner(), api, ["record"], "all records", tmp_path / "e2")  # type: ignore[arg-type]
    dialog.image_labels.setChecked(True)
    assert dialog.current_only.isEnabled()
    dialog.label_sources["vlm"].setChecked(True)
    dialog.current_only.setChecked(False)
    assert dialog.start()
    assert api.calls[-1]["image_labels"] == {"sources": ["human", "vlm"], "states": "all"}
    assert "Image labels: 7 labels in 3 frames." in dialog.message.text()
    dialog.close()


def test_no_source_is_refused(tmp_path: Path) -> None:
    api = Api()
    dialog = ExportDialog(None, Runner(), api, ["record"], "all records", tmp_path / "e")  # type: ignore[arg-type]
    dialog.image_labels.setChecked(True)
    dialog.label_sources["human"].setChecked(False)
    assert not dialog.start()
    assert api.calls == [] and "Select a source" in dialog.message.text()
    dialog.close()


def test_an_export_function_without_the_option_disables_the_box(tmp_path: Path) -> None:
    class Old:
        def export_manifest(self, records: Any, dest: Path, copy_files: bool) -> Any:
            return None

    assert not accepts_keyword(Old().export_manifest, "image_labels")
    dialog = ExportDialog(None, Runner(), Old(), ["record"], "", tmp_path / "e")  # type: ignore[arg-type]
    assert not dialog.image_labels.isEnabled()
    assert "Image labels" not in result_text(object(), 1, tmp_path)
    dialog.close()
