"""The warning that stays while the OpenGolfSim output is on without the full calibration
(ui/calibration_warning.py, issue #411). The tests emit the events as the core does."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint
from test_ui_main_window import NO_FONTS_CONF, assert_fits_the_screen, fill_with_long_texts
from ui_rig import UiRig, font_boxes, process_events

from flopshot.core.analysis import (
    MODE_FULL,
    MODE_NO_SESSION,
    MODE_NOMINAL,
    MODE_SYNTHETIC,
    NOMINAL_TEXT,
    REASON_SESSION_CALIBRATION_OLD_CAMERA,
)
from flopshot.core.outputs import LiveCalibrationStatus, OpenGolfSimStatus
from flopshot.ui.bridge import AppStarted
from flopshot.ui.calibration_warning import (
    ESTIMATED_OFF_TEXT,
    ESTIMATED_ON_TEXT,
    HEADLINES,
    HLA_AS_ZERO_TEXT,
    NOTHING_SENT_TEXT,
    OLD_CAMERA_HEADLINE,
    calibration_warning,
)

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

MISMATCH = "The camera calibration is for the rotation 90, the shot has the rotation 270."
WARNING_MODES = (MODE_NOMINAL, MODE_NO_SESSION)
QUIET_MODES = (MODE_FULL, MODE_SYNTHETIC, "unknown")


OLD_CAMERA = LiveCalibrationStatus(
    1,
    MODE_FULL,
    REASON_SESSION_CALIBRATION_OLD_CAMERA,
    "The session calibration was made with another camera calibration: do the session "
    "calibration again.",
    None,
    "cam-0123456789abcdef",
    "sc-20261225-1",
)


def live(mode: str, text: str = "", number: int | None = None) -> LiveCalibrationStatus:
    return LiveCalibrationStatus(1, mode, "", text, number)


def ogs(enabled: bool, connected: bool = True) -> OpenGolfSimStatus:
    state = "connected" if enabled else "disabled"
    return OpenGolfSimStatus(1, enabled, connected and enabled, "127.0.0.1", 3111, state, "")


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def shown(rig: UiRig) -> str:
    """The first line of the warning on the screen, or "" (hidden)."""
    bar = rig.window.calibration_warning_bar
    assert bar.isVisible() == (bar.warning is not None)
    return bar.headline_label.text() if bar.isVisible() else ""


# ---------------------------------------------------------------- the decision (no widget)


@pytest.mark.parametrize("allow_estimated", [False, True])
@pytest.mark.parametrize("mode", WARNING_MODES)
def test_a_mode_without_the_full_calibration_warns_only_with_the_output_on(
    mode: str, allow_estimated: bool
) -> None:
    assert calibration_warning(live(mode, MISMATCH), False, allow_estimated) is None
    warning = calibration_warning(live(mode, MISMATCH), True, allow_estimated)
    assert warning is not None
    assert warning.headline == HEADLINES[mode]
    assert warning.reason == MISMATCH
    switch = ESTIMATED_ON_TEXT if allow_estimated else ESTIMATED_OFF_TEXT
    rules = [NOTHING_SENT_TEXT] if mode == MODE_NOMINAL else [HLA_AS_ZERO_TEXT, switch]
    assert warning.detail.split("\n") == [HEADLINES[mode], MISMATCH, *rules]


def test_without_a_camera_calibration_the_warning_tells_that_no_shot_goes() -> None:
    """Owner decision of 31 December 2026 (issue #627): no ball values, and nothing is sent. The
    warning does not tell the rules of the estimated values and of the launch angle 0."""
    for allow_estimated in (False, True):
        warning = calibration_warning(live(MODE_NOMINAL, MISMATCH), True, allow_estimated)
        assert warning is not None
        assert "No shot goes to OpenGolfSim. Calibrate the cameras." in warning.headline
        for text in ("estimated", "as 0"):
            assert text not in warning.detail


def test_the_two_lines_do_not_tell_that_the_shot_is_sent() -> None:
    """The output can refuse the shot (the switch "Send estimated values" is off)."""
    warning = calibration_warning(live(MODE_NO_SESSION, MISMATCH), True, False)
    assert warning is not None
    assert "sent" not in warning.headline
    assert "does not send a shot with an estimated ball speed" in warning.detail


@pytest.mark.parametrize("output_on", [False, True])
def test_the_other_modes_do_not_warn(output_on: bool) -> None:
    assert calibration_warning(None, output_on, True) is None
    for mode in QUIET_MODES:
        assert calibration_warning(live(mode, "a text"), output_on, True) is None


def test_the_two_states_have_their_own_text() -> None:
    assert HEADLINES[MODE_NOMINAL] != HEADLINES[MODE_NO_SESSION]
    assert "NO CAMERA CALIBRATION" in HEADLINES[MODE_NOMINAL]
    assert "no horizontal launch angle" in HEADLINES[MODE_NO_SESSION]
    assert "NO SESSION CALIBRATION" in HEADLINES[MODE_NO_SESSION]


def test_nominal_with_a_session_calibration_has_no_launch_angles() -> None:
    """The rare case of vision design 11.4: the analysis refused the camera calibration, and the
    session calibration still applies."""
    status = replace(live(MODE_NOMINAL, MISMATCH), session_calibration_id="sc-20261225-1")
    warning = calibration_warning(status, True, True)
    assert warning is not None and warning.headline == HEADLINES[MODE_NOMINAL]
    lines = [warning.headline, MISMATCH, NOTHING_SENT_TEXT]
    assert warning.detail.split("\n") == lines


def test_full_with_the_old_camera_calibration_warns_only_with_the_output_on() -> None:
    assert calibration_warning(OLD_CAMERA, False, True) is None
    warning = calibration_warning(OLD_CAMERA, True, True)
    assert warning is not None
    assert "do the session calibration" not in warning.headline  # the second line tells it
    assert warning.detail.split("\n") == [OLD_CAMERA_HEADLINE, OLD_CAMERA.text, ESTIMATED_ON_TEXT]
    # Another reason code, or none, with the mode "full": no warning.
    for code in ("", "another_code"):
        assert calibration_warning(replace(OLD_CAMERA, reason_code=code), True, True) is None


# ---------------------------------------------------------------- the main window


@pytest.mark.parametrize("mode", WARNING_MODES)
def test_the_warning_stays_and_follows_the_output(rig: UiRig, mode: str) -> None:
    rig.start()
    assert shown(rig) == ""
    rig.emit(live(mode, MISMATCH))
    assert shown(rig) == ""  # the output is off
    rig.emit(ogs(True, connected=False))  # on, but not connected yet: the output is on
    assert shown(rig) == HEADLINES[mode]
    bar = rig.window.calibration_warning_bar
    assert bar.reason_label.isVisible() and bar.reason_label.text() == MISMATCH
    assert MISMATCH in bar.toolTip()
    rig.window.tick()
    rig.window.messages.add("info", "", "another message")
    assert shown(rig) == HEADLINES[mode]
    rig.emit(ogs(False))
    assert shown(rig) == ""
    rig.emit(ogs(True))
    assert shown(rig) == HEADLINES[mode]


def test_the_window_warns_of_the_old_camera_calibration(rig: UiRig) -> None:
    rig.start()
    rig.emit(ogs(True), OLD_CAMERA)
    assert shown(rig) == OLD_CAMERA_HEADLINE
    assert rig.window.calibration_warning_bar.reason_label.text() == OLD_CAMERA.text
    rig.emit(replace(OLD_CAMERA, reason_code="", text=""))  # a new session calibration
    assert shown(rig) == ""


def test_the_tooltip_follows_the_switch_of_the_output(rig: UiRig) -> None:
    rig.start()
    rig.emit(ogs(True), live(MODE_NO_SESSION, MISMATCH))
    bar, control = rig.window.calibration_warning_bar, rig.window.opengolfsim
    assert control.settings.allow_estimated and ESTIMATED_ON_TEXT in bar.toolTip()
    control.set_options(replace(control.settings, allow_estimated=False))
    assert ESTIMATED_OFF_TEXT in bar.toolTip() and ESTIMATED_ON_TEXT not in bar.toolTip()
    assert ESTIMATED_OFF_TEXT in bar.headline_label.tooltip_text()
    assert shown(rig) == HEADLINES[MODE_NO_SESSION]  # the two lines stay
    control.set_options(replace(control.settings, allow_estimated=True))
    assert ESTIMATED_ON_TEXT in bar.toolTip()


@pytest.mark.parametrize("quiet", QUIET_MODES)
def test_another_state_removes_the_warning(rig: UiRig, quiet: str) -> None:
    rig.start()
    rig.emit(ogs(True), live(MODE_NOMINAL, MISMATCH))
    assert shown(rig) == HEADLINES[MODE_NOMINAL]
    rig.emit(live(quiet))
    assert shown(rig) == ""


def test_the_warning_changes_with_the_state_and_the_reason(rig: UiRig) -> None:
    rig.start()
    bar = rig.window.calibration_warning_bar
    rig.emit(ogs(True), live(MODE_NOMINAL, "First reason."))
    rig.emit(live(MODE_NOMINAL, "Second reason.", 4))
    assert bar.reason_label.text() == "Second reason." and "First" not in bar.toolTip()
    rig.emit(live(MODE_NO_SESSION, "Third reason."))
    assert shown(rig) == HEADLINES[MODE_NO_SESSION]
    assert bar.reason_label.text() == "Third reason."
    rig.emit(live(MODE_NO_SESSION))  # no reason: no empty line
    assert shown(rig) == HEADLINES[MODE_NO_SESSION] and not bar.reason_label.isVisible()


def test_the_warning_ends_with_the_session(rig: UiRig) -> None:
    rig.start()
    rig.emit(ogs(True), live(MODE_NOMINAL, MISMATCH))
    rig.window.end_session()
    assert rig.proxy.wait_worker(5.0)
    rig.drain()
    assert rig.proxy.state == "none" and shown(rig) == ""
    rig.start("second")  # nothing of the first session stays
    assert shown(rig) == ""
    rig.emit(ogs(True))
    assert shown(rig) == ""
    rig.emit(live(MODE_NO_SESSION))
    assert shown(rig) == HEADLINES[MODE_NO_SESSION]


def test_a_state_that_comes_before_the_end_of_the_start_stays(rig: UiRig) -> None:
    """The core gives its first states in ``CaptureApp.start``, before ``AppStarted``."""
    events = (ogs(True), live(MODE_NOMINAL, MISMATCH))
    for event in events:
        rig.proxy.queue.put(event)
    rig.start()
    assert shown(rig) == HEADLINES[MODE_NOMINAL]


def test_a_failed_start_removes_the_warning(rig: UiRig) -> None:
    for event in (ogs(True), live(MODE_NOMINAL, MISMATCH), AppStarted(False, "no port")):
        rig.proxy.queue.put(event)
    rig.drain()
    assert shown(rig) == "" and rig.window.live_calibration is None


# ---------------------------------------------------------------- the size


def assert_the_window_fits_with_the_warning(rig: UiRig) -> None:
    window = rig.window
    fill_with_long_texts(rig)
    long_reason = f"{NOMINAL_TEXT} {MISMATCH}"
    rig.emit(ogs(True), live(MODE_NOMINAL, long_reason))
    process_events()
    bar = window.calibration_warning_bar
    hint = assert_fits_the_screen(window)
    # The columns of the play screen give the height of the bar. The radar plot keeps its minimum
    # height (before issue #576 it became lower, down to 30 px).
    assert window.radar_plot.isVisible() and window.radar_plot.height() >= 92
    assert bar.isVisible() and bar.height() >= bar.minimumSizeHint().height()
    corner = bar.mapTo(window, QPoint(bar.width(), bar.height()))
    assert window.rect().contains(corner - QPoint(1, 1))
    window.resize(hint)
    process_events()
    assert bar.reason_label.is_elided() and bar.reason_label.text() == long_reason
    assert long_reason in bar.reason_label.tooltip_text()
    rig.emit(live(MODE_FULL))  # hidden: the bar takes no space
    assert not bar.isVisible() and window.minimumSizeHint().height() < hint.height()
    assert window.minimumSizeHint().width() == hint.width()


def test_the_window_fits_the_screen_with_the_warning(rig: UiRig) -> None:
    assert_the_window_fits_with_the_warning(rig)


def test_the_window_fits_with_the_warning_without_fonts(tmp_path: Path) -> None:
    """Each character is a box of 1 em, as on the Windows runner (tests/fit_without_fonts.py)."""
    (tmp_path / "fonts").mkdir()
    conf = tmp_path / "fonts.conf"
    text = NO_FONTS_CONF.format(fonts=tmp_path / "fonts", cache=tmp_path / "cache")
    conf.write_text(text, encoding="utf-8", newline="\n")
    (tmp_path / "rig").mkdir()
    env = {**os.environ, "FONTCONFIG_FILE": str(conf), "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), str(tmp_path / "rig")],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


if __name__ == "__main__":  # the child process of the test above
    assert font_boxes()[0], "this process has fonts"
    with UiRig(Path(sys.argv[1])) as child_rig:
        assert_the_window_fits_with_the_warning(child_rig)
        print("FITS:", child_rig.window.minimumSizeHint())
