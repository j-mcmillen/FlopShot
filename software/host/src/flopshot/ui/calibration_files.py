"""The kept camera calibrations, and the calculation from a folder of picture pairs, for the page
"Camera calibration" (V3-T1, issue #75; software/docs/calibration.md; issue #637).

``StoredCard`` lists the calibration store and makes one of them active. ``FolderCard`` calculates
from the pictures of a folder, in a worker thread, and shows the report. A result that is not
refused is kept and becomes the active camera calibration.

The rotation of each camera (0 or 180) is an input (review I6 of pull request #201). It starts from
``capture.json`` of the folder, else from the rotation that the app stored for the cameras. The user
must confirm values that do not come from ``capture.json``. The optics are those of the page. When
they differ from those of ``capture.json``, the card shows the two values, and the user must confirm
them (issue #616). Only one calculation runs at a time, and it goes on when the page hides. The
folder field is read when the user stops typing, not at each key (issue #345).

The only command here is ``ReloadCameraCalibration``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import astuple, replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
)

from flopshot.calibration.folder import (
    FolderSolve,
    folder_optics,
    folder_rotations,
    solve_picture_folder,
)
from flopshot.calibration.guidance import with_camera_height
from flopshot.calibration.result import Optics
from flopshot.calibration.solve import DEFAULT_SETTINGS
from flopshot.calibration.store import (
    active_camera_calibration_id,
    load_calibration_result,
    scan_camera_calibrations,
    set_active_camera_calibration,
)
from flopshot.core import commands as cmd
from flopshot.ui import style
from flopshot.ui.board_settings import BoardValues
from flopshot.ui.browser_jobs import JobRunner
from flopshot.ui.calibration_values import OPTICS_TEXT, SpacingOffer, ValuesCard, optics_text
from flopshot.ui.setting_editors import prepare_editor, set_css, text_label
from flopshot.ui.step_page import Card, push_button

CAMERA_LANE = "files"
#: The folder field is read this time after the last key (issue #345).
FOLDER_CHECK_DELAY_MS = 400
ID_ROLE = int(Qt.ItemDataRole.UserRole)
LIST_PX, REPORT_PX = 96, 180
RUN_BUTTON = "Calculate and keep"
ERROR = style.LEVEL_COLOURS["error"]
#: The two marks in the note of the optics, as ``ValuesCard.optics`` writes them.
MARKS = tuple(
    f"{filters}, {focus}"
    for filters in ("filters installed", "no IR filters")
    for focus in ("focus locked", "focus not locked")
)


def optics_differ(page: Optics, folder: Optics | None) -> bool:
    """The optics of the page are not those of the pictures: another state, or other marks. A
    folder without optics is as a provisional one. A note that is not of the app (the tool
    ``flopshot-calibrate`` takes each text) has no marks: then only the state counts."""
    if folder is None:
        return page.state == "final"
    return page.state != folder.state or (folder.note in MARKS and page.note != folder.note)


def stored_rotations(store: Any) -> dict[str, int]:
    """The rotation of each camera that the app stored (``cameras/<camera>/rotation`` of the
    preference store of the main window, as ``flopshot-record`` reads it). 0 without a store,
    without a value, or if the store cannot be read."""
    from flopshot.cameras.rotation import load_rotations

    try:
        return load_rotations(store)
    except Exception:
        return {"a": 0, "b": 0}


def active_from_scan(results: list[Any], root: Path) -> Any:
    """The active camera calibration, with the result of ``scan_camera_calibrations`` (newest
    first): the same choice as ``get_active_calibration_result``, without a second scan. The
    calibration that ``active.json`` names is read again only if it is not in ``results`` (a
    file that is not valid: the error of the store goes to the caller)."""
    cid = active_camera_calibration_id(root)
    if cid is None:
        return results[0] if results else None
    for result in results:
        if result.calibration_id == cid:
            return result
    return load_calibration_result(cid, root)


def calibration_line(result: Any, active_id: str | None) -> str:
    """One line of the list of the stored camera calibrations."""
    st = result.stereo
    base = "-" if st is None else f"{st.baseline_m * 1000:.2f} mm"
    rms = ", ".join(f"{lens.rms_px:.3f}" for _, lens in sorted(result.cameras.items()))
    mark = " [ACTIVE]" if result.calibration_id == active_id else ""
    rot = "/".join(str(v) for _, v in sorted(result.rotation.items()))
    return (
        f"{result.calibration_id}{mark} | {result.status} | optics {result.optics.state} | "
        f"rotation {rot} | baseline {base} | rms ({rms}) px | {result.created_utc}"
    )


class StoredCard(Card):
    """The calibration store: the active camera calibration, and the list."""

    def __init__(self, proxy: Any, calibration_root: Callable[[], Path]) -> None:
        super().__init__("Kept camera calibrations")
        self.proxy = proxy
        self.root = calibration_root
        self.active_label = text_label(name="stored_active")
        self.list = QListWidget()
        self.list.setFixedHeight(LIST_PX)
        # A click selects a line. The keys stay for the window: R and Esc operate.
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.activate_button = push_button(
            "Set active", "The app uses the selected camera calibration from now on"
        )
        self.activate_button.clicked.connect(self.activate)
        self.refresh_button = push_button("Refresh", "Read the calibration folder again")
        self.refresh_button.clicked.connect(self.refresh)
        self.message = text_label(colour=ERROR, name="stored_message")
        self.message.hide()
        self.list.currentItemChanged.connect(lambda *_: self._enable())
        row = QHBoxLayout()
        row.addWidget(self.activate_button)
        row.addWidget(self.refresh_button)
        row.addStretch(1)
        self.rows.addWidget(self.active_label)
        self.rows.addWidget(self.list)
        self.rows.addLayout(row)
        self.rows.addWidget(self.message)
        self._enable()

    def _enable(self) -> None:
        self.activate_button.setEnabled(self.list.currentItem() is not None)

    def _tell(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def refresh(self, *_: Any) -> None:
        """One scan of the store (issue #345). A file that is not used is visible, not only in the
        log (review I7 of #201)."""
        self._tell("")
        self.list.clear()
        root = self.root()
        results, skipped = scan_camera_calibrations(root)
        active = None
        try:
            active = active_from_scan(results, root)
        except (OSError, ValueError) as exc:
            text, colour = f"The active camera calibration cannot be read: {exc}", ERROR
        else:
            if active is None:
                text = "No camera calibration exists. Take the pictures of the board on this page."
                colour = style.WARNING
            else:
                text = (
                    f"Active camera calibration: {active.calibration_id} ({active.status}, "
                    f"optics {active.optics.state})"
                )
                colour = style.OK
                if active.optics.state == "provisional":
                    text += ". Provisional: calibrate again with the IR filters and locked focus."
                    colour = style.WARNING
        self.active_label.setText("\n".join((text, *skipped)))
        set_css(self.active_label, f"color: {colour};")
        active_id = None if active is None else active.calibration_id
        for result in results:
            item = QListWidgetItem(calibration_line(result, active_id))
            item.setData(ID_ROLE, result.calibration_id)
            self.list.addItem(item)
        self._enable()

    def activate(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        cid = str(item.data(ID_ROLE))
        try:
            set_active_camera_calibration(cid, self.root())
        except (OSError, ValueError) as exc:
            self._tell(f"{cid} cannot be made active: {exc}")
            return
        self.refresh()
        reload_in_core(self.proxy, cid, click=True)


def reload_in_core(proxy: Any, cid: str, *, click: bool) -> None:
    """A session that runs uses the calibration from now on. ``click``: the user did it now. The end
    of a calculation is no user activity."""
    if proxy.running:
        if click:
            proxy.command(cmd.UserActivity())
        proxy.command(cmd.ReloadCameraCalibration(cid))


class FolderCard(Card):
    """The calculation from a folder, and the report of the last calculation."""

    kept = Signal()  # a new calibration is in the store

    def __init__(
        self, proxy: Any, store: Any, calibration_root: Callable[[], Path], values: ValuesCard
    ) -> None:
        super().__init__("Calculate from a folder of picture pairs")
        self.proxy = proxy
        self.store = store
        self.root = calibration_root
        self.values = values
        self.jobs: JobRunner | None = None  # only while a calculation runs
        self.note = text_label(
            "For pictures that the app took before. It uses the camera spacing, the optics and the "
            "uncertainty of the values above, and the board of the folder until you change a "
            "value of the board."
        )
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("folder in calibrations/board-pictures")
        self.browse_button = push_button("Browse...", "Select the folder of the pictures")
        self.browse_button.clicked.connect(self._browse)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder_edit, 1)
        folder_row.addWidget(self.browse_button)
        rotation_row = QHBoxLayout()
        self.rotation_combos: dict[str, QComboBox] = {}
        for camera in ("a", "b"):
            combo = QComboBox()
            combo.addItem("0 degrees", 0)
            combo.addItem("180 degrees", 180)
            prepare_editor(combo)
            combo.setMinimumContentsLength(8)
            combo.currentIndexChanged.connect(self._rotation_changed)
            self.rotation_combos[camera] = combo
            label = text_label(f"Rotation {camera.upper()}")
            label.setWordWrap(False)
            rotation_row.addWidget(label)
            rotation_row.addWidget(combo)
        rotation_row.addStretch(1)
        self.source_label = text_label(name="folder_source")
        self.confirm_check = QCheckBox("The rotation was the same when the pictures were taken")
        self.confirm_check.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.optics_label = text_label(name="folder_optics")
        self.optics_check = QCheckBox("The optics of this page are correct for these pictures")
        self.optics_check.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.run_button = push_button(RUN_BUTTON, "It does not use the strobe")
        self.run_button.clicked.connect(self.run)
        self.result_label = text_label(name="folder_result")
        self.offer = SpacingOffer(values)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setPlaceholderText("The report of the last calculation")
        self.report.setFixedHeight(REPORT_PX)
        self.report.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.rows.addWidget(self.note)
        self.rows.addLayout(folder_row)
        self.rows.addLayout(rotation_row)
        self.rows.addWidget(self.source_label)
        self.rows.addWidget(self.confirm_check)
        self.rows.addWidget(self.optics_label)
        self.rows.addWidget(self.optics_check)
        self.rows.addWidget(self.run_button)
        self.rows.addWidget(self.result_label)
        self.rows.addWidget(self.offer)
        self.rows.addWidget(self.report)

        #: The rotation of capture.json of the folder, or None.
        self.folder_rotation: dict[str, int] | None = None
        #: The optics of capture.json of the folder, or None.
        self.folder_optics: Optics | None = None
        self._page_optics: Optics | None = None  # those that the confirmation is for
        self._setting_rotation = False
        self._pending = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(FOLDER_CHECK_DELAY_MS)
        self._timer.timeout.connect(self.check_folder_now)
        self.folder_edit.textChanged.connect(self._folder_text_changed)
        self.folder_edit.editingFinished.connect(self.check_folder_now)
        values.changed.connect(self._values_changed)
        self._folder_changed("")

    # ------------------------------------------------------------------ the folder, the rotation

    def _browse(self) -> None:
        picked = QFileDialog.getExistingDirectory(self, "Select the folder of the pictures")
        if picked:
            self.folder_edit.setText(picked)

    def _folder_text_changed(self, _text: str) -> None:
        """A key in the folder field: the folder is read later (no file work at each key).
        A text that the program sets (``setText``, the "Browse..." button) is read at once."""
        self._pending = True
        if self.folder_edit.isModified():
            self._timer.start()
        else:
            self.check_folder_now()

    def check_folder_now(self) -> None:
        """Read the changed folder now, if a change waits."""
        if self._pending:
            self._pending = False
            self._timer.stop()
            self._folder_changed(self.folder_edit.text())

    def _folder_changed(self, text: str) -> None:
        """A new folder: the rotation of ``capture.json``, else the stored rotation. Its optics are
        only for the comparison."""
        from flopshot.calibration.capture import read_capture_info

        folder = Path(text.strip()) if text.strip() else None
        self.folder_rotation = self.folder_optics = None
        self.offer.show_result(None)  # it is of the folder before
        if folder is not None and folder.is_dir():
            try:
                info = read_capture_info(folder)
            except (OSError, ValueError):
                info = {}
            self.folder_rotation = folder_rotations(info)
            self.folder_optics = folder_optics(info)
        found = self.folder_rotation
        self._set_rotations(found if found is not None else stored_rotations(self.store))
        self._rotation_changed()
        self._optics_changed()

    def rotations(self) -> dict[str, int]:
        """The rotation of each camera (after the check of a changed folder)."""
        self.check_folder_now()
        return self._combo_rotations()

    def _combo_rotations(self) -> dict[str, int]:
        return {c: int(combo.currentData()) for c, combo in self.rotation_combos.items()}

    def _set_rotations(self, values: Mapping[str, int]) -> None:
        self._setting_rotation = True
        try:
            for camera, combo in self.rotation_combos.items():
                combo.setCurrentIndex(max(0, combo.findData(int(values.get(camera, 0)))))
        finally:
            self._setting_rotation = False

    def needs_confirmation(self) -> bool:
        """The values do not come from ``capture.json`` of the folder."""
        self.check_folder_now()
        return self._needs_confirmation()

    def _needs_confirmation(self) -> bool:
        return self.folder_rotation is None or self._combo_rotations() != self.folder_rotation

    def _rotation_changed(self, *_: Any) -> None:
        if self._setting_rotation:
            return
        self.confirm_check.setChecked(False)
        there = self.folder_rotation
        if there is not None and self._combo_rotations() == there:
            text = "From capture.json of the folder."
        elif there is not None:
            text = (
                f"Changed: capture.json of the folder has A {there['a']}, B {there['b']} degrees. "
                "Confirm the values below."
            )
        elif self.folder_edit.text().strip():
            text = (
                "The folder has no rotation information (capture.json). The values are the "
                "stored rotation of the cameras of the app. Check them and confirm below."
            )
        else:
            text = "The values are the stored rotation of the cameras of the app."
        self.source_label.setText(text)
        self.confirm_check.setVisible(self._needs_confirmation())

    # ------------------------------------------------------------------ the optics

    def page_optics(self) -> Optics:
        return Optics(*self.values.optics())

    def needs_optics_confirmation(self) -> bool:
        """The optics of the page are not those of ``capture.json`` of the folder."""
        self.check_folder_now()
        return self._needs_optics_confirmation()

    def _needs_optics_confirmation(self) -> bool:
        there = bool(self.folder_edit.text().strip())
        return there and optics_differ(self.page_optics(), self.folder_optics)

    def _values_changed(self) -> None:
        """A value of the page changed. Only other optics need a new confirmation."""
        if self.page_optics() != self._page_optics:
            self._optics_changed()

    def _optics_changed(self) -> None:
        """Other optics of the page, or another folder."""
        self._page_optics = page = self.page_optics()
        self.optics_check.setChecked(False)
        there = self.folder_optics
        found = "no optics" if there is None else f"the optics {optics_text(*astuple(there))}"
        self.optics_label.setText(
            f"The values above have the optics {optics_text(*astuple(page))}. capture.json of the "
            f"folder has {found}. The calculation uses the values above. Check them and confirm "
            "below."
        )
        needs = self._needs_optics_confirmation()
        self.optics_label.setVisible(needs)
        self.optics_check.setVisible(needs)

    # ------------------------------------------------------------------ the calculation

    @property
    def running(self) -> bool:
        return self.jobs is not None

    def _tell(self, text: str, colour: str = "") -> None:
        self.result_label.setText(text)
        set_css(self.result_label, f"color: {colour};" if colour else "")

    def run(self) -> None:
        """Start the calculation in the worker (the GUI thread does not wait)."""
        if self.running:
            self._tell("A camera calibration is being calculated. Wait for its result.")
            return
        text = self.folder_edit.text().strip()
        if not text:
            self._tell("Select the folder of the pictures.")
            return
        folder = Path(text)
        if not folder.is_dir():
            self._tell(f"Folder not found: {folder}")
            return
        if self.values.optics_problem():
            self._tell(OPTICS_TEXT)
            return
        if self.needs_confirmation() and not self.confirm_check.isChecked():
            self._tell(
                "Check the rotation of each camera and confirm it: " + self.source_label.text()
            )
            return
        if self.needs_optics_confirmation() and not self.optics_check.isChecked():
            self._tell("Check the optics and confirm them: " + self.optics_label.text())
            return
        self.values.complete()
        # The kept board is only for the strobe: the folder has its own one.
        board = BoardValues() if self.values.is_kept else self.values.board_values()
        kwargs: dict[str, Any] = {
            "board_file": Path(board.path) if board.path else None,
            "square_mm": board.square_mm,
            "marker_mm": board.marker_mm,
            "optics": self.page_optics(),
            "jackknife": self.values.uncertainty_check.isChecked(),
            "calibration_root": self.root(),
            "rotation": self.rotations(),
            "settings": with_camera_height(
                replace(DEFAULT_SETTINGS, mechanical_baseline_m=self.values.spacing_m()),
                self.values.height_m() or None,
            ),
        }
        self.jobs = JobRunner(self)
        self.run_button.setEnabled(False)
        self._tell("Calculating...")
        self.offer.show_result(None)
        self.report.setPlainText("")
        self.jobs.submit(
            CAMERA_LANE, lambda: solve_picture_folder(folder, **kwargs), self._done, self._failed
        )

    def _job_ended(self) -> None:
        jobs, self.jobs = self.jobs, None
        self.run_button.setEnabled(True)
        if jobs is not None:
            jobs.close()
            jobs.deleteLater()

    def _done(self, done: FolderSolve) -> None:
        from flopshot.calibration.cli import report_text

        self._job_ended()
        result = done.result
        self.report.setPlainText(report_text(result) + f"\nfile: {done.file}")
        self.offer.show_result(result, RUN_BUTTON)
        if done.stored is None:
            reasons = "; ".join(r.text for r in result.refusals())
            self._tell(
                f"REFUSED: {result.calibration_id} is not kept and not used. {reasons}", ERROR
            )
            return
        self._tell(
            f"{result.status.upper()}: {result.calibration_id} (optics {result.optics.state}) "
            "is kept and is the active camera calibration.",
            style.OK if result.status == "ok" else style.WARNING,
        )
        self.kept.emit()
        reload_in_core(self.proxy, result.calibration_id, click=False)

    def _failed(self, exc: BaseException) -> None:
        self._job_ended()
        self._tell(f"The calculation stopped: {exc}", ERROR)

    def show_report(self, event: Any) -> None:
        """The report of the pictures of this page (``BoardCaptureEvent`` with a result)."""
        from flopshot.calibration.cli import report_text

        self.report.setPlainText(report_text(event.result) + f"\nfolder: {event.folder}")
        self._tell("The report below is of the last pictures of this page.")
        self.offer.show_result(None)  # the card of that result has its own one

    def close_jobs(self) -> None:
        """The app ends: the result of a calculation that runs is lost in the window."""
        if self.jobs is not None:
            self.jobs.close()
