"""Core: regression tests of the third app review (final check finding F6; the reviewer's
scene final/mytests/test_fin_stop.py::test_fin_extension_behind_ball_present_then_esc_then_r).
"""

from __future__ import annotations

import time

from test_core_stop_path import AT_ONCE_S, Rig, SlowLink

from flopshot.core.arm import TAG_AUTO, TAG_USER


def test_a_user_extension_that_waited_does_not_arm_after_a_stop() -> None:
    """F6: armed; 'ball present' waits 1.5 s for its ack; R (a user extension waits for the
    send lock); Esc; R again. The extension went after the stop from IDLE, without the tee
    watcher settings of an arm from IDLE. Now it is refused, and the second R arms with the
    settings."""
    link = SlowLink({"ball present": 1.5})
    rig = Rig(link)
    arm = rig.arm
    preps: list[str] = []

    def prep(safe):  # type: ignore[no-untyped-def]
        preps.append("prep")
        safe.request("get")
        return "PREP"

    try:
        rig.armed()
        rig.host.prep_fn = prep
        assert arm.ball_present()
        rig.pump_until(lambda: "ball present" in link.commands())
        arm.ready()  # the user extension: it waits behind 'ball present'
        time.sleep(0.1)
        esc = time.monotonic() - link.t0
        arm.stop("user")
        rig.pump_until(lambda: "stop" in link.commands() and arm._stops_out == 0, 1.0)
        assert link.time_of("stop") - esc < AT_ONCE_S
        arm.ready()  # the user arms again
        rig.pump_until(lambda: arm.owned and not arm._arm_running, 4.0)
        rig.pump(0.2)
        cmds = link.commands()
        after = cmds[cmds.index("stop") + 1 :]
        # Only the arm from IDLE: its settings first ('get'), then one arm command.
        assert after == ["get", "ready 300"], cmds
        assert preps == ["prep"] and rig.host.prepared == ["PREP"]
        assert any("User extension not sent" in m and "Push R" in m for m in rig.host.messages)
        assert arm.controller == "armed" and not arm.stop_pending
    finally:
        rig.close()


def test_the_send_check_refuses_extensions_of_an_old_arm_session() -> None:
    link = SlowLink({})
    rig = Rig(link)
    arm = rig.arm
    try:
        rig.armed()
        now = arm._arm_no
        assert arm._send_check(TAG_USER, now) == ""
        assert arm._send_check(TAG_AUTO, now) == ""
        assert "Push R" in arm._send_check(TAG_USER, now - 1)
        assert arm._send_check(TAG_AUTO, now - 1)
    finally:
        rig.close()


def test_r_after_esc_is_an_arm_from_idle_with_the_tee_settings() -> None:
    """F6: R in the ack time of the stop was a user extension of the session that the stop
    ended; it armed from IDLE without the tee watcher settings. Now it is an arm from IDLE:
    the settings go after the stop, then the arm command (R after Esc still arms: review
    arm-recheck finding 2)."""
    link = SlowLink({"stop": 0.3})
    rig = Rig(link)
    arm = rig.arm
    try:
        rig.armed()
        rig.host.prep_fn = lambda safe: (safe.request("get"), "PREP")[1]
        arm.stop("user")
        time.sleep(0.05)
        arm.ready()  # R while the stop waits for its ack
        rig.pump_until(lambda: arm.owned and not arm._arm_running, 4.0)
        cmds = link.commands()
        assert cmds[cmds.index("stop") :] == ["stop", "get", "ready 300"], cmds
        assert link.time_of("get") >= link.time_of("stop") + 0.3  # after the stop ack
        assert rig.host.prepared == ["PREP"]
        assert arm.controller == "armed" and not arm.stop_pending
    finally:
        rig.close()


def test_a_user_extension_whose_arm_time_ended_arms_with_the_tee_settings() -> None:
    """F6 and "R means arm": R while armed; the extension waits behind a 'ball present' that
    waits for its ack; meanwhile the arm time ends (state idle). The extension does not go as
    a plain 'ready' into the ended session: an arm from IDLE goes in its place, with the tee
    watcher settings first."""
    link = SlowLink({"ball present": 1.0})
    rig = Rig(link)
    arm = rig.arm
    try:
        rig.armed()
        rig.host.prep_fn = lambda safe: (safe.request("get"), "PREP")[1]
        assert arm.ball_present()
        rig.pump_until(lambda: "ball present" in link.commands())
        arm.ready()  # the user extension: it waits behind 'ball present'
        time.sleep(0.1)
        arm.on_state(rig.host.now_ns(), "idle", None, None, False, None)  # arm time ended
        rig.pump_until(lambda: arm.owned and not arm._arm_running, 4.0)
        rig.pump(0.2)
        cmds = link.commands()
        assert cmds[cmds.index("ball present") + 1 :] == ["get", "ready 300"], cmds
        assert rig.host.prepared == ["PREP"]
        assert any("arms again" in m for m in rig.host.messages)
        assert arm.controller == "armed"
    finally:
        rig.close()
