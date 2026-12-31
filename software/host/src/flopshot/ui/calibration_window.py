"""The window of the session calibration (V3-T2, V3-T5, V3-T7, V3-T10).

The camera calibration is the page "Camera calibration" of the main window (issue #637,
``flopshot.ui.calibration_step``). This window only shows which one the core uses. While the
pictures of the board are in work, the button "Run session calibration" is disabled.

A closed window is released (issue #345): it is disconnected from the events of the core and
deleted.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QKeyEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from flopshot.calibration.store import (
    default_calibration_root,
    default_fixture_file,
    load_fixture_definition,
    save_fixture_definition,
)
from flopshot.core import commands as cmd
from flopshot.ui import style
from flopshot.ui.board_capture import CYCLE
from flopshot.ui.bridge import AppProxy

_DIALOG: CalibrationWindow | None = None
#: The pictures of the board are in work (``BoardCaptureEvent.phase``).
BOARD_PHASES = CYCLE | {"paused", "calculating"}
#: The button "Run session calibration" waits for the answer of the core at most this time
#: after a click (finding S2 of pull request #471).
RUN_ANSWER_MS = 3000
#: The size of the window that also had the camera calibration. With it, the steps for the user show
#: until the start of step 5 (safety). A smaller window cuts them.
WINDOW_SIZE = (736, 705)
#: "Run session calibration" does not operate while the core has these pictures, also in a pause.
BOARD_BUSY_TEXT = (
    "The app has pictures of the camera calibration that are not complete. End them on the page "
    "Camera calibration (the button 'End without a result'), then run the session calibration."
)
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
    """Non-modal dialog for the session calibration with the fixture."""

    def __init__(
        self,
        proxy: AppProxy,
        *,
        calibration_root: Path | None = None,
        board_phase: str = "off",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.proxy = proxy
        #: The calibration store: that of the data root of the app (``calibration_root_for``;
        #: review F9 of #202). None: the store of the default data root.
        self.calibration_root: Path = (
            Path(calibration_root) if calibration_root is not None else default_calibration_root()
        )
        # Each way to close (the Close button, ``close()``, Esc, ``reject()``, ``accept()``,
        # ``done()``) goes to ``_closed``. No ``WA_DeleteOnClose``: ``QDialog.done`` would delete
        # the window with no close event (review B1 of #384).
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
        #: The pictures of the board are in work: they use the strobe and the cameras.
        self._board_busy = board_phase in BOARD_PHASES
        self.setWindowTitle("FlopShot Session calibration")
        self.resize(*WINDOW_SIZE)

        root_layout = QVBoxLayout(self)
        self.session_tab = self._build_session_tab()
        root_layout.addWidget(self.session_tab, 1)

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
        """Release the closed window (issue #345): disconnect it from the proxy and delete it."""
        if self._released:
            return
        self._release()
        self.deleteLater()

    def _release(self) -> None:
        """Disconnect the window from the proxy (the window is deleted after this)."""
        global _DIALOG
        self._released = True
        if self._connected:
            self._connected = False
            with contextlib.suppress(RuntimeError, TypeError):  # already disconnected
                self.proxy.events.calibration_status.disconnect(self.on_calibration_status)
                self.proxy.events.board_capture.disconnect(self.on_board_capture)
                self.proxy.events.app_ended.disconnect(self._on_app_ended)
        self._run_timer.stop()
        if _DIALOG is self:
            _DIALOG = None

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        # A held Enter, or Enter while the tab keeps the focus of the disabled button "Run
        # session calibration", does not push the default button of the window.
        if event.key() in _ENTER_KEYS and (
            event.isAutoRepeat() or self.focusWidget() is self.session_tab
        ):
            event.accept()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------ tabs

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

        self.board_note = QLabel(BOARD_BUSY_TEXT)
        self.board_note.setWordWrap(True)
        self.board_note.setStyleSheet(f"color: {style.WARNING};")
        self.board_note.setVisible(self._board_busy)
        layout.addWidget(self.board_note)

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

    def on_board_capture(self, event: Any) -> None:
        self._board_busy = event.phase in BOARD_PHASES
        self.board_note.setVisible(self._board_busy)
        self._enable_run_button()

    def _on_app_ended(self, _event: Any) -> None:
        self._board_busy = False
        self.board_note.hide()
        self._enable_run_button()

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
            and not self._board_busy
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
    *,
    calibration_root: Path | None = None,
    board_phase: str = "off",
) -> CalibrationWindow:
    """Show the window. The open window is shown again. ``calibration_root``: the calibration store
    of the data root of the app. ``board_phase``: the last phase of the pictures of the board."""
    global _DIALOG
    if _DIALOG is not None and not shiboken6.isValid(_DIALOG):
        _DIALOG = None  # deleted by Qt (for example with its parent)
    if _DIALOG is None or not _DIALOG.isVisible():
        _DIALOG = CalibrationWindow(
            proxy, calibration_root=calibration_root, board_phase=board_phase, parent=parent
        )
    _DIALOG.show()
    _DIALOG.raise_()
    _DIALOG.activateWindow()
    return _DIALOG
