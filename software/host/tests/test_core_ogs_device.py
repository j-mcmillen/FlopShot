"""The tracker of the device status inputs (``flopshot.core.ogs_device``): with event objects,
and with the events of a core with a fake link (no output, no network)."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_rig import Rig
from test_tee_core import TeeRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.ogs_device import DeviceTracker
from flopshot.link.client import LinkDisconnected, RequestTimeout
from flopshot.link.protocol import dumps_record
from flopshot.output.sendstate import DeviceDecision


def _link(ready: bool) -> out.LinkStatus:
    return out.LinkStatus(0, ready, ready, "")


def _arm(state: str, armed: bool | None = None, unconfirmed: bool = False) -> out.ArmState:
    on = state in ("armed", "bench") if armed is None else armed
    return out.ArmState(0, on, "", state, unconfirmed=unconfirmed)


def _tee(enabled: bool, gate: out.TeeGate | None, known: bool = True) -> out.TeeEvent:
    return out.TeeEvent(0, enabled, "", None, gate, False, False, None, gate_known=known)


def _shown(d: DeviceDecision | None) -> tuple[str | None, str] | None:
    return None if d is None else (d.status, d.reason)


READY = ("ready", "armed")
OPEN = ("ready", "armed, ball gate open")
CLOSED = ("busy", "ball gate closed")
NOT_KNOWN = ("busy", "ball gate not known")
NO_LINK = ("busy", "controller link not ready")
IDLE = ("busy", "not armed")


@pytest.fixture
def tracker() -> DeviceTracker:
    """The output on, the link ready, not armed."""
    t = DeviceTracker()
    t.set_output(True, True)
    t.update(_link(True))
    return t


def test_start_and_reset() -> None:
    t = DeviceTracker()
    assert _shown(t.decision) == (None, "output off")
    assert _shown(t.set_output(True, True)) == ("busy", "controller link not ready")
    assert _shown(t.update(_link(True))) == IDLE
    # The session start: the controller did not confirm its arm state.
    start = t.update(_arm("stopped", armed=False, unconfirmed=True))
    assert _shown(start) == ("busy", "stop not confirmed")
    assert _shown(t.update(_arm("idle"))) == IDLE
    assert _shown(t.update(_arm("armed"))) == READY
    t.reset()
    assert _shown(t.decision) == (None, "output off")
    assert _shown(t.set_output(True, True)) == ("busy", "controller link not ready")


def test_a_decision_only_on_a_change(tracker: DeviceTracker) -> None:
    assert _shown(tracker.update(_arm("armed"))) == READY
    assert tracker.update(_arm("armed")) is None  # an extension
    assert tracker.update(_link(True)) is None
    assert tracker.update(_tee(False, None)) is None
    assert tracker.set_output(True, True) is None
    assert tracker.update(out.ShotStarted(0, 1, 1)) is None
    assert tracker.update("no event") is None
    assert _shown(tracker.decision) == READY


def test_the_output_off_and_on_keeps_the_inputs(tracker: DeviceTracker) -> None:
    tracker.update(_arm("armed"))
    assert _shown(tracker.set_output(False, True)) == (None, "output off")
    assert tracker.update(_arm("idle")) is None
    assert tracker.update(_arm("armed")) is None
    assert _shown(tracker.set_output(True, True)) == READY
    per_shot = (None, "no device status in per-shot mode")
    assert _shown(tracker.set_output(True, False)) == per_shot


def test_link_lost_while_armed(tracker: DeviceTracker) -> None:
    tracker.update(_arm("armed"))
    assert _shown(tracker.update(_link(False))) == ("busy", "controller link not ready")
    assert tracker.update(_arm("armed")) is None  # the arm stays until its end
    assert _shown(tracker.update(_link(True))) == READY


def test_fault(tracker: DeviceTracker) -> None:
    tracker.update(_arm("armed"))
    assert _shown(tracker.update(out.FaultRaised(0, "x", False))) == ("busy", "fault")
    assert tracker.update(_arm("fault", armed=True, unconfirmed=True)) is None
    assert tracker.update(_arm("fault", armed=False)) is None
    assert tracker.update(out.FaultCleared(0)) is None  # the ArmState is "fault" still
    assert _shown(tracker.update(_arm("idle"))) == IDLE


def test_unconfirmed_bench_and_stop(tracker: DeviceTracker) -> None:
    maybe = tracker.update(_arm("armed", unconfirmed=True))
    assert _shown(maybe) == ("busy", "the arm is not confirmed")
    assert _shown(tracker.update(_arm("armed"))) == READY
    stop = tracker.update(_arm("stopped", armed=True, unconfirmed=True))
    assert _shown(stop) == ("busy", "stop not confirmed")
    tracker.update(_arm("idle"))
    assert _shown(tracker.update(_arm("bench"))) == ("busy", "strobe armed for the bench test")
    # Without a gate a bench arm stays busy, also with the tee watcher.
    assert tracker.update(_tee(True, None)) is None


def test_the_gate_of_an_arm(tracker: DeviceTracker) -> None:
    assert tracker.update(_tee(True, None)) is None  # idle, the tee watcher is on
    # Armed, no gate told yet: the firmware holds it closed. No short "ready".
    assert _shown(tracker.update(_arm("armed"))) == CLOSED
    assert tracker.update(_tee(True, None)) is None
    assert tracker.update(_tee(True, "closed")) is None
    assert _shown(tracker.update(_tee(True, "open"))) == OPEN
    assert _shown(tracker.update(_tee(True, "closed"))) == CLOSED
    # The gate was told in this arm and is None now: the gate is off.
    assert _shown(tracker.update(_tee(True, None))) == READY
    # The next arm starts with a closed gate again.
    tracker.update(_arm("idle"))
    assert _shown(tracker.update(_arm("armed"))) == CLOSED


def test_the_tee_watcher_does_not_operate_for_this_arm(tracker: DeviceTracker) -> None:
    tracker.update(_tee(True, None))
    tracker.update(_arm("armed"))
    # The firmware refused the settings of the tee watcher: the arm has no gate.
    assert _shown(tracker.update(_tee(False, None))) == READY
    assert tracker.update(_tee(False, "closed")) is None  # an old value of the gate


def test_an_open_gate_is_not_for_the_next_arm(tracker: DeviceTracker) -> None:
    tracker.update(_arm("armed"))
    tracker.update(_tee(True, "open"))
    tracker.update(_arm("stopped", armed=False))  # a disarm with no "idle" state
    assert _shown(tracker.update(_arm("armed"))) == CLOSED


def test_a_gate_that_the_core_does_not_know_counts_as_closed(tracker: DeviceTracker) -> None:
    tracker.update(_arm("armed"))
    assert _shown(tracker.update(_tee(True, "open", known=False))) == NOT_KNOWN
    assert _shown(tracker.update(_tee(True, "open"))) == OPEN
    assert _shown(tracker.update(_tee(True, "closed"))) == CLOSED


# ====================================================================== the events of a core


def _follow(rig: Rig) -> tuple[DeviceTracker, list[tuple[str | None, str]]]:
    """A tracker that gets each event of the core (as ``Core.emit`` will give them)."""
    tracker = DeviceTracker()
    seen: list[tuple[str | None, str]] = []

    def take(event: out.CoreEvent) -> None:
        new = tracker.update(event)
        if new is not None:
            seen.append((new.status, new.reason))

    tracker.set_output(True, True)
    for event in rig.events:  # the events before now
        take(event)
    rig.core.add_listener(take)
    return tracker, seen


def test_core_arm_with_the_tee_watcher_gives_no_short_ready(tmp_path: Path) -> None:
    t = TeeRig(tmp_path)
    tracker, seen = _follow(t.rig)
    t.enable()
    t.tick(1.1)
    assert _shown(tracker.decision) == IDLE
    seen.clear()
    t.arm()
    t.tick(1.3)
    assert seen == [CLOSED]
    t.state(gate="open", watch=False)
    assert seen == [CLOSED, OPEN]
    t.state(gate="closed", watch=False)
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.tick(1.5)
    assert seen == [CLOSED, OPEN, CLOSED, ("busy", "stop not confirmed"), IDLE]
    seen.clear()
    t.arm()  # the second arm
    assert seen == [CLOSED]


def test_core_arm_without_the_tee_watcher(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    _tracker, seen = _follow(rig)
    rig.at(1.0)
    rig.ready()
    rig.at(1.1)
    assert seen[-1] == IDLE and "ready" not in [s for s, _ in seen]
    seen.clear()
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    rig.state_ready()
    assert seen == [READY]
    rig.feed([dumps_record({"t": "fault", "text": "a test fault"})])
    assert seen == [READY, ("busy", "fault")]


def test_a_problem_of_the_tee_watcher_is_never_ready(tmp_path: Path) -> None:
    """Issue #560: not the reason "fault", because no fault window is open. But "busy" from the
    ``stop`` on, until the ball gate opens in the next arm of the user."""
    t = TeeRig(tmp_path)
    seen = _armed_with_a_ball(t)
    t.watch_stop()
    t.state(gate="open", watch=False)
    assert seen[-1] == OPEN
    seen.clear()
    t.core.arm.tee_problem("flash_not_seen", "Watch flash not seen.", None)
    assert seen == [("busy", "stop not confirmed")]  # before the controller confirms it
    t.rig.run_jobs()
    t.tick(5.0)
    assert seen == [("busy", "stop not confirmed"), IDLE]
    t.arm()  # R, with no acknowledgement
    assert seen[-1] == CLOSED and all(status == "busy" for status, _ in seen)


def _lose_link(rig: Rig) -> None:
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "x", "lost"))
    rig.run_jobs()


def _armed_with_a_ball(t: TeeRig) -> list[tuple[str | None, str]]:
    """Armed with the tee watcher, and the ball is placed: the app sent ``ball present``."""
    _tracker, seen = _follow(t.rig)
    t.enable()
    t.tick(1.1)
    t.arm()
    t.state(gate="closed", watch=True)
    t.watch_start(1.5)
    t.watch_frames(2.0)
    return seen


def test_after_a_lost_link_the_gate_counts_as_closed_until_a_new_gate_value(
    tmp_path: Path,
) -> None:
    """The firmware can close the gate while the link is lost (a shot, ``ball_hold_s``)."""
    t = TeeRig(tmp_path)
    seen = _armed_with_a_ball(t)
    t.watch_stop()
    t.state(gate="open", watch=False)
    assert seen[-1] == OPEN
    seen.clear()
    sent = len(t.sent())
    _lose_link(t.rig)
    t.rig.at(10.0)
    t.rig.ready(proto=3)
    t.tick(10.5)
    t.tick(20.0)
    assert seen == [NO_LINK, NOT_KNOWN]
    assert t.core.tee.gate == "open"  # the tee watcher did not change its work
    assert t.sent()[sent:] == []
    t.state(gate="open", watch=False)  # the same value, but new from the controller
    assert seen == [NO_LINK, NOT_KNOWN, OPEN]
    t.state(gate="closed", watch=False)
    assert seen[-1] == CLOSED


def test_ball_present_without_an_answer_is_a_gate_that_is_not_known(tmp_path: Path) -> None:
    t = TeeRig(tmp_path)
    for command in ("ball present", "ball absent"):
        t.rig.link.replies[command] = RequestTimeout("no answer")
    seen = _armed_with_a_ball(t)
    assert t.core.tee._gate_unknown and t.core.tee.gate == "open"
    assert seen[-1] == NOT_KNOWN
    assert OPEN not in seen
    t.state(gate="open", watch=False)
    assert seen[-1] == OPEN


def test_without_the_tee_watcher_a_reconnect_gives_ready_again(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    _tracker, seen = _follow(rig)
    rig.at(1.0)
    rig.ready()
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    rig.state_ready()
    seen.clear()
    _lose_link(rig)
    rig.at(2.0)
    rig.ready()
    assert seen == [NO_LINK, READY]
