"""Camera and session calibration dialog (V3-T1, V3-T2, V3-T5, V3-T7, V3-T10).

The camera calibration tab uses the ChArUco tool of task V3-T1 (issue #75;
software/docs/calibration.md). It starts the pictures of the board with the flashes of the strobe
(issue #528): the core takes them and calculates (``flopshot.core.board_capture``), and the tab
"Pictures of the board" shows the timed guidance (``flopshot.ui.board_capture``). The focus
step is the page "Focus of the lenses" of the main window (issue #630): a button here shows it. The
app keeps the board and its measured sizes for the two (``flopshot.ui.board_settings``). It can also
calculate from a folder of picture pairs, in a worker thread. It shows the result (quality
numbers, reasons, optics state, identifier). A result that is not refused is kept in the
calibration store as the active camera calibration.

The rotation of each camera (0 or 180) is an input of the tab (review I6 of pull request #201).
It starts from ``capture.json`` of the folder, else from the rotation that the app stored for
the cameras (page Settings, key ``cameras/<camera>/rotation`` of the preference store of the
main window). The user must confirm values
that do not come from ``capture.json``. Only one camera calculation runs at a time in the app:
a window that is closed during a calculation is shown again by ``open_calibration``, and a
second window does not start a second calculation.

A closed window is released (issue #345): it is disconnected from the events of the core, its
job runner is closed and the window is deleted. A window that is closed during its camera
calculation is released when the calculation ends, if it is not shown again before. The folder
field is read when the user stops typing, not at each key.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QFontDatabase, QKeyEvent, QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from flopshot.calibration.folder import FolderSolve, folder_rotations, solve_picture_folder
from flopshot.calibration.store import (
    active_camera_calibration_id,
    default_calibration_root,
    default_fixture_file,
    load_calibration_result,
    load_fixture_definition,
    save_fixture_definition,
    scan_camera_calibrations,
    set_active_camera_calibration,
)
from flopshot.core import commands as cmd
from flopshot.ui import style
from flopshot.ui.board_capture import SAFETY_TEXT, BoardCaptureView
from flopshot.ui.board_settings import BoardValues, load_board_values, save_board_values
from flopshot.ui.bridge import AppProxy
from flopshot.ui.browser_jobs import JobRunner

_DIALOG: CalibrationWindow | None = None
#: The window whose camera calculation runs, or None: one calculation at a time in the app.
_CAMERA_JOB_OWNER: CalibrationWindow | None = None

#: The job lane of the camera calibration (one job at a time).
CAMERA_LANE = "files"
#: The folder field is read this time after the last key (issue #345).
FOLDER_CHECK_DELAY_MS = 400
#: The button "Run session calibration" waits for the answer of the core at most this time
#: after a click (finding S2 of pull request #471).
RUN_ANSWER_MS = 3000
_ENTER_KEYS = (Qt.Key.Key_Return, Qt.Key.Key_Enter)


#: The first step of the two instructions. It starts with the condition of the strobe (finding
#: S3 of pull request #471): a person is at the fixture in this step.
_FIXTURE_STEP = (
    "Read all the steps before you start.\n"
    "1. The strobe must not be armed while you put, point or move the fixture. If the strobe "
    "is armed, push Stop (Esc) first. Put the 4-ball calibration fixture on the mat, 0.50 m to "
    "0.70 m from the unit. Point the fixture along the target line. Look at the spirit level "
    "of the fixture. If you made the mat level with it, select this in 'Level reference'.\n"
)
_ARM_STEP = (
    "3. Go to the computer. Switch the tee watch on and arm the strobe there (Ready key in the "
    "main window).\n"
)
_AFTER_STEP = (
    "6. Push Stop (Esc) before you go to the fixture. Move, point or remove the fixture only "
    "when the strobe is not armed."
)
#: The instructions of the session tab (issues #79 and #527). Step 5: each sentence is a sentence
#: of docs/safety.md, section 2.5, word for word (do not change them only here), except the
#: sentence "Keep hands and eyes clear of the strobe emitters.", which is a text of the app.
#: The sentence about children and animals is a sentence of the CAUTION of that section, which
#: has capital letters.
CALIBRATION_FRAMES_TEXT = (
    _FIXTURE_STEP
    + "2. The cameras must be in the stream mode (the default). The session calibration does not "
    "operate in the trigger mode (start option --camera-mode trigger). The controller needs the "
    "firmware 0.8.0 or later.\n"
    + _ARM_STEP
    + "4. Push 'Run session calibration'. The controller gives 8 calibration frames with "
    "calibration flashes (approximately 2 s).\n"
    "5. Safety (docs/safety.md, section 2.5): Keep children and animals away from the unit "
    "during the session calibration. Keep hands and eyes clear of the strobe emitters. The "
    "calibration flashes do not change the distances: 100 mm or more between the emitters and "
    "the eyes of persons and animals, and 77 mm for the failure condition (section 2.1). Point "
    "the fixture before you arm the strobe. Then go to the computer. Do not put your head "
    "between the unit and the fixture. During the calibration frames, the lamp IR ON (D8) "
    "blinks approximately 4 times per second. A continuous light still shows a fault (section "
    "2.1). Disconnect the USB-C power supply immediately.\n" + _AFTER_STEP
)


def _board_folder() -> str:
    """The folder of the printed calibration target, when the app runs from the repository."""
    parents = Path(__file__).resolve().parents
    folder = parents[5] / "hardware" / "calibration-target" if len(parents) > 5 else None
    return str(folder) if folder is not None and folder.is_dir() else ""


#: The place of the focus step (issue #630).
FOCUS_PLACE_TEXT = (
    "Set the focus of the lenses before you take the pictures: page Setup, step Focus of the "
    "lenses. A new focus makes each earlier camera calibration not valid."
)
FOCUS_PAGE_BUTTON = "Close this window, show the focus page"
#: The board fields have the values of the last time.
KEPT_BOARD_TEXT = (
    "The app kept this board and its measured sizes. Examine them before you start. A folder of "
    "pictures uses its own board until you change a value here."
)

#: The instructions of the pictures of the board (issue #528).
BOARD_STEPS_TEXT = (
    "1. The cameras must be in the stream mode (the default), and the controller needs the "
    "firmware 0.8.0 or later. Select the file of your board above (the printed calibration target: "
    "hardware/calibration-target/board.json), and give its measured sizes.\n"
    "2. Switch the tee watch on with its watch flashes, and arm the strobe (Ready key in the main "
    "window). An arm time of 300 s is sufficient for approximately 35 poses of 8 s.\n"
    "3. Push 'Start', then take the board and go to the unit. The display tells when to HOLD STILL "
    "(two short flash sequences) and when to MOVE. No key is necessary.\n"
    "4. Show the board to the two cameras at 0.35 m to 0.8 m: in each corner of the pictures, "
    "tilted by 20 degrees or more up, down, left and right. The app stops when the pictures are "
    "enough, and calculates.\n" + SAFETY_TEXT
)


#: What the state "session calibration" waits for, and how to leave it (review F6 of #202,
#: calibration-fixture-spec.md section 14.6).
GATE_LOCKED_TEXT = (
    "Locked (session calibration state). To leave the state: push Stop (Esc), remove the "
    "fixture, then arm the strobe again (R) with the tee watcher and its watch flashes on. The "
    "state ends when 10 lit watch frames of each camera in 2 s do not show the fixture. Without "
    "watch flashes, push 'Leave calibration state'. Do the same if the state does not end: the app "
    "possibly did not see the fixture in the watch flashes before."
)


#: The question of the button "Leave calibration state" (review F5 a of #202).
LEAVE_CONFIRM_TEXT = (
    "Is the calibration fixture off the mat?\n\n"
    "When you leave the calibration state, the ball gate opens again with the rules of the "
    "tee watch: the tee watch can see the ball B1 of the fixture as a ball on the tee. Remove "
    "the fixture first (with the strobe not armed)."
)


def _camera_job_owner() -> CalibrationWindow | None:
    """The window whose camera calculation runs, or None. A window whose job runner was closed
    keeps the calculation only while its worker still runs. A window that Qt deleted (for
    example with its parent) has no calculation."""
    global _CAMERA_JOB_OWNER
    owner = _CAMERA_JOB_OWNER
    if owner is not None and (
        not shiboken6.isValid(owner) or (owner.jobs.closed and not owner.jobs.busy())
    ):
        _CAMERA_JOB_OWNER = owner = None
    return owner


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


class RunButton(QPushButton):
    """The button "Run session calibration" (finding S2 of pull request #471). It is never the
    default button of the window. Enter on the button operates it, but a held Enter operates it
    one time only: each request can cause calibration flashes."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.setAutoDefault(False)
        self.setDefault(False)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        if event.key() in _ENTER_KEYS:
            event.accept()  # never to the window: it would push its default button
            if not event.isAutoRepeat():
                self.click()
            return
        super().keyPressEvent(event)


class CalibrationWindow(QDialog):
    """Non-modal dialog for camera calibration management and session fixture calibration."""

    def __init__(
        self,
        proxy: AppProxy,
        *,
        calibration_root: Path | None = None,
        store: Any = None,
        parent: QWidget | None = None,
        focus_page: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.proxy = proxy
        #: The calibration store: that of the data root of the app (``calibration_root_for``;
        #: review F9 of #202). None: the store of the default data root.
        self.calibration_root: Path = (
            Path(calibration_root) if calibration_root is not None else default_calibration_root()
        )
        #: The preference store of the main window (the stored rotation of the cameras).
        self.store = store
        #: Shows the page "Focus of the lenses" of the main window.
        self.focus_page = focus_page
        self.jobs = JobRunner(self)
        # A closed window is released (issue #345), except while its camera calculation runs:
        # ``_closed`` then keeps it, and ``open_calibration`` shows it again. Each way to close
        # (the Close button, ``close()``, Esc, ``reject()``, ``accept()``, ``done()``) goes to
        # ``_closed``. No ``WA_DeleteOnClose``: ``QDialog.done`` would delete the window with
        # no close event (review B1 of #384).
        #: True if the window was closed while its camera calculation ran: the window is
        #: released when the calculation ends, if it is not shown again before.
        self._release_after_job = False
        #: True after ``_release``: the window is deleted.
        self._released = False
        #: True while the window is connected to ``calibration_status``.
        self._connected = False
        #: The core has a session calibration with calibration frames in work (last event).
        self._frames_running = False
        #: True from a request of a session calibration to the next event of the core.
        self._run_waits = False
        #: Ends the wait if no event comes: the button does not stay disabled.
        self._run_timer = QTimer(self)
        self._run_timer.setSingleShot(True)
        self._run_timer.setInterval(RUN_ANSWER_MS)
        self._run_timer.timeout.connect(self._run_answered)
        #: The start command of the camera calibration that waits for the answer of the core: a
        #: second click sends no second one. The same time limit.
        self._board_waits = False
        self._board_timer = QTimer(self)
        self._board_timer.setSingleShot(True)
        self._board_timer.setInterval(RUN_ANSWER_MS)
        self._board_timer.timeout.connect(self._board_answered)
        self.setWindowTitle("FlopShot Calibration")
        self.resize(640, 520)

        root_layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root_layout.addWidget(self.tabs, 1)

        self.camera_tab = self._build_camera_tab()
        self.session_tab = self._build_session_tab()
        self.tabs.addTab(self.session_tab, "Session calibration")
        self.tabs.addTab(self.camera_tab, "Camera calibration")
        #: The timed guidance of the pictures of the board (issue #528).
        self.board_view = BoardCaptureView(self.proxy)
        self.board_view.start_requested.connect(self.start_board_capture)
        self.board_view.calculate_requested.connect(self.calculate_board_capture)
        self.tabs.addTab(self.board_view, "Pictures of the board")

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        close_row.addWidget(close_btn)
        root_layout.addLayout(close_row)

        self.proxy.events.calibration_status.connect(self.on_calibration_status)
        self.proxy.events.board_capture.connect(self.on_board_capture)
        self.proxy.events.app_ended.connect(self._on_app_ended)
        self._connected = True
        self.refresh_camera_list()
        self.refresh_fixture_state()
        self.on_calibration_status(self.proxy.calibration_status)

    # ------------------------------------------------------------------ close and release

    def done(self, result: int) -> None:
        """Esc, ``reject()``, ``accept()`` and ``done()``: hide the window, then ``_closed``.
        (``close()`` and the close button come here too, through ``QDialog.closeEvent``.)"""
        super().done(result)
        self._closed()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt name)
        # ``QDialog.closeEvent`` calls ``reject()`` for a shown window. ``_closed`` again covers
        # a window that is already hidden (it does nothing the second time).
        super().closeEvent(event)
        if event.isAccepted():
            self._closed()

    def _closed(self) -> None:
        """Release the closed window (issue #345): disconnect it from the proxy, close its job
        runner and delete it. While its camera calculation runs, the window is only hidden: it
        keeps the calculation, ``open_calibration`` shows it again, and it is released when the
        calculation ends (if it is not shown again before)."""
        if self._released:
            return
        self.board_view.end()  # nobody sees the guidance: no more flash sequences
        if self.camera_job_running:
            self._release_after_job = True
            return
        self._release()
        self.deleteLater()

    def _release_if_closed(self) -> None:
        """After the calculation of a window that was closed during it: release the window if
        it was not shown again. (Qt sends no second close event to the hidden window.)"""
        if self._release_after_job and not self.isVisible() and not self.camera_job_running:
            self._release()
            self.deleteLater()

    def _release(self) -> None:
        """Disconnect the window from the proxy and close its job runner (the window is
        deleted after this)."""
        global _DIALOG
        self._release_after_job = False
        self._released = True
        if self._connected:
            self._connected = False
            with contextlib.suppress(RuntimeError, TypeError):  # already disconnected
                self.proxy.events.calibration_status.disconnect(self.on_calibration_status)
                self.proxy.events.board_capture.disconnect(self.on_board_capture)
                self.proxy.events.app_ended.disconnect(self._on_app_ended)
        self._folder_timer.stop()
        self._run_timer.stop()
        self._board_timer.stop()
        self.jobs.close()
        if _DIALOG is self:
            _DIALOG = None

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt name)
        # Shown again during its calculation: the window stays after the calculation.
        self._release_after_job = False
        super().showEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        # A held Enter, or Enter while the tab keeps the focus of the disabled button "Run
        # session calibration", does not push the default button of the window.
        if event.key() in _ENTER_KEYS and (
            event.isAutoRepeat() or self.focusWidget() is self.session_tab
        ):
            event.accept()
            return
        # Esc stops the strobe (the main window sends it, ``stop_path``). It must not also close
        # the window during the pictures of the board: the user continues after the stop.
        if event.key() == Qt.Key.Key_Escape and self.board_view.takes_esc:
            event.accept()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------ tabs

    def _build_camera_tab(self) -> QWidget:
        tab = QScrollArea()
        tab.setWidgetResizable(True)
        content = QWidget()
        tab.setWidget(content)
        layout = QVBoxLayout(content)

        self.cam_active_label = QLabel()
        self.cam_active_label.setWordWrap(True)
        layout.addWidget(self.cam_active_label)

        box_list = QGroupBox("Stored camera calibrations")
        bl = QVBoxLayout(box_list)
        self.cam_list = QListWidget()
        bl.addWidget(self.cam_list)
        row_btn = QHBoxLayout()
        self.activate_btn = QPushButton("Set active")
        self.activate_btn.clicked.connect(self.activate_selected_camera_calibration)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_camera_list)
        row_btn.addWidget(self.activate_btn)
        row_btn.addWidget(refresh_btn)
        row_btn.addStretch(1)
        bl.addLayout(row_btn)
        layout.addWidget(box_list)

        box_board = QGroupBox("Board and optics")
        form = QFormLayout(box_board)
        board_row = QHBoxLayout()
        self.board_edit = QLineEdit()
        self.board_edit.setPlaceholderText(
            "board.json (for a picture folder, empty: the board of the folder)"
        )
        board_btn = QPushButton("Browse...")
        board_btn.clicked.connect(self._browse_board)
        board_row.addWidget(self.board_edit, 1)
        board_row.addWidget(board_btn)
        form.addRow("Board:", board_row)

        self.square_spin = QDoubleSpinBox()
        self.square_spin.setRange(0.0, 200.0)
        self.square_spin.setDecimals(3)
        self.square_spin.setSpecialValueText("as the board")
        self.marker_spin = QDoubleSpinBox()
        self.marker_spin.setRange(0.0, 200.0)
        self.marker_spin.setDecimals(3)
        self.marker_spin.setSpecialValueText("as the board")
        form.addRow("Measured square (mm):", self.square_spin)
        form.addRow("Measured marker (mm):", self.marker_spin)
        self.kept_label = QLabel(KEPT_BOARD_TEXT)
        self.kept_label.setWordWrap(True)
        self.kept_label.hide()
        form.addRow(self.kept_label)
        #: The fields have the kept values, and the user did not change them in this window.
        self._board_is_kept = False
        self._board_file = ""  # the file that the measured sizes are for
        self._show_kept_board()
        self.board_edit.textEdited.connect(self._board_changed)
        self.board_edit.editingFinished.connect(self._board_edited)
        for spin in (self.square_spin, self.marker_spin):
            spin.valueChanged.connect(self._board_changed)
            spin.editingFinished.connect(self._board_edited)

        self.optics_combo = QComboBox()
        self.optics_combo.addItem("Provisional (no IR filters or focus not locked)", "provisional")
        self.optics_combo.addItem("Final (IR filters installed, focus locked)", "final")
        self.filters_check = QCheckBox("IR filters installed")
        self.focus_check = QCheckBox("Focus locked")
        form.addRow("Optics:", self.optics_combo)
        form.addRow("", self.filters_check)
        form.addRow("", self.focus_check)
        self.uncertainty_check = QCheckBox("Calculate the uncertainty (slower)")
        self.uncertainty_check.setChecked(True)
        form.addRow("", self.uncertainty_check)
        layout.addWidget(box_board)

        box_take = QGroupBox("Take the pictures with the strobe")
        form = QFormLayout(box_take)
        self.board_steps = QLabel(BOARD_STEPS_TEXT)
        self.board_steps.setWordWrap(True)
        form.addRow(self.board_steps)
        self.focus_place_label = QLabel(FOCUS_PLACE_TEXT)
        self.focus_place_label.setWordWrap(True)
        form.addRow(self.focus_place_label)
        self.focus_page_btn = QPushButton(FOCUS_PAGE_BUTTON)
        self.focus_page_btn.setAutoDefault(False)
        self.focus_page_btn.clicked.connect(self._show_focus_page)
        form.addRow(self.focus_page_btn)
        if self.focus_page is None:
            self.focus_page_btn.hide()
        self.pose_spin = QDoubleSpinBox()
        self.pose_spin.setRange(8.0, 30.0)
        self.pose_spin.setSingleStep(0.5)
        self.pose_spin.setDecimals(1)
        self.pose_spin.setValue(8.0)
        form.addRow("Time for each pose (s):", self.pose_spin)
        self.start_board_btn = RunButton("Start")
        self.start_board_btn.clicked.connect(lambda: self.start_board_capture(False))
        form.addRow(self.start_board_btn)
        self.board_message = QLabel()
        self.board_message.setWordWrap(True)
        form.addRow(self.board_message)
        layout.addWidget(box_take)

        box_run = QGroupBox("Calculate from a folder of picture pairs")
        form = QFormLayout(box_run)
        dir_row = QHBoxLayout()
        self.pair_dir_edit = QLineEdit()
        self.pair_dir_edit.setPlaceholderText("folder in calibrations/board-pictures")
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_pair_dir)
        dir_row.addWidget(self.pair_dir_edit, 1)
        dir_row.addWidget(browse_btn)
        form.addRow("Pictures folder:", dir_row)

        # The rotation of each camera at the pictures (review I6 of #201).
        rot_row = QHBoxLayout()
        self.rotation_combos: dict[str, QComboBox] = {}
        for cam in ("a", "b"):
            combo = QComboBox()
            combo.addItem("0 degrees", 0)
            combo.addItem("180 degrees", 180)
            combo.currentIndexChanged.connect(self._rotation_changed)
            self.rotation_combos[cam] = combo
            rot_row.addWidget(QLabel(f"Camera {cam.upper()}:"))
            rot_row.addWidget(combo)
        rot_row.addStretch(1)
        form.addRow("Rotation:", rot_row)
        self.rotation_source_label = QLabel()
        self.rotation_source_label.setWordWrap(True)
        form.addRow("", self.rotation_source_label)
        self.rotation_confirm_check = QCheckBox(
            "The rotation values are those of the cameras when the pictures were taken"
        )
        form.addRow("", self.rotation_confirm_check)
        #: The rotation of capture.json of the folder, or None.
        self.folder_rotation: dict[str, int] | None = None
        self._setting_rotation = False
        # The folder is read when the user stops typing, not at each key (issue #345): a
        # short timer, or at once when the field loses the focus or a value of the rotation
        # is read (``_check_folder_now``).
        self._folder_pending = False
        self._folder_timer = QTimer(self)
        self._folder_timer.setSingleShot(True)
        self._folder_timer.setInterval(FOLDER_CHECK_DELAY_MS)
        self._folder_timer.timeout.connect(self._check_folder_now)
        self.pair_dir_edit.textChanged.connect(self._folder_text_changed)
        self.pair_dir_edit.editingFinished.connect(self._check_folder_now)

        self.run_cam_btn = QPushButton("Calculate and keep")
        self.run_cam_btn.clicked.connect(self.run_camera_calibration_from_dir)
        form.addRow(self.run_cam_btn)

        self.cam_result_label = QLabel()
        self.cam_result_label.setWordWrap(True)
        form.addRow("Result:", self.cam_result_label)
        self.cam_report = QPlainTextEdit()
        self.cam_report.setReadOnly(True)
        self.cam_report.setMinimumHeight(180)
        self.cam_report.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        form.addRow(self.cam_report)
        layout.addWidget(box_run)
        self._folder_changed("")
        return tab

    def _build_session_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        notice = QLabel(CALIBRATION_FRAMES_TEXT)
        notice.setWordWrap(True)
        #: The instructions of the session tab (review F6 of #202).
        self.session_notice = notice
        layout.addWidget(notice)

        form = QFormLayout()
        # The fixture definition of the app: fixture.json in the calibration store (review F1
        # of #202). Without it a session calibration gives no_fixture_definition.
        fixture_row = QHBoxLayout()
        self.fixture_label = QLabel("-")
        self.fixture_label.setWordWrap(True)
        self.fixture_btn = QPushButton("Select fixture file...")
        self.fixture_btn.clicked.connect(lambda: self.select_fixture_file())
        fixture_row.addWidget(self.fixture_label, 1)
        fixture_row.addWidget(self.fixture_btn)
        form.addRow("Fixture definition:", fixture_row)
        self.level_combo = QComboBox()
        self.level_combo.addItem("Mat not adjusted (mat)", "mat")
        self.level_combo.addItem("Mat levelled with spirit level", "spirit_level_adjusted")
        form.addRow("Level reference:", self.level_combo)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        self.lock_gate_btn = QPushButton("Lock ball gate (fixture on mat)")
        self.lock_gate_btn.clicked.connect(
            lambda: self.proxy.command(cmd.SetSessionCalibrationState(True))
        )
        self.run_sess_btn = RunButton("Run session calibration")
        self.run_sess_btn.clicked.connect(self.run_session_calibration)
        self.unlock_gate_btn = QPushButton("Leave calibration state")
        self.unlock_gate_btn.clicked.connect(self.leave_calibration_state)
        btn_row.addWidget(self.lock_gate_btn)
        btn_row.addWidget(self.run_sess_btn)
        btn_row.addWidget(self.unlock_gate_btn)
        layout.addLayout(btn_row)

        box_status = QGroupBox("Session calibration and movement status")
        sl = QFormLayout(box_status)
        # The active camera calibration: identifier, optics state, or why it is not used
        # (review I2, I4 of #201).
        self.sess_camera_label = QLabel("-")
        self.sess_camera_label.setWordWrap(True)
        sl.addRow("Camera calibration:", self.sess_camera_label)
        self.sess_status_label = QLabel("-")
        self.sess_id_label = QLabel("-")
        self.sess_metrics_label = QLabel("-")
        self.sess_metrics_label.setWordWrap(True)
        self.sess_reasons_label = QLabel("-")
        self.sess_reasons_label.setWordWrap(True)
        self.sess_gate_label = QLabel("-")
        self.sess_gate_label.setWordWrap(True)
        self.sess_movement_label = QLabel("-")
        sl.addRow("Status:", self.sess_status_label)
        sl.addRow("Calibration ID:", self.sess_id_label)
        sl.addRow("Aim / level / distance:", self.sess_metrics_label)
        sl.addRow("Checks / notes:", self.sess_reasons_label)
        sl.addRow("Ball gate state:", self.sess_gate_label)
        sl.addRow("Background movement:", self.sess_movement_label)
        layout.addWidget(box_status)
        layout.addStretch(1)
        return tab

    # ------------------------------------------------------------------ actions

    def refresh_camera_list(self) -> None:
        self.cam_list.clear()
        # One scan of the store (issue #345): the active calibration comes from its result,
        # as ``get_active_calibration_result`` selects it (the file that ``active.json`` names,
        # else the newest one).
        results, skipped = scan_camera_calibrations(self.calibration_root)
        try:
            active = active_from_scan(results, self.calibration_root)
        except (OSError, ValueError) as exc:
            active = None
            self.cam_active_label.setText(f"The active camera calibration cannot be read: {exc}")
            self.cam_active_label.setStyleSheet(f"color: {style.FAIL}; font-weight: bold;")
        else:
            if active is None:
                self.cam_active_label.setText(
                    "No camera calibration exists. Take the pictures of the board below."
                )
                self.cam_active_label.setStyleSheet(f"color: {style.WARNING}; font-weight: bold;")
            else:
                text = f"Active camera calibration: {active.calibration_id} ({active.status}, "
                text += f"optics {active.optics.state})"
                if active.optics.state == "provisional":
                    text += ". Provisional: calibrate again with the IR filters and locked focus."
                self.cam_active_label.setText(text)
                color = style.OK if active.optics.state == "final" else style.WARNING
                self.cam_active_label.setStyleSheet(f"color: {color}; font-weight: bold;")
        if skipped:
            # Review I7 of #201: a file that is not used is visible, not only in the log.
            self.cam_active_label.setText(self.cam_active_label.text() + "\n" + "\n".join(skipped))
        active_id = None if active is None else active.calibration_id
        for result in results:
            item = QListWidgetItem(calibration_line(result, active_id))
            item.setData(1000, result.calibration_id)
            self.cam_list.addItem(item)

    def refresh_fixture_state(self) -> None:
        """Show the fixture definition of the store, or tell the user that there is none."""
        path = default_fixture_file(self.calibration_root)
        try:
            fdef = load_fixture_definition(path)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            text, color = f"{path} is not valid: {exc}", style.FAIL
        else:
            if fdef is None:
                text = (
                    f"None. A session calibration gives the fail no_fixture_definition. Select "
                    "the fixture definition file of your fixture (measured: "
                    "calibration-fixture-spec.md section 12; the design file "
                    "hardware/calibration-fixture/fixture-definition-design.json gives the "
                    f"warning fixture_not_measured). The app keeps it as {path}."
                )
                color = style.FAIL
            elif fdef.measured_positions_m is None:
                text = (
                    f"{fdef.fixture_id}: design positions only (warning fixture_not_measured: "
                    f"the scale of the cameras is not checked). File: {path}"
                )
                color = style.WARNING
            else:
                text, color = f"{fdef.fixture_id}: measured positions. File: {path}", style.OK
        self.fixture_label.setText(text)
        self.fixture_label.setStyleSheet(f"color: {color};")

    def select_fixture_file(self, source: Path | None = None) -> bool:
        """Copy a fixture definition file into the store (``fixture.json``). ``source`` None:
        the user selects the file. Returns True if the file is kept."""
        if source is None:
            picked, _ = QFileDialog.getOpenFileName(
                self, "Select the fixture definition", "", "Fixture definition (*.json)"
            )
            if not picked:
                return False
            source = Path(picked)
        try:
            save_fixture_definition(source, self.calibration_root)
        except (OSError, ValueError) as exc:
            self.refresh_fixture_state()
            self.fixture_label.setText(f"{source} is not kept: {exc}")
            self.fixture_label.setStyleSheet(f"color: {style.FAIL};")
            return False
        self.refresh_fixture_state()
        return True

    def activate_selected_camera_calibration(self) -> None:
        item = self.cam_list.currentItem()
        if item is None:
            return
        cid = str(item.data(1000))
        try:
            set_active_camera_calibration(cid, self.calibration_root)
        except (OSError, ValueError) as exc:
            self.cam_result_label.setText(f"{cid} cannot be made active: {exc}")
            return
        self.refresh_camera_list()
        if self.proxy.running:
            self.proxy.command(cmd.ReloadCameraCalibration(cid))

    def _browse_pair_dir(self) -> None:
        picked = QFileDialog.getExistingDirectory(self, "Select the folder of the pictures")
        if picked:
            self.pair_dir_edit.setText(picked)

    def _browse_board(self) -> None:
        picked, _ = QFileDialog.getOpenFileName(
            self, "Select board.json", _board_folder(), "Board (board.json *.json)"
        )
        if picked:
            self.board_edit.setText(picked)
            self._board_changed()
            self._board_edited()

    # ------------------------------------------------------------------ the kept board

    def _show_kept_board(self) -> None:
        """The board of the last time (issue #630). It sends nothing."""
        values = load_board_values(self.store)
        if not values.path:
            return
        self.board_edit.setText(values.path)
        self.square_spin.setValue(values.square_mm)
        self.marker_spin.setValue(values.marker_mm)
        self._board_file, self._board_is_kept = values.path, True
        self.kept_label.show()

    def _board_changed(self, *_: Any) -> None:
        """The user changed a value: the fields are for all the functions of the tab."""
        self._board_is_kept = False
        self.kept_label.hide()

    def _board_edited(self) -> None:
        """The user completed a value. Another file is another board: its sizes are not known."""
        path = self.board_edit.text().strip()
        if self._board_file and path != self._board_file:
            self.square_spin.setValue(0.0)
            self.marker_spin.setValue(0.0)
        self._board_file = path
        self._keep_board()

    def _board_values(self) -> BoardValues:
        return BoardValues(
            self.board_edit.text().strip(), self.square_spin.value(), self.marker_spin.value()
        )

    def _keep_board(self) -> None:
        try:
            save_board_values(self.store, self._board_values())
        except Exception as exc:  # the calibration continues
            self.board_message.setText(f"The app did not keep the board: {exc}")

    def _show_focus_page(self) -> None:
        """Show the focus page of the main window in the place of this window."""
        if self.focus_page is not None and self.close():
            self.focus_page()

    # ------------------------------------------------------------------ the rotation input

    def rotations(self) -> dict[str, int]:
        """The rotation of each camera in the tab (after the check of a changed folder)."""
        self._check_folder_now()
        return self._combo_rotations()

    def _combo_rotations(self) -> dict[str, int]:
        return {cam: int(combo.currentData()) for cam, combo in self.rotation_combos.items()}

    def _folder_text_changed(self, _text: str) -> None:
        """A key in the folder field: the folder is read later (no file work at each key).
        A text that the program sets (``setText``, the "Browse..." button) is read at once."""
        self._folder_pending = True
        if self.pair_dir_edit.isModified():
            self._folder_timer.start()
        else:
            self._check_folder_now()

    def _check_folder_now(self) -> None:
        """Read the changed folder now, if a change waits."""
        if not self._folder_pending:
            return
        self._folder_pending = False
        self._folder_timer.stop()
        self._folder_changed(self.pair_dir_edit.text())

    def _set_rotations(self, values: Mapping[str, int]) -> None:
        self._setting_rotation = True
        try:
            for cam, combo in self.rotation_combos.items():
                combo.setCurrentIndex(max(0, combo.findData(int(values.get(cam, 0)))))
        finally:
            self._setting_rotation = False

    def rotation_needs_confirmation(self) -> bool:
        """True if the values do not come from ``capture.json`` of the folder."""
        self._check_folder_now()
        return self._needs_confirmation()

    def _needs_confirmation(self) -> bool:
        return self.folder_rotation is None or self._combo_rotations() != self.folder_rotation

    def _folder_changed(self, text: str) -> None:
        """A new folder: the rotation of ``capture.json``, else the stored rotation."""
        from flopshot.calibration.capture import read_capture_info

        folder = Path(text.strip()) if text.strip() else None
        self.folder_rotation = None
        if folder is not None and folder.is_dir():
            try:
                self.folder_rotation = folder_rotations(read_capture_info(folder))
            except (OSError, ValueError):
                self.folder_rotation = None
        self._set_rotations(
            self.folder_rotation
            if self.folder_rotation is not None
            else stored_rotations(self.store)
        )
        self._rotation_changed()

    def _rotation_changed(self, *_: Any) -> None:
        if self._setting_rotation:
            return
        self.rotation_confirm_check.setChecked(False)
        folder_rot = self.folder_rotation
        if folder_rot is not None and self._combo_rotations() == folder_rot:
            text = "From capture.json of the folder."
        elif folder_rot is not None:
            text = (
                f"Changed: capture.json of the folder has A {folder_rot['a']}, B "
                f"{folder_rot['b']} degrees. Confirm the values below."
            )
        else:
            text = (
                "The folder has no rotation information (capture.json). The values are the "
                "stored rotation of the cameras of the app. Check them and confirm below."
            )
        self.rotation_source_label.setText(text)
        self.rotation_confirm_check.setVisible(self._needs_confirmation())

    # ------------------------------------------------------------------ the strobe (issue #528)

    def _optics(self) -> tuple[str, str] | None:
        """The state of the optics and its note, or None if they do not agree."""
        state = str(self.optics_combo.currentData())
        filters, focus = self.filters_check.isChecked(), self.focus_check.isChecked()
        if state == "final" and not (filters and focus):
            return None
        note = ", ".join(
            [
                "filters installed" if filters else "no IR filters",
                "focus locked" if focus else "focus not locked",
            ]
        )
        return state, note

    def _board(self) -> Any:
        """The board of the file in the tab, with the measured sizes. Raises ValueError (also
        without a file: a wrong board gives a wrong scale or no detection) or OSError."""
        values = self._board_values()
        if not values.path:
            raise ValueError(
                "select the file of your board (field 'Board'). The printed calibration target of "
                "the repository has the file hardware/calibration-target/board.json."
            )
        board = values.board()
        self._keep_board()  # a good board: also for the focus page
        return board

    def start_board_capture(self, resume: bool) -> None:
        """Start the pictures of the board (``resume``: with the pictures until now)."""
        if self._board_waits:
            return
        message = ""
        board, optics = None, self._optics()
        if not self.proxy.running:
            message = "Start a session first."
        elif optics is None:
            message = "A final calibration needs the IR filters installed and the focus locked."
        else:
            try:
                board = self._board()
            except (OSError, ValueError) as exc:
                message = f"The board is not valid: {exc}"
        self.board_message.setText(message)
        if message or optics is None:
            self.tabs.setCurrentWidget(self.camera_tab)
            return
        self._show_board_view()
        self.board_view.started()
        sent = self.proxy.command(
            cmd.StartBoardCapture(
                board=board,
                optics=optics[0],
                optics_note=optics[1],
                pose_s=float(self.pose_spin.value()),
                uncertainty=self.uncertainty_check.isChecked(),
                resume=resume,
            )
        )
        if sent:
            self._wait_for_board()

    def calculate_board_capture(self) -> None:
        """The button "Calculate now": with the sizes of the board that are in the tab now."""
        try:
            board = self._board()
        except (OSError, ValueError) as exc:
            self.board_view.show_notice(f"The board is not valid: {exc}")
            return
        self.proxy.command(cmd.EndBoardCapture(True, board))

    def _wait_for_board(self) -> None:
        self._board_waits = True
        self._board_timer.start()
        self._enable_board_buttons()

    def _board_answered(self) -> None:
        """The core answered, or the time limit ended."""
        self._board_waits = False
        self._board_timer.stop()
        self._enable_board_buttons()

    def _show_board_view(self) -> None:
        """The display must be readable from the unit: a large window."""
        self.tabs.setCurrentWidget(self.board_view)
        area = self.screen().availableGeometry()
        size = self.size()
        self.resize(
            max(size.width(), min(1300, area.width() - 40)),
            max(size.height(), min(950, area.height() - 60)),
        )

    def on_board_capture(self, event: Any) -> None:
        from flopshot.calibration.cli import report_text

        self.board_view.on_board_capture(event)
        self._board_answered()
        self.board_message.setText(event.text)
        if event.result is None:
            return
        self.cam_report.setPlainText(report_text(event.result) + f"\nfolder: {event.folder}")
        self.cam_result_label.setText(event.text)
        color = {"ok": style.OK, "warning": style.WARNING}.get(event.status, style.FAIL)
        self.cam_result_label.setStyleSheet(f"color: {color};")
        self.refresh_camera_list()

    def _on_app_ended(self, _event: Any) -> None:
        self.board_view.reset()
        self._board_answered()

    def _enable_board_buttons(self) -> None:
        self.start_board_btn.setEnabled(not self.board_view.in_work and not self._board_waits)
        self.focus_page_btn.setEnabled(not self.board_view.in_work and not self._board_waits)
        self.board_view.enable_start(not self._board_waits)
        self._enable_run_button()

    # ------------------------------------------------------------------ the calculation

    @property
    def camera_job_running(self) -> bool:
        """True while the camera calculation of this window runs."""
        return _camera_job_owner() is self

    def run_camera_calibration_from_dir(self) -> None:
        """Start the calculation in the worker (the GUI thread does not wait). Only one
        calculation at a time in the app (review I6 of #201)."""
        global _CAMERA_JOB_OWNER
        from flopshot.calibration.result import Optics

        if _camera_job_owner() is not None:
            self.cam_result_label.setText(
                "A camera calibration is being calculated. Wait for its result."
            )
            return
        folder_text = self.pair_dir_edit.text().strip()
        if not folder_text:
            self.cam_result_label.setText("Select the folder of the pictures.")
            return
        folder = Path(folder_text)
        if not folder.is_dir():
            self.cam_result_label.setText(f"Folder not found: {folder}")
            return
        state_note = self._optics()
        if state_note is None:
            self.cam_result_label.setText(
                "A final calibration needs the IR filters installed and the focus locked."
            )
            return
        if self.rotation_needs_confirmation() and not self.rotation_confirm_check.isChecked():
            self.cam_result_label.setText(
                "Check the rotation of each camera and confirm it: "
                + self.rotation_source_label.text()
            )
            return
        # The board of the last time is only for the strobe: the folder has its own one.
        values = BoardValues() if self._board_is_kept else self._board_values()
        kwargs: dict[str, Any] = {
            "board_file": Path(values.path) if values.path else None,
            "square_mm": values.square_mm,
            "marker_mm": values.marker_mm,
            "optics": Optics(*state_note),
            "jackknife": self.uncertainty_check.isChecked(),
            "calibration_root": self.calibration_root,
            "rotation": self.rotations(),
        }
        if not self.jobs.submit(
            CAMERA_LANE,
            lambda: solve_picture_folder(folder, **kwargs),
            self._camera_calibration_done,
            self._camera_calibration_failed,
        ):
            self.cam_result_label.setText("The window is closed: the calculation did not start.")
            return
        _CAMERA_JOB_OWNER = self
        self.run_cam_btn.setEnabled(False)
        self.cam_result_label.setText("Calculating...")
        self.cam_report.setPlainText("")

    def _camera_job_ended(self) -> None:
        global _CAMERA_JOB_OWNER
        if _CAMERA_JOB_OWNER is self:
            _CAMERA_JOB_OWNER = None
        self.run_cam_btn.setEnabled(True)
        if self._release_after_job and not self.isVisible():
            # Closed during the calculation and not shown again: release the window now
            # (after the result slot, not inside the drain of its job runner).
            QTimer.singleShot(0, self, self._release_if_closed)

    def _camera_calibration_done(self, done: FolderSolve) -> None:
        from flopshot.calibration.cli import report_text

        self._camera_job_ended()
        result = done.result
        self.cam_report.setPlainText(report_text(result) + f"\nfile: {done.file}")
        if done.stored is None:
            self.cam_result_label.setText(
                f"REFUSED: {result.calibration_id} is not kept and not used. "
                + "; ".join(r.text for r in result.refusals())
            )
            self.cam_result_label.setStyleSheet(f"color: {style.FAIL};")
            return
        self.cam_result_label.setText(
            f"{result.status.upper()}: {result.calibration_id} (optics {result.optics.state}) "
            "is kept and is the active camera calibration."
        )
        self.cam_result_label.setStyleSheet(
            f"color: {style.OK if result.status == 'ok' else style.WARNING};"
        )
        self.refresh_camera_list()
        if self.proxy.running:
            self.proxy.command(cmd.ReloadCameraCalibration(result.calibration_id))

    def _camera_calibration_failed(self, exc: BaseException) -> None:
        self._camera_job_ended()
        self.cam_result_label.setText(f"The calculation stopped: {exc}")
        self.cam_result_label.setStyleSheet(f"color: {style.FAIL};")

    def confirm_leave(self, text: str) -> bool:
        """Ask the user (Yes/No, default No). The tests replace this method."""
        answer = QMessageBox.question(
            self,
            "Leave the calibration state",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def leave_calibration_state(self) -> bool:
        """The button "Leave calibration state" (review F5 a of #202; a decision of the owner
        is open): the state ends only after the user confirms that the fixture is off the mat.
        Returns True if the command was sent."""
        if not self.confirm_leave(LEAVE_CONFIRM_TEXT):
            return False
        return bool(self.proxy.command(cmd.SetSessionCalibrationState(False)))

    def run_session_calibration(self) -> None:
        if not self.proxy.running:
            self.sess_reasons_label.setText("Start a session first to run session calibration.")
            return
        lvl = str(self.level_combo.currentData())
        if self.proxy.command(cmd.RunSessionCalibration(level_reference=lvl)):
            self._run_waits = True
            self._run_timer.start()
            self._enable_run_button()

    def _run_answered(self) -> None:
        """An event of the core came after the request, or the wait for it ended."""
        self._run_waits = False
        self._run_timer.stop()
        self._enable_run_button()

    def _enable_run_button(self) -> None:
        """The button "Run session calibration" is enabled with a session, when no request
        waits for the core and no calibration frames are in work (finding S2 of #471)."""
        enable = (
            self.proxy.running
            and not self._run_waits
            and not self._frames_running
            and not self.board_view.in_work
        )
        button = self.run_sess_btn
        if not enable and button.isEnabled() and self.focusWidget() is button:
            # Qt gives the focus of a disabled button to the next button ("Leave calibration
            # state"): a held Enter would operate that button. The tab keeps the focus.
            self.session_tab.setFocus()
        button.setEnabled(enable)
        if enable and self.focusWidget() is self.session_tab:
            button.setFocus()

    def _show_camera_state(self, event: Any) -> None:
        """The camera calibration of the core in the session tab (review I2, I4 of #201)."""
        if event is None:
            self.sess_camera_label.setText("-")
            self.sess_camera_label.setStyleSheet("")
            return
        problem = getattr(event, "camera_problem", "")
        cid = event.camera_calibration_id
        optics = getattr(event, "camera_optics", None)
        if problem:
            text, color = problem, style.FAIL
        elif not cid:
            text, color = "No camera calibration stored.", style.WARNING
        elif optics == "provisional":
            text = (
                f"{cid}, optics provisional: the analysis uses it. Calibrate again with the IR "
                "filters and locked focus."
            )
            color = style.WARNING
        else:
            text, color = f"{cid}, optics {optics or '-'}", style.OK
        self.sess_camera_label.setText(text)
        self.sess_camera_label.setStyleSheet(f"color: {color};")

    def on_calibration_status(self, event: Any) -> None:
        running = self.proxy.running
        self.lock_gate_btn.setEnabled(running)
        self._frames_running = bool(getattr(event, "frames_running", False))
        self._run_answered()
        self.unlock_gate_btn.setEnabled(running)
        self._show_camera_state(event)
        if event is None:
            self.sess_status_label.setText("Not run")
            self.sess_id_label.setText("-")
            self.sess_metrics_label.setText("-")
            self.sess_reasons_label.setText("-")
            self.sess_gate_label.setText("Unlocked")
            self.sess_movement_label.setText("not_run")
            return
        self.sess_status_label.setText(str(event.status or "not run"))
        self.sess_id_label.setText(str(event.session_calibration_id or "-"))
        if event.distance_m is not None:
            self.sess_metrics_label.setText(metrics_text(event))
        else:
            self.sess_metrics_label.setText("-")
        self.sess_reasons_label.setText(
            ", ".join(event.reasons) if event.reasons else (event.text or "-")
        )
        self.sess_gate_label.setText(
            GATE_LOCKED_TEXT if event.session_cal_active else "Normal (the tee rules apply)"
        )
        mv = str(event.movement)
        self.sess_movement_label.setText(mv)
        if mv == "moved":
            self.sess_movement_label.setStyleSheet(f"color: {style.FAIL}; font-weight: bold;")
        elif mv == "not_moved":
            self.sess_movement_label.setStyleSheet(f"color: {style.OK}; font-weight: bold;")
        else:
            self.sess_movement_label.setStyleSheet("")


def metrics_text(event: Any) -> str:
    """The aim, the level and the distance of a session calibration, with their sigmas
    (review F12 of #202: the values, not only the sigmas)."""

    def deg(value: Any) -> str:
        return "-" if value is None else f"{float(value):.2f}"

    def sig(value: Any) -> str:
        return "-" if value is None else f"{float(value):.3f}"

    aim, level = getattr(event, "aim_deg", None), getattr(event, "level_deg", None)
    return (
        f"aim {deg(aim)} deg from the X axis of camera A (sigma {sig(event.aim_sigma_deg)}) | "
        f"level {deg(level)} deg from the up direction of camera A "
        f"(sigma {sig(event.level_sigma_deg)}) | distance {event.distance_m:.3f} m"
    )


def open_calibration(
    parent: QWidget | None,
    proxy: AppProxy,
    store: Any = None,
    *,
    calibration_root: Path | None = None,
    tab: str | None = None,
    focus_page: Callable[[], None] | None = None,
) -> CalibrationWindow:
    """Show the calibration window. The open window, or a closed window whose camera
    calculation still runs, is shown again: never a second calculation (review I6 of #201).
    ``calibration_root``: the calibration store of the data root of the app. ``tab``: the title
    of the tab to show. A window whose pictures of the board run keeps its tab. ``focus_page``
    shows the focus page of the main window."""
    global _DIALOG
    if _DIALOG is not None and not shiboken6.isValid(_DIALOG):
        _DIALOG = None  # deleted by Qt (for example with its parent)
    keep = _DIALOG is not None and (_DIALOG.isVisible() or _DIALOG.camera_job_running)
    if not keep:
        _DIALOG = CalibrationWindow(
            proxy,
            calibration_root=calibration_root,
            store=store,
            parent=parent,
            focus_page=focus_page,
        )
    assert _DIALOG is not None
    if tab is not None and not _DIALOG.board_view.in_work:
        for index in range(_DIALOG.tabs.count()):
            if _DIALOG.tabs.tabText(index) == tab:
                _DIALOG.tabs.setCurrentIndex(index)
    _DIALOG.show()
    _DIALOG.raise_()
    _DIALOG.activateWindow()
    return _DIALOG
