"""A watch ``set`` straight after ``stop`` in the simulator (found by CI for issue #356).

Firmware settings.c ``settings_set``: with the strobe disarmed and the sequencer not IDLE yet,
the console waits for IDLE (at most 2.5 s) and then does the ``set``. The simulator refused it
when the line came from the console queue: the thread of the sequencer ran the line, so the
sequencer could not go to IDLE during the wait.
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
