"""Second arm review (arm-recheck): the session start stop, Esc then R during an extension, the
arm guard on the characters of a line, "not connected before the write", and the owner of an
arm acked during a stop.

The proofs of the review are here with the assertions inverted (finding 1 in the UI part is
in test_ui_arm_recheck.py).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, Rig, S, make_hello, relation
from integration_rig import start_app
from test_core_arm import Controller, after_start, armed_rig, last_arm, make
from test_core_arm_sim import sent

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import NOT_SENT_ERRORS, TAG_ARM, TAG_STOP
from flopshot.core.safety import ArmLink
from flopshot.link.client import (
    GUARD_CHARS,
    CommandRefused,
    LinkDisconnected,
    LinkNotConnected,
    LinkReady,
    NotConnectedNotSent,
    RequestTimeout,
    unsafe_chars,
)
from flopshot.link.protocol import dumps_record
from flopshot.runner.simulate import SimSetup


def _hook(rig: Rig, ctl: Controller, on: Any) -> Any:
    """``on(command)`` runs while the command is on its way, before the fake firmware does it.
    It can return an exception: the request raises it (the firmware got nothing)."""
    inner = ctl.request

    def wrapped(command: str, timeout: float | None = None) -> Any:
        extra = on(command)
        if isinstance(extra, Exception):
            raise extra
        return inner(command, timeout)

    rig.link.request = wrapped  # type: ignore[method-assign]
    return inner


def _link_ready(rig: Rig) -> None:
    """LinkReady without running the jobs."""
    now = rig.clock.now_ns()
    rig.core.handle(LinkReady(now, make_hello(BOOT), relation(BOOT, 0, now)))


def _armed_by_an_earlier_app(rig: Rig, seconds: int = 300) -> Controller:
    """The controller is armed when the session starts (a crashed app, an earlier session)."""
    ctl = Controller(rig)
    ctl.mode = "normal"
    ctl.end_ns = rig.clock.now_ns() + seconds * S
    return ctl


# ====================================================================== finding 1: the start


def test_a_new_session_does_not_say_not_armed_before_the_start_stop(tmp_path: Path) -> None:
    """Review arm-recheck finding 1 (core part): the controller is armed at the session start.
    The arm manager says "stopped" and unconfirmed (not "idle") until the controller confirms
    the stop that it sends at the first link ready."""
    rig = Rig(tmp_path)
    ctl = _armed_by_an_earlier_app(rig)
    rig.core.arm.publish()
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("stopped", False, True)
    assert not state.can_arm and "not known" in state.text
    rig.ready()
    assert rig.stop_jobs.tags == [TAG_STOP] and rig.arm_jobs.tags == []  # the first command
    assert rig.link.commands == ["get", "stop"] and not ctl.armed
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("idle", False, False)
    assert state.can_arm


def test_each_arm_state_before_the_confirmation_is_stopped_and_unconfirmed(
    tmp_path: Path,
) -> None:
    rig = Rig(tmp_path)
    _armed_by_an_earlier_app(rig)
    rig.core.arm.publish()
    _link_ready(rig)  # the stop is in the queue, not done
    rig.core.check_disk()
    rig.core.handle(cmd.SetArmTime(120))
    before = rig.of(out.ArmState)
    assert before and all(s.state == "stopped" and s.unconfirmed for s in before)
    rig.run_jobs()
    assert last_arm(rig).state == "idle" and not last_arm(rig).unconfirmed


def test_r_before_the_confirmation_sends_the_start_stop_first(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    ctl = _armed_by_an_earlier_app(rig, seconds=600)
    _link_ready(rig)
    rig.core.handle(cmd.Ready())
    state = last_arm(rig)
    assert state.state == "stopped" and state.unconfirmed  # not known yet: no "NOT ARMED"
    rig.run_jobs()
    assert rig.stop_jobs.tags == [TAG_STOP] and rig.arm_jobs.tags == [TAG_ARM]
    assert rig.link.commands[-2:] == ["stop", "ready 300"]  # the stop first on the wire
    assert after_start(rig) == ["ready 300"] and ctl.armed
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("armed", True, False)


def test_the_start_stop_fails_then_goes_again_at_the_next_link_ready(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    ctl = _armed_by_an_earlier_app(rig)
    ctl.stop_error = RequestTimeout("no ack for 'stop'")
    rig.ready()
    assert rig.stop_jobs.tags == [TAG_STOP, TAG_STOP]  # one more at once, then it waits
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("stopped", False, True)
    ctl.stop_error = None
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "gone"))
    assert last_arm(rig).unconfirmed
    rig.ready()
    assert rig.link.commands[-1] == "stop" and not ctl.armed
    assert (last_arm(rig).state, last_arm(rig).unconfirmed) == ("idle", False)


def test_r_after_a_failed_start_stop_and_an_arm_not_sent_keeps_maybe_armed(
    tmp_path: Path,
) -> None:
    """R ends the stop intention, but not the unknown state of the session start."""
    rig = Rig(tmp_path)
    ctl = _armed_by_an_earlier_app(rig)
    ctl.stop_error = RequestTimeout("no ack for 'stop'")
    rig.ready()

    def on(command: str) -> Exception | None:
        return NotConnectedNotSent("the link is not connected") if command == "ready 300" else None

    _hook(rig, ctl, on)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    state = last_arm(rig)
    assert not rig.core.arm.stop_pending and ctl.armed
    assert (state.state, state.armed, state.unconfirmed) == ("stopped", False, True)


def test_a_state_record_with_ready_at_the_start_shows_stop_sent_still_armed(
    tmp_path: Path,
) -> None:
    rig = Rig(tmp_path)
    ctl = _armed_by_an_earlier_app(rig, seconds=41)
    ctl.stop_error = RequestTimeout("no ack for 'stop'")
    rig.state_ready(seconds=41)  # the controller tells its arm (before the stop)
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("stopped", True, True)
    assert state.arm_end_ns is not None
    ctl.stop_error = None
    rig.ready()
    assert not ctl.armed and last_arm(rig).state == "idle"


def test_a_fault_at_the_start_stays_unconfirmed_until_the_stop_is_confirmed(
    tmp_path: Path,
) -> None:
    rig = Rig(tmp_path)
    ctl = _armed_by_an_earlier_app(rig)
    ctl.stop_error = RequestTimeout("no ack for 'stop'")
    rig.feed([dumps_record({"t": "fault", "text": "FAULT: test"})])
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("fault", False, True)
    ctl.stop_error = None
    rig.ready()
    state = last_arm(rig)
    assert (state.state, state.unconfirmed) == ("fault", False) and not ctl.armed


def test_600_s_after_the_start_an_earlier_arm_has_ended(tmp_path: Path) -> None:
    """No link: no confirmation. Firmware rule R5: an arm is 600 s at most."""
    rig = Rig(tmp_path)
    rig.core.arm.publish()
    start = rig.clock.now_ns() / S
    rig.at(start + 600.0)
    assert last_arm(rig).unconfirmed and last_arm(rig).state == "stopped"
    rig.at(start + 603.0)
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("idle", False, False)
    assert not rig.core.arm.stop_pending
    assert "session start ended" in state.text


def test_the_end_of_an_assumed_arm_does_not_confirm_the_start(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    ctl = _armed_by_an_earlier_app(rig)
    ctl.stop_error = RequestTimeout("no ack for 'stop'")
    rig.ready()

    def on(command: str) -> Exception | None:
        return RequestTimeout("no ack") if command == "ready 300" else None

    _hook(rig, ctl, on)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    state = last_arm(rig)
    assert state.armed and state.unconfirmed  # possibly done
    rig.at(rig.clock.now_ns() / S + 303.0)  # its arm time ended; the start is still unknown
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("stopped", False, True)


# ====================================================================== finding 2


def test_r_after_esc_while_an_extension_is_on_its_way_arms(tmp_path: Path) -> None:
    """Review arm-recheck finding 2 (proof A inverted): R after Esc while a user extension
    waits for its ack was lost (``_user_pending`` stayed True)."""
    rig, ctl = armed_rig(tmp_path)
    rig.at(10.0)
    done: list[int] = []

    def on(command: str) -> None:
        if command == "ready 300" and not done:
            done.append(1)
            rig.core.handle(cmd.Stop())  # Esc while the extension waits for its ack
            rig.core.handle(cmd.Ready())  # then R: the user wants the arm
        return None

    _hook(rig, ctl, on)
    rig.core.handle(cmd.Ready())  # user extension
    rig.run_jobs()
    assert after_start(rig)[-3:] == ["ready 300", "stop", "ready 300"]
    assert ctl.armed and last_arm(rig).armed and last_arm(rig).state == "armed"


# ====================================================================== finding 4


def test_not_connected_before_the_write_is_not_maybe_armed(tmp_path: Path) -> None:
    """Review arm-recheck finding 4 (proof G inverted)."""
    rig, ctl = make(tmp_path)

    def on(command: str) -> Exception | None:
        if command.startswith("ready"):
            return NotConnectedNotSent("the link is not connected")
        return None

    _hook(rig, ctl, on)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    state = last_arm(rig)
    assert not ctl.armed
    assert (state.state, state.armed, state.unconfirmed, state.arm_end_ns) == (
        "idle",
        False,
        False,
        None,
    )
    assert any("Ready not sent" in m for m in rig.messages("info"))
    assert state.can_arm  # the bench arm is not blocked for 300 s


def test_a_link_lost_after_the_write_is_still_possibly_done(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)

    def on(command: str) -> Exception | None:
        return LinkNotConnected("gone during the wait") if command.startswith("ready") else None

    _hook(rig, ctl, on)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    state = last_arm(rig)
    assert state.armed and state.unconfirmed


def test_the_client_tells_not_connected_before_the_write() -> None:
    from test_core_safety import _client

    assert NotConnectedNotSent in NOT_SENT_ERRORS
    assert issubclass(NotConnectedNotSent, LinkNotConnected)
    client = _client(True)
    arm = ArmLink(client)
    with pytest.raises(NotConnectedNotSent):
        arm.request("ready 300")
    with pytest.raises(NotConnectedNotSent):
        client.request("stop")
    with pytest.raises(NotConnectedNotSent):
        client.send_console("info")


# ====================================================================== finding 5


def test_an_arm_ack_during_a_stop_intention_is_not_the_apps_arm(tmp_path: Path) -> None:
    """Review arm-recheck finding 5: the ack of an arm that arrives while a stop waits."""
    rig, ctl = make(tmp_path)
    ctl.lose_state = True  # only the ack tells the arm

    def on(command: str) -> None:
        if command == "ready 300":
            rig.core.handle(cmd.Stop())  # Esc while the arm waits for its ack
        return None

    _hook(rig, ctl, on)
    rig.core.handle(cmd.Ready())
    (arm_done, *rest) = rig.arm_jobs.run()
    assert arm_done.tag == TAG_ARM and arm_done.error is None
    rig.core.handle(arm_done)
    assert rig.core.arm.stop_pending and not rig.core.arm.owned
    assert last_arm(rig).auto_end_ns is None
    for d in rest:
        rig.core.handle(d)
    rig.run_jobs()
    # The arm command crossed the stop (review N10 and N11: stop does not wait for it): one
    # more 'stop' after its ack.
    assert after_start(rig) == ["ready 300", "stop", "stop"]
    assert not ctl.armed and last_arm(rig).state == "idle"


# ====================================================================== finding 3


#: Lines that the firmware line reader or the argv split of esp_console turn into an arm
#: command (firmware 0.4.0 cmdline.c feed(); esp_console_split_argv).
FIRMWARE_ARM_TRICKS = [
    "re\x01ady 300",  # control bytes are ignored
    "rex\x08ady 300",  # backspace deletes
    "rex\x7fady 300",  # DEL deletes
    "reéady 300",  # non-ASCII bytes are ignored
    "re\x1b[Aady 300",  # escape sequences are skipped
    "info\x03ready 300",  # Ctrl-C forgets the line before it
    '"re"ady 300',  # quotes are removed
    're""ady 300',
    "re\\ady 300",  # a backslash escapes the next character
    "\tready 300",
    "ready\t300",
    "@7\tready 300",
    "fl\x00ash 1",
    " ready 300",
]


@pytest.mark.parametrize("line", FIRMWARE_ARM_TRICKS)
def test_the_guard_refuses_lines_with_characters_that_the_firmware_changes(line: str) -> None:
    from test_core_safety import _client

    assert unsafe_chars(line)
    client = _client(True)
    with pytest.raises(CommandRefused):
        client.request(line)
    with pytest.raises(CommandRefused):
        client.send_console(line)
    arm = ArmLink(client)
    with pytest.raises(CommandRefused):
        client.request(line, arm_key=arm._key)  # the key does not help


def test_the_guard_characters() -> None:
    assert " " in GUARD_CHARS and "~" in GUARD_CHARS and "!" in GUARD_CHARS
    for c in ('"', "\\", "\t", "\x7f", "\x00", "é"):
        assert c not in GUARD_CHARS
    assert unsafe_chars("set radar_threshold 7.5") == ""
    assert unsafe_chars("trig") == "" and unsafe_chars("dump 10") == ""


def test_without_the_guard_the_characters_are_not_checked() -> None:
    from test_core_safety import _client

    with pytest.raises(NotConnectedNotSent):
        _client(False).request("re\x01ady 300")


def test_arm_guard_in_capture_app(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    """Review arm-recheck finding 3 (the proof with the simulator, inverted): the guard let
    through lines that the firmware turns into 'ready 300'."""
    s = arm_sim_setup
    app, events = start_app(tmp_path, s)
    try:
        link = app.link
        assert link is not None
        for text in FIRMWARE_ARM_TRICKS:
            with pytest.raises(CommandRefused):
                link.request(text)
            with pytest.raises(CommandRefused):
                link.send_console(text)
        time.sleep(0.3)
        assert not s.server.controller.armed
        assert not [line for line in sent(s) if "ady" in line or "ash" in line]
        # The commands of the app still go.
        assert link.request("get").ok
        link.send_console("status")
    finally:
        app.end()
