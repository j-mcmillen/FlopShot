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
from flopshot.core import commands as cmd
from flopshot.core.outputs import BoardCaptureEvent
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import calibration_rig, exact_result
from flopshot.ui.board_capture import SAFETY_TEXT
from flopshot.ui.board_settings import BoardValues, load_board_values, save_board_values
from flopshot.ui.calibration_window import CalibrationWindow
from flopshot.ui.setup_steps import StepKey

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
    assert "Movement not known: 1." in view.count.text()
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


def test_two_clicks_send_one_start(rig: UiRig, win: CalibrationWindow) -> None:
    view = win.board_view
    win.start_board_btn.click()
    win.start_board_btn.click()
    win.start_board_capture(False)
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


def test_a_window_that_closes_before_the_first_event(rig: UiRig, win: CalibrationWindow) -> None:
    """The core possibly started: the window ends what it started."""
    win.start_board_btn.click()
    win.close()
    start, *end = rig.fake_app.commands
    assert isinstance(start, cmd.StartBoardCapture)
    assert end == [cmd.EndBoardCapture(False)]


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


# ---------------------------------------------------------------- the kept board (issue #630)


def kept_window(rig: UiRig, tmp_path: Path) -> CalibrationWindow:
    return CalibrationWindow(rig.proxy, calibration_root=tmp_path / "store", store=rig.store)


def test_the_app_keeps_the_board_and_its_sizes(rig: UiRig, tmp_path: Path) -> None:
    write_board(DEFAULT_BOARD, tmp_path)
    path = str(tmp_path / "board.json")
    first = kept_window(rig, tmp_path)
    assert not first.board_edit.text() and first.kept_label.isHidden()
    first.board_edit.setText(path)
    first.square_spin.setValue(18.05)
    first.square_spin.editingFinished.emit()
    first.close()
    assert load_board_values(rig.store) == BoardValues(path, 18.05, 0.0)
    again = kept_window(rig, tmp_path)
    assert again.board_edit.text() == path and again.square_spin.value() == 18.05
    assert not again.kept_label.isHidden()  # the text: examine the sizes
    again.start_board_btn.click()
    assert commands(rig, cmd.StartBoardCapture)[0].board.square_m == pytest.approx(0.01805)
    again.close()


def test_another_board_does_not_get_the_measured_sizes_of_before(
    rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_board_values(rig.store, BoardValues("one/board.json", 18.05, 13.02))
    window = kept_window(rig, tmp_path)
    monkeypatch.setattr(
        "flopshot.ui.calibration_window.QFileDialog.getOpenFileName", lambda *_a: ("two.json", "")
    )
    window._browse_board()
    assert load_board_values(rig.store) == BoardValues("two.json")
    assert window.square_spin.value() == window.marker_spin.value() == 0.0
    assert window.kept_label.isHidden()
    window.close()


def test_a_picture_folder_does_not_get_the_kept_board(
    rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty field was "the board of the folder". A kept value must not change this."""
    save_board_values(rig.store, BoardValues("one/board.json", 18.05, 13.02))
    window = kept_window(rig, tmp_path)
    seen: list[Any] = []
    monkeypatch.setattr(
        "flopshot.ui.calibration_window.solve_picture_folder", lambda _f, **k: seen.append(k)
    )
    monkeypatch.setattr(window.jobs, "submit", lambda _lane, job, *_a: bool(job()))
    window.pair_dir_edit.setText(str(tmp_path))
    window._check_folder_now()
    window.rotation_confirm_check.setChecked(True)
    window.run_camera_calibration_from_dir()
    assert (seen[0]["board_file"], seen[0]["square_mm"], seen[0]["marker_mm"]) == (None, 0.0, 0.0)
    window.square_spin.setValue(18.1)  # the user changed a value: now it is for the folder too
    window.rotation_confirm_check.setChecked(True)
    window.run_camera_calibration_from_dir()
    assert (seen[1]["board_file"], seen[1]["square_mm"]) == (Path("one/board.json"), 18.1)
    window.close()


def test_the_button_for_the_focus_page(rig: UiRig) -> None:
    """The one place of the focus step is the page. This window starts none."""
    rig.window.open_calibration("Camera calibration")
    window = rig.window.findChildren(CalibrationWindow)[0]
    assert window.camera_tab.isAncestorOf(window.focus_page_btn)
    rig.emit(event("move"))
    assert not window.focus_page_btn.isEnabled()  # it would end the pictures
    rig.emit(event("off"))
    rig.clear_sent()
    window.focus_page_btn.click()
    process_events()
    assert rig.window.step_page is StepKey.FOCUS and rig.window.focus_page.isVisible()
    assert not commands(rig, cmd.SetFocusStep) and not commands(rig, cmd.UserActivity)
    assert not shiboken6.isValid(window) or not window.isVisible()
