"""The extend-only command (issue #50) with the threads of the app and the simulated controller:
a key other than R extends the app's normal arm with ``ready extend`` (protocol 5), and it never
arms, also when the controller disarms while the command is on its way.

The simulated controller is not the firmware: these tests do not examine a board. The same rules
with a fake controller, without threads: tests/test_core_arm_extend_only.py.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from integration_rig import Events, start_app
from test_core_arm_sim import arm_state, push_ready, wait_for
from test_core_safety import is_arm_command

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.sim.controller import REASON_EXTEND_ONLY, SimController

EXTEND = "ready extend 300"
Disarm = Callable[[SimController], None]


def wire(s: SimSetup) -> list[str]:
    """The arm commands and the ``stop`` that the app sent. The app gives each command a request
    number (``@``); a line that a test gives to the simulator has no number."""
    lines = [x.split(" ", 1)[1] for x in list(s.server.controller.lines_received) if x[0] == "@"]
    return [x for x in lines if x == "stop" or is_arm_command(x)]


def done(app: CaptureApp, events: Events) -> None:
    """Wait until the core did all the commands before this call, and until no arm command waits
    or is on its way. After this, a command that is not on the wire does not come."""
    n = len(events.of(out.ControllerSettings))
    app.command(cmd.ReadSettings())
    events.wait(out.ControllerSettings, n + 1)
    core = app.core
    assert core is not None
    wait_for(lambda: not core.arm.arm_jobs_out)


def key(app: CaptureApp, events: Events) -> None:
    """A key of the main window other than R (and other than Stop)."""
    app.command(cmd.UserActivity())
    done(app, events)


def disarmed(ctl: SimController) -> bool:
    return not ctl.armed and ctl.seq == "idle"


def arm_with_r(app: CaptureApp, events: Events, s: SimSetup) -> out.ArmState:
    """R from IDLE. Gives the arm state after the ``ack`` of the command."""
    n = len(events.of(out.ArmState, lambda e: e.state == "armed"))
    push_ready(app)
    arm_state(events, "armed", n + 1)
    done(app, events)
    assert s.server.controller.armed and s.server.controller.mode == "normal"
    return events.of(out.ArmState)[-1]


@pytest.fixture
def old_sim() -> Iterator[SimSetup]:
    """Firmware 0.6.1 (protocol 4): no command ``ready extend``."""
    s = make_sim_setup(seed=13, proto=4)
    yield s
    s.close()


# ====================================================================== it extends


def test_a_key_extends_the_arm(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        first = arm_with_r(app, events, s)
        n, end, user = len(wire(s)), ctl._arm_end_us, ctl._last_user_us
        app.command(cmd.SetArmTime(600))  # a new end that is 300 s later
        key(app, events)
        assert wire(s)[n:] == ["ready extend 600"]
        assert ctl.armed and ctl.mode == "normal"
        assert ctl._last_user_us > user
        assert ctl._arm_end_us == ctl._last_user_us + 600_000_000 >= end + 300_000_000
        state = events.of(out.ArmState)[-1]
        assert state.state == "armed" and not state.unconfirmed
        assert first.arm_end_ns is not None and state.arm_end_ns is not None
        assert state.arm_end_ns - first.arm_end_ns >= 299 * 10**9
        # The automatic extensions stop auto_limit_s after the last key.
        assert first.auto_end_ns is not None and state.auto_end_ns is not None
        assert state.auto_end_ns > first.auto_end_ns
    finally:
        app.end()
    assert wire(s)[-1] == "stop" and disarmed(ctl)


def test_old_firmware_gets_nothing_and_r_operates(tmp_path: Path, old_sim: SimSetup) -> None:
    s, ctl = old_sim, old_sim.server.controller
    app, events = start_app(tmp_path, s)
    try:
        n = len(wire(s))  # after the stop of the session start
        key(app, events)
        assert wire(s)[n:] == [] and disarmed(ctl)
        first = arm_with_r(app, events, s)
        assert wire(s)[n:] == ["ready 300"]
        end = ctl._arm_end_us
        key(app, events)
        assert wire(s)[n:] == ["ready 300"] and ctl._arm_end_us == end
        assert events.of(out.ArmState)[-1].auto_end_ns == first.auto_end_ns
        push_ready(app)
        done(app, events)
        assert wire(s)[n:] == ["ready 300"] * 2 and ctl._arm_end_us > end
        assert not any("extend" in line for line in ctl.lines_received)
    finally:
        app.end()
    assert wire(s)[-1] == "stop" and disarmed(ctl)


# ====================================================================== it never arms


def _arm_end(ctl: SimController) -> None:
    """The arm time ends now, and the sequencer goes to IDLE."""
    with ctl._lock:
        ctl._arm_end_us = ctl.clock.now_us()
        ctl._tick()


def _arm_end_not_idle(ctl: SimController) -> None:
    """The arm time ends now. The sequencer is not in IDLE yet."""
    with ctl._lock:
        ctl._arm_end_us = ctl.clock.now_us()


def _fault(ctl: SimController) -> None:
    ctl.inject_fault()


def _stop(ctl: SimController) -> None:
    ctl._do("stop")


def _disarm(ctl: SimController) -> None:
    ctl._do("disarm")


DISARMS = pytest.mark.parametrize("disarm", [_arm_end, _arm_end_not_idle, _fault, _stop, _disarm])


def after_the_disarm(app: CaptureApp, events: Events, s: SimSetup, disarm: Disarm) -> None:
    """The app shows the disarm, and it sends nothing for the refused extension."""
    ctl = s.server.controller
    wait_for(lambda: disarmed(ctl))
    if disarm is _fault:
        arm_state(events, "fault")
        wait_for(lambda: not events.of(out.ArmState)[-1].unconfirmed)
    else:
        wait_for(lambda: events.of(out.ArmState)[-1].state == "idle")
    done(app, events)
    key(app, events)  # one more key, after the app knows the disarm: nothing goes
    assert disarmed(ctl)


@DISARMS
def test_the_controller_disarms_while_the_extension_is_on_its_way(
    tmp_path: Path, arm_sim_setup: SimSetup, disarm: Disarm
) -> None:
    """The race of issue #50. The app sent the extension while the strobe was armed, and the
    controller disarms before the command arrives. The old command of a user extension was
    ``ready 300``, the same text as an arm: a controller in IDLE arms on it, without a push of
    R. ``ready extend 300`` is refused, and the strobe stays disarmed."""
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    handle_line = ctl.handle_line
    after: list[bool] = []

    def on_line(line: str) -> None:
        if not line.endswith(" " + EXTEND):
            handle_line(line)
            return
        with ctl._lock:  # the sequencer makes no step between the disarm and the command
            disarm(ctl)
            handle_line(line)
            after.append(ctl.armed and ctl.clock.now_us() < ctl._arm_end_us)

    ctl.handle_line = on_line  # type: ignore[method-assign]
    app, events = start_app(tmp_path, s)
    try:
        # Not push_ready(): its UserActivity in IDLE sends nothing, but R must be alone here.
        app.command(cmd.Ready())
        arm_state(events, "armed")
        done(app, events)
        n = len(wire(s))
        key(app, events)
        assert after == [False]  # it arrived one time, and it did not arm
        refused = events.wait(
            out.Message, pred=lambda m: "Extension by a key refused by the controller" in m.text
        )
        assert [m.level for m in refused] == ["info"]
        after_the_disarm(app, events, s, disarm)
        # The app sends one stop for a fault (design section 9), and none for the refusal.
        assert wire(s)[n:] == ([EXTEND, "stop"] if disarm is _fault else [EXTEND])
        assert after == [False]
        assert len(events.of(out.FaultRaised)) == (1 if disarm is _fault else 0)
    finally:
        app.end()
    assert wire(s)[-1] == "stop" and disarmed(ctl)


@DISARMS
def test_the_controller_disarms_just_before_the_key(
    tmp_path: Path, arm_sim_setup: SimSetup, disarm: Disarm
) -> None:
    """The app possibly does not know the disarm yet when the key comes. The extension goes and
    the controller refuses it, or it does not go. With ``ready 300`` in its place, the
    controller would arm again."""
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        arm_with_r(app, events, s)
        n = len(wire(s))
        disarm(ctl)
        key(app, events)
        after_the_disarm(app, events, s, disarm)
        lines = wire(s)[n:]
        assert lines.count(EXTEND) <= 1
        assert [x for x in lines if x != EXTEND] == (["stop"] if disarm is _fault else [])
    finally:
        app.end()
    assert wire(s)[-1] == "stop" and disarmed(ctl)


def test_a_key_in_idle_sends_nothing(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        n = len(wire(s))
        key(app, events)  # never armed
        assert wire(s)[n:] == [] and disarmed(ctl)
        arm_with_r(app, events, s)
        n = len(wire(s))
        app.command(cmd.Stop())
        app.command(cmd.UserActivity())  # at once after Stop
        wait_for(lambda: disarmed(ctl))
        wait_for(lambda: events.of(out.ArmState)[-1].state == "idle")
        key(app, events)  # after the controller confirmed the stop
        assert wire(s)[n:] == ["stop"] and disarmed(ctl)
    finally:
        app.end()
    assert wire(s)[-1] == "stop" and disarmed(ctl)


def test_a_key_does_not_extend_an_arm_that_the_app_did_not_start(
    tmp_path: Path, arm_sim_setup: SimSetup
) -> None:
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        n = len(wire(s))
        ctl.test_ready(400)
        arm_state(events, "armed")
        end = ctl._arm_end_us
        key(app, events)
        assert wire(s)[n:] == []
        assert ctl.armed and ctl._arm_end_us == end
    finally:
        app.end()
    assert wire(s)[-1] == "stop" and disarmed(ctl)


def test_a_key_does_not_extend_a_bench_arm(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        n = len(wire(s))
        app.command(cmd.BenchArm(60, True))
        arm_state(events, "bench")
        done(app, events)
        end = ctl._arm_end_us
        key(app, events)
        assert wire(s)[n:] == ["ready bench 60"]
        # The controller refuses the command too, if it arrives.
        assert not ctl._do(EXTEND).ok
        assert ctl.armed and ctl.mode == "bench" and ctl._arm_end_us == end
    finally:
        app.end()
    assert wire(s)[-1] == "stop" and disarmed(ctl)


def test_the_text_of_the_refusal_in_idle(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    """The user sees the text of the controller as information."""
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    handle_line = ctl.handle_line

    def on_line(line: str) -> None:
        if line.endswith(" " + EXTEND):
            _stop(ctl)
        handle_line(line)

    ctl.handle_line = on_line  # type: ignore[method-assign]
    app, events = start_app(tmp_path, s)
    try:
        arm_with_r(app, events, s)
        key(app, events)
        events.wait(out.Message, pred=lambda m: REASON_EXTEND_ONLY in m.text)
    finally:
        app.end()
    assert disarmed(ctl)
