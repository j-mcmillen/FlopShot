"""The button "Run session calibration" of the calibration window (finding S2 of pull request
#471): one request for each push, also with a held Enter key, and no request while the
calibration frames of the controller are in work."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QPushButton
from ui_rig import UiRig, process_events

from flopshot.core.outputs import BoardCaptureEvent, CalibrationStatusEvent
from flopshot.ui import calibration_window
from flopshot.ui.calibration_window import CalibrationWindow

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

RUN = "RunSessionCalibration"


def status_event(*, frames_running: bool) -> Any:
    """A calibration status event with ``frames_running``. The real class if it has the field,
    else an object with the same fields and this one."""
    base = CalibrationStatusEvent(
        t_ns=1,
        camera_calibration_id=None,
        session_cal_active=frames_running,
        session_calibration_id=None,
        status=None,
    )
    names = [f.name for f in dataclasses.fields(base)]
    if "frames_running" in names:
        return dataclasses.replace(base, **{"frames_running": frames_running})
    fields = {n: getattr(base, n) for n in names}
    return SimpleNamespace(**fields, frames_running=frames_running)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    r = UiRig(tmp_path / "ui")
    r.start()
    yield r
    r.close()


@pytest.fixture
def win(rig: UiRig, tmp_path: Path) -> Iterator[CalibrationWindow]:
    w = CalibrationWindow(rig.proxy, calibration_root=tmp_path / "store")
    w.confirm_leave = lambda text: pytest.fail("a held key pushed 'Leave'")  # type: ignore[method-assign]
    # The default button of the window: a real file dialog would stop the test run.
    dialogs: list[int] = []
    w.select_fixture_file = lambda *_: dialogs.append(1) or False  # type: ignore[method-assign]
    w.show()
    w.activateWindow()
    process_events()
    w.run_sess_btn.setFocus()
    process_events()
    assert w.run_sess_btn.isEnabled() and w.focusWidget() is w.run_sess_btn
    rig.clear_sent()
    yield w
    w.close()
    assert dialogs == [], "a key opened the file dialog of the fixture"


def _press(win: CalibrationWindow, key: Qt.Key, *, repeat: bool = False) -> None:
    """One key press, to the widget that has the focus of the window (as the platform does)."""
    target = win.focusWidget() or win
    mods = Qt.KeyboardModifier.NoModifier
    QApplication.sendEvent(target, QKeyEvent(QEvent.Type.KeyPress, key, mods, "\r", repeat))
    process_events()


def _no_other_button(win: CalibrationWindow) -> list[str]:
    """The texts of the other buttons that were pushed after this call."""
    pushed: list[str] = []
    for button in win.findChildren(QPushButton):
        if button is not win.run_sess_btn:
            button.clicked.disconnect()
            text = button.text()
            button.clicked.connect(lambda *_, t=text: pushed.append(t))
    return pushed


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_a_held_enter_gives_one_request(rig: UiRig, win: CalibrationWindow, key: Qt.Key) -> None:
    pushed = _no_other_button(win)
    _press(win, key)
    for _ in range(4):
        _press(win, key, repeat=True)
    assert rig.sent().count(RUN) == 1
    # The key is still held while the frames are in work and after their end.
    for running in (True, False):
        win.on_calibration_status(status_event(frames_running=running))
        for _ in range(5):
            _press(win, key, repeat=True)
    assert rig.sent().count(RUN) == 1
    assert pushed == []
    # The button has the focus again: a new push is a new request.
    assert win.focusWidget() is win.run_sess_btn
    _press(win, key)
    assert rig.sent().count(RUN) == 2


def test_five_repeated_enter_events_on_the_button_itself(
    rig: UiRig, win: CalibrationWindow
) -> None:
    """The events go to the button, also when it lost the focus."""
    mods = Qt.KeyboardModifier.NoModifier
    for n in range(5):
        event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, mods, "\r", n > 0)
        QApplication.sendEvent(win.run_sess_btn, event)
    assert rig.sent().count(RUN) == 1


def test_enter_after_the_request_pushes_no_other_button(rig: UiRig, win: CalibrationWindow) -> None:
    pushed = _no_other_button(win)
    for _ in range(3):  # three pushes, not a held key
        _press(win, Qt.Key.Key_Return)
    assert rig.sent().count(RUN) == 1 and pushed == []


def test_the_run_button_is_never_the_default_button(win: CalibrationWindow) -> None:
    assert not win.run_sess_btn.autoDefault() and not win.run_sess_btn.isDefault()


def test_the_run_button_is_disabled_while_the_frames_are_in_work(
    rig: UiRig, win: CalibrationWindow
) -> None:
    win.on_calibration_status(status_event(frames_running=True))
    assert not win.run_sess_btn.isEnabled()
    assert win.lock_gate_btn.isEnabled() and win.unlock_gate_btn.isEnabled()
    win._run_timer.timeout.emit()  # the fallback does not enable it in this time
    assert not win.run_sess_btn.isEnabled()
    win.run_sess_btn.click()
    assert RUN not in rig.sent()
    win.on_calibration_status(status_event(frames_running=False))
    assert win.run_sess_btn.isEnabled()


def test_a_window_that_opens_during_the_frames_has_the_button_disabled(
    rig: UiRig, tmp_path: Path
) -> None:
    rig.proxy._calibration_status = status_event(frames_running=True)
    w = CalibrationWindow(rig.proxy, calibration_root=tmp_path / "store")
    assert not w.run_sess_btn.isEnabled()
    w.close()


def test_the_button_waits_for_the_answer_of_the_core(rig: UiRig, win: CalibrationWindow) -> None:
    win.run_sess_btn.click()
    assert not win.run_sess_btn.isEnabled()
    win.run_sess_btn.click()
    assert rig.sent().count(RUN) == 1
    win.on_calibration_status(status_event(frames_running=False))  # for example a refusal
    assert win.run_sess_btn.isEnabled() and not win._run_timer.isActive()


def test_the_button_does_not_stay_disabled_without_an_answer(
    rig: UiRig, win: CalibrationWindow
) -> None:
    from PySide6.QtTest import QTest

    assert win._run_timer.interval() == calibration_window.RUN_ANSWER_MS == 3000
    win._run_timer.setInterval(20)
    win.run_sess_btn.click()
    assert not win.run_sess_btn.isEnabled()
    for _ in range(200):
        if win.run_sess_btn.isEnabled():
            break
        QTest.qWait(10)
    assert win.run_sess_btn.isEnabled()
    win.run_sess_btn.click()
    assert rig.sent().count(RUN) == 2


def test_without_a_session_the_button_does_not_wait(rig: UiRig, tmp_path: Path) -> None:
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    w = CalibrationWindow(rig.proxy, calibration_root=tmp_path / "store")
    w.run_session_calibration()
    assert "Start a session first" in w.sess_reasons_label.text()
    assert not w._run_timer.isActive() and not w._run_waits
    w.close()


def test_the_run_button_is_disabled_while_the_pictures_of_the_board_are_in_work(
    rig: UiRig, win: CalibrationWindow, tmp_path: Path
) -> None:
    """The pictures use the strobe and the cameras (page Camera calibration)."""
    phases = ("still", False), ("calculating", False), ("done", True), ("paused", False)
    for phase, there in phases:
        rig.emit(BoardCaptureEvent(1, phase, ""))  # type: ignore[arg-type]
        assert win.run_sess_btn.isEnabled() is there, phase
        assert win.board_note.isVisibleTo(win) is not there, phase  # it tells why
    # A window that opens during the calculation: no event tells it again.
    w = CalibrationWindow(rig.proxy, calibration_root=tmp_path / "store", board_phase="calculating")
    assert not w.run_sess_btn.isEnabled()
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert not w._board_busy
    w.close()


def test_the_window_has_only_the_session_calibration(win: CalibrationWindow) -> None:
    """Issue #637: the camera calibration is a page of the main window."""
    # As large as before: else the safety text of the steps is cut (the review of #640).
    assert win.width() >= 736 and win.height() >= 705
    texts = [b.text() for b in win.findChildren(QPushButton)]
    assert "Session calibration" in win.windowTitle() and "Start" not in texts
    assert not hasattr(win, "tabs") and not hasattr(win, "store")
