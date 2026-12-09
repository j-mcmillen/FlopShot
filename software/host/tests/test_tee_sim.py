"""The simulated controller, protocol 3 (firmware 0.5.0, issues #53 and #54): the watch and
gate settings, rules R12 and R13, the watch frames and records, ``ball present``, ``ball
absent``, ``ball``, the new fields, and the switch to protocol 2.

The simulator is not the firmware. These tests check that it follows the contract.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import pytest
from conftest import ClientFactory, drain, wait_item

from flopshot.link.client import LineReceived, LinkClient
from flopshot.link.protocol import DumpEnd, DumpGated, Shot, State, Watch
from flopshot.sim import SimServer
from flopshot.sim import settings as cfg

WATCH_ON = ("watch_flash_div 2", "watch_hz 19", "ball_gate 1")
PERIOD_US = 1_000_000 // 19


def _until(cond: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.005)


def _set(c: LinkClient, *settings: str) -> None:
    for s in settings:
        r = c.request(f"set {s}")
        assert r.ok, r.text


def _record(c: LinkClient, kind: type, pred: Callable = lambda r: True) -> object:
    return wait_item(
        c.items,
        lambda it: isinstance(it, LineReceived) and isinstance(it.item, kind) and pred(it.item),
    ).item


def test_watch_settings_defaults_ranges_and_rules(
    sim: SimServer, make_client: ClientFactory
) -> None:
    c = make_client(sim)
    get = c.request("get")
    settings, ranges = get.ack.settings or {}, get.ack.ranges or {}
    assert {k: settings[k] for k in cfg.WATCH_NAMES} == {
        "watch_hz": 0,
        "watch_flash_div": 0,
        "watch_flash_width_us": 12,
        "ball_gate": 0,
        "ball_hold_s": 120,
    }
    assert ranges["watch_hz"] == [0, 20] and ranges["ball_hold_s"] == [10, 600]
    # The rate rule: watch_flash_div x period_us >= 101000 us; lower the rate first.
    _set(c, "watch_hz 19")
    r = c.request("set watch_flash_div 1")
    assert not r.ok and r.text.startswith("Refused: ") and "101000" in r.text
    _set(c, "watch_flash_div 2", "watch_hz 0", "watch_flash_div 1", "watch_hz 9")
    assert not c.request("set watch_hz 10").ok  # exactly 10 each second: refused
    _set(c, "watch_hz 0", "watch_flash_div 2")
    assert not c.request("set watch_hz 20").ok
    _set(c, "watch_hz 19")
    assert not c.request("set watch_flash_width_us 41").ok
    # Only in IDLE.
    assert c.request("ready 60").ok
    r = c.request("set ball_gate 1")
    assert not r.ok and r.text == cfg.WATCH_IDLE_ONLY
    assert c.request("set flash_count 4").ok  # the other settings: as before


def test_defaults_behave_as_firmware_0_4_0(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    assert c.request("ready 60").ok
    s = _record(c, State, lambda s: s.state == "ready")
    assert s.has_gate and s.gate is None and s.watch is False
    assert c.request("trig").ok
    shot = _record(c, Shot)
    assert shot.gate is None
    time.sleep(0.2)
    assert not [it for it in drain(c.items) if isinstance(getattr(it, "item", None), Watch)]


def test_watch_frames_gate_and_shot(sim: SimServer, make_client: ClientFactory) -> None:
    frames: list[tuple[int, bool]] = []
    sim.controller.on_watch_frame = lambda us, lit: frames.append((us, lit))
    c = make_client(sim)
    _set(c, *WATCH_ON)
    drain(c.items)
    assert c.request("ready 60").ok
    start = _record(c, Watch, lambda w: w.ev == "start")
    assert start.period_us == PERIOD_US and start.flash_div == 2 and start.width_us == 12
    s = _record(c, State, lambda s: s.watch is True)
    assert s.gate == "closed"
    tick = _record(c, Watch, lambda w: w.ev == "tick")
    assert tick.frames is not None and 15 <= tick.frames <= 21
    assert tick.flashes is not None and abs(tick.flashes - tick.frames / 2) <= 1
    assert tick.late == 0 and "late" in tick.raw
    # The schedule: frame i at start + i x period; lit frames at i mod 2 = 0.
    assert frames[0] == (start.start_us, True)
    for us, lit in frames[:20]:
        i, rest = divmod(us - start.start_us, PERIOD_US)
        assert rest == 0 and lit == (i % 2 == 0)
    # A gated trigger while the gate is closed.
    assert not sim.controller.inject_shot("radar")
    r = c.request("trig")
    assert not r.ok and r.text == "Refused: the ball gate is closed."
    # ball present: the watch frames stop, then the gate opens; the ack after that.
    r = c.request("ball present")
    assert r.ok and r.text == "Ball gate open for 120 s."
    stop = _record(c, Watch, lambda w: w.ev == "stop")
    assert stop.why == "ball present" and stop.gated == 2
    _record(c, State, lambda s: s.gate == "open" and s.watch is False)
    r = c.request("ball present")
    assert r.ok and r.text == "The ball gate is already open."
    assert "gate open" in c.request("ball").text
    # A shot: the gate closes at its start; after the lock-out the watch frames start again.
    assert sim.controller.inject_shot("radar")
    shot = _record(c, Shot)
    assert shot.gate == "open" and shot.settings is not None
    assert shot.settings["ball_gate"] == 1 and shot.settings["watch_hz"] == 19
    _record(c, Watch, lambda w: w.ev == "start")
    _record(c, State, lambda s: s.gate == "closed" and s.watch is True)
    assert sim.controller.gate_open is False


def test_ball_absent_and_hold_time(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    _set(c, *WATCH_ON)
    assert c.request("ready 60").ok
    assert c.request("ball present").ok
    assert c.request("ball absent").ok
    _record(c, State, lambda s: s.gate == "closed" and s.watch is True)
    assert c.request("ball absent").ok  # also when closed
    assert c.request("ball present").ok
    drain(c.items)
    sim.controller._gate_until_us = sim.controller.clock.now_us() + 100_000  # a short hold
    _record(c, State, lambda s: s.gate == "closed" and s.watch is True)
    assert not sim.controller.gate_open


@pytest.mark.parametrize(
    ("setup", "text"),
    [
        ((), "Refused: The strobe is not armed."),
        (("ready bench 30",), "Refused: a bench arm has no ball gate."),
        (("ready 60",), "Refused: ball_gate is 0."),
    ],
)
def test_ball_present_refusals(
    sim: SimServer, make_client: ClientFactory, setup: tuple[str, ...], text: str
) -> None:
    c = make_client(sim)
    for command in setup:
        assert c.request(command).ok
    r = c.request("ball present")
    assert not r.ok and r.text == text


def test_stop_ends_the_watch_and_closes_the_gate(
    sim: SimServer, make_client: ClientFactory
) -> None:
    c = make_client(sim)
    _set(c, *WATCH_ON)
    assert c.request("ready 60").ok
    _record(c, Watch, lambda w: w.ev == "start")
    assert c.request("stop").ok
    stop = _record(c, Watch, lambda w: w.ev == "stop")
    assert stop.why == "stop"
    idle = _record(c, State, lambda s: s.state == "idle")
    assert not idle.has_gate
    assert not sim.controller.watch_on and not sim.controller.gate_open


def test_dump_gated_record(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    _set(c, *WATCH_ON)
    assert c.request("ready 60").ok
    _record(c, Watch, lambda w: w.ev == "start")
    assert not sim.controller.inject_shot("radar")
    assert not sim.controller.inject_shot("mic")
    assert c.request("dump 2").ok
    gated = _record(c, DumpGated)
    assert [src for _, src in gated.gated] == ["radar", "mic"]
    _record(c, DumpEnd)


def test_protocol_2_switch(make_client: ClientFactory) -> None:
    server = SimServer(port=0, seed=5, proto=2)
    server.start()
    try:
        c = make_client(server)
        settings = c.request("get").ack.settings or {}
        assert not cfg.WATCH_NAMES & settings.keys()
        assert not c.request("set ball_gate 1").ok
        assert not c.request("ball present").ok
        assert c.request("ready 60").ok
        s = _record(c, State, lambda s: s.state == "ready")
        assert not s.has_gate
        assert c.request("trig").ok
        shot = _record(c, Shot)
        assert "gate" not in shot.raw
        assert c.request("dump 1").ok
        _record(c, DumpEnd)
    finally:
        server.close()


def test_record_lines_are_short(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    _set(c, *WATCH_ON)
    assert c.request("ready 60").ok
    _until(lambda: sim.controller.watch_frames_total > 25)
    lines = [it.line for it in drain(c.items) if isinstance(it, LineReceived)]
    watch_lines = [ln for ln in lines if '"t":"watch"' in ln]
    assert watch_lines and max(len(ln) for ln in watch_lines) < 4000
