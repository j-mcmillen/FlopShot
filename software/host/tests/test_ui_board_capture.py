"""The display of the camera calibration with the strobe in the calibration window (issue #528).
The fake app of ``ui_rig.py``: no core, only its events and the commands of the window."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication
from ui_rig import UiRig, process_events

from flopshot.calibration.board import DEFAULT_BOARD, write_board
from flopshot.calibration.flash_pictures import CameraPose
from flopshot.calibration.lens_focus import FocusReading
from flopshot.core import commands as cmd
from flopshot.core.outputs import BoardCaptureEvent, FocusEvent
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import calibration_rig, exact_result
from flopshot.ui.board_capture import SAFETY_TEXT
from flopshot.ui.calibration_window import CalibrationWindow

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

VIEW = np.full((400, 640, 3), 90, dtype=np.uint8)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    r = UiRig(tmp_path / "ui")
    r.start()
    yield r
    r.close()


@pytest.fixture
def win(rig: UiRig, tmp_path: Path) -> Iterator[CalibrationWindow]:
    w = CalibrationWindow(rig.proxy, calibration_root=tmp_path / "store")
    write_board(DEFAULT_BOARD, tmp_path)
    w.board_edit.setText(str(tmp_path / "board.json"))
    w.show()
    process_events()
    rig.clear_sent()
    yield w
    if shiboken6.isValid(w):
        w.close()


def event(phase: str, **fields: Any) -> BoardCaptureEvent:
    return BoardCaptureEvent(1, phase, f"text of {phase}", **fields)  # type: ignore[arg-type]


def commands(rig: UiRig, kind: type) -> list[Any]:
    return [c for c in rig.fake_app.commands if isinstance(c, kind)]


def test_start_sends_the_values_of_the_tab(rig: UiRig, win: CalibrationWindow) -> None:
    win.square_spin.setValue(18.05)
    win.pose_spin.setValue(9.0)
    win.uncertainty_check.setChecked(False)
    win.optics_combo.setCurrentIndex(1)
    win.start_board_btn.click()
    assert commands(rig, cmd.StartBoardCapture) == []
    assert "final" in win.board_message.text()
    win.filters_check.setChecked(True)
    win.focus_check.setChecked(True)
    win.start_board_btn.click()
    (sent,) = commands(rig, cmd.StartBoardCapture)
    assert sent.board.square_m == pytest.approx(0.01805) and sent.pose_s == 9.0
    assert (sent.optics, sent.uncertainty, sent.resume) == ("final", False, False)
    assert sent.optics_note == "filters installed, focus locked"
    assert win.tabs.currentWidget() is win.board_view
    assert win.board_view.safety.text() == SAFETY_TEXT
    assert "0.3 m" in SAFETY_TEXT and "100 mm" in SAFETY_TEXT


def test_a_board_file_that_is_not_valid(rig: UiRig, win: CalibrationWindow, tmp_path: Path) -> None:
    win.board_edit.setText(str(tmp_path / "none.json"))
    win.start_board_btn.click()
    assert rig.sent() == [] and "board is not valid" in win.board_message.text()


def test_the_start_needs_the_file_of_the_board(rig: UiRig, win: CalibrationWindow) -> None:
    win.board_edit.clear()
    for focus in (False, True):
        win.focus_first_check.setChecked(focus)
        win.start_board_btn.click()
        assert rig.sent() == [] and "board.json" in win.board_message.text()


def test_the_display_of_the_cycle(rig: UiRig, win: CalibrationWindow) -> None:
    view = win.board_view
    end = rig.proxy.now_ns() + 3_000_000_000
    rig.emit(event("start", phase_end_ns=end, pairs_wanted=20))
    assert view.word.text().startswith("GO TO THE UNIT") and not win.start_board_btn.isEnabled()
    assert not win.run_sess_btn.isEnabled()
    rig.emit(event("still", phase_end_ns=end, pairs_wanted=20))
    assert view.word.text().startswith("HOLD STILL") and view.word.font().pointSize() >= 60
    poses = {
        "a": CameraPose(True, 60, "board found, 60 corners", VIEW),
        "b": CameraPose(False, 0, "board not found", VIEW),
    }
    rig.emit(
        event(
            "move",
            pose_good=True,
            pose_text="GOOD, but only camera A found the board.",
            cameras=poses,
            pictures=3,
            pairs=2,
            poses=5,
            pairs_wanted=20,
            unchecked=1,
            missing=("camera A: tilt the board",),
        )
    )
    assert view.word.text() == "MOVE" and "GOOD" in view.pose.text()
    assert "Good poses: 3" in view.count.text() and "2 of 20" in view.count.text()
    assert "Movement not checked: 1." in view.count.text()
    # The long texts of this tab wrap, thus the window is not wider than the screen. (Only this tab:
    # the other tabs show paths, and the test has no real font.)
    assert view.count.wordWrap() and view.safety.wordWrap()
    assert view.minimumSizeHint().width() <= 1000
    assert "tilt the board" in view.missing.text()
    assert view.panels["b"].text.text() == "board not found"
    assert not view.panels["a"].picture.pixmap().isNull()
    view.calculate_btn.click()
    assert commands(rig, cmd.EndBoardCapture) == [cmd.EndBoardCapture(True, DEFAULT_BOARD)]


def test_a_pause_offers_to_continue(rig: UiRig, win: CalibrationWindow) -> None:
    win.tabs.setCurrentWidget(win.board_view)
    rig.emit(event("paused", can_continue=True, pictures=4))
    assert win.board_view.continue_btn.isVisible()
    win.board_view.continue_btn.click()
    (sent,) = commands(rig, cmd.StartBoardCapture)
    assert sent.resume


def test_the_result(rig: UiRig, win: CalibrationWindow) -> None:
    truth = calibration_rig()
    result = exact_result(synthetic_camera_calibration(truth, calibration_id="cam-exact"))
    rig.emit(event("calculating"))
    assert not win.start_board_btn.isEnabled()
    rig.emit(
        event("done", result=result, status="ok", calibration_id=result.calibration_id, folder="x")
    )
    view = win.board_view
    assert view.word.text() == "DONE" and "Distance of the cameras" in view.missing.text()
    assert "Camera A: error" in view.missing.text()
    assert result.calibration_id in win.cam_report.toPlainText()
    assert win.start_board_btn.isEnabled() and win.run_sess_btn.isEnabled()


def test_the_focus_step_comes_first(rig: UiRig, win: CalibrationWindow) -> None:
    win.focus_first_check.setChecked(True)
    win.start_board_btn.click()
    (sent,) = commands(rig, cmd.SetFocusStep)
    assert sent.active and commands(rig, cmd.StartBoardCapture) == []
    rig.emit(FocusEvent(1, True))
    view = win.board_view
    assert view.word.text() == "FOCUS" and view.focus_done_btn.isVisible()
    for reading, word in (
        (FocusReading("board", 412.0, 412.0, "better", VIEW), "BETTER"),
        (FocusReading("board", 206.0, 412.0, "worse", VIEW), "WORSE"),
    ):
        rig.emit(FocusEvent(2, True, {"a": reading}))
        assert view.panels["a"].trend.text() == word
        assert view.panels["a"].source.text() == "BOARD"
    panel = view.panels["a"]
    assert panel.value.text() == "206" and panel.bar.value() == 50 and "412" in panel.best.text()
    centre = FocusReading("centre", 5.4, 5.5, "same", VIEW)
    rig.emit(FocusEvent(3, True, {"b": centre}))
    assert view.panels["b"].source.text() == "CENTRE"
    assert view.panels["b"].best.text() == "Best value (CENTRE): 5.5"
    rig.emit(FocusEvent(3, True, {}, "No light from the watch flashes."))
    assert "No light" in view.instruction.text()
    view.focus_done_btn.click()
    assert len(commands(rig, cmd.StartBoardCapture)) == 1
    rig.emit(FocusEvent(4, False))
    assert not view.focus_done_btn.isVisible() and not panel.focus_box.isVisible()


def test_a_refusal_in_the_focus_step_stays_on_the_display(
    rig: UiRig, win: CalibrationWindow
) -> None:
    view = win.board_view
    win.tabs.setCurrentWidget(view)
    rig.emit(FocusEvent(1, True))
    view.focus_done_btn.click()
    rig.emit(event("off"))
    for _ in range(3):
        rig.emit(FocusEvent(2, True, {"a": FocusReading("board", 1.0, 1.0, "same", VIEW)}))
    assert view.notice.isVisible() and view.notice.text() == "text of off"
    assert "Turn the lens" in view.instruction.text()
    view.focus_done_btn.click()  # the next try
    assert not view.notice.isVisible()
    rig.emit(FocusEvent(3, False))
    rig.emit(event("start"))
    assert not view.notice.isVisible() and view.instruction.text() == "text of start"


def test_two_clicks_send_one_start(rig: UiRig, win: CalibrationWindow) -> None:
    view = win.board_view
    win.start_board_btn.click()
    win.start_board_btn.click()
    win.start_board_calibration()
    assert len(commands(rig, cmd.StartBoardCapture)) == 1 and not win.start_board_btn.isEnabled()
    rig.emit(event("off"))  # the core refused it: the user can start again
    assert win.start_board_btn.isEnabled()
    rig.emit(event("paused", can_continue=True))
    win.tabs.setCurrentWidget(view)
    view.continue_btn.click()
    view.continue_btn.click()
    assert len(commands(rig, cmd.StartBoardCapture)) == 2
    win._board_timer.timeout.emit()  # no answer in the time limit
    assert view.continue_btn.isEnabled()


def test_two_clicks_in_the_focus_step(rig: UiRig, win: CalibrationWindow) -> None:
    view = win.board_view
    win.focus_first_check.setChecked(True)
    win.start_board_btn.click()
    win.start_board_calibration()
    assert len(commands(rig, cmd.SetFocusStep)) == 1
    rig.emit(FocusEvent(1, True))
    assert view.focus_done_btn.isEnabled()
    view.focus_done_btn.click()
    rig.emit(FocusEvent(2, True))  # a reading from before the answer
    view.focus_done_btn.click()
    assert len(commands(rig, cmd.StartBoardCapture)) == 1


def test_continue_and_calculate_send_the_corrected_size(rig: UiRig, win: CalibrationWindow) -> None:
    rig.emit(event("failed", can_continue=True))
    win.square_spin.setValue(18.1)
    win.board_view.calculate_btn.click()
    win.board_view.continue_btn.click()
    assert commands(rig, cmd.EndBoardCapture)[-1].board.square_m == pytest.approx(0.0181)
    assert commands(rig, cmd.StartBoardCapture)[-1].board.square_m == pytest.approx(0.0181)


def test_esc_does_not_close_the_window_during_the_pictures(
    rig: UiRig, win: CalibrationWindow
) -> None:
    def esc() -> None:
        key = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier, "")
        QApplication.sendEvent(win, key)
        process_events()

    rig.emit(event("move"))
    esc()
    assert win.isVisible() and commands(rig, cmd.EndBoardCapture) == []
    win.board_view.stop_btn.click()
    assert len(commands(rig, cmd.Stop)) == 1
    rig.emit(event("off"))
    esc()
    assert not shiboken6.isValid(win) or not win.isVisible()


def test_a_closed_window_ends_the_pictures(rig: UiRig, win: CalibrationWindow) -> None:
    rig.emit(event("move"))
    win.close()
    assert commands(rig, cmd.EndBoardCapture) == [cmd.EndBoardCapture(False)]


@pytest.mark.parametrize("focus", [False, True])
def test_a_window_that_closes_before_the_first_event(
    rig: UiRig, win: CalibrationWindow, focus: bool
) -> None:
    """The core possibly started: the window ends what it started."""
    win.focus_first_check.setChecked(focus)
    win.start_board_btn.click()
    win.close()
    start, *end = rig.fake_app.commands
    assert isinstance(start, cmd.SetFocusStep if focus else cmd.StartBoardCapture)
    assert end == [cmd.SetFocusStep(False), cmd.EndBoardCapture(False)]


def test_a_window_that_started_nothing_ends_nothing(rig: UiRig, win: CalibrationWindow) -> None:
    win.close()
    assert rig.fake_app.commands == []


def test_the_end_after_a_result(rig: UiRig, win: CalibrationWindow) -> None:
    """The core holds the ball gate until the end. Esc stops the strobe, and the result stays."""
    view = win.board_view
    win.tabs.setCurrentWidget(view)
    rig.emit(event("done"))
    assert view.end_btn.isVisible() and view.end_btn.text() == "End"
    key = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier, "")
    QApplication.sendEvent(win, key)
    process_events()
    assert win.isVisible()
    view.end_btn.click()
    assert commands(rig, cmd.EndBoardCapture) == [cmd.EndBoardCapture(False)]
    rig.emit(event("off"))
    assert not view.end_btn.isVisible()


def test_the_safety_text_is_large_and_complete(rig: UiRig, win: CalibrationWindow) -> None:
    label = win.board_view.safety
    assert label.font().pointSize() >= 18 and label.font().bold()
    # The two sentences of docs/safety.md, section 2.5 ("the board" is the calibration target).
    assert "Do not put your head between the board and the unit." in label.text()
    assert "Keep children and animals away." in label.text()


def test_the_session_end_resets_the_display(rig: UiRig, win: CalibrationWindow) -> None:
    rig.emit(event("move"))
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert not win.board_view.in_work and win.board_view.word.text() == "NOT STARTED"
