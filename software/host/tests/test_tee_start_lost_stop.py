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
from core_rig import S, tee_problems
from test_tee_core import DELAY_S, PERIOD_US, TeeRig, _armed_and_watching
from test_tee_gate_proof import _held_ack, _hold_over, _now_s, _opened, _ready
from test_tee_integration import _gate, _sent_without_clock, _start, _wait
from test_tee_lost_start import (
    _dropped_events,
    _event,
    _expire,
    _frame_pair,
    _lost_messages,
    _same,
    _watch_utc,
)
from test_tee_review_fixes import _shot_lines
from test_tee_review_fixes2 import _tick_record
from test_watch_light import LightRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp
from flopshot.core.tee import START_LOST_NO_TICK_S, START_LOST_STOP_S, TeeManager
from flopshot.core.tee_lost import LOST_TEXT
from flopshot.link.client import LineReceived, LinkDisconnected, LinkReady, RequestTimeout
from flopshot.link.protocol import dumps_record, parse_line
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


def test_no_stop_for_a_ready_after_a_stop_on_its_way(tmp_path: Path) -> None:
    """The user pushes Stop, then R 2.9 s after the lost record. The answer of that ``stop`` is not
    there yet when the old time ends: the new Ready stays, and it arms."""
    t, n = _lost(tmp_path)
    _run(t, STOP_S - 0.1)
    t.core.handle(cmd.Stop())
    t.core.handle(cmd.Ready())
    for _ in range(5):
        t.rig.at(_now_s(t) + 0.1)  # the jobs of the two commands do not run yet
    assert not tee_problems(t.rig) and not t.core.arm.tee_stopped
    t.rig.run_jobs()
    sent = [c for c in t.sent()[n:] if not c.startswith(("set", "get"))]
    assert sent == ["stop", "ready 300"] and t.core.arm.controller == "armed"
    t.state(gate="closed", watch=True)
    t.watch_start(_now_s(t) + 0.005)
    t.watch_frames(5.0)
    assert t.sent()[-1] == "ball present" and not tee_problems(t.rig)


@pytest.mark.parametrize("answer_s", [0.0, 0.5])
def test_the_time_starts_again_at_ready(tmp_path: Path, answer_s: float) -> None:
    """R in the state only extends the arm. No ``stop`` while it is on its way."""
    t, n = _lost(tmp_path)
    _run(t, STOP_S - 0.1)
    t.core.handle(cmd.Ready())
    for _ in range(round(answer_s * 10)):
        t.rig.at(_now_s(t) + 0.1)
    assert t.sent()[n:] == [] and not tee_problems(t.rig)
    t.rig.run_jobs()
    _run(t, STOP_S - 0.2)
    assert t.sent()[n:] == ["ready 300"] and not tee_problems(t.rig)
    _run(t, 0.4)
    assert t.sent()[n:] == ["ready 300", "stop"] and len(tee_problems(t.rig)) == 1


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


def test_a_tick_of_an_earlier_state_does_not_count(tmp_path: Path) -> None:
    """The first lost start record had tick records. The second start record is only late, without
    a tick record: it has 20 s, not 3 s."""
    t, n = _lost(tmp_path)
    _run(t, 2.5)
    t.watch_stop("calibration")
    t.state(gate="closed", watch=False)
    t.tick(_now_s(t) + 0.5)
    t.state(gate="closed", watch=True)
    _run(t, 10.0, ticks=False)
    assert t.sent()[n:] == [] and not tee_problems(t.rig)
    t.watch_start(_now_s(t) + 0.005)
    t.watch_frames(4.0)
    assert t.sent()[n:] == ["ball present"] and not tee_problems(t.rig)


def test_no_stop_before_the_link_is_ready(tmp_path: Path) -> None:
    """The records can come before the link is ready: they show the state, but no ``stop`` can
    go. The time starts when the link is ready."""
    t, n = _lost(tmp_path)
    ready = _down(t)
    t.state(gate="closed", watch=True)
    _run(t, 10.0)
    assert t.core.tee.gate_known_closed and t.core.tee.watch
    assert t.sent()[n:] == [] and not tee_problems(t.rig)
    t.core.handle(ready)
    t.rig.run_jobs()
    _run(t, STOP_S - 0.2)
    assert t.sent()[n:] == [] and not tee_problems(t.rig)


@pytest.mark.parametrize("end", ["state", "arm"])
def test_the_check_examines_the_state_itself(tmp_path: Path, end: str) -> None:
    """``publish`` and ``sync_arm`` clear the time of an ended state before the check. The check
    does not depend on that: it looks at the state and at the arm of now."""
    t, n = _lost(tmp_path)
    _run(t, 2.5)
    if end == "state":
        t.core.tee.watch = False
    else:
        t.core.arm.controller = "idle"
    t.core.tee._check_start_lost(t.rig.clock.now_ns() + 60 * S)
    assert not tee_problems(t.rig) and not t.core.arm.stop_pending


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


# ====================================================================== the two records lost


def _both_lost(tmp_path: Path, case: str) -> TeeRig:
    """The ``state`` record and the start record of the watch frames are lost together."""
    if case == "first arm":
        t = TeeRig(tmp_path)
        t.enable()
        t.tick(1.1)
        t.core.handle(cmd.Ready())
        t.rig.run_jobs()
        assert t.core.tee.gate is None and t.core.arm.controller == "armed"
    elif case == "after a shot":
        t = _opened(tmp_path)
        trigger_s = _now_s(t) + 1.0
        t.tick(trigger_s + DELAY_S)
        _frame_pair(t)
        t.rig.feed(_shot_lines(t, trigger_s), at_s=trigger_s + 0.2)
        t.tick(trigger_s + 0.65)
    else:  # after calibration frames
        t = TeeRig(tmp_path)
        t.enable()
        t.tick(1.1)
        t.arm()
        t.watch_start(_now_s(t) + 0.005)
        t.state(gate="closed", watch=True)
        t.watch_stop("calibration")
        t.state(gate="closed", watch=False)
        t.tick(_now_s(t) + 0.5)
    assert not t.core.tee.watch and t.core.tee._open_run() is None
    t.start_us, t.frame_i = round((_now_s(t) - 0.001) * 1e6), 0
    return t


BOTH_LOST = ["first arm", "after a shot", "after calibration frames"]


@pytest.mark.parametrize("case", BOTH_LOST)
def test_a_tick_proves_the_watch_frames(tmp_path: Path, case: str) -> None:
    """The first tick record comes after 1 s. The time of 3 s starts with it."""
    t = _both_lost(tmp_path, case)
    n = len(t.sent())
    _run(t, 1.0 + STOP_S - 0.1)
    assert t.sent()[n:] == [] and not tee_problems(t.rig)
    ev = t.tee_events()[-1]
    assert ev.gate == "closed" and ev.gate_known and ev.watch and "Push Stop, then R" in ev.reason
    _run(t, 0.3)
    assert t.sent()[n:] == ["stop"]
    assert [(p.kind, p.text) for p in tee_problems(t.rig)] == [("start_lost", TEXT)]
    n = len(t.sent())
    t.arm()
    t.watch_start(_now_s(t) + 0.005)
    t.state(gate="closed", watch=True)
    t.watch_frames(2.0)
    assert t.core.tee.gate == "open" and "stop" not in t.sent()[n:]


def _old_tick(t: TeeRig, received_ns: int) -> None:
    """A tick record that the link client received at this time; the core gets it now."""
    line = dumps_record({"t": "watch", "ev": "tick", "frames": 19, "flashes": 10})
    t.core.handle(LineReceived(received_ns, line, parse_line(line)))
    t.rig.run_jobs()


def _believes(t: TeeRig) -> tuple[str | None, bool]:
    return t.core.tee.gate, t.core.tee.watch


def test_a_tick_of_the_arm_before_proves_nothing(tmp_path: Path) -> None:
    """The ack of ``stop`` comes to the core from another thread than the records: the last tick
    record of the arm before can come after it, also after the next arm."""
    t = _armed_and_watching(tmp_path)
    t.watch_frames(0.5)
    old_ns = t.rig.clock.now_ns() - 1000
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    _old_tick(t, old_ns)
    assert _believes(t) == (None, False)  # not armed
    t.tick(_now_s(t) + 0.01)
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    assert t.core.arm.controller == "armed"
    _old_tick(t, old_ns)
    assert _believes(t) == (None, False)
    t.state(gate="closed", watch=True)
    t.watch_start(_now_s(t) + 0.005)
    n = len(t.sent())
    t.watch_frames(5.0)
    assert t.sent()[n:] == ["ball present"] and not tee_problems(t.rig)


def test_a_tick_during_an_opening_proves_nothing(tmp_path: Path) -> None:
    """``ball present`` is on its way: also a tick record of before it can come now. With the ok ack
    the gate is open, and a tick of before the ack changes nothing, also after a shot."""
    t, done = _held_ack(tmp_path)
    old_ns = t.rig.clock.now_ns() - 1000
    t.watch_stop()
    line = dumps_record({"t": "watch", "ev": "tick", "frames": 19, "flashes": 10})
    t.core.handle(LineReceived(t.rig.clock.now_ns() + 1000, line, parse_line(line)))
    assert _believes(t) == ("closed", False) and t.core.arm.gate_open_out
    t.core.handle(done)
    t.rig.run_jobs()
    assert _believes(t) == ("open", False)
    _old_tick(t, old_ns)
    assert _believes(t) == ("open", False)
    trigger_s = _now_s(t) + 1.0
    t.tick(trigger_s + DELAY_S)
    t.rig.feed(_shot_lines(t, trigger_s), at_s=trigger_s + 0.2)
    _old_tick(t, old_ns)
    assert _believes(t) == ("closed", False)


def test_a_tick_of_an_idle_controller_proves_nothing(tmp_path: Path) -> None:
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    n = len(t.sent())
    _tick_record(t)
    _run(t, 30.0, ticks=False)
    assert _believes(t) == (None, False) and t.sent()[n:] == []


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
    last = t.frame_i - 1
    assert _same(_expire(t), _watch_utc(t, 0, 1), later)
    assert _lost_messages(t) == [LOST_TEXT.format(n=2 * (last - 1))] and last > 50
    assert _dropped_events(t) == [_event(t, t.start_us, 2, last)]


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
    monkeypatch.setattr(TeeManager, "_tick_proves_watch", lambda *a: None)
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
        n = len(_sent_now(app))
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


def _sent_now(app: CaptureApp) -> list[str]:
    """The sent lines, after the writer of ``link.log`` wrote all the lines that were sent: two
    reads 0.3 s apart are the same. On a slow computer the file is late, and a count that is
    taken too early gives the earlier lines to the part that the test examines."""
    deadline = time.monotonic() + 10.0
    lines = _sent_without_clock(app)
    while True:
        time.sleep(0.3)
        again = _sent_without_clock(app)
        if again == lines:
            return lines
        assert time.monotonic() < deadline, "link.log does not stop to change"
        lines = again


@pytest.mark.parametrize("case", BOTH_LOST)
def test_the_simulated_controller_stops_without_the_two_records(
    tmp_path: Path, tee_sim_setup: SimSetup, case: str
) -> None:
    """The ``state`` and the start record of the watch frames are lost; the first tick record
    shows that they run."""
    s = tee_sim_setup
    sim = s.server.controller
    if case != "after a shot":
        assert s.scenes is not None
        for scene in s.scenes.values():
            scene.remove()  # no ball: the gate stays closed
    app, events, _ = _start(tmp_path, s)

    def lose() -> None:
        s.server.faults.drop_filter = lambda kind, line: (
            '"ev":"start"' in line or '"gate":"closed","watch":true' in line
        )

    try:
        if case == "first arm":
            lose()
        app.command(cmd.Ready())
        _wait(lambda: sim.armed, what="armed")
        if case == "after a shot":
            events.wait(out.TeeEvent, pred=_gate("open"), timeout=15)
            _wait(lambda: app.core is not None and app.core.tee._gate_ok, what="the ok ack")
            lose()
            assert sim.inject_shot("radar")
            events.wait(out.RecordCompleted, pred=lambda e: e.kind == "shot")
        elif case == "after calibration frames":
            events.wait(out.TeeEvent, pred=lambda e: e.lit)
            lose()
            with sim._lock:
                assert sim._cmd_calframes(["1"]).ok
        n = len(_sent_now(app))
        [problem] = events.wait(out.TeeWatchProblem, timeout=20)
        assert problem.kind == "start_lost"
        _wait(lambda: not sim.armed, what="the disarm")
        time.sleep(0.5)
        assert [c for c in _sent_without_clock(app)[n:] if c.split()[0] != "ready"] == ["stop"]
        assert len(events.of(out.TeeWatchProblem)) == 1
    finally:
        s.server.faults.drop_filter = None
        app.command(cmd.Stop())
        time.sleep(0.5)
        app.end()
