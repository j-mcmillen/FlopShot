"""Issue #638: after a refusal of an arm for a calibration step, the arm state tells the true
reason, and each rule of the refusal has a test. The rigs without threads, and one part with the
threads of the core and the simulated controller."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from core_rig import reply
from integration_rig import usual_switch_interval  # noqa: F401
from test_board_capture import Images, pictures  # noqa: F401
from test_calibration_arms import (
    CAMERA,
    FOCUS,
    SESSION,
    STATE,
    PictureRig,
    _disk,
    _fault,
)
from test_calibration_arms_pause import NO_FOCUS, PauseRig, rig  # noqa: F401
from test_calibration_arms_sim import setup  # noqa: F401
from test_calibration_arms_start import _bench, _go, _lit, _no_camera, _trigger_mode, pictures_now
from test_core_safety import is_arm_command

from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.flash_pictures import OTHER_LAYOUT
from flopshot.core import arm, board_capture, watch_light
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.link.client import LinkDisconnected

NO_STATE = cmd.SetSessionCalibrationState(False)
#: The command with values that the core takes (the rigs without threads have the usual limits).
GO = pictures_now(pose_s=8.0, start_delay_s=1.0)


@pytest.fixture
def p(tmp_path: Path) -> Iterator[PictureRig]:
    yield PictureRig(tmp_path)


def _arms(p: PictureRig) -> int:
    return sum(is_arm_command(c) for c in p.sent())


# ====================================================================== the arm state after it


def _stop(p: PictureRig) -> None:
    p.core.handle(cmd.Stop())


def _preview(p: PictureRig) -> None:
    p.core.handle(cmd.SetPreview(True))


def _no_link(p: PictureRig) -> None:
    p.core.handle(LinkDisconnected(p.core.now_ns(), "tcp", "x"))


def _refuse(line: str) -> Callable[[PictureRig], None]:
    def cause(p: PictureRig) -> None:
        p.rig.link.replies[line] = reply(line.split()[0], ok=False, text="Refused: no.")

    return cause


#: The cause of the refusal, and the start of the reason of Ready (R) after it. Empty: R can arm.
CAUSES: dict[str, tuple[Callable[[PictureRig], None], str]] = {
    "stop": (_stop, ""),
    "disk": (_disk, "The free disk space is less than 2 GB"),
    "fault": (_fault, "A fault occurred."),
    "link": (_no_link, "The controller is not connected."),
    "preview": (_preview, "The setup preview is open."),
    "bench": (_bench, ""),
    "modes": (_trigger_mode, ""),
    "camera": (_no_camera, ""),
    "set": (_refuse("set ball_gate 1"), ""),
    "ready": (_refuse("ready 300"), ""),
}
#: The new command, and the commands of before it: the step starts, asks for its arm, and ends.
WAYS: dict[str, tuple[Any, ...]] = {
    "one command": (GO,),
    "focus step": (FOCUS, CAMERA, NO_FOCUS),
    "light": (FOCUS, cmd.SetWatchLight("calibration", True), NO_FOCUS),
    "session": (STATE, SESSION, NO_STATE),
}


@pytest.mark.parametrize("tee", [False, True], ids=["no zone", "zone"])
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("cause", CAUSES)
def test_the_arm_state_tells_the_true_reason(
    tmp_path: Path, cause: str, way: str, tee: bool
) -> None:
    """Also when the refusal was the last change: no other event corrects the text."""
    p = PictureRig(tmp_path, tee=tee)
    do, reason = CAUSES[cause]
    do(p)
    p.rig.run_jobs()
    for c in WAYS[way]:
        p.core.handle(c)
        p.rig.run_jobs()
        p.wait(0.1)
    if cause == "bench":
        p.disarm()
    p.wait(1.5)
    p.rig.run_jobs()
    p.wait(0.1)
    last, real = p.rig.of(out.ArmState)[-1], p.core.arm.block_reason()
    assert not p.board.in_use and not p.core.light.requested
    assert (last.reason, last.can_arm) == (real, not real)
    if not last.armed:
        assert real.startswith(reason) and bool(real) == bool(reason)


def test_the_block_stays_while_the_step_is_active(p: PictureRig) -> None:
    """The arm state never tells "can arm" while the step blocks the arm."""
    for c in (FOCUS, cmd.Stop(), CAMERA):
        p.core.handle(c)
        p.rig.run_jobs()
    n = len(p.rig.of(out.ArmState))
    p.wait(3.0)
    assert not any(e.can_arm for e in p.rig.of(out.ArmState)[n - 1 :])
    assert "does not have it now" in p.core.arm.block_reason()
    p.core.handle(cmd.Ready())
    p.rig.run_jobs()
    assert _arms(p) == 0


def test_no_publish_in_each_poll(p: PictureRig, monkeypatch: pytest.MonkeyPatch) -> None:
    p.core.handle(cmd.Stop())
    p.core.handle(GO)
    p.rig.run_jobs()
    p.wait(0.2)
    calls: list[int] = []
    publish = p.core.arm.publish
    monkeypatch.setattr(p.core.arm, "publish", lambda *a: (calls.append(1), publish(*a)))
    for _ in range(20):
        p.core.light.poll()
    assert not calls


@pytest.mark.usefixtures("usual_switch_interval")
@pytest.mark.parametrize("tee", [False, True], ids=["no zone", "zone"])
def test_the_arm_state_after_a_refusal_with_the_threads(
    rig: PauseRig,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    tee: bool,
) -> None:
    """The command after a confirmed Stop, in the time without an arm of a step (here without an
    end, for a slow computer)."""
    monkeypatch.setattr(arm, "STEP_AFTER_STOP_S", 1000.0)
    if tee:
        rig.tee_arm()
    else:
        rig.light(FOCUS, CAMERA)
        rig.do(NO_FOCUS)
    rig.do(cmd.Stop())
    rig.off()
    rig.do(pictures_now())
    rig.wait(
        lambda: rig.events.of(out.BoardCaptureEvent, lambda e: e.start == "refused"), "the answer"
    )
    # Not ``handled``: its command gives a new arm state.
    rig.wait(lambda: rig.events.of(out.ArmState)[-1].can_arm, "the arm state")
    assert rig.core.arm.block_reason() == rig.events.of(out.ArmState)[-1].reason == ""


# ====================================================================== the rules of the command


def test_no_arm_while_the_app_examines_the_last_pose(p: PictureRig) -> None:
    p.board._checking = True
    _go(p)
    p.wait(1.0)
    assert _arms(p) == 0 and p.last().start == "refused"
    assert board_capture.EXAMINES in p.last().text


def test_no_arm_during_a_shot_record(p: PictureRig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(p.core, "record_in_progress", lambda: True)
    _go(p)
    p.wait(1.0)
    assert _arms(p) == 0 and p.last().start == "refused"
    assert "A shot record is in progress." in p.last().text


def test_no_arm_to_continue_with_another_board(
    p: PictureRig,
    pictures: list[Images],  # noqa: F811
) -> None:
    p.core.handle(FOCUS)
    p.light()
    p.begin(uncertainty=False)
    p.pose(pictures[0])
    p.core.handle(cmd.Stop())
    p.rig.run_jobs()
    p.disarm()
    p.wait(2.0)
    n = _arms(p)
    _go(p, resume=True, board=dataclasses.replace(DEFAULT_BOARD, dictionary="DICT_5X5_50"))
    p.wait(1.0)
    assert _arms(p) == n and p.last().start == "refused" and OTHER_LAYOUT in p.last().text
    assert p.board.phase == "paused" and p.last().can_continue
    _go(p, resume=True, board=dataclasses.replace(DEFAULT_BOARD, square_m=0.0181))
    assert _arms(p) == n + 1 and p.last().start == "waiting"  # other sizes are correct


def test_a_wait_after_a_result_does_not_release_the_gate(p: PictureRig) -> None:
    """The arm of the wait is not a new arm of the user: after a cancel, a person is still possibly
    at the unit, and the gate stays closed until the user ends the procedure."""
    p.board._arm_seen = p.board._arm_state()
    p.board._set("done", "The result.")
    _go(p)
    p.state(gate="closed", watch=True)
    p.wait(0.5)
    assert p.core.arm.armed and p.last().start == "waiting"
    p.core.handle(cmd.SetWatchLight("calibration", False))
    p.rig.run_jobs()
    p.disarm()
    p.wait(1.0)
    assert p.board.phase == "done" and not p.board.in_use and p.board.holds_gate
    p.core.handle(cmd.EndBoardCapture(False))
    assert not p.board.holds_gate


def test_the_light_is_confirmed_only_with_the_closed_gate(p: PictureRig) -> None:
    """SAFETY: ``confirmed`` examines the gate itself, also between two polls."""
    p.core.handle(FOCUS)
    p.light()
    p.wait(0.1)
    light, tee, manager = p.core.light, p.core.tee, p.core.arm
    assert light.confirmed("calibration")
    for thing, name, value in (
        (tee, "gate", "open"),
        (tee, "gate", None),
        (tee, "_gate_unknown", True),
        (manager, "_gate_open_out", 1),
        (manager, "_gate_close_out", 1),
    ):
        before = getattr(thing, name)
        setattr(thing, name, value)
        assert light._on and light.has("calibration")
        assert not light.confirmed("calibration"), (name, value)
        setattr(thing, name, before)
    assert light.confirmed("calibration")


# ====================================================================== the texts


def test_an_arm_of_r_on_its_way(p: PictureRig) -> None:
    """The arm of R stays on: the user must push Stop."""
    p.core.handle(cmd.Ready())
    p.core.handle(GO)
    text = p.last().text
    assert p.last().start == "refused" and watch_light.OTHER_ARM_COMES in text
    assert "Push Stop." in text and text.endswith(watch_light.AGAIN)
    p.rig.run_jobs()
    p.wait(3.0)
    assert p.core.arm.armed and "stop" not in p.new()
    p.core.handle(cmd.Stop())  # the action of the text
    p.rig.run_jobs()
    p.disarm()
    p.wait(1.5)
    _go(p)
    _lit(p)
    assert p.board.phase == "start"


def test_an_arm_of_a_step_that_ended_on_its_way(p: PictureRig) -> None:
    """Its stop goes already: the user only waits."""
    p.core.handle(GO)
    results = p.rig.arm_jobs.run()  # on the wire, no answer in the core yet
    p.core.handle(cmd.EndBoardCapture(False))
    assert p.core.arm.stop_pending and p.core.arm.arm_jobs_out
    p.core.handle(GO)
    assert watch_light.OLD_ARM_COMES in p.last().text and "Push Stop" not in p.last().text
    for done in results:
        p.core.handle(done)
    p.rig.run_jobs()
    assert p.new()[-1] == "stop"


def test_the_reason_when_another_step_keeps_the_light(p: PictureRig) -> None:
    p.core.handle(STATE)
    p.core.handle(SESSION)
    p.rig.run_jobs()
    p.state(gate="closed", watch=True)
    p.core.handle(GO)
    assert p.last().start == "waiting"
    p.core.handle(cmd.SetWatchLight("calibration", False))
    p.rig.run_jobs()
    p.wait(0.1)
    end = "The light of the watch flashes ended: the camera calibration does not need it."
    assert p.last().start == "refused"
    assert p.last().text == f"Camera calibration not started: {end}"
    warnings = [m.text for m in p.rig.of(out.Message) if end in m.text]
    assert len(warnings) == 1  # a message tells it one time
    assert p.core.light.has("session_calibration") and p.core.arm.armed
    # A reason of before is not the reason of the next end.
    p.core.handle(GO)
    p.core.handle(cmd.Stop())
    p.rig.run_jobs()
    assert p.last().start == "refused" and "sent 'stop' (user)" in p.last().text


def test_a_second_command_gets_no_refusal(p: PictureRig) -> None:
    """In the wait, during the pictures and in the calculation: a warning and one event with the
    state of now (capture-app-design.md section 10.2)."""

    def second(start: str | None, phase: str) -> None:
        for command in (GO, GO.start):
            n, arms = len(p.rig.of(out.BoardCaptureEvent)), _arms(p)
            told = len(p.rig.of(out.Message))
            p.core.handle(command)
            assert "in progress already" in p.rig.of(out.Message)[told].text
            p.rig.run_jobs()
            (event,) = p.rig.of(out.BoardCaptureEvent)[n:]
            assert (event.start, event.phase) == (start, phase) and _arms(p) == arms

    p.core.handle(GO)
    p.rig.run_jobs()
    second("waiting", "off")
    _lit(p)
    second(None, "start")
    p.board._set("calculating", "The app calculates.")
    second(None, "calculating")
