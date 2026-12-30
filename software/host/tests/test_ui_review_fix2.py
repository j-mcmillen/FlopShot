"""UI: regression tests of the second app review (re-check note N13, verification finding X7)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from core_rig import S, reply
from test_tee_core import TeeRig
from ui_rig import UiRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import fake, status, style
from flopshot.ui import tee_settings as tee
from flopshot.ui import tee_status as ts
from flopshot.ui.keys import Action, KeyAction

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

#: The text of the firmware when a watch setting is refused (the reviewer's scene).
REFUSED = "Refused: change the watch settings while the strobe is disarmed."
REFUSED_SETS = ("set watch_hz 0", "set ball_gate 0", "set watch_flash_div 0", "set ball_hold_s 120")


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path / "ui") as r:
        yield r


def _refused_prep_events(tmp_path: Path) -> list[object]:
    """The events of the real core for R when the controller refuses the tee settings."""
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.rig.link.settings.update(
        {"watch_hz": 19, "watch_flash_div": 2, "ball_gate": 1, "ball_hold_s": 60}
    )
    for command in REFUSED_SETS:
        t.rig.link.replies[command] = reply("set", ok=False, text=REFUSED)
    first = len(t.rig.events)
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    assert not t.core.arm.armed
    return [e for e in t.rig.events[first:] if isinstance(e, out.ArmState | out.Message)]


def test_a_refused_tee_prep_shows_the_reason_in_the_arm_badge(tmp_path: Path, rig: UiRig) -> None:
    """Re-check note N13: after a refused tee prep, the arm badge said "Not armed. Arm
    requested." (the core keeps that text). It now gives the reason of the core message."""
    events = _refused_prep_events(tmp_path / "core")
    rig.start()
    rig.emit(*events)
    badge = rig.window.top_bar.arm_label
    assert badge.text() == "NOT ARMED"
    tip = badge.toolTip()
    assert "Arm requested" not in tip
    # The core of round 2 also puts the reason in the ArmState text ("Not armed. Ready not
    # sent: ..."); the tooltip gives the reason either way.
    assert "Ready not sent:" in tip and REFUSED in tip
    # The next R: the note of the message ends (the core sends no new ArmState for the same
    # text). The core of round 2 also puts the reason in the ArmState text itself.
    rig.window.do_action(KeyAction(Action.READY))
    assert rig.window.top_bar.arm_not_sent == ""


def test_the_not_sent_reason_ends_with_the_next_arm_state(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(out.ArmState(now, False, "Not armed. Arm requested.", "idle", can_arm=True))
    rig.emit(out.Message(now, "info", "arm", "Ready not sent: the reason"))
    badge = rig.window.top_bar.arm_label
    assert badge.toolTip().startswith("Ready not sent: the reason")
    rig.emit(out.ArmState(now, True, "Armed (normal arm).", "armed", now + 300 * S, None, True))
    assert badge.text() == "ARMED 300 s" and "not sent" not in badge.toolTip()


def test_other_messages_do_not_change_the_arm_badge() -> None:
    assert status.is_arm_not_sent(out.Message(0, "info", "arm", "Ready not sent: x"))
    assert status.is_arm_not_sent(out.Message(0, "info", "arm", "Bench arm not sent: x"))
    assert not status.is_arm_not_sent(out.Message(0, "info", "tee", "Ready not sent: x"))
    assert not status.is_arm_not_sent(out.Message(0, "info", "arm", "User extension not sent"))
    # The user activity only extends: it is no request to arm.
    extension = "Extension by a key not sent: A stop waits for the confirmation of the controller."
    assert not status.is_arm_not_sent(out.Message(0, "info", "arm", extension))
    # While the strobe can be armed, the text of the arm state stays.
    armed = out.ArmState(0, True, "Armed (normal arm).", "armed", 300 * S, None, True)
    view = status.arm_view(armed, 0, wall_now_s=0.0, not_sent="Ready not sent: x")
    assert view.detail.startswith("Armed (normal arm).")


def test_tee_ready_only_while_the_strobe_can_be_armed(rig: UiRig) -> None:
    """Verification finding X7: the core kept the gate "open" after the arm manager ended
    the arm (link lost); the indicator showed "TEE READY" with the arm state idle."""
    rig.start()
    now = rig.clock.value
    label = rig.window.tee_panel
    rig.emit(out.ArmState(now, True, "Armed (normal arm).", "armed", now + 300 * S, None, True))
    rig.emit(fake.tee_event("placed", gate="open", watch=True, lit=True))
    assert label.state_text == ts.GATE_OPEN_TEXT
    rig.emit(out.ArmState(now, False, "Not armed.", "idle", can_arm=True))
    assert label.state_text == ts.PLACED_TEXT
    assert ts.GATE_OPEN_DETAIL not in label.toolTip()
    # A doubt about the arm state: the gate value counts again.
    unconfirmed = out.ArmState(
        now, False, "Possibly armed.", "armed", now + 300 * S, None, True, unconfirmed=True
    )
    rig.emit(unconfirmed)
    assert label.state_text == ts.GATE_OPEN_TEXT


def test_a_stale_status_with_an_open_gate_is_not_tee_ready() -> None:
    """The core of round 2 reports an old status as "stale" while frames are due. The
    indicator says that there is no tee image; the tooltip says that the gate is open."""
    view = ts.tee_indicator(fake.tee_event("stale", gate="open", watch=True, lit=True), True)
    assert view.text == ts.NO_IMAGE_TEXT and view.colour != style.PASS
    assert ts.GATE_OPEN_STALE_DETAIL in view.detail
    assert ts.GATE_OPEN_DETAIL not in view.detail


def test_an_event_without_config_keeps_the_remembered_settings(rig: UiRig) -> None:
    """Re-check finding N2 (UI side): the core of round 2 sends ``TeeEvent.config`` None
    until a ``SetTeeWatch`` or the settings of session.json. The remembered settings stay the
    base of the windows."""
    rig.start()
    remembered = cmd.SetTeeWatch(
        True, TeeWatchConfig(zones={"a": TeeZone(640, 420, 40)}, ball_r_ref_px={"a": 18.0})
    )
    rig.proxy.remembered_tee_watch = remembered
    rig.emit(fake.tee_event("no_ball", config=None))
    assert rig.proxy.tee_watch is None
    assert tee.base_tee_watch(rig.proxy) == (remembered, "remembered")
    # A config of the core (a SetTeeWatch of this session, or session.json) is the base.
    session = TeeWatchConfig(zones={"b": TeeZone(600, 400, 30)})
    rig.emit(fake.tee_event("no_ball", config=session, config_enabled=True))
    assert tee.base_tee_watch(rig.proxy) == (cmd.SetTeeWatch(True, session), "session")
