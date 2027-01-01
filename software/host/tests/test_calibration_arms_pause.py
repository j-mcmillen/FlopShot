"""Issue #642: an arm that a calibration step started ends with its last user, also while the
pictures of the board pause. The core with its threads and the simulated controller."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from integration_rig import start_app, usual_switch_interval  # noqa: F401
from test_board_capture import PAUSED
from test_calibration_arms import CAMERA, FOCUS
from test_calibration_arms_sim import _on, setup  # noqa: F401
from test_tee_integration import _config, _wait

from flopshot.core import board_capture
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.runner.simulate import SimSetup

pytestmark = pytest.mark.usefixtures("usual_switch_interval")

NO_FOCUS = cmd.SetFocusStep(False)
#: A limit for a computer with much load. A test does not wait for it.
LONG_S = 30.0
START: dict[str, Any] = {"pose_s": 1.5, "start_delay_s": 0.0, "uncertainty": False}


class PauseRig:
    """The app with the simulator, and what a test asks."""

    def __init__(self, tmp_path: Path, sim: SimSetup) -> None:
        self.setup, self.sim = sim, sim.server.controller
        self.app, self.events = start_app(tmp_path, sim)
        self.core: Any = self.app.core
        self.lines: list[str] = []  # what the controller got
        handle = self.sim.handle_line

        def record(line: str) -> Any:
            self.lines.append(line.split(" ", 1)[1] if line.startswith("@") else line)
            return handle(line)

        self.sim.handle_line = record  # type: ignore[method-assign]

    def do(self, *commands: Any) -> None:
        for c in commands:
            self.app.command(c)

    def handled(self) -> None:
        """The core handled each command of before, and the rules after it. The answer comes from
        the core thread: a job of the link can wait for a lock that the test holds."""

        def answers() -> int:
            return len(self.events.of(out.Message, lambda e: e.text == "Arm time: 300 s."))

        n = answers()
        self.do(cmd.SetArmTime(300))
        self.wait(lambda: answers() > n, "the answer of the core")

    def wait(self, cond: Callable[[], Any], what: str) -> None:
        _wait(cond, timeout=LONG_S, what=what)

    @property
    def last(self) -> out.BoardCaptureEvent:
        return self.events.of(out.BoardCaptureEvent)[-1]

    @property
    def arms(self) -> int:
        return self.lines.count("ready 300")

    def light(self, *commands: Any) -> None:
        """These commands, and the light of a new request."""
        n = len(self.events.of(out.WatchLightEvent))
        self.do(*commands)
        self.wait(lambda: any(_on(e) for e in self.events.of(out.WatchLightEvent)[n:]), "the light")

    def off(self) -> None:
        """The strobe is off, and nothing arms it."""
        self.wait(lambda: not self.sim.armed and not self.core.arm.stop_pending, "the strobe off")
        self.handled()
        arm = self.core.arm
        assert not self.sim.armed and not arm.armed and not arm.arm_jobs_out
        assert self.core.light.step is None and not self.core.light.requested

    def still_armed(self) -> None:
        self.handled()
        assert self.sim.armed and self.core.arm.armed and not self.core.arm.stop_pending

    def dark(self) -> None:
        """The pictures of the board need the light of one flash."""
        for scene in (self.setup.stream_scenes or {}).values():
            scene.watch = None

    def pause(self, tee: bool = False) -> None:
        """The pictures start, then the user pushes Stop. ``tee``: in an arm of the tee watcher."""
        if tee:
            self.tee_arm()
        else:
            self.light(FOCUS, CAMERA)
        self.do(cmd.StartBoardCapture(**{**START, "start_delay_s": 20.0}))
        self.wait(lambda: self.core.board.phase == "start", "the start of the pictures")
        self.do(cmd.Stop())
        self.wait(lambda: self.core.board.phase == "paused", "the pause")
        self.off()
        self.after_stop()

    def tee_arm(self) -> None:
        """R with a tee zone: the arm of the user."""
        self.do(cmd.SetTeeWatch(True, _config()), cmd.Ready())
        self.wait(lambda: self.sim.armed and self.core.tee.gate_known_closed, "the arm of R")
        self.wait(lambda: self.core.arm.owned and not self.core.arm.arm_jobs_out, "its answer")

    def after_stop(self) -> None:
        """A step can arm again: not directly after the Stop of the user."""
        self.wait(lambda: not self.core.arm.step_reason(), "the time after Stop")


@pytest.fixture
def rig(tmp_path: Path, setup: SimSetup) -> Iterator[PauseRig]:  # noqa: F811
    made = PauseRig(tmp_path, setup)
    yield made
    made.app.end()


# ====================================================================== the end of the focus step


def test_the_end_of_the_focus_step_in_a_pause_ends_its_arm(rig: PauseRig) -> None:
    """Case 1 of the issue. The pictures of the pause stay."""
    rig.pause()
    rig.light(FOCUS, CAMERA)
    assert rig.core.light.step == "calibration"
    rig.do(NO_FOCUS)
    rig.off()
    assert rig.core.board.phase == "paused" and rig.last.can_continue
    assert "focus step ended" in rig.events.of(out.WatchLightEvent)[-1].text


def test_the_text_of_a_pause_does_not_tell_to_push_ready(rig: PauseRig) -> None:
    """Issue #639: the reason for R was in the text of the pause. The page reads this text. R keeps
    its reason (``ArmState.reason``)."""
    rig.pause()
    text = rig.last.text
    assert rig.last.pictures == 0 and text == PAUSED
    assert text in [m.text for m in rig.events.of(out.Message)]
    assert rig.core.arm.block_reason() == board_capture.LIGHT_BLOCKED


def test_the_text_of_a_pause_while_the_strobe_is_armed(rig: PauseRig) -> None:
    """Issue #639: each ``stop`` is lost, thus the strobe stays armed. The text does not tell that
    the light ended."""
    rig.light(FOCUS, CAMERA)
    rig.do(cmd.StartBoardCapture(**{**START, "start_delay_s": 20.0}))
    rig.wait(lambda: rig.core.board.phase == "start", "the start of the pictures")
    handle = rig.sim.handle_line

    def lost(line: str) -> Any:
        return None if line.split()[-1] == "stop" else handle(line)

    rig.sim.handle_line = lost  # type: ignore[method-assign]
    try:
        rig.do(cmd.Stop())
        rig.wait(lambda: rig.core.board.phase == "paused", "the pause")
        text = rig.last.text
        assert rig.sim.armed and rig.core.arm.stop_pending
        assert text == PAUSED
    finally:
        rig.sim.handle_line = handle  # type: ignore[method-assign]


def test_the_end_of_the_focus_step_while_its_arm_is_on_its_way(rig: PauseRig) -> None:
    rig.pause()
    rig.do(FOCUS, CAMERA, NO_FOCUS)
    rig.off()
    assert rig.core.board.phase == "paused"


def test_r_does_not_make_the_arm_of_a_step_an_arm_of_the_user(rig: PauseRig) -> None:
    """R extends the arm of the step: it ends with the step, as without a pause."""
    rig.pause()
    rig.light(FOCUS, CAMERA)
    n = rig.arms
    rig.do(cmd.Ready())
    rig.wait(lambda: rig.arms > n and not rig.core.arm.arm_jobs_out, "the extension")
    rig.do(NO_FOCUS)
    rig.off()


def test_a_focus_step_without_an_arm_in_a_pause(rig: PauseRig) -> None:
    rig.pause()
    stops = rig.lines.count("stop")
    rig.do(FOCUS, NO_FOCUS)
    rig.off()
    assert rig.lines.count("stop") == stops and rig.core.board.phase == "paused"


def test_the_usual_end_without_a_pause(rig: PauseRig) -> None:
    rig.light(FOCUS, CAMERA)
    rig.do(NO_FOCUS)
    rig.off()
    assert rig.core.board.phase == "off"


def test_an_arm_of_r_in_a_pause_goes_on(rig: PauseRig) -> None:
    """``SetWatchLight`` and R: the user armed, also if a step then uses the light."""
    rig.pause()
    rig.light(cmd.SetWatchLight("calibration", True), cmd.Ready())
    rig.do(FOCUS, CAMERA)
    rig.still_armed()
    rig.do(NO_FOCUS)
    rig.still_armed()
    assert rig.core.board.phase == "paused"


def test_an_arm_of_the_tee_watcher_in_a_pause_goes_on(rig: PauseRig) -> None:
    rig.pause(tee=True)
    rig.tee_arm()
    rig.light(FOCUS, CAMERA)
    rig.do(NO_FOCUS)
    rig.still_armed()
    rig.do(cmd.EndBoardCapture(False))
    rig.still_armed()


def test_the_pictures_that_continue_keep_the_arm(rig: PauseRig) -> None:
    """The start of the pictures ends the focus step itself: this is not an end of the arm."""
    rig.pause()
    n = rig.arms
    rig.light(FOCUS, CAMERA)
    rig.dark()
    rig.do(cmd.StartBoardCapture(resume=True, **START))
    rig.events.wait(out.BoardCaptureEvent, timeout=LONG_S, pred=lambda e: e.pictures >= 1)
    rig.still_armed()
    assert rig.arms == n + 1 and not rig.core.board.focus


# ====================================================================== a start that does not go


def test_no_start_while_the_app_examines_the_last_pose(
    rig: PauseRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Case 2 of the issue: the arm for "Continue" ends, and the text tells why."""
    go, examine = threading.Event(), board_capture._examine_pose

    def held(*args: Any) -> Any:
        assert go.wait(2 * LONG_S)
        return examine(*args)

    monkeypatch.setattr(board_capture, "_examine_pose", held)
    try:
        rig.light(FOCUS, CAMERA)
        rig.dark()
        rig.do(cmd.StartBoardCapture(**START))
        rig.wait(lambda: rig.core.board._checking, "the first pose")
        rig.do(cmd.Stop())
        rig.wait(lambda: rig.core.board.phase == "paused", "the pause")
        rig.off()
        rig.after_stop()
        rig.do(CAMERA)
        rig.wait(lambda: rig.sim.armed and not rig.core.arm.arm_jobs_out, "the arm")
        rig.do(cmd.StartBoardCapture(resume=True, **START))
        rig.off()
        assert "last pose" in rig.last.text and rig.last.phase == "paused"
    finally:
        go.set()
    rig.events.wait(out.BoardCaptureEvent, timeout=LONG_S, pred=lambda e: e.pictures == 1)
    assert rig.core.board.phase == "paused" and rig.last.can_continue
