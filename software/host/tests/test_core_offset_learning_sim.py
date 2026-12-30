"""The learning of the distance from the radar to the impact with the threads of the app and the
simulated controller (issue #546). The simulated controller is not the firmware."""

from __future__ import annotations

from pathlib import Path

import pytest
from integration_rig import Events, start_app
from test_core_arm_sim import arm_state, push_ready, shot, wait_for

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.core.offset_learning import OLD_FIRMWARE_TEXT
from flopshot.runner.simulate import SimSetup, make_sim_setup

#: The club passes the radar 10 ms before the sound: 127 mm with 12.7 m/s.
PASS_US = 50_000


def offset_sets(s: SimSetup) -> list[str]:
    lines = [x.split(" ", 1)[1] for x in list(s.server.controller.lines_received) if x[0] == "@"]
    return [x for x in lines if x.startswith("set impact_offset_mm") or x == "stop"]


def shots(s: SimSetup, events: Events, count: int, first: int = 1) -> None:
    for number in range(first, first + count):
        shot(s, events, number)
        wait_for(lambda: s.server.controller.seq == "ready")


def last(events: Events) -> out.ImpactOffsetStatus:
    return events.of(out.ImpactOffsetStatus)[-1]


def start(
    tmp_path: Path, s: SimSetup, params: SessionParams | None = None
) -> tuple[CaptureApp, Events]:
    app, events = start_app(tmp_path, s, params=params)
    app.command(cmd.SetArmTime(600))
    push_ready(app)
    arm_state(events, "armed")
    return app, events


def test_the_app_learns_the_distance_and_sends_it_after_the_arm(
    tmp_path: Path, arm_sim_setup: SimSetup
) -> None:
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    ctl.settings.update(club_auto=2, club_flash_count=4, mic_wait_ms=150)
    ctl.club_pass_after_us = PASS_US
    app, events = start(tmp_path, s)
    try:
        before = offset_sets(s)
        shots(s, events, 3)
        wait_for(lambda: last(events).waiting_mm is not None)
        status = last(events)
        assert (status.shots, status.start_mm, status.present_mm) == (3, 50, 50)
        assert status.learned_mm is not None and abs(status.learned_mm - 79) <= 2
        assert offset_sets(s) == before and ctl.armed  # it waits, and the app does not disarm
        # The user stops and arms again at once: the value is there before the arm.
        app.command(cmd.Stop())
        push_ready(app)
        arm_state(events, "armed", len(events.of(out.ArmState, lambda e: e.state == "armed")) + 1)
        wait_for(lambda: last(events).present_mm == status.learned_mm)
        assert ctl.settings["impact_offset_mm"] == status.learned_mm
        assert offset_sets(s)[len(before) :] == [
            "stop",
            f"set impact_offset_mm {status.learned_mm}",
        ]
        # The next shots use it: the prediction is nearer to the sound.
        shots(s, events, 1, first=4)
        wait_for(lambda: last(events).shots == 4)
    finally:
        app.end()


@pytest.mark.parametrize("proto", [9, 10])
def test_nothing_goes_with_an_old_controller_or_with_the_switch_off(
    tmp_path: Path, proto: int
) -> None:
    s = make_sim_setup(seed=13, proto=proto)
    ctl = s.server.controller
    ctl.settings.update(lockout_ms=100, club_flash_count=4, mic_wait_ms=150)
    ctl.settings["club_auto"] = 2 if proto >= 10 else 1
    ctl.club_pass_after_us = PASS_US
    params = SessionParams("integration", tmp_path, learn_offset=False)
    app, events = start(tmp_path, s, params if proto >= 10 else None)
    try:
        shots(s, events, 3)
        app.command(cmd.Stop())
        wait_for(lambda: not ctl.armed)
        push_ready(app)
        wait_for(lambda: ctl.armed)
        assert not [x for x in offset_sets(s) if x != "stop"]
        status = last(events)
        if proto < 10:
            assert (status.in_use, status.text, status.shots) == (False, OLD_FIRMWARE_TEXT, 0)
        else:
            assert (status.in_use, status.enabled, status.shots) == (True, False, 3)
    finally:
        app.end()
        s.close()
