"""Issue #614: ``ArmForCalibration`` arms the strobe for a calibration step, always with the closed
ball gate (core/watch_light.py, "The arm of a step"). The rigs of the setup light, of the tee
watcher and of the camera calibration (a fake link, manual job runners).
``test_calibration_arms_sim.py`` has the tests with the simulated controller."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, S, make_hello, reply
from test_board_capture import BoardRig, Images, pictures  # noqa: F401
from test_calibration_calframes import CALFRAMES, CalRig
from test_core_safety import is_arm_command
from test_watch_light import LightRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import watch_light
from flopshot.core.jobs import JobDone
from flopshot.link.client import ControllerRestart, LinkDisconnected, RequestTimeout
from flopshot.link.protocol import dumps_record
from flopshot.ui.hit_state import CALIBRATION_ARM_TEXT, HitInputs, hit_state

CAMERA = cmd.ArmForCalibration("calibration")
SESSION = cmd.ArmForCalibration("session_calibration")
FOCUS = cmd.SetFocusStep(True)
STATE = cmd.SetSessionCalibrationState(True)
STEPS = pytest.mark.parametrize(("start", "arm"), [(FOCUS, CAMERA), (STATE, SESSION)])
SETS = [
    "set watch_flash_div 2",
    "set watch_hz 19",
    "set watch_flash_width_us 40",
    "set ball_gate 1",
    "set ball_hold_s 120",
]


class StepRig(LightRig):
    """Stream mode, firmware with the calibration frames, no tee zone, the tee watcher off."""

    def __init__(self, tmp_path: Path, mode: str = "stream", proto: int = 9) -> None:
        super().__init__(tmp_path, mode, proto)
        self.tick(1.2)
        self.n = len(self.sent())

    def new(self) -> list[str]:
        """The commands after the start of the rig that change or arm something."""
        return self.since(self.n)

    def on(self) -> None:
        """The records of the controller after the arm: the gate is closed, the flashes run."""
        self.state(gate="closed", watch=True)
        self.watch_start(self.rig.clock.now_ns() / S + 0.05)
        self.rig.run_jobs()

    @property
    def armed(self) -> out.ArmState:
        return self.rig.of(out.ArmState)[-1]

    def wait(self, seconds: float) -> None:
        self.tick(self.rig.clock.now_ns() / S + seconds)


@pytest.fixture
def t(tmp_path: Path) -> StepRig:
    return StepRig(tmp_path)


# ====================================================================== the arm


@STEPS
def test_the_command_arms_with_the_closed_gate(t: StepRig, start: Any, arm: Any) -> None:
    t.do(start)
    t.wait(3.0)
    assert t.new() == [] and not t.armed.armed  # the start of the step does not arm
    t.do(arm)
    assert t.new() == [*SETS, "ready 300"]
    # Not "on" and no "no shot" before the controller tells the closed gate.
    assert t.light.state == "waiting" and t.light.text == watch_light.GATE_WAIT
    assert t.armed.step is None and "can still start a shot" in t.armed.text
    t.on()
    assert t.armed.step == arm.step and "no shot" in t.armed.text
    assert t.light.state == "on" and t.light.users == (arm.step,)
    assert t.core.tee_may_open() != ""
    t.core.arm.ball_present()  # its last check refuses it
    t.rig.run_jobs()
    t.do(cmd.ManualTrigger())
    assert t.new() == [*SETS, "ready 300"]


def test_the_settings_are_those_of_the_other_arms(tmp_path: Path) -> None:
    """The same ``set`` lines as an arm for the light with R, and as an arm of the tee watcher."""
    light, tee, step = (StepRig(tmp_path / n) for n in ("light", "tee", "step"))
    light.do(FOCUS, cmd.SetWatchLight("calibration", True), cmd.Ready())
    step.do(FOCUS, CAMERA)
    tee.enable()
    tee.do(cmd.Ready())
    assert light.new() == tee.new() == step.new() == [*SETS, "ready 300"]
    assert light.armed.step is None and tee.armed.step is None


def test_the_arm_time_is_the_setting_of_the_app(t: StepRig) -> None:
    assert [f.name for f in dataclasses.fields(cmd.ArmForCalibration)] == ["step"]
    t.do(cmd.SetArmTime(60), FOCUS, CAMERA)
    assert t.arms() == ["ready 60"]


def test_a_second_command_sends_nothing(t: StepRig) -> None:
    """Also before the first one went. A loop of commands does not keep the strobe on."""
    t.core.handle(FOCUS)
    for _ in range(3):
        t.core.handle(CAMERA)
    t.rig.run_jobs()
    t.on()
    end = t.armed.arm_end_ns
    for _ in range(20):
        t.do(CAMERA)
        t.watch_frames(0.2)
    assert t.arms() == ["ready 300"] and t.armed.arm_end_ns == end and t.light.state == "on"
    t.do(cmd.Ready())  # the user can extend it, as each other arm
    assert t.arms() == ["ready 300"] * 2 and t.armed.step == "calibration"


def test_a_second_command_after_the_state_record_and_before_the_ack(t: StepRig) -> None:
    t.core.handle(FOCUS)
    t.core.handle(CAMERA)
    results = t.rig.arm_jobs.run()
    rec = {"t": "state", "state": "ready", "mode": "normal", "seconds": 300}
    t.rig.feed([dumps_record({**rec, "gate": "closed", "watch": True})])
    t.core.handle(CAMERA)
    for done in results:
        t.core.handle(done)
    t.rig.run_jobs()
    assert t.new() == [*SETS, "ready 300"] and t.armed.step == "calibration"


# ====================================================================== who can send it


def test_only_for_an_active_step(t: StepRig) -> None:
    t.do(CAMERA, SESSION, cmd.SetPreview(True), CAMERA, cmd.SetPreview(False))
    t.do(cmd.ArmForCalibration("preview"))  # type: ignore[arg-type]
    t.do(cmd.SetWatchLight("session_calibration", True))  # type: ignore[arg-type]
    assert t.arms() == [] and not t.core.light.requested and len(t.refused) == 3
    assert "Start the step. Then push the button" in t.refused[0]
    # Not for later: the step starts after the command.
    t.do(FOCUS, STATE)
    t.wait(5.0)
    assert t.arms() == []
    t.do(cmd.SetFocusStep(False), CAMERA)  # the other step does not count
    assert t.arms() == []
    t.do(cmd.SetSessionCalibrationState(False))
    assert t.reason() == ""


def test_other_commands_do_not_arm(t: StepRig) -> None:
    others = [
        FOCUS,
        cmd.StartBoardCapture(),
        cmd.StartBoardCapture(resume=True),
        cmd.EndBoardCapture(),
        cmd.SetFocusStep(False),
        STATE,
        cmd.RunSessionCalibration(),
        cmd.SetWatchLight("calibration", True),
        cmd.SetPreview(True),
        cmd.SetPreview(False),
        cmd.UserActivity(),
    ]
    for c in others:
        t.do(c)
        t.wait(0.5)
    assert t.arms() == []


# ====================================================================== the refusals


def _fault(t: StepRig) -> None:
    t.rig.feed([dumps_record({"t": "fault", "text": "FAULT"})])


def _disk(t: StepRig) -> None:
    t.rig.free_gb = 1.0
    t.core.check_disk()


def _no_link(t: StepRig) -> None:
    t.do(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "x"))


def _preview(t: StepRig) -> None:
    t.do(cmd.SetPreview(True))


def _released(t: StepRig) -> None:
    t.core.link_released = True


def _stream_problem(t: StepRig) -> None:
    t.core.stream_problem = "The stream mode has a problem."  # type: ignore[misc]


def _ending(t: StepRig) -> None:
    t.core.arm.ended = True


def _modes(t: StepRig) -> None:
    t.core.session_camera_modes["b"] = "trigger"


READY_REFUSALS: list[tuple[Callable[[StepRig], None], str]] = [
    (_fault, "Close the fault window first."),
    (_disk, "Make free space on the disk."),
    (_no_link, "Examine the USB cable"),
    (_preview, "Close the setup preview."),
    (_released, "Wait for the end of the firmware update."),
    (_ending, "Start a session."),
]


@STEPS
@pytest.mark.parametrize(
    ("cause", "action"), READY_REFUSALS, ids=lambda v: getattr(v, "__name__", "")
)
def test_refused_as_ready(
    t: StepRig, start: Any, arm: Any, cause: Callable[[StepRig], None], action: str
) -> None:
    t.do(start)
    cause(t)
    t.rig.run_jobs()
    if cause is _released or cause is _ending:
        assert t.reason() != ""
    t.do(arm)
    assert t.arms() == [] and action in t.refused[-1] and "again." in t.refused[-1]
    assert not t.core.light.requested and not t.armed.can_arm
    t.wait(5.0)
    assert t.arms() == []


def test_each_reason_of_ready_refuses_it(t: StepRig, monkeypatch: pytest.MonkeyPatch) -> None:
    """The two use the same function (``block_reason``), also for the camera problem."""
    monkeypatch.setattr(
        type(t.core), "stream_problem", "The cameras have a problem.", raising=False
    )
    t.do(FOCUS, CAMERA)
    assert t.arms() == [] and "The cameras have a problem." in t.refused[-1]


@STEPS
def test_cameras_in_different_modes_or_in_trigger_mode(
    tmp_path: Path, start: Any, arm: Any
) -> None:
    t = StepRig(tmp_path / "mixed")
    _modes(t)
    t.do(start, arm)
    assert t.arms() == [] and watch_light.MIXED_MODES in t.refused[-1]
    t = StepRig(tmp_path / "trigger", mode="trigger")
    t.do(start, arm)
    if arm is CAMERA:
        assert t.arms() == ["ready 300"]  # the focus step does not need the stream mode
    else:
        assert t.arms() == [] and watch_light.STEP_STREAM in t.refused[-1]


@pytest.mark.parametrize("proto", [2, 5])
def test_old_firmware(tmp_path: Path, proto: int) -> None:
    t = StepRig(tmp_path, proto=proto)
    t.do(FOCUS, CAMERA)
    assert t.arms() == ([] if proto == 2 else ["ready 300"])
    if proto == 2:
        assert "firmware" in t.refused[-1]
    t = StepRig(tmp_path / "session", proto=proto)
    t.do(STATE, SESSION)
    assert t.arms() == [] and "firmware" in t.refused[-1]


@STEPS
def test_the_controller_refuses_or_does_not_confirm_the_gate(
    tmp_path: Path, start: Any, arm: Any
) -> None:
    for k, answer in enumerate(
        (reply("set", ok=False, text="Refused: no."), RequestTimeout("no ack"))
    ):
        t = StepRig(tmp_path / str(k))
        t.rig.link.replies["set ball_gate 1"] = answer
        t.do(start, arm)
        t.wait(3.0)
        assert t.arms() == [] and not t.core.light.requested and t.light.state == "off"
        assert "does not arm the strobe" in t.light.text and "button" in t.light.text
        assert not t.armed.can_arm  # the step asked and has no light: R does not arm
        del t.rig.link.replies["set ball_gate 1"]
        t.do(arm)
        assert t.arms() == ["ready 300"]


def test_the_controller_refuses_the_arm(t: StepRig) -> None:
    t.rig.link.replies["ready 300"] = reply("ready", ok=False, text="Refused: The bank is low.")
    t.do(FOCUS, CAMERA)
    assert "The bank is low." in t.light.text and t.light.state == "off"
    assert not t.armed.armed and t.armed.step is None
    t.wait(5.0)
    assert t.arms() == ["ready 300"]


def test_no_answer_to_the_arm_command(t: StepRig) -> None:
    """Possibly armed: the state tells it, and without light the app stops it after 4 s."""
    t.rig.link.replies["ready 300"] = RequestTimeout("no ack")
    t.do(FOCUS, CAMERA)
    assert t.armed.armed and t.armed.unconfirmed and t.armed.step is None
    for _ in range(50):
        t.wait(0.1)
    assert t.new().count("stop") == 1 and t.light.state == "off" and len(t.arms()) == 1


# ====================================================================== the user's Stop


def test_stop_wins_in_the_two_sequences(tmp_path: Path) -> None:
    for k, sequence in enumerate(((CAMERA, cmd.Stop()), (cmd.Stop(), CAMERA))):
        t = StepRig(tmp_path / str(k))
        t.do(FOCUS)
        for c in sequence:
            t.core.handle(c)
        t.rig.run_jobs()
        t.wait(0.5)
        assert t.arms() == [] and not t.core.light.requested, k
        t.wait(1.0)
        t.do(CAMERA)
        assert t.arms() == ["ready 300"]


def test_stop_between_the_settings_and_the_arm_command(t: StepRig) -> None:
    answer = t.rig.link.request

    def request(command: str, *args: Any, **kw: Any) -> Any:
        result = answer(command, *args, **kw)
        if command == "set ball_hold_s 120":
            t.core.handle(cmd.Stop())
        return result

    t.do(FOCUS)
    t.rig.link.request = request  # type: ignore[method-assign]
    t.do(CAMERA)
    t.wait(3.0)
    assert t.arms() == [] and "stop" in t.new() and not t.armed.armed


def test_stop_while_the_arm_command_waits_for_its_answer(t: StepRig) -> None:
    """The stop goes, and again after the arm command that crossed it."""
    t.core.handle(FOCUS)
    t.core.handle(CAMERA)
    results = t.rig.arm_jobs.run()
    t.core.handle(cmd.Stop())
    for done in results:
        t.core.handle(done)
    t.rig.run_jobs()
    assert t.new()[-1] == "stop" and not t.armed.armed and not t.core.light.requested


def test_no_arm_until_the_stop_is_confirmed(t: StepRig) -> None:
    t.do(FOCUS, CAMERA)
    t.on()
    t.rig.link.replies["stop"] = RequestTimeout("no ack")
    t.do(cmd.Stop())
    t.wait(2.0)
    t.do(CAMERA)
    assert t.arms() == ["ready 300"] and "You pushed Stop." in t.refused[-1]
    assert t.light.possibly_on
    t.idle()
    t.do(CAMERA)
    assert t.arms() == ["ready 300"] * 2


# ====================================================================== the end


def _restart(t: StepRig) -> None:
    t.do(ControllerRestart(t.rig.clock.now_ns(), BOOT, 9, make_hello(9, "0.13.0", 9), 1))


def _time_limit(t: StepRig) -> None:
    rec = {"t": "state", "state": "idle", "reason": "time limit", "fault": False}
    t.rig.feed([dumps_record(rec)])


def _focus_error(t: StepRig) -> None:
    done = JobDone("board_focus", error=RuntimeError("x"), data={"number": t.core.board._focus_no})
    t.core.handle(done)


def _error(t: StepRig) -> None:
    t.core.light._seen_ns = None  # type: ignore[assignment]
    t.wait(0.1)


ENDS: list[tuple[Callable[[StepRig], None], bool]] = [
    (lambda t: t.do(cmd.SetFocusStep(False)), True),
    (lambda t: t.do(cmd.Stop()), True),
    (_time_limit, False),
    (_fault, True),
    (_disk, True),
    (_no_link, True),  # the fake link takes it
    (_restart, False),
    (_focus_error, True),
    (_error, True),
    (lambda t: t.do(cmd.SetPreview(True)), True),
    (lambda t: t.do(cmd.EndSession()), True),
]
END_IDS = ["step", "Stop", "time", "fault", "disk", "link", "restart", "worker", "error"]


@pytest.mark.parametrize(("end", "stops"), ENDS, ids=[*END_IDS, "preview", "session"])
def test_the_end_of_the_arm(t: StepRig, end: Callable[[StepRig], None], stops: bool) -> None:
    t.do(FOCUS, CAMERA)
    t.on()
    n = len(t.sent())
    end(t)
    t.rig.run_jobs()
    assert not t.core.light.requested and t.light.state == "off" and t.armed.step is None
    assert ("stop" in t.sent()[n:]) is stops
    if not t.core.ended:
        for _ in range(20):
            t.wait(0.5)
    assert t.arms() == ["ready 300"]  # nothing arms again by itself


def test_the_stop_goes_when_the_link_is_back(t: StepRig) -> None:
    t.do(FOCUS, CAMERA)
    t.on()
    t.rig.link.replies["stop"] = RequestTimeout("no link")
    _no_link(t)
    assert t.light.possibly_on and t.armed.armed
    del t.rig.link.replies["stop"]
    n = len(t.sent())
    t.rig.ready(proto=9)
    t.rig.run_jobs()
    assert "stop" in t.sent()[n:] and t.arms() == ["ready 300"] and not t.light.possibly_on


def test_after_the_end_the_step_must_ask_again(t: StepRig) -> None:
    """R does not arm for a step that has no light. The command arms again."""
    t.do(FOCUS, CAMERA)
    t.on()
    _time_limit(t)
    t.do(cmd.Ready())
    assert t.arms() == ["ready 300"] and "Ask for the light there again" in t.armed.reason
    t.do(CAMERA)
    assert t.arms() == ["ready 300"] * 2


def test_another_step_does_not_get_the_arm(t: StepRig) -> None:
    """The session calibration starts, and the focus step ends: its arm ends too."""
    t.do(FOCUS, CAMERA)
    t.on()
    t.do(STATE, cmd.SetFocusStep(False))
    assert t.new()[-1] == "stop" and not t.core.light.requested


def test_the_last_step_that_asked_has_the_arm(t: StepRig) -> None:
    t.do(FOCUS, CAMERA, STATE)
    t.on()
    t.do(SESSION)
    assert t.arms() == ["ready 300"] and t.armed.step == "session_calibration"
    t.do(cmd.SetFocusStep(False))
    assert "stop" not in t.new() and t.armed.step == "session_calibration"
    t.do(cmd.SetSessionCalibrationState(False))
    assert t.new()[-1] == "stop"


# ====================================================================== an arm that is on


def test_an_arm_of_the_tee_watcher_goes_on(t: StepRig) -> None:
    t.enable()
    t.arm()
    t.state(gate="open", watch=False)
    n = len(t.sent())
    text = "User extension: the strobe stays armed for 300 s from now."
    t.rig.link.replies["ready extend 300"] = reply("ready", text=text)
    t.do(FOCUS)
    t.do(cmd.UserActivity())  # a window can send it before each button
    t.core.handle(cmd.UserActivity())
    t.core.handle(CAMERA)
    assert t.light.state == "waiting" and not t.refused
    assert t.light.text == watch_light.GATE_TEXT
    t.rig.run_jobs()
    assert "ball absent" in t.since(n) and t.light.state == "waiting"
    t.on()
    assert t.light.state == "on" and t.armed.step is None  # the user started this arm
    t.do(cmd.SetFocusStep(False))
    assert t.armed.armed and t.core.tee.active and not t.core.light.requested
    assert "stop" not in t.since(n) and "ready 300" not in t.since(n)


@STEPS
def test_a_still_ball_does_not_open_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, start: Any, arm: Any
) -> None:
    """An arm of the tee watcher with a still ball in the zone: 'ball present' only after the step.
    The watch frames of the rig are those of the trigger mode; only the command sees the stream
    mode."""
    t = LightRig(tmp_path, proto=9)
    t.enable()
    t.lit(0.8)
    n = len(t.sent())
    with monkeypatch.context() as m:
        m.setattr(t.core, "session_camera_modes", {"a": "stream", "b": "stream"})
        t.do(start, arm)
    t.watch_frames(4.0)
    assert t.light.state == "on" and "ball present" not in t.since(n)
    assert not t.core.arm.ball_present() or not t.rig.run_jobs()
    assert "ball present" not in t.since(n) and t.core.arm.armed
    t.do(dataclasses.replace(start, active=False))
    t.watch_frames(3.0)
    assert t.since(n)[-1] == "ball present" and "stop" not in t.since(n)


@STEPS
def test_an_arm_without_a_gate_never_goes_on(t: StepRig, start: Any, arm: Any) -> None:
    """It gets a stop first. The settings and the new arm come after it."""
    t.arm()
    n = len(t.sent())
    t.core.handle(start)
    t.core.handle(arm)
    assert t.light.text == watch_light.STEP_OLD_ARM and t.light.state == "waiting"
    assert t.armed.step is None and "calibration" not in t.armed.text
    t.rig.run_jobs()
    t.on()
    assert t.since(n) == ["stop", *SETS, "ready 300"] and t.armed.step == arm.step


@STEPS
def test_the_stop_of_an_arm_without_a_gate_fails(t: StepRig, start: Any, arm: Any) -> None:
    t.arm()
    n = len(t.sent())
    t.rig.link.replies["stop"] = RequestTimeout("no ack")
    for name in SETS:
        t.rig.link.replies[name] = reply("set", ok=False, text="Refused: armed.")
    t.do(start, arm)
    t.wait(2.0)
    assert "ready 300" not in t.since(n) and t.core.arm.stop_pending
    assert t.armed.armed and t.armed.step is None and not t.core.light.requested


@STEPS
def test_a_bench_arm_gets_a_stop(t: StepRig, start: Any, arm: Any) -> None:
    t.do(start, cmd.BenchArm(60, confirmed=True), arm)
    assert t.new() == ["ready bench 60", "stop"] and watch_light.STEP_BENCH in t.refused[-1]
    t.idle()
    t.do(arm)
    t.on()
    assert t.new()[-1] == "ready 300" and t.armed.step == arm.step


def test_a_ready_on_its_way_without_a_gate(t: StepRig) -> None:
    t.core.handle(cmd.Ready())
    results = t.rig.arm_jobs.run()  # on the wire, no answer in the core yet
    t.core.handle(STATE)
    t.core.handle(SESSION)
    assert "on its way" in t.refused[-1]
    for done in results:
        t.core.handle(done)
    t.rig.run_jobs()
    assert t.new()[-1] == "stop" and not t.armed.armed


def test_an_arm_with_a_gate_and_no_flashes(t: StepRig) -> None:
    """The tee watcher without watch flashes: the arm of the step takes its place."""
    t.enable(lit=False)
    t.arm()
    n = len(t.sent())
    t.do(FOCUS, CAMERA)
    t.on()
    sent = t.since(n)
    assert sent[0] == "stop" and sent[-1] == "ready 300" and t.armed.step == "calibration"


# ====================================================================== the pictures


class PictureRig(BoardRig):
    """No tee zone, the strobe not armed."""

    def __init__(self, tmp_path: Path, tee: bool = False) -> None:
        super().__init__(tmp_path, arm=False)
        if not tee:
            self.core.handle(cmd.SetTeeWatch(False, self.core.tee.config))
            self.rig.run_jobs()
        self.wait(1.0)
        self.n = len(self.sent())

    def light(self) -> None:
        self.core.handle(CAMERA)
        self.rig.run_jobs()
        self.state(gate="closed", watch=True)
        self.watch_start(self.now + 0.01)

    def new(self) -> list[str]:
        no = ("get", "dump", "trig", "clock")
        return [c for c in self.sent()[self.n :] if c.split()[0] not in no]


def test_the_pictures_of_the_board_without_a_tee_zone(
    tmp_path: Path,
    pictures: list[Images],  # noqa: F811
) -> None:
    t = PictureRig(tmp_path)
    t.core.handle(FOCUS)
    t.light()
    t.begin()
    assert t.pose(pictures[0]).pictures == 1 and t.core.light.has("calibration")
    # A pause ends the arm of the step. Continue: the command, then the pictures.
    t.board._pause("no picture from 5 poses.")
    t.rig.run_jobs()
    assert "stop" in t.new() and not t.core.light.requested
    t.disarm()
    t.wait(0.5)
    t.begin(resume=True)
    assert t.board.phase == "paused"  # not armed
    t.light()
    t.begin(resume=True)
    assert t.pose(pictures[1]).pictures == 2
    t.core.handle(cmd.EndBoardCapture(False))
    t.rig.run_jobs()
    t.disarm()
    t.wait(1.0)
    burst = ["set cal_flash_count 4", "set cal_flash_period_us 450"]
    shots = ["calframes 1", "calframes 1", "stop"]
    sent = t.new()
    first = [*SETS, "ready 300", *burst, *shots]
    assert sent[: len(first)] == first
    assert [c for c in sent if is_arm_command(c)] == ["ready 300", *["calframes 1"] * 2] * 2
    assert sent.count("stop") == 2


def test_a_start_with_an_error_ends_the_arm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = PictureRig(tmp_path)
    t.core.handle(FOCUS)
    t.light()

    def fail(*args: Any) -> None:
        raise RuntimeError("no folder")

    monkeypatch.setattr(t.board, "_new_capture", fail)
    t.begin(trigger="still")
    t.rig.run_jobs()
    event = t.last()
    assert (event.phase, event.start) == ("off", "refused") and "no folder" in event.text
    assert "stop" in t.new() and not t.core.light.requested


def test_a_pause_in_an_arm_of_the_tee_watcher(tmp_path: Path) -> None:
    t = PictureRig(tmp_path, tee=True)
    t.arm()
    t.begin()
    n = len(t.sent())
    t.board._pause("x")
    t.rig.run_jobs()
    assert "stop" not in t.sent()[n:] and t.core.arm.armed


def test_the_calculation_ends_the_arm(tmp_path: Path, pictures: list[Images]) -> None:  # noqa: F811
    t = PictureRig(tmp_path)
    t.core.handle(FOCUS)
    t.light()
    t.begin()
    t.pose(pictures[0])
    n = len(t.sent())
    t.core._calibration_jobs.submit = lambda *a, **k: None  # type: ignore[method-assign]
    t.core.handle(cmd.EndBoardCapture(True))
    t.rig.run_jobs()
    assert t.board.phase == "calculating" and "stop" in t.sent()[n:]
    t.disarm()
    t.core.handle(CAMERA)
    t.rig.run_jobs()
    assert not t.core.arm.armed and "ready 300" not in t.sent()[n:]


# ====================================================================== the session calibration


def _session_rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CalRig:
    t = CalRig(tmp_path, monkeypatch, arm=False)
    t.core.handle(cmd.SetTeeWatch(False, t.core.tee.config))
    t.rig.run_jobs()
    t.wait(1.0)
    t.core.handle(STATE)
    t.core.handle(SESSION)
    t.rig.run_jobs()
    t.state(gate="closed", watch=True)
    return t


def test_the_session_calibration_without_a_tee_zone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = _session_rig(tmp_path, monkeypatch)
    t.run()
    assert t.sent()[-1] == CALFRAMES and t.core.light.has("session_calibration")
    t.frames(t.start())
    n = len(t.sent())
    t.end()
    t.wait(0.1)
    assert len(t.solves) == 1 and "stop" in t.sent()[n:]  # it needs no more light
    assert t.cal.session_cal_active and not t.core.light.requested
    t.record("state", state="idle", mode=None, reason="stop command", fault=False)
    t.wait(2.0)
    t.core.handle(SESSION)  # the step ended
    t.rig.run_jobs()
    assert t.sent().count("ready 300") == 1


def test_a_session_calibration_that_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = _session_rig(tmp_path, monkeypatch)
    t.rig.link.replies[CALFRAMES] = reply("calframes", ok=False, text="Refused: no.")
    t.run()
    assert t.sent()[-1] == "stop" and not t.core.light.requested


def test_the_step_of_another_run_of_the_app_does_not_count(t: StepRig) -> None:
    t.core.calibration.session_cal_active = True  # as from session.json
    t.do(SESSION)
    assert t.arms() == [] and t.refused


def test_no_board_pictures_in_the_light_of_the_session_calibration(tmp_path: Path) -> None:
    t = PictureRig(tmp_path)
    t.core.handle(STATE)
    t.core.handle(SESSION)
    t.rig.run_jobs()
    t.state(gate="closed", watch=True)
    t.begin()
    t.until("paused")
    assert not [c for c in t.sent() if c.startswith("calframes")]


# ====================================================================== the main window


def test_the_banner_never_tells_that_a_trigger_starts_a_shot(t: StepRig) -> None:
    def banner() -> Any:
        now = t.rig.clock.now_ns()
        link = out.LinkStatus(now, True, True, "connected")
        tee = (t.rig.of(out.TeeEvent) or [None])[-1]
        return hit_state(HitInputs(now, "running", link, arm=t.armed, tee=tee))

    t.do(FOCUS, CAMERA)
    t.on()
    assert banner().action == CALIBRATION_ARM_TEXT and banner().word == "NOT READY"
    t.do(cmd.SetFocusStep(False))
    t.idle()
    assert CALIBRATION_ARM_TEXT not in banner().text
