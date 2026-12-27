"""A watch ``set`` straight after ``stop`` in the simulator (found by CI for issue #356).

Firmware settings.c ``settings_set``: with the strobe disarmed and the sequencer not IDLE yet,
the console waits for IDLE (at most 2.5 s) and then does the ``set``. The simulator refused it
when the line came from the console queue: the thread of the sequencer ran the line, so the
sequencer could not go to IDLE during the wait. The wait does not need a ``stop``: a
``disarm``, a fault or the end of the arm time during a shot also disarms the strobe before the
sequencer is IDLE.
"""

from __future__ import annotations

import time

import pytest

from flopshot.link.protocol import Ack, State, parse_line
from flopshot.sim import settings as cfg
from flopshot.sim.controller import SimController
from flopshot.sim.output import SimFaults, SimOutput


def _controller(delay_s: float) -> tuple[SimController, list[object]]:
    items: list[object] = []
    out = SimOutput(SimFaults())
    out.send = lambda line, kind="", *a, **k: items.append(parse_line(line))  # type: ignore[assignment,method-assign]
    ctl = SimController(out, seed=1, stop_records_delay_s=delay_s)
    ctl.test_ready(300)
    return ctl, items


@pytest.mark.parametrize("queued", [True, False])
def test_a_watch_set_after_stop_waits_for_idle(queued: bool) -> None:
    ctl, items = _controller(0.05)
    ctl.handle_line("@1 stop")
    if queued:  # the console is busy: the thread of the sequencer runs the line
        ctl._console_until_us = ctl.clock.now_us() + 1000
    ctl.handle_line("@2 set watch_hz 5")
    ctl.handle_line("@3 set watch_hz 0")
    deadline = time.monotonic() + 5
    while ctl._console and time.monotonic() < deadline:
        time.sleep(0.002)
        ctl._step()  # as the thread of the sequencer
    acks = [i for i in items if isinstance(i, Ack)]
    assert [(a.req, a.ok) for a in acks] == [(1, True), (2, True), (3, True)]
    idle = next(k for k, i in enumerate(items) if isinstance(i, State) and i.state == "idle")
    assert idle < items.index(acks[1])  # IDLE first, then the ack of 'set'


def test_a_watch_set_is_refused_while_armed_and_after_the_longest_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctl, items = _controller(0.5)
    ctl.handle_line("@1 set watch_hz 5")  # armed: refused at once
    ctl.handle_line("@2 stop")
    monkeypatch.setattr("flopshot.sim.controller.SET_IDLE_WAIT_S", 0.02)
    ctl.handle_line("@3 set watch_hz 5")  # not IDLE after the longest wait
    acks = [i for i in items if isinstance(i, Ack)]
    assert [(a.req, a.ok) for a in acks] == [(1, False), (2, True), (3, False)]
    assert acks[0].text == acks[2].text == cfg.WATCH_IDLE_ONLY


def test_the_radar_detector_settings_change_only_in_idle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Firmware 0.11.0 (issue #413): the same rule and the same wait, with their own text."""
    ctl, items = _controller(0.5)
    ctl.handle_line("@1 set radar_direction 1")  # armed: refused at once
    ctl.handle_line("@2 set radar_threshold 7")  # not one of them: at any time
    ctl.handle_line("@3 stop")
    monkeypatch.setattr("flopshot.sim.controller.SET_IDLE_WAIT_S", 0.02)
    ctl.handle_line("@4 set radar_detector 0")  # not IDLE after the longest wait
    acks = [i for i in items if isinstance(i, Ack)]
    assert [(a.req, a.ok) for a in acks] == [(1, False), (2, True), (3, True), (4, False)]
    assert acks[0].text == acks[3].text == cfg.RADAR_IDLE_ONLY
    assert ctl.settings["radar_direction"] == -1 and ctl.settings["radar_detector"] == 1
    ctl.seq = "idle"
    for k, (text, ok) in enumerate(
        [("-1", True), ("0", True), ("1", True), ("-2", False), ("2", False), ("--1", False)], 5
    ):
        ctl.handle_line(f"@{k} set radar_direction {text}")
        ack = items[-1]
        assert isinstance(ack, Ack) and (ack.req, ack.ok) == (k, ok)
    assert ctl.settings["radar_direction"] == 1


def _disarm_in_a_shot(ctl: SimController, cause: str) -> None:
    ctl.handle_line("@1 trig")
    time.sleep(0.03)
    ctl._step()
    if cause == "disarm":
        ctl.handle_line("@2 disarm")
    elif cause == "fault":
        ctl.inject_fault()
    else:
        ctl._arm_end_us = ctl.clock.now_us()
    ctl._step()
    assert ctl.seq == "shot" and not ctl.armed


@pytest.mark.parametrize("queued", [True, False])
@pytest.mark.parametrize("cause", ["disarm", "fault", "arm time"])
def test_a_watch_set_waits_for_the_end_of_a_shot(cause: str, queued: bool) -> None:
    ctl, items = _controller(0.05)
    _disarm_in_a_shot(ctl, cause)
    if queued:
        ctl._console_until_us = ctl.clock.now_us() + 1000
    ctl.handle_line("@3 set watch_hz 5")
    deadline = time.monotonic() + 5
    while ctl._console and time.monotonic() < deadline:
        time.sleep(0.002)
        ctl._step()
    ack = next(i for i in items if isinstance(i, Ack) and i.req == 3)
    assert ack.ok and ctl.settings["watch_hz"] == 5
    idle = next(k for k, i in enumerate(items) if isinstance(i, State) and i.state == "idle")
    assert idle < items.index(ack)


def test_other_settings_do_not_wait_for_the_end_of_a_shot() -> None:
    ctl, items = _controller(0.05)
    _disarm_in_a_shot(ctl, "disarm")
    ctl.handle_line("@3 set lockout_ms 700")
    assert ctl.seq == "shot" and ctl.settings["lockout_ms"] == 700
    assert isinstance(items[-1], Ack) and items[-1].ok


def test_a_watch_set_in_a_shot_is_refused_after_the_longest_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("flopshot.sim.controller.SET_IDLE_WAIT_S", 0.02)
    ctl, items = _controller(0.05)
    ctl.settings["radar_post_ms"] = 5000  # a long shot
    _disarm_in_a_shot(ctl, "disarm")
    ctl.handle_line("@3 set watch_hz 5")
    ack = items[-1]
    assert isinstance(ack, Ack) and not ack.ok and ack.text == cfg.WATCH_IDLE_ONLY
    assert ctl.seq == "shot" and ctl.settings["watch_hz"] == 0
