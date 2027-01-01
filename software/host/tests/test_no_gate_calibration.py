"""Issue #605: no arm without a ball gate while the focus step or the pictures of the board are
active (``BoardCaptureManager.holds_gate``): a trigger would start a shot while a person is at the
unit. An arm with the ball gate and an arm for the setup light operate as before.

The rigs of the setup light, of the tee watcher and of the camera calibration (a fake link, manual
job runners); the last tests use the simulated controller and the core with its threads.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from core_rig import reply
from integration_rig import start_app
from tee_fake import FakeTeeWatcher
from test_board_capture import BoardRig, Images, pictures  # noqa: F401
from test_calibration_calframes import CALFRAMES, CalRig
from test_core_arm_sim import push_ready
from test_tee_core import TeeRig, _armed_and_watching
from test_tee_gate_proof import _now_s, _opened
from test_tee_integration import _config, _sent, _wait
from test_tee_start_lost_stop import _session
from test_watch_light import LightRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.board_capture import BoardCaptureManager
from flopshot.core.tee_fw import OLD_FIRMWARE
from flopshot.core.watch_light import NO_GATE, NO_GATE_STOP, NOT_KNOWN, WatchLight
from flopshot.link.client import LinkDisconnected, RequestTimeout
from flopshot.runner.simulate import SimSetup

OFF = NO_GATE.format(why="The tee watcher is off.")
PHASES = [
    "focus",
    "start",
    "still",
    "picture",
    "move",
    "wait",
    "paused",
    "calculating",
    "done",
    "failed",
]


def _enter(t: TeeRig, phase: str) -> None:
    """The step or the phase, as the core has it after its input."""
    if phase == "focus":
        t.core.handle(cmd.SetFocusStep(True))
        return
    board = t.core.board
    board._arm_seen = board._arm_state()
    board._set(phase, "")  # type: ignore[arg-type]
    t.core.light.poll()  # as after each input of the core


def _leave(t: TeeRig, phase: str) -> None:
    if phase == "focus":
        t.core.handle(cmd.SetFocusStep(False))
    else:
        t.core.board._set("off", "")
        t.core.light.poll()
    t.rig.run_jobs()


def _no_cycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """The phases stay: the steps of the cycle do not run."""
    monkeypatch.setattr(BoardCaptureManager, "_cycle_step", lambda *a: None)


def _state(t: TeeRig) -> out.ArmState:
    return t.rig.of(out.ArmState)[-1]


def _stop_messages(t: TeeRig) -> list[str]:
    return [m.text for m in t.rig.of(out.Message) if m.text.startswith(NO_GATE_STOP)]


# ====================================================================== Ready is refused


@pytest.mark.parametrize("phase", PHASES)
def test_ready_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str) -> None:
    _no_cycle(monkeypatch)
    t = LightRig(tmp_path)
    _enter(t, phase)
    assert t.core.board.holds_gate
    assert not _state(t).can_arm and _state(t).reason == OFF
    n = len(t.sent())
    t.do(cmd.Ready(), cmd.UserActivity())
    t.tick(5.0)
    assert t.arms() == [] and "stop" not in t.sent()[n:]
    assert [m.text for m in t.rig.of(out.Message) if OFF in m.text]
    _leave(t, phase)
    assert _state(t).can_arm and _state(t).reason == ""
    t.do(cmd.Ready())
    assert t.arms() == ["ready 300"] and t.rig.link.settings["ball_gate"] == 0


def test_the_reason_goes_when_the_tee_watcher_is_on(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.do(cmd.SetFocusStep(True))
    assert _state(t).reason == OFF
    t.do(cmd.SetTeeWatch(True, type(t.core.tee.config)()))
    zone = "No tee zone: set a zone on the page Tee zones."
    assert _state(t).reason == NO_GATE.format(why=zone)
    t.enable()
    assert _state(t).can_arm and _state(t).reason == ""
    t.do(cmd.Ready())
    assert t.arms() == ["ready 300"] and t.rig.link.settings["ball_gate"] == 1


def test_a_detector_that_is_not_there(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.enable()
    t.core.tee.unavailable = "Tee watcher not available"
    t.do(cmd.SetFocusStep(True), cmd.Ready())
    assert (
        t.arms() == [] and "(Tee watcher not available. Without the ball gate" in _state(t).reason
    )


def test_the_controller_refuses_the_gate(tmp_path: Path) -> None:
    """Without the step, the arm goes without the tee watcher, as before."""
    for step in (True, False):
        t = LightRig(tmp_path / str(step))
        t.enable()
        t.tick(1.1)
        t.rig.link.replies["set ball_gate 1"] = reply("set", ok=False, text="Refused: no.")
        t.do(cmd.SetFocusStep(step))
        assert t.reason() == ""
        t.do(cmd.Ready())
        assert t.arms() == ([] if step else ["ready 300"])
        if step:
            assert "Without the ball gate" in _state(t).text and "Refused: no." in _state(t).text


def test_a_step_that_starts_during_the_arm_job(tmp_path: Path) -> None:
    """The arm command is in the queue: it does not go."""
    t = LightRig(tmp_path)
    t.core.handle(cmd.Ready())
    t.core.handle(cmd.SetFocusStep(True))
    t.rig.run_jobs()
    assert t.arms() == [] and not t.core.arm.armed
    # Between the settings and the last check: the check of the settings finds it.
    assert t.core.tee.arm_refusal(None).startswith("End the camera calibration or set a tee zone.")


def test_a_doubt_gives_no_arm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fails(self: object) -> str:
        raise RuntimeError("x")

    t = LightRig(tmp_path)
    t.enable()
    t.do(cmd.SetFocusStep(True))
    monkeypatch.setattr(type(t.core.tee), "session_reason", fails)
    assert t.reason() == NOT_KNOWN


@pytest.mark.parametrize("tee_on", [False, True])
def test_firmware_without_a_ball_gate(tmp_path: Path, tee_on: bool) -> None:
    """A tee zone does not help: the only action is to end the camera calibration."""
    t = TeeRig(tmp_path, proto=2)
    if tee_on:
        t.enable()
    t.core.handle(cmd.SetFocusStep(True))
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    reason = _state(t).reason
    assert (
        reason.startswith("End the camera calibration. Then push R. (") and OLD_FIRMWARE in reason
    )
    assert "tee zone" not in reason and "tee watcher must" not in reason
    assert not [c for c in t.sent() if c.startswith("ready")]


def test_ready_in_a_bench_arm_tells_its_own_reason(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.do(cmd.SetFocusStep(True), cmd.BenchArm(60, confirmed=True))
    assert _state(t).state == "bench"
    n = len(t.sent())
    t.do(cmd.Ready())
    assert _state(t).reason == "Bench arm: the firmware does not extend a bench arm."
    assert t.since(n) == [] and not [m for m in t.rig.of(out.Message) if OFF in m.text]
    t.do(cmd.Stop())
    assert not _state(t).armed and _state(t).reason == OFF


@pytest.mark.parametrize("tee_on", [False, True])
def test_an_arm_that_the_app_did_not_start(tmp_path: Path, tee_on: bool) -> None:
    """It possibly has the ball gate. The app does not know it, and it stops the arm."""
    t = LightRig(tmp_path)
    if tee_on:
        t.enable()
        t.tick(1.1)
    t.do(cmd.SetFocusStep(True))
    n = len(t.sent())
    t.state(gate="closed", watch=True)
    assert t.since(n)[:1] == ["stop"]
    texts = [m.text for m in t.rig.of(out.Message) if m.text.startswith("The app stops the strobe")]
    [text] = texts
    assert "the app does not know if this arm has the ball gate" in text
    assert "this arm has no ball gate" not in text and "does not have the settings" not in text
    assert ("Then push R." in text) and (OFF in text) is not tee_on
    assert not any("does not have the settings" in e.reason for e in t.rig.of(out.ArmState))


# ====================================================================== an arm that is on


@pytest.mark.parametrize("phase", PHASES)
def test_an_arm_from_before_the_step_gets_a_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    _no_cycle(monkeypatch)
    t = LightRig(tmp_path)
    t.arm()
    n = len(t.sent())
    t.rig.link.replies["stop"] = reply("stop", ok=False, text="busy")
    _enter(t, phase)
    t.rig.run_jobs()
    for _ in range(30):
        t.tick(_now_s(t) + 0.1)
    sent = [c for c in t.since(n) if not c.startswith("set cal_flash_")]  # those of the pictures
    assert sent == ["stop", "stop"]  # the second one: the rule for a stop that failed
    assert _stop_messages(t) == [f"{NO_GATE_STOP} {OFF}"]
    assert t.core.board.holds_gate and _state(t).state == "stopped"
    del t.rig.link.replies["stop"]
    t.idle()
    assert not _state(t).armed and _state(t).reason == OFF


def test_the_step_starts_all_the_same(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.arm()
    t.do(cmd.SetFocusStep(True))
    assert t.core.board.focus and t.rig.of(out.FocusEvent)[-1].active
    t.do(cmd.SetWatchLight("calibration", True))
    t.lit()
    assert t.light.state == "on" and t.arms() == ["ready 300"] * 2


def test_an_arm_command_on_the_wire_gets_a_stop(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.core.handle(cmd.Ready())
    results = t.rig.arm_jobs.run()
    assert t.arms() == ["ready 300"]
    t.core.handle(cmd.SetFocusStep(True))
    n = len(t.sent())
    for done in results:
        t.core.handle(done)
    t.rig.run_jobs()
    assert t.since(n)[:1] == ["stop"] and not t.core.arm.armed


def test_an_arm_that_nobody_asked_for_gets_a_stop(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.do(cmd.SetFocusStep(True))
    n = len(t.sent())
    t.state(gate=None, watch=False)
    assert t.since(n)[:1] == ["stop"]


def test_the_step_starts_without_a_link(tmp_path: Path) -> None:
    """The controller is possibly armed: ``stop`` goes when the link is back. One message."""
    t = LightRig(tmp_path)
    t.arm()
    t.do(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "x"))
    t.rig.link.replies["stop"] = RequestTimeout("no link")
    t.do(cmd.SetFocusStep(True))
    for _ in range(30):
        t.tick(_now_s(t) + 0.1)
    assert len(_stop_messages(t)) == 1
    del t.rig.link.replies["stop"]
    n = len(t.sent())
    t.rig.ready(proto=3)
    assert "stop" in t.sent()[n:] and t.arms() == ["ready 300"]


def test_an_arm_without_a_gate_does_not_end_the_procedure(tmp_path: Path) -> None:
    """After the result, a new arm of the user releases the ball gate. An arm that gets a ``stop``
    does not: else the next Ready would go."""
    t = LightRig(tmp_path)
    _enter(t, "done")
    t.rig.link.replies["stop"] = reply("stop", ok=False, text="busy")
    t.state(gate=None, watch=False)
    for _ in range(10):
        t.tick(_now_s(t) + 0.1)
    assert t.core.arm.controller == "armed" and t.core.board.holds_gate and t.reason() == OFF


# ====================================================================== an arm with the gate


def test_an_arm_of_the_tee_watcher_operates(tmp_path: Path) -> None:
    """R before and during the step. The gate stays closed with a still ball on the tee."""
    t = _armed_and_watching(tmp_path)
    t.watch_frames(0.3)
    n = len(t.sent())
    t.core.handle(cmd.SetFocusStep(True))
    t.watch_frames(3.0)
    assert t.sent()[n:] == [] and t.core.tee.gate == "closed"
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    assert t.sent()[n:] == ["ready 300"] and not _stop_messages(t)
    t.core.handle(cmd.UserActivity())
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.tick(_now_s(t) + 1.0)
    n = len(t.sent())
    t.arm()
    assert t.sent()[-1] == "ready 300" and t.rig.link.settings["ball_gate"] == 1
    t.watch_start(_now_s(t) + 0.005)
    t.state(gate="closed", watch=True)
    t.watch_frames(3.0)
    assert "stop" not in t.sent()[n:] and "ball present" not in t.sent()[n:]
    assert t.core.tee_may_open()


def test_the_state_record_comes_before_the_answer(tmp_path: Path) -> None:
    """The settings of the arm are known only with the answer of the arm job: no wrong reason."""
    t = LightRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.do(cmd.SetFocusStep(True))
    t.core.handle(cmd.Ready())
    results = t.rig.arm_jobs.run()
    n = len(t.sent())
    t.state(gate="closed", watch=True)
    assert t.core.arm.armed and t.core.arm.arm_jobs_out and t.reason() == ""
    for done in results:
        t.core.handle(done)
    t.rig.run_jobs()
    assert "stop" not in t.since(n) and t.core.tee.active and t.reason() == ""


def test_an_arm_of_the_tee_watcher_and_a_lost_link(tmp_path: Path) -> None:
    """The arm of before the link loss keeps its gate: no ``stop`` of this rule."""
    t = _armed_and_watching(tmp_path)
    t.watch_frames(0.3)
    t.core.handle(cmd.SetFocusStep(True))
    n = len(t.sent())
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "x"))
    t.tick(_now_s(t) + 2.0)
    t.rig.ready(proto=3)
    t.rig.run_jobs()
    t.tick(_now_s(t) + 0.2)
    assert "stop" not in t.sent()[n:] and not _stop_messages(t) and t.core.arm.armed


def test_an_open_gate_closes_and_the_arm_goes_on(tmp_path: Path) -> None:
    t = _opened(tmp_path)
    n = len(t.sent())
    t.core.handle(cmd.SetFocusStep(True))
    t.rig.run_jobs()
    t.tick(_now_s(t) + 1.0)
    assert t.sent()[n:] == ["ball absent"] and t.core.arm.armed


def test_stream_mode_without_watch_flashes_has_the_gate(tmp_path: Path) -> None:
    t = TeeRig(tmp_path, mode="stream")
    t.enable(lit=False)
    t.tick(1.1)
    t.core.handle(cmd.SetFocusStep(True))
    t.arm()
    t.tick(3.0)
    assert t.sent()[-1] == "ready 300" and t.rig.link.settings["ball_gate"] == 1
    assert t.core.arm.armed


def test_the_tee_watcher_goes_off_in_the_step(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.core.handle(cmd.SetFocusStep(True))
    n = len(t.sent())
    t.core.handle(cmd.SetTeeWatch(False, t.core.tee.config))
    t.rig.run_jobs()
    assert [c for c in t.sent()[n:] if c == "stop"] == ["stop"]  # as before
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    assert not [c for c in t.sent()[n:] if c.startswith("ready")] and _state(t).reason == OFF


def test_the_rule_ends_with_an_arm_with_the_gate(tmp_path: Path) -> None:
    """The present design (docs/safety.md, 2.3, point 8): in the result phase, an arm with the ball
    gate ends the procedure, also while its window is still open. After it, the rule does not
    apply any more. Before it, R without a gate is refused."""
    t = LightRig(tmp_path)
    _enter(t, "done")
    t.do(cmd.Ready())
    assert t.arms() == [] and _state(t).reason == OFF and t.core.board.holds_gate
    t.enable()
    t.tick(1.1)
    t.do(cmd.Ready())
    t.tick(1.3)
    assert t.arms() == ["ready 300"] and not t.core.board.holds_gate
    t.do(cmd.SetTeeWatch(False, t.core.tee.config))
    t.tick(1.5)
    assert not t.core.arm.armed and t.core.board.phase == "done"
    t.do(cmd.Ready())
    assert t.arms() == ["ready 300"] * 2 and t.rig.link.settings["ball_gate"] == 0
    t.tick(3.0)
    assert t.core.arm.armed and not _stop_messages(t)


def test_a_stop_that_waits_does_not_end_the_procedure(tmp_path: Path) -> None:
    """The arm with the gate shows after Stop, before the controller confirmed the ``stop``: it is
    not a new arm of the user. The rule goes on."""
    t = LightRig(tmp_path)
    t.enable()
    t.tick(1.1)
    _enter(t, "done")
    t.core.handle(cmd.Ready())
    results = t.rig.arm_jobs.run()
    t.rig.link.replies["stop"] = reply("stop", ok=False, text="busy")
    t.core.handle(cmd.Stop())
    for done in results:
        t.core.handle(done)
    t.rig.run_jobs()
    for _ in range(5):
        t.tick(_now_s(t) + 0.1)
    arm = t.core.arm
    assert arm.controller == "armed" and arm.stop_pending and t.core.tee.arm_has_gate
    assert t.core.board.holds_gate


def test_a_gateless_arm_does_not_wait_for_a_job(tmp_path: Path) -> None:
    """``arm_has_gate``: only a job on its way can bring a gate. Without a job, an arm that has no
    gate has none, also when the next Ready would give one."""
    t = LightRig(tmp_path)
    t.arm()
    t.enable()  # the settings of the next arm: with the gate
    assert not t.core.arm.arm_jobs_out and not t.core.tee.arm_has_gate
    n = len(t.sent())
    t.do(cmd.SetFocusStep(True))
    assert "stop" in t.since(n)


def test_a_new_arm_with_the_gate_ends_the_procedure(tmp_path: Path) -> None:
    """After the result, as before."""
    t = LightRig(tmp_path)
    t.enable()
    t.tick(1.1)
    _enter(t, "done")
    t.arm()
    t.tick(_now_s(t) + 0.2)
    assert t.arms() == ["ready 300"] and not t.core.board.holds_gate


@pytest.mark.parametrize("tee_on", [False, True])
def test_a_bench_arm_as_before(tmp_path: Path, tee_on: bool) -> None:
    """The rule is only for the normal arm. A bench arm has its warning in the settings window."""
    t = LightRig(tmp_path)
    if tee_on:
        t.enable()
    t.do(cmd.SetFocusStep(True), cmd.BenchArm(60, confirmed=True))
    assert t.arms() == ["ready bench 60"]
    n = len(t.sent())
    t.tick(3.0)
    assert t.since(n) == [] and t.core.arm.controller == "bench"


# ====================================================================== the same commands


def _calibrations(tmp_path: Path, images: list[Images]) -> list[str]:
    """With tee zones: 2 poses, a pause (Stop), a new arm, one pose, the end; a session
    calibration; a focus step; Stop."""
    t = BoardRig(tmp_path)
    t.core.handle(cmd.SetFocusStep(True))
    t.wait(1.0)
    t.begin()
    t.pose(images[0])
    t.pose(images[1])
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.disarm()
    t.wait(0.5)
    t.arm()
    t.begin(resume=True)
    assert t.pose(images[2]).pictures == 3
    t.core.handle(cmd.EndBoardCapture(False))
    t.wait(1.0)
    t.run()
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.wait(1.0)
    assert t.sent().count("ready 300") == 2 and CALFRAMES in t.sent()
    return t.sent()


def test_the_flows_with_tee_zones_send_the_same_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pictures: list[Images],  # noqa: F811
) -> None:
    now = _session(tmp_path / "a"), _calibrations(tmp_path / "b", pictures)
    monkeypatch.setattr(WatchLight, "_no_gate_reason", lambda self: "")  # as before #605
    before = _session(tmp_path / "c"), _calibrations(tmp_path / "d", pictures)
    assert now == before


def test_no_calibration_without_a_tee_zone_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the tee watcher, the core refused the pictures of the board and the session
    calibration already before this rule."""
    monkeypatch.setattr(WatchLight, "_no_gate_reason", lambda self: "")
    t = CalRig(tmp_path, arm=False)
    t.core.handle(cmd.SetTeeWatch(False, t.core.tee.config))
    t.rig.run_jobs()
    t.arm()
    t.core.handle(cmd.StartBoardCapture())
    assert "The tee watch does not operate" in t.rig.of(out.BoardCaptureEvent)[-1].text
    t.run()
    t.wait(1.0)
    assert not [c for c in t.sent() if c.startswith("calframes")]


# ====================================================================== the simulated controller


def test_no_shot_during_the_step(tmp_path: Path, tee_sim_setup: SimSetup) -> None:
    s = tee_sim_setup
    sim = s.server.controller
    app, events = start_app(tmp_path, s, tee_factory=FakeTeeWatcher)
    try:
        # Armed without a gate, then the step starts.
        push_ready(app)
        _wait(lambda: sim.armed, what="armed")
        app.command(cmd.SetFocusStep(True))
        _wait(lambda: not sim.armed, what="the stop")
        app.command(cmd.Ready())
        events.wait(out.Message, pred=lambda m: "does not arm the strobe" in m.text)
        time.sleep(0.5)
        assert not sim.armed and _sent(app).count("ready 300") == 1
        for source in ("radar", "mic"):
            assert not sim.inject_shot(source)
        # With a tee zone: Ready arms, and each trigger is blocked.
        app.command(cmd.SetTeeWatch(True, _config()))
        events.wait(out.ArmState, pred=lambda e: e.can_arm and not e.armed)
        time.sleep(0.5)
        app.command(cmd.Ready())
        _wait(lambda: sim.armed and sim.watch_on, what="armed with the gate")
        time.sleep(2.0)  # the ball is on the tee and still
        assert not sim.gate_open
        for source in ("radar", "mic"):
            assert not sim.inject_shot(source)
        events.wait(out.TriggerBlocked)
        assert not events.of(out.ShotStarted) and sim.armed
        # The end of the step: the gate opens.
        app.command(cmd.SetFocusStep(False))
        _wait(lambda: sim.gate_open, what="the open gate")
    finally:
        app.command(cmd.Stop())
        time.sleep(0.3)
        app.end()
    assert "ball present" in _sent(app)
