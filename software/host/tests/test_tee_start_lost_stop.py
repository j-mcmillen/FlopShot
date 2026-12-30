"""Issue #594: the ``watch`` start record of the watch frames was lost, and the link is up. The
controller makes watch flashes that nobody can use, and no health check sees them. The app sends
``stop`` after some seconds, as for "No watch frames", and the user pushes R to arm again.

The rig of tests/test_tee_core.py (a manual clock, a fake link); the last test uses the real core
with its threads and the simulated controller.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from core_rig import tee_problems
from test_tee_core import DELAY_S, PERIOD_US, TeeRig
from test_tee_gate_proof import _hold_over, _now_s, _opened, _ready
from test_tee_integration import _gate, _sent_without_clock, _start, _wait
from test_tee_lost_start import _expire, _frame_pair, _lost_messages, _same, _watch_utc
from test_tee_review_fixes import _shot_lines
from test_tee_review_fixes2 import _tick_record
from test_watch_light import LightRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.tee import START_LOST_NO_TICK_S, START_LOST_STOP_S, TeeManager
from flopshot.link.client import LinkDisconnected, LinkReady, RequestTimeout
from flopshot.link.protocol import dumps_record
from flopshot.runner.simulate import SimSetup

STOP_S = 3.0  # not the constant: a change must fail
NO_TICK_S = 20.0
TEXT = (
    "No watch frames (the start of the watch frames was lost). The app stopped the strobe. "
    "Push R to arm again."
)


def _lost(tmp_path: Path, mode: str = "trigger") -> tuple[TeeRig, int]:
    """The end of the hold time; its ``watch`` start record is lost. The number of commands."""
    if mode == "trigger":
        t = _opened(tmp_path)
        _hold_over(t)
    else:
        t = TeeRig(tmp_path, mode=mode)
        t.enable()
        t.tick(1.1)
        t.arm()
    t.state(gate="closed", watch=True)
    t.start_us, t.frame_i = round((_now_s(t) + 0.005) * 1e6), 0
    return t, len(t.sent())


def _run(t: TeeRig, seconds: float, ticks: bool = True) -> None:
    """Time in steps of 0.1 s, with a tick record each second."""
    end = _now_s(t) + seconds
    while _now_s(t) < end - 0.05:
        t.tick(_now_s(t) + 0.1)
        since = _now_s(t) - t.start_us / 1e6
        if ticks and since >= 1.0 and round(since * 10) % 10 == 0:
            t.frame_i = round(since * 19)
            _tick_record(t)


def _down(t: TeeRig) -> LinkReady:
    hello, relation = t.core.hello, t.core.relation(t.core.boot_id)
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "gone"))
    return LinkReady(0, hello, relation)  # type: ignore[arg-type]


# ====================================================================== the stop


@pytest.mark.parametrize("mode", ["trigger", "stream"])
def test_one_stop_after_the_time(tmp_path: Path, mode: str) -> None:
    """Also in stream mode with watch flashes: they have the same ``watch`` records."""
    assert (START_LOST_STOP_S, START_LOST_NO_TICK_S) == (STOP_S, NO_TICK_S)
    t, n = _lost(tmp_path, mode)
    _run(t, STOP_S - 0.1)
    assert t.sent()[n:] == [] and not tee_problems(t.rig)
    _run(t, 0.2)
    assert t.sent()[n:] == ["stop"]
    [problem] = tee_problems(t.rig)
    assert (problem.kind, problem.text, problem.camera) == ("start_lost", TEXT, None)
    _run(t, 30.0, ticks=False)
    assert [c for c in t.sent()[n:] if not c.startswith(("set", "get"))] == ["stop"]
    assert [m.text for m in t.rig.of(out.Message) if m.level == "error"] == [TEXT]
    assert len(tee_problems(t.rig)) == 1 and not t.rig.of(out.FaultRaised)
    arm = t.rig.of(out.ArmState)[-1]
    assert not arm.armed and arm.state == "idle" and arm.can_arm
    assert "Cause: a problem of the tee watcher. Push R to arm again." in arm.text
    event = t.tee_events()[-1]
    assert event.flash_ok is False and event.gate is None and not event.watch
    assert event.reason == TEXT.replace(" The app stopped the strobe.", "")


def test_the_next_ready_arms_and_the_gate_opens(tmp_path: Path) -> None:
    t, _ = _lost(tmp_path)
    _run(t, STOP_S + 0.1)
    n = len(t.sent())
    t.arm()
    assert t.sent()[-1] == "ready 300" and t.tee_events()[-1].flash_ok is None
    t.watch_start(_now_s(t) + 0.005)
    t.state(gate="closed", watch=True)
    t.watch_frames(2.0)
    assert t.sent()[n:].count("ball present") == 1 and t.core.tee.gate == "open"
    assert len(tee_problems(t.rig)) == 1 and "stop" not in t.sent()[n:]


def test_a_stop_without_an_answer(tmp_path: Path) -> None:
    """The arm manager sends the ``stop`` again one time (its rule for each ``stop``); the time of
    the lost start record sends no other one. After R, the state has its time again."""
    t, n = _lost(tmp_path)
    t.rig.link.replies["stop"] = RequestTimeout("no ack")
    _run(t, 20.0)
    assert t.sent()[n:] == ["stop", "stop"] and len(tee_problems(t.rig)) == 1
    assert t.rig.of(out.ArmState)[-1].state == "stopped" and t.rig.of(out.ArmState)[-1].armed
    del t.rig.link.replies["stop"]
    _ready(t)
    t.state(gate="closed", watch=True)
    n = len(t.sent())
    _run(t, STOP_S - 0.2)
    assert t.sent()[n:] == []
    _run(t, 0.4)
    assert t.sent()[n:] == ["stop"] and len(tee_problems(t.rig)) == 2


def test_no_stop_between_a_ready_and_its_answer(tmp_path: Path) -> None:
    """The first ``stop`` had no answer. R ends its intention: the old time sends no new one."""
    t, n = _lost(tmp_path)
    t.rig.link.replies["stop"] = RequestTimeout("no ack")
    _run(t, 10.0)
    t.core.handle(cmd.Ready())  # its job does not run yet
    for _ in range(5):
        t.rig.at(_now_s(t) + 0.1)
    assert len(tee_problems(t.rig)) == 1 and not t.core.arm.stop_pending


# ====================================================================== no stop


@pytest.mark.parametrize("late_s", [0.5, 2.9, 10.0])
def test_a_late_start_record_repairs_the_state(tmp_path: Path, late_s: float) -> None:
    """The link stood still: no record came, also no tick record. The start record comes late."""
    t, n = _lost(tmp_path)
    _run(t, late_s, ticks=False)
    rec = {"t": "watch", "ev": "start", "start_us": t.start_us, "period_us": PERIOD_US}
    t.rig.feed([dumps_record({**rec, "flash_div": 2, "width_us": 12})])
    t.frame_i = round((_now_s(t) - t.start_us / 1e6) / (PERIOD_US / 1e6))
    t.watch_frames(4.0)
    assert t.sent()[n:] == ["ball present"] and not tee_problems(t.rig)


def test_without_a_tick_record_the_stop_comes_later(tmp_path: Path) -> None:
    t, n = _lost(tmp_path)
    _run(t, NO_TICK_S - 0.1, ticks=False)
    assert t.sent()[n:] == []
    _run(t, 0.2, ticks=False)
    assert t.sent()[n:] == ["stop"] and len(tee_problems(t.rig)) == 1


@pytest.mark.parametrize("end", ["watch stop", "gate open", "idle"])
def test_no_stop_when_the_state_ended(tmp_path: Path, end: str) -> None:
    t, n = _lost(tmp_path)
    _run(t, 2.5)
    if end == "watch stop":
        t.watch_stop("calframes")
    elif end == "gate open":
        t.state(gate="open", watch=False)
    else:
        t.rig.feed([dumps_record({"t": "state", "state": "idle", "reason": "end of arm time"})])
    _run(t, 30.0, ticks=False)
    assert "stop" not in t.sent()[n:] and not tee_problems(t.rig)


def test_a_lost_link(tmp_path: Path) -> None:
    """No ``stop`` while the link is down. When it is back, the time starts with the first record
    that shows the state again."""
    t, n = _lost(tmp_path)
    _run(t, 2.5)
    ready = _down(t)
    _run(t, 60.0, ticks=False)
    assert t.sent()[n:] == []
    t.core.handle(ready)
    t.rig.run_jobs()
    _run(t, 4.0, ticks=False)  # no record tells the state yet
    assert t.sent()[n:] == []
    t.frame_i = 1000
    _tick_record(t)
    _run(t, STOP_S - 0.1)
    assert t.sent()[n:] == [] and t.tee_events()[-1].gate_known
    _run(t, 0.2)
    assert t.sent()[n:] == ["stop"] and len(tee_problems(t.rig)) == 1


def test_a_stop_of_the_user_is_the_only_one(tmp_path: Path) -> None:
    t, n = _lost(tmp_path)
    _run(t, 2.5)
    t.core.handle(cmd.Stop())
    _run(t, 10.0)
    assert t.sent()[n:].count("stop") == 1 and not tee_problems(t.rig)


def test_stream_mode_without_watch_flashes_has_no_watch_records(tmp_path: Path) -> None:
    t = TeeRig(tmp_path, mode="stream")
    t.enable(lit=False)
    t.tick(1.1)
    t.arm()
    n = len(t.sent())
    for _ in range(300):
        t.tick(_now_s(t) + 0.1)
    assert "stop" not in t.sent()[n:] and not tee_problems(t.rig)
    assert t.core.tee._no_start_ns is None


def test_the_setup_light_keeps_its_own_check(tmp_path: Path) -> None:
    """Without pictures with light, ``WatchLight`` stops its arm after 4 s, with its text."""
    t = LightRig(tmp_path)
    t.focus()
    t.do(cmd.SetWatchLight("calibration", True), cmd.Ready())
    t.state(gate="closed", watch=True)
    t.start_us = t.rig.clock.now_ns() // 1000
    n = len(t.sent())
    _run(t, 3.8)
    assert t.core.tee.light_arm and t.sent()[n:] == []
    _run(t, 0.6)
    assert t.sent()[n:].count("stop") == 1 and not tee_problems(t.rig)


# ====================================================================== the frames and a shot


def test_the_frames_of_the_state(tmp_path: Path) -> None:
    """The rule of issue #585 with the ``stop`` of the app: the first 2 frames of each camera are
    orphan frames, and the ``stop`` ends the time span: a later frame is an orphan frame."""
    t, _ = _lost(tmp_path)
    p = PERIOD_US / 1e6
    for _ in range(80):
        if tee_problems(t.rig):
            break
        t.watch_frames(p)
        if t.frame_i % 19 == 0:
            _tick_record(t)
    t.tick(_now_s(t) + 0.5)
    later = _frame_pair(t)
    assert _same(_expire(t), _watch_utc(t, 0, 1), later)
    assert len(_lost_messages(t)) == 1


def test_the_record_of_the_shot_before_is_complete(tmp_path: Path) -> None:
    """The gate is closed in this state, thus no shot starts. The records of a shot before it can
    still be on their way: the ``stop`` does not end the record."""
    t = _opened(tmp_path)
    trigger_s = _now_s(t) + 1.0
    t.tick(trigger_s + DELAY_S)
    _frame_pair(t)
    lines = _shot_lines(t, trigger_s)
    t.rig.feed(lines[:-1], at_s=trigger_s + 0.2)
    t.tick(trigger_s + 0.65)
    t.state(gate="closed", watch=True)
    t.start_us = round(_now_s(t) * 1e6)
    _run(t, STOP_S + 0.1)
    assert t.sent()[-1] == "stop" and len(tee_problems(t.rig)) == 1
    t.rig.feed(lines[-1:])
    t.tick(_now_s(t) + 4.0)
    [rec] = t.rig.writer.records
    assert all(rec.cameras[c].frames[0].status == "ok" for c in ("a", "b"))


def _session(tmp_path: Path) -> list[str]:
    """4 shots, the end of the hold time, Stop, a new arm."""
    t = _opened(tmp_path)

    def open_again() -> None:
        t.state(gate="closed", watch=True)
        t.tick(_now_s(t) + 0.3)  # the start record is a little late
        t.watch_start(_now_s(t) + 0.005)
        for _ in range(100):
            t.watch_frames(PERIOD_US / 1e6)
            if t.frame_i % 19 == 0:
                _tick_record(t)
            if t.core.tee.gate == "open":
                break
        t.watch_stop()
        t.state(gate="open", watch=False)

    for k in range(4):
        trigger_s = _now_s(t) + 5.0
        t.tick(trigger_s + DELAY_S)
        _frame_pair(t)
        lines = [ln.replace('"id":1,', f'"id":{k + 1},') for ln in _shot_lines(t, trigger_s)]
        t.rig.feed(lines, at_s=trigger_s + 0.2)
        t.tick(trigger_s + 0.65)
        open_again()
    _hold_over(t)
    open_again()
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.tick(_now_s(t) + 1.0)
    t.arm()
    open_again()
    assert len(t.rig.writer.records) == 4 and not tee_problems(t.rig)
    return t.sent()


def test_a_normal_session_sends_the_same_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = _session(tmp_path / "now")
    monkeypatch.setattr(TeeManager, "_check_start_lost", lambda *a: None)  # as before #594
    assert now == _session(tmp_path / "before")
    assert now.count("ball present") == 7 and [c for c in now if c == "stop"][1:] == ["stop"]


# ====================================================================== the simulated controller


def test_the_simulated_controller_stops(tmp_path: Path, tee_sim_setup: SimSetup) -> None:
    s = tee_sim_setup
    sim = s.server.controller
    app, events, _ = _start(tmp_path, s)
    try:
        app.command(cmd.Ready())
        events.wait(out.TeeEvent, pred=_gate("open"), timeout=15)
        _wait(lambda: app.core is not None and app.core.tee._gate_ok, what="the ok ack")
        time.sleep(0.6)
        n = len(_sent_without_clock(app))
        s.server.faults.drop_filter = lambda kind, line: '"ev":"start"' in line
        t0 = time.monotonic()
        sim._close_gate()  # the end of ball_hold_s
        [problem] = events.wait(out.TeeWatchProblem, timeout=20)
        assert time.monotonic() - t0 >= STOP_S - 0.1 and problem.kind == "start_lost"
        _wait(lambda: not sim.armed, what="the disarm")
        s.server.faults.drop_filter = None
        time.sleep(1.0)
        assert _sent_without_clock(app)[n:] == ["stop"]
        opened = sum(e.gate == "open" for e in events.of(out.TeeEvent))
        app.command(cmd.Ready())
        _wait(
            lambda: sum(e.gate == "open" for e in events.of(out.TeeEvent)) > opened,
            timeout=15,
            what="the gate opens in the new arm",
        )
        assert len(events.of(out.TeeWatchProblem)) == 1
    finally:
        s.server.faults.drop_filter = None
        app.command(cmd.Stop())
        time.sleep(0.5)
        app.end()
