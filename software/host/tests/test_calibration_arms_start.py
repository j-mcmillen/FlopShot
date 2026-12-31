"""Issue #638: ``ArmAndStartBoardCapture`` arms the strobe for the pictures of the board, and the
core starts them when the light is confirmed, with the closed ball gate. The core with its threads
and the simulated controller; the rules without a wait use the rig without threads."""

from __future__ import annotations

import dataclasses
import random
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from core_rig import reply
from integration_rig import usual_switch_interval  # noqa: F401
from test_board_capture import Images, pictures  # noqa: F401
from test_calibration_arms import CAMERA, FOCUS, SETS, STATE, PictureRig, _disk, _fault
from test_calibration_arms_pause import LONG_S, NO_FOCUS, START, PauseRig, rig  # noqa: F401
from test_calibration_arms_sim import BURST, _three_triggers, setup  # noqa: F401
from test_core_safety import is_arm_command

from flopshot.cameras.service import CameraEvent
from flopshot.core import arm, board_capture, watch_light
from flopshot.core import commands as cmd
from flopshot.core import outputs as out

pytestmark = pytest.mark.usefixtures("usual_switch_interval")

SLOW = {**START, "start_delay_s": 20.0}  # no flash of the pictures in the time of the test


def pictures_now(**fields: Any) -> cmd.ArmAndStartBoardCapture:
    return cmd.ArmAndStartBoardCapture(cmd.StartBoardCapture(**{**START, **fields}))


def starts(rig: PauseRig) -> set[int | None]:  # noqa: F811
    """The starts of the pictures: a refused second start sends the event of the first one again."""
    return {e.phase_end_ns for e in rig.events.of(out.BoardCaptureEvent, _started)}


def _started(e: out.BoardCaptureEvent) -> bool:
    return e.phase == "start"


def refused(rig: PauseRig) -> list[out.BoardCaptureEvent]:  # noqa: F811
    return rig.events.of(out.BoardCaptureEvent, lambda e: e.start == "refused")


def flashes(rig: PauseRig) -> int:  # noqa: F811
    return rig.lines.count("calframes 1")


# ====================================================================== the sequence


def test_one_command_arms_and_takes_the_pictures(rig: PauseRig) -> None:  # noqa: F811
    rig.dark()
    gate: list[tuple[bool, bool, int]] = []
    emit = rig.core.board._emit

    def recorded(*args: Any) -> None:
        if rig.core.board.phase == "start":
            gate.append((rig.sim.armed, rig.sim.gate_open, int(rig.sim.settings["ball_gate"])))
        emit(*args)

    rig.core.board._emit = recorded
    rig.do(pictures_now())
    rig.events.wait(out.BoardCaptureEvent, timeout=LONG_S, pred=lambda e: e.pictures >= 1)
    _three_triggers(rig.app, rig.sim, rig.events)
    first, second, *_ = rig.events.of(out.BoardCaptureEvent)
    assert (first.phase, first.start) == ("off", "waiting") and "light" in first.text
    assert (second.phase, second.start) == ("start", None)
    assert gate[0] == (True, False, 1) and len(starts(rig)) == 1
    (armed, *_) = rig.events.of(out.ArmState, lambda e: e.step == "calibration")
    assert armed.t_ns <= second.t_ns
    assert rig.events.of(out.WatchLightEvent, lambda e: e.state == "on")[0].t_ns <= second.t_ns
    rig.do(cmd.UserActivity(), cmd.EndBoardCapture(False))
    rig.off()
    sent = [x for x in rig.lines if x.startswith(("set ", "ready", "ball", "stop", "calframes"))]
    i = sent.index("ready 300")
    assert sent[i - 5 : i] == SETS and sent[i + 1 : i + 4] == [*BURST, "calframes 1"]
    assert rig.arms == 1 and not [x for x in sent if x.startswith(("ready extend", "ball p"))]


def test_nothing_starts_before_the_light(rig: PauseRig) -> None:  # noqa: F811
    """The arm job waits for the lock of the settings: no picture and no flash until the light."""
    with rig.core.settings_lock:
        rig.do(pictures_now(**SLOW))
        rig.handled()
        assert rig.last.start == "waiting" and rig.core.board.holds_gate
        assert rig.core.board.phase == "off" and rig.arms == flashes(rig) == 0
        rig.do(pictures_now(), cmd.StartBoardCapture(**START), CAMERA, FOCUS)
        rig.handled()
        assert rig.last.start == "waiting" and not rig.core.board.focus
        assert not refused(rig) and not starts(rig) and rig.arms == 0
    rig.wait(lambda: starts(rig), "the start")
    rig.handled()
    rig.do(pictures_now())  # the pictures are in progress
    rig.still_armed()
    assert rig.arms == 1 and len(starts(rig)) == 1 and not refused(rig)


def test_the_pictures_continue_with_one_command(rig: PauseRig) -> None:  # noqa: F811
    rig.dark()
    rig.do(pictures_now())
    rig.events.wait(out.BoardCaptureEvent, timeout=LONG_S, pred=lambda e: e.pictures == 1)
    folder = rig.last.folder
    rig.do(cmd.Stop())
    rig.wait(lambda: rig.core.board.phase == "paused", "the pause")
    rig.off()
    rig.after_stop()
    rig.wait(lambda: not rig.core.board._checking, "the last pose")
    kept = rig.last.pictures
    rig.do(pictures_now(resume=True))
    rig.wait(lambda: len(starts(rig)) == 2, "the second start")
    waits = rig.events.of(out.BoardCaptureEvent, lambda e: e.start == "waiting")
    assert waits[-1].phase == "paused" and waits[-1].can_continue
    rig.wait(lambda: rig.core.board._poses > kept, "the next pose")
    assert rig.last.folder == folder and rig.last.pictures >= kept and rig.arms == 2


def test_in_the_light_of_the_focus_step(rig: PauseRig) -> None:  # noqa: F811
    """The light is there: the pictures start at once, with no second arm command."""
    rig.light(FOCUS, CAMERA)
    rig.do(pictures_now(**SLOW))
    rig.wait(lambda: starts(rig), "the start")
    rig.still_armed()
    assert rig.arms == 1 and not rig.core.board.focus and rig.core.light.step == "calibration"


def test_in_an_arm_of_the_tee_watcher(rig: PauseRig) -> None:  # noqa: F811
    rig.tee_arm()
    rig.do(pictures_now(**SLOW))
    rig.wait(lambda: starts(rig), "the start")
    assert not rig.sim.gate_open and rig.arms == 1
    rig.do(cmd.EndBoardCapture(False))
    rig.still_armed()  # the arm of the user goes on


# ====================================================================== the cancel


def _unplug(rig: PauseRig) -> None:  # noqa: F811
    rig.setup.layers["b"].unplug()
    rig.wait(lambda: not rig.core.camera_connected["b"], "the lost camera")


def _no_link(rig: PauseRig) -> None:  # noqa: F811
    rig.setup.server.disconnect()
    rig.wait(lambda: refused(rig), "the lost link")
    rig.wait(lambda: rig.core.link_ready, "the link")


#: The cancel, and a part of its text: not the text of the time limit.
CANCELS: dict[str, tuple[Callable[[PauseRig], None], str]] = {
    "stop": (lambda r: r.do(cmd.Stop()), "sent 'stop' (user)"),
    "end": (lambda r: r.do(cmd.EndBoardCapture(False)), "ended before the light"),
    "calculate": (lambda r: r.do(cmd.EndBoardCapture(True)), "ended before the light"),
    "light": (lambda r: r.do(cmd.SetWatchLight("calibration", False)), "does not need it"),
    "preview": (lambda r: r.do(cmd.SetPreview(True)), "setup preview"),
    "camera": (_unplug, "Camera B is not connected"),
    "link": (_no_link, "link to the controller is lost"),
}


@pytest.mark.parametrize("cancel", CANCELS)
def test_a_cancel_before_the_light(rig: PauseRig, cancel: str) -> None:  # noqa: F811
    do, text = CANCELS[cancel]
    with rig.core.settings_lock:
        rig.do(pictures_now())
        rig.handled()
        assert rig.last.start == "waiting"
        do(rig)
        rig.wait(lambda: refused(rig), "the answer")
        assert not rig.core.board.in_use
    rig.off()
    assert rig.arms == flashes(rig) == 0 and not starts(rig)
    assert len(refused(rig)) == 1 and text in refused(rig)[0].text


def test_the_end_of_the_focus_step_before_the_light(rig: PauseRig) -> None:  # noqa: F811
    rig.do(FOCUS)
    with rig.core.settings_lock:
        rig.do(pictures_now(), NO_FOCUS)
        rig.wait(lambda: refused(rig), "the answer")
    rig.off()
    assert rig.arms == 0 and not starts(rig) and rig.core.board.phase == "off"
    assert "focus step ended" in refused(rig)[0].text


def test_the_end_of_the_session_before_the_light(rig: PauseRig) -> None:  # noqa: F811
    with rig.core.settings_lock:
        rig.do(pictures_now())
        rig.handled()
        rig.do(cmd.EndSession())
        rig.wait(lambda: refused(rig), "the answer")
    rig.app.end()
    assert rig.arms == flashes(rig) == 0 and not starts(rig) and not rig.sim.armed
    assert rig.lines[-1] == "stop"


def test_a_cancel_keeps_the_pictures_of_a_pause(rig: PauseRig) -> None:  # noqa: F811
    rig.pause()
    n = rig.arms
    with rig.core.settings_lock:
        rig.do(pictures_now(resume=True), cmd.Stop())
        rig.wait(lambda: refused(rig), "the answer")
    rig.off()
    assert rig.arms == n and rig.last.phase == "paused" and rig.last.can_continue


def test_races_with_stop(rig: PauseRig, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """The command and Stop, 0 to 20 ms apart, in the two sequences: no arm stays, and the
    pictures do not go on."""
    monkeypatch.setattr(arm, "STEP_AFTER_STOP_S", 0.0)
    rng = random.Random(638)
    core = rig.core
    for k in range(30):
        pair = (pictures_now(**SLOW), cmd.Stop()) if k % 3 else (cmd.Stop(), pictures_now(**SLOW))
        n = len(refused(rig))
        rig.do(pair[0])
        time.sleep(rng.uniform(0.0, 0.02))
        rig.do(pair[1])
        rig.handled()
        if k % 3 == 0 and not core.arm.stop_pending and len(refused(rig)) == n:
            rig.do(cmd.Stop())  # the stop was confirmed before the command: it can arm
        rig.off()
        # The pictures that started before the stop pause with the next tick.
        rig.wait(lambda: core.board.phase in ("off", "paused"), f"race {k}: no pictures")
        assert core.board._wait is None, k
        assert len(refused(rig)) > n or core.board.phase == "paused", k
        rig.do(cmd.EndBoardCapture(False))
    assert flashes(rig) == 0 and not rig.sim.gate_open


# ====================================================================== the rules (no threads)


@pytest.fixture
def p(tmp_path: Path) -> Iterator[PictureRig]:
    yield PictureRig(tmp_path)


def _go(p: PictureRig, **fields: Any) -> None:
    p.core.handle(pictures_now(**{"pose_s": 8.0, "start_delay_s": 1.0, **fields}))
    p.rig.run_jobs()


def _lit(p: PictureRig) -> None:
    p.state(gate="closed", watch=True)
    p.watch_start(p.now + 0.01)
    p.wait(0.1)


def test_the_command_has_only_the_values_of_the_start() -> None:
    assert [f.name for f in dataclasses.fields(cmd.ArmAndStartBoardCapture)] == ["start"]


def test_the_pictures_wait_for_the_record_of_the_closed_gate(p: PictureRig) -> None:
    _go(p)
    assert p.new() == [*SETS, "ready 300"] and p.core.arm.armed
    p.wait(1.0)
    assert p.last().start == "waiting" and p.board.phase == "off"
    p.state(gate="closed", watch=True)
    assert p.board.phase == "off"  # the gate, but no flash yet
    p.watch_start(p.now + 0.01)
    p.wait(0.1)
    assert p.board.phase == "start" and p.last().start is None


def test_an_open_gate_in_the_record_starts_nothing(p: PictureRig) -> None:
    _go(p)
    p.state(gate="open", watch=True)
    p.rig.run_jobs()
    p.wait(1.0)
    assert "stop" in p.new() and p.board.phase == "off" and p.board._wait is None
    assert [e.start for e in p.rig.of(out.BoardCaptureEvent)] == ["waiting", "refused"]


def test_the_controller_refuses(tmp_path: Path) -> None:
    for k, line in enumerate(("set ball_gate 1", "ready 300")):
        p = PictureRig(tmp_path / str(k))  # noqa: F811
        p.rig.link.replies[line] = reply(line.split()[0], ok=False, text="Refused: no.")
        _go(p)
        p.wait(0.1)
        assert p.last().start == "refused" and "Refused: no." in p.last().text
        assert not p.core.light.requested and not p.board.in_use
        del p.rig.link.replies[line]
        n = p.sent().count("ready 300")
        p.wait(5.0)
        assert p.sent().count("ready 300") == n  # nothing is kept for later


def test_no_light_in_the_limit(p: PictureRig, monkeypatch: pytest.MonkeyPatch) -> None:
    """A light that stays "waiting": the core ends the start and the arm."""
    monkeypatch.setattr(watch_light, "DARK_S", 1000.0)
    _go(p)
    p.wait(board_capture.LIGHT_WAIT_S - 0.5)
    assert p.last().start == "waiting" and "stop" not in p.new()
    p.wait(1.0)
    p.rig.run_jobs()
    assert p.last().start == "refused" and "20 s" in p.last().text
    assert p.new()[-1] == "stop" and not p.core.light.requested
    _lit(p)
    assert p.board.phase == "off"


def _trigger_mode(p: PictureRig) -> None:
    p.core.session_camera_modes["b"] = "trigger"


def _no_camera(p: PictureRig) -> None:
    p.core.handle(CameraEvent("a", "disconnected", 5, "Camera A.", {}))


def _bench(p: PictureRig) -> None:
    p.core.handle(cmd.BenchArm(60, confirmed=True))
    p.rig.run_jobs()


REFUSALS: list[tuple[Any, dict[str, Any], str]] = [
    (None, {"resume": True}, "no pictures to continue"),
    (None, {"pose_s": 0.1}, "The time for each pose"),
    (_trigger_mode, {}, "stream mode"),
    (_no_camera, {}, "Camera A is not connected"),
    (_fault, {}, "Close the fault window first"),
    (_disk, {}, "Make free space"),
    (_bench, {}, "bench arm"),
]


@pytest.mark.parametrize(("cause", "fields", "text"), REFUSALS)
def test_a_refusal_before_the_arm(
    p: PictureRig, cause: Any, fields: dict[str, Any], text: str
) -> None:
    if cause is not None:
        cause(p)
    p.rig.run_jobs()
    _go(p, **fields)
    p.wait(3.0)
    assert "ready 300" not in p.sent() and p.last().start == "refused" and text in p.last().text
    assert not p.core.light.requested and not p.board.in_use
    p.board._emit()
    assert p.last().start is None  # only the one event tells it


def test_old_firmware(tmp_path: Path) -> None:
    p = PictureRig(tmp_path)  # noqa: F811
    p.core.hello = dataclasses.replace(p.core.hello, proto=5)
    _go(p)
    assert "ready 300" not in p.sent() and "0.8.0" in p.last().text


def test_a_start_that_fails_at_the_light_ends_the_arm(
    p: PictureRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    for error in (OSError("The disk is full."), RuntimeError("a fault of the app")):

        def fail(command: Any, error: Exception = error) -> Any:
            raise error

        monkeypatch.setattr(p.board, "_new_capture", fail)
        n = len(p.sent())
        _go(p)
        _lit(p)
        p.rig.run_jobs()
        assert p.last().start == "refused" and str(error) in p.last().text
        assert p.sent()[n:].count("stop") == 1 and not p.core.light.requested
        p.disarm()
        p.wait(2.0)


def test_other_commands_do_not_arm(p: PictureRig) -> None:
    """Only the command, at its time: not a start, and not a step that comes after a refusal."""
    p.core.handle(pictures_now(resume=True))
    for c in (cmd.StartBoardCapture(), FOCUS, cmd.UserActivity(), NO_FOCUS, STATE):
        p.core.handle(c)
        p.rig.run_jobs()
        p.wait(1.0)
    assert not [c for c in p.sent() if is_arm_command(c)]


def test_the_arm_has_the_rules_of_a_step(p: PictureRig) -> None:
    """A key does not extend it."""
    _go(p)
    _lit(p)
    n = p.sent().count("ready 300")
    p.core.handle(cmd.UserActivity())
    p.rig.run_jobs()
    assert p.sent().count("ready 300") == n == 1
    assert not [c for c in p.sent() if c.startswith("ready extend")]
    assert p.rig.of(out.ArmState)[-1].step == "calibration"
