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
from flopshot.core.impact_offset import (
    Distance,
    OffsetLearning,
    ShotTimes,
    shot_distance,
    shot_times,
)
from flopshot.core.offset_learning import OLD_FIRMWARE_TEXT
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.sim import records
from flopshot.sim import settings as cfg
from flopshot.ui.profiles import defaults_profile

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


def test_the_app_sends_the_distance_between_two_shots_of_an_arm(
    tmp_path: Path, arm_sim_setup: SimSetup
) -> None:
    """Protocol 11 (issue #625): the arm continues, and the record of a shot has the value that the
    shot used."""
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    ctl.settings.update(
        club_auto=2, club_flash_count=4, mic_wait_ms=150, impact_margin_us=0, impact_offset_mm=50
    )
    ctl.club_pass_after_us = PASS_US
    app, events = start(tmp_path, s)
    try:
        before = offset_sets(s)
        shots(s, events, 3)
        wait_for(lambda: last(events).present_mm not in (None, 50))
        learned = last(events).learned_mm
        assert learned is not None and abs(learned - 79) <= 2
        assert ctl.armed and ctl.settings["impact_offset_mm"] == learned
        assert offset_sets(s)[len(before) :] == [f"set impact_offset_mm {learned}"]
        shots(s, events, 1, first=4)
        records_ = [e.record for e in events.of(out.RecordCompleted, lambda e: e.kind == "shot")]
        used = [r.controller_record["settings"]["impact_offset_mm"] for r in records_]
        assert used == [50, 50, 50, learned]
        for r, mm in zip(records_, used, strict=True):
            c = r.controller_record
            way = c["impact_pred_us"] - c["club_pass_us"]
            assert abs(way - mm * 1000 / c["club_speed_mps"]) <= 2
    finally:
        app.end()


def test_the_app_learns_the_distance_and_sends_it_after_the_arm(tmp_path: Path) -> None:
    """Protocol 10: the controller refuses the value while the strobe is armed."""
    s = make_sim_setup(seed=13, proto=10)
    ctl = s.server.controller
    ctl.settings["lockout_ms"] = 100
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
        s.close()


def test_the_learning_stays_at_the_true_distance_when_later_estimates_are_late() -> None:
    """The closed loop: the controller of the simulator (its plan and its record), the learning and
    the next shots with the learned value. The estimates until the impact are good, and those after
    it are 3 ms later. Without the frozen estimate in the record, the distance goes to 20 mm and
    the flashes come too early (review of pull request 620)."""
    true_mm, mps, passed = 50, 10.0, 60_000
    impact = passed + true_mm * 100
    estimates = tuple(
        records.Estimate(at, passed + (3000 if at > impact else 0), mps)
        for at in range(31_000, 80_000, 5000)
    )
    settings = cfg.default_settings(10)
    settings.update(club_auto=2, camera_sync="delay", mic_wait_ms=150, impact_offset_mm=true_mm)
    learning = OffsetLearning(true_mm)
    errors = []
    for number in range(1, 41):
        at = number * 1_000_000
        run = records.ShotRun(
            number, "radar", at, at, at + impact, 0, dict(settings), 15_000, proto=10,
            club_estimates=estimates,
        )  # fmt: skip
        record = records.shot_head(run, cameras=False)
        errors.append(record["flash_us"][0] - at - impact)
        times = shot_times(record)
        assert isinstance(times, ShotTimes)
        found = shot_distance(times, None)
        assert isinstance(found, Distance)
        learning.set(number, found)
        settings["impact_offset_mm"] = (
            learning.to_send(settings["impact_offset_mm"]) or (settings["impact_offset_mm"])
        )
    assert abs(settings["impact_offset_mm"] - true_mm) <= 2
    assert max(map(abs, errors)) <= 200


def test_the_app_learns_from_the_estimate_that_the_flashes_used(
    tmp_path: Path, arm_sim_setup: SimSetup
) -> None:
    """The same with the threads of the app and the test hook ``club_estimates``."""
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    ctl.settings.update(club_auto=2, club_flash_count=4, mic_wait_ms=150)
    passed = 60_000 - 3937  # 50 mm at 12.7 m/s before the sound
    ctl.club_estimates = tuple(
        records.Estimate(at, passed + (3000 if at > passed else 0), 12.7)
        for at in range(31_000, 80_000, 5000)
    )
    app, events = start(tmp_path, s)
    try:
        shots(s, events, 3)
        wait_for(lambda: last(events).shots == 3)
        assert last(events).learned_mm == 50 and last(events).waiting_mm is None
    finally:
        app.end()


@pytest.mark.parametrize("proto", [9, 10, 11])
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


# ----- a mic_wait_ms that is too short (issue #625) ----------------------------------------------


#: The values of 0.15.0 that make a warning possible (the tests do not depend on its defaults).
CURVE = {"club_auto": 2, "mic_wait_ms": 200, "impact_margin_us": 5000}


def wait_warnings(events: Events) -> list[str]:
    return [e.text for e in events.of(out.Message) if e.level == "warning" and "Warning:" in e.text]


@pytest.mark.parametrize(("firmware", "flashes"), [("0.12.0", 0), ("0.15.0", 7)])
def test_the_user_sees_that_an_old_profile_gives_no_ball_flash(
    tmp_path: Path, arm_sim_setup: SimSetup, firmware: str, flashes: int
) -> None:
    """The defaults of 0.12.0 have ``mic_wait_ms`` 50 and no ``club_auto``. A good profile gives
    7 flashes (the row of the flash table for this speed) and no warning."""
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    ctl.club_pass_after_us = PASS_US
    ctl.settings.update(CURVE)
    values = dict(defaults_profile(firmware).controller)
    values |= CURVE if flashes else {}
    values.pop("camera_sync", None)
    app, events = start_app(tmp_path, s)
    try:
        app.command(cmd.ApplySettings(values))
        assert events.wait(out.SettingsApplied)[-1].ok
        push_ready(app)
        arm_state(events, "armed")
        shot(s, events, 1)
        (record,) = [e.record for e in events.of(out.RecordCompleted) if e.kind == "shot"]
        assert len(record.controller_record["flash_us"]) == flashes
        shown = [cfg.CLUB_CURVE_WAIT in text for text in wait_warnings(events)]
        assert shown == ([] if flashes else [True])
    finally:
        app.end()


def test_the_user_sees_that_a_learned_distance_is_too_long(
    tmp_path: Path, arm_sim_setup: SimSetup
) -> None:
    """More than 128 mm with ``mic_wait_ms`` 200."""
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    ctl.settings.update(CURVE, impact_offset_mm=125)
    ctl.club_pass_after_us = 46_000  # 14 ms before the sound: 178 mm with 12.7 m/s
    app, events = start(tmp_path, s)
    try:
        shots(s, events, 8)
        wait_for(lambda: last(events).shots == 8 and last(events).waiting_mm is None)
        assert last(events).present_mm == ctl.settings["impact_offset_mm"] > 140
        (text,) = wait_warnings(events)
        assert cfg.CLUB_CURVE_WAIT in text
    finally:
        app.end()
