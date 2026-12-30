"""Issue #614, the review of pull request 617: an arm for the light whose ``state`` record shows no
closed ball gate gets a ``stop`` at once, and "no shot" shows only after such a record."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from integration_rig import start_app, usual_switch_interval  # noqa: F401
from test_calibration_arms import CAMERA, FOCUS, SESSION, SETS, STATE, StepRig, t  # noqa: F401
from test_calibration_arms_sim import _on, setup  # noqa: F401
from test_no_gate_calibration import _stop_messages
from test_tee_integration import _sent, _wait

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import watch_light
from flopshot.link.client import RequestTimeout
from flopshot.link.protocol import dumps_record
from flopshot.runner.simulate import SimSetup
from flopshot.ui.hit_state import CALIBRATION_ARM_TEXT, HitInputs, hit_state

LIGHT = cmd.SetWatchLight("calibration", True)
#: The arm of a step, and an arm for the setup light with R.
ARMS = pytest.mark.parametrize(
    "commands", [(FOCUS, CAMERA), (STATE, SESSION), (FOCUS, LIGHT, cmd.Ready())]
)
READY_RECORD = {"t": "state", "state": "ready", "mode": "normal", "seconds": 300}


def _banner(t: StepRig) -> str:  # noqa: F811
    now = t.rig.clock.now_ns()
    link = out.LinkStatus(now, True, True, "connected")
    tee = (t.rig.of(out.TeeEvent) or [None])[-1]
    return hit_state(HitInputs(now, "running", link, arm=t.armed, tee=tee)).text


def _no_shot(t: StepRig) -> bool:  # noqa: F811
    """One of the texts tells that a trigger starts no shot."""
    texts = (t.armed.text, t.light.text, _banner(t))
    return any("no shot" in text for text in texts)


@ARMS
@pytest.mark.parametrize("record", [{}, {"gate": None, "watch": False}, {"gate": "open"}])
def test_a_record_without_the_closed_gate_gives_a_stop(
    t: StepRig,  # noqa: F811
    commands: tuple[Any, ...],
    record: dict[str, Any],
) -> None:
    t.do(*commands)
    assert not _no_shot(t) and "can still start a shot" in t.light.text
    n = len(t.sent())
    t.rig.feed([dumps_record({**READY_RECORD, **record})])  # no time and no tick
    assert t.core.arm.stop_pending and not _no_shot(t)
    t.rig.run_jobs()
    assert t.since(n) == ["stop"]
    assert t.light.state == "off" and not t.core.light.requested
    assert watch_light.NO_GATE_RECORD in t.light.text and "again" in t.light.text
    errors = [m.text for m in t.rig.of(out.Message) if m.level == "error"]
    assert len(errors) == 1 and "can start a shot until" in errors[0]
    t.wait(5.0)
    assert len(t.arms()) == 1


def test_the_stop_goes_before_the_answer_to_the_arm_command(t: StepRig) -> None:  # noqa: F811
    t.core.handle(FOCUS)
    t.core.handle(CAMERA)
    results = t.rig.arm_jobs.run()
    t.rig.feed([dumps_record({**READY_RECORD, "gate": None, "watch": False})])
    assert t.core.arm.stop_pending
    for done in results:
        t.core.handle(done)
    t.rig.run_jobs()
    t.idle()
    t.wait(3.0)
    sent = [x for x in t.new() if not x.startswith("set ")]
    assert sent == ["ready 300", "stop", "stop"] and not t.armed.armed


def test_the_texts_wait_for_the_record(t: StepRig) -> None:  # noqa: F811
    t.do(FOCUS, CAMERA)
    assert not _no_shot(t) and CALIBRATION_ARM_TEXT not in _banner(t)
    t.state(gate="closed", watch=True)
    assert "no shot" in t.armed.text and CALIBRATION_ARM_TEXT in _banner(t)
    assert t.light.state == "waiting" and t.light.text == watch_light.ARMED_TEXT


def test_the_record_does_not_come(t: StepRig) -> None:  # noqa: F811
    """The record was lost. A count of the watch frames proves the closed gate (rule R13); without
    each record, the app stops after ``DARK_S``."""
    t.do(FOCUS, CAMERA)
    t.wait(0.5)
    tick = {"t": "watch", "ev": "tick", "frames": 9, "flashes": 5, "no_shutter": 0, "gated": 0}
    t.rig.feed([dumps_record(tick)])
    t.wait(0.1)
    assert t.armed.step == "calibration" and "no shot" in t.armed.text
    t.do(cmd.Stop())
    t.idle()
    t.wait(2.0)
    n = len(t.sent())
    t.do(CAMERA)
    for _ in range(36):  # pictures with light, but no record
        t.wait(0.1)
        t.core.light._seen_ns = dict.fromkeys(("a", "b"), t.rig.clock.now_ns())
    assert t.since(n) == [*SETS, "ready 300"] and not _no_shot(t)
    for _ in range(6):
        t.wait(0.1)
        t.core.light._seen_ns = dict.fromkeys(("a", "b"), t.rig.clock.now_ns())
    assert t.since(n)[len(SETS) + 1] == "stop" and watch_light.NO_GATE_WORD in t.light.text


def test_a_record_of_the_arm_before_does_not_end_the_step(t: StepRig) -> None:  # noqa: F811
    """An arm without a gate is on. Its last record comes after the click."""
    t.arm()
    t.core.handle(FOCUS)
    t.core.handle(CAMERA)
    n = len(t.sent())
    t.rig.feed([dumps_record({**READY_RECORD, "gate": None, "watch": False})])
    t.rig.run_jobs()
    t.on()
    assert t.since(n) == ["stop", *SETS, "ready 300"] and t.light.state == "on"


def test_the_answer_to_the_stop_of_the_arm_before_was_lost(t: StepRig) -> None:  # noqa: F811
    """The controller did the ``stop`` of the arm of before, but its answer and its record were
    lost: the core has no new arm session. The rules for the arm of the step apply all the same."""
    t.arm()  # the rig: its record tells a closed gate
    t.wait(1.0)
    t.rig.link.replies["stop"] = RequestTimeout("no ack")
    t.do(FOCUS, CAMERA)
    del t.rig.link.replies["stop"]
    assert t.arms() == ["ready 300"] * 2 and t.armed.armed and t.core.light.step_arm
    assert not _no_shot(t) and t.light.state == "waiting"
    n = len(t.sent())
    t.do(cmd.UserActivity())
    assert t.since(n) == []
    t.state(gate=None, watch=False)
    assert t.since(n) == ["stop"] and watch_light.NO_GATE_RECORD in t.light.text


def test_ready_with_a_tee_zone_in_a_calibration_step(t: StepRig) -> None:  # noqa: F811
    """The rule of issue #605 reads the record too, not only the settings of the arm job."""
    t.enable()
    t.do(FOCUS)
    t.arm()
    n = len(t.sent())
    t.state(gate=None, watch=False)
    assert t.since(n) == ["stop"] and len(_stop_messages(t)) == 1


# ====================================================================== the simulator


def _restart_before(sim: Any, command: str, then: Any = None) -> list[float]:
    """The controller restarts directly before it does ``command``: it has the default settings,
    without the ball gate. The times: the arm, and the ``stop``."""
    times: list[float] = []
    handle = sim.handle_line

    def line(text: str) -> Any:
        word = text.split(" ", 1)[1] if text.startswith("@") else text
        if word == command and not times:
            sim.restart()
            times.append(time.perf_counter())
            result = handle(text)
            if then is not None:
                then()
            return result
        if word == "stop" and len(times) == 1:
            times.append(time.perf_counter())
        return handle(text)

    sim.handle_line = line
    return times


def _after_arm(app: Any) -> list[str]:
    sent = _sent(app)
    return sent[sent.index("ready 300") :] if "ready 300" in sent else []


def _lose_hello(setup: SimSetup) -> None:  # noqa: F811
    """The USB link loses the ``hello`` record: the app does not see the restart at once."""
    setup.server.faults.drop_filter = lambda kind, line: kind == "hello"


@pytest.mark.usefixtures("usual_switch_interval")
@ARMS
@pytest.mark.parametrize("lost", [False, True], ids=["hello", "hello lost"])
def test_a_restart_between_the_settings_and_the_arm(
    lost: bool,
    tmp_path: Path,
    setup: SimSetup,  # noqa: F811
    commands: tuple[Any, ...],
) -> None:
    sim = setup.server.controller
    app, events = start_app(tmp_path, setup)
    try:
        if lost:
            _lose_hello(setup)
        times = _restart_before(sim, "ready 300")
        for c in commands:
            app.command(c)
        _wait(lambda: len(times) == 2, what="the stop")
        _wait(lambda: not sim.armed, what="the strobe off")
        assert times[1] - times[0] < app.core.config.tick_s + 0.05  # type: ignore[union-attr]
        print(f"\nSTOP {1000 * (times[1] - times[0]):.1f} ms after the arm command")
        time.sleep(1.0)
        assert not sim.armed and _sent(app).count("ready 300") == 1
        texts = [e.text for e in events.of(out.WatchLightEvent)]
        assert not lost or any(watch_light.NO_GATE_RECORD in text for text in texts)
        assert not events.of(out.WatchLightEvent, _on)
        assert not events.of(out.ArmState, lambda e: "no shot" in e.text)
    finally:
        app.end()


@pytest.mark.usefixtures("usual_switch_interval")
def test_a_trigger_before_that_stop(tmp_path: Path, setup: SimSetup) -> None:  # noqa: F811
    """The app cannot prevent this shot. It stops the strobe, and no text tells "no shot"."""
    sim = setup.server.controller
    app, events = start_app(tmp_path, setup)
    try:
        _lose_hello(setup)
        accepted: list[bool] = []
        _restart_before(sim, "ready 300", lambda: accepted.append(bool(sim.inject_shot("radar"))))
        app.command(FOCUS)
        app.command(CAMERA)
        _wait(lambda: bool(accepted), what="the shot")
        _wait(lambda: "stop" in _after_arm(app), what="the stop")
        _wait(lambda: not sim.armed, what="the strobe off")
        assert accepted == [True]
        assert not events.of(out.ArmState, lambda e: "no shot" in e.text)
        assert events.of(out.Message, lambda e: "can start a shot until" in e.text)
    finally:
        app.end()


def test_no_answer_and_no_record(t: StepRig) -> None:  # noqa: F811
    t.rig.link.replies["ready 300"] = RequestTimeout("no ack")
    t.do(FOCUS, CAMERA)
    assert t.armed.armed and not _no_shot(t)
