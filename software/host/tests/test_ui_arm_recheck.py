"""Second arm review (arm-recheck) finding 1, the UI part: the MAYBE ARMED of the last session
stays in the next session until the controller confirms the stop of the session start.

The proof of the review (test_zz_r2_ui.py) is here with the assertion inverted. Its second
session starts with the ArmStates that the fixed core publishes ("stopped", unconfirmed).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from ui_rig import UiRig

from flopshot.core import outputs as out
from flopshot.ui import style
from flopshot.ui.status import arm_view, clock_text

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

S = 1_000_000_000


def _start_unknown(t_ns: int, can_arm: bool = False) -> out.ArmState:
    """The ArmState of the arm manager from the session start until the controller confirms
    the stop of the session start."""
    reason = "" if can_arm else "The controller is not connected."
    return out.ArmState(t_ns, False, "Arm state not known.", "stopped", None, None, can_arm,
                        reason, 300, True)  # fmt: skip


def _end_maybe_armed(rig: UiRig, wall: list[float]) -> str:
    """Session 1: armed, the link is lost, the session ends: MAYBE ARMED (proof setup)."""
    rig.proxy._wall_clock = lambda: wall[0]
    rig.window.status_row.wall_clock = lambda: wall[0]
    rig.start()
    now = rig.clock.value
    rig.emit(out.ArmState(now, True, "armed", "armed", now + 300 * S, None, True, ""))
    rig.emit(out.LinkStatus(now, False, False, "The controller is disconnected."))
    rig.proxy.end_session()
    rig.proxy.wait_worker(5)
    rig.drain()
    rig.window.tick()
    text = rig.window.status_row.arm_label.text()
    assert text.startswith("MAYBE ARMED until ")
    return text


def test_new_session_keeps_maybe_armed_until_the_start_stop_is_confirmed(tmp_path: Path) -> None:
    """Review arm-recheck finding 1 (proof inverted): the new session showed "NOT ARMED"."""
    with UiRig(tmp_path) as rig:
        wall = [1_800_000_000.0]
        after_end = _end_maybe_armed(rig, wall)
        wall[0] += 10.0
        rig.start("second")
        label = rig.window.status_row.arm_label
        assert label.text() == after_end  # no ArmState yet: the time of the last session
        rig.emit(_start_unknown(rig.clock.value))
        rig.window.tick()
        assert label.text() == after_end
        assert style.ARMED in label.styleSheet()
        assert "sends 'stop' at the start" in label.toolTip()
        rig.emit(_start_unknown(rig.clock.value, can_arm=True))  # the link is ready
        rig.window.tick()
        assert label.text() == after_end
        # The controller confirms the stop: the core publishes "idle".
        rig.emit(out.ArmState(rig.clock.value, False, "Not armed.", "idle", None, None, True, ""))
        rig.window.tick()
        assert label.text() == "NOT ARMED"
        assert rig.proxy.maybe_armed_until_s is None


def test_the_time_of_the_last_session_passes_while_the_start_is_not_confirmed(
    tmp_path: Path,
) -> None:
    with UiRig(tmp_path) as rig:
        wall = [1_800_000_000.0]
        _end_maybe_armed(rig, wall)
        rig.start("second")
        rig.emit(_start_unknown(rig.clock.value))
        wall[0] += 303.0  # the arm of the last session ended (300 s + 2 s)
        rig.window.tick()
        assert rig.window.status_row.arm_label.text() == "MAYBE ARMED (stop not confirmed)"


def test_first_session_start_shows_maybe_armed_not_not_armed(tmp_path: Path) -> None:
    """A crashed app can leave the strobe armed: the first session also waits for the stop."""
    with UiRig(tmp_path) as rig:
        rig.start()
        rig.emit(_start_unknown(rig.clock.value))
        rig.window.tick()
        label = rig.window.status_row.arm_label
        assert label.text() == "MAYBE ARMED (stop not confirmed)"
        assert style.ARMED in label.styleSheet()
        rig.emit(out.LinkStatus(rig.clock.value, False, False, "The controller is disconnected."))
        assert label.text() == "MAYBE ARMED (stop not confirmed) (link lost)"


@pytest.mark.parametrize(
    ("armed", "state", "unconfirmed", "text"),
    [
        (False, "stopped", True, "MAYBE ARMED until {until} (stop not confirmed)"),
        (False, "fault", True, "FAULT - STOP NOT CONFIRMED"),
        (True, "stopped", True, "STOP SENT - STILL ARMED 41 s"),
        (True, "armed", True, "MAYBE ARMED until {until} (not confirmed)"),
        (True, "armed", False, "ARMED 41 s"),
        (False, "idle", False, "NOT ARMED"),
    ],
)
def test_arm_view_in_a_session_with_the_time_of_the_last_session(
    armed: bool, state: str, unconfirmed: bool, text: str
) -> None:
    """The time of the last session (1000 s + 100 s) is later than the arm end of the session
    (41 s): an unconfirmed arm shows the later time."""
    end_ns = 41 * S if armed else None
    arm = out.ArmState(0, armed, "x", state, end_ns, None, False, "r", 300, unconfirmed)
    view = arm_view(arm, 0, wall_now_s=1000.0, maybe_armed_until_s=1100.0)
    assert view.text == text.format(until=clock_text(1100.0))
