"""The end of ``ball_hold_s`` when its records are lost, during a link loss (issue #580) or with
the link up (issue #586). The next ``watch`` start or tick record shows that the ball gate is
closed (firmware rule R13: watch frames run only with the gate closed).

The rig of tests/test_tee_core.py: a manual clock, a fake link and the fake detector. The last
tests use the real core with its threads and the simulated controller.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import BOOT, S, make_hello
from test_tee_core import DELAY_S, PERIOD_US, TeeRig, _armed_and_watching
from test_tee_integration import _gate, _sent, _start, _wait
from test_tee_review_fixes import _shot_lines
from test_tee_review_fixes2 import _open_gate, _stream_open, _tick_record

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import tee as tee_mod
from flopshot.core.jobs import JobDone
from flopshot.link.client import (
    ControllerRestart,
    LineReceived,
    LinkDisconnected,
    LinkReady,
    Reply,
)
from flopshot.link.protocol import dumps_record, parse_line
from flopshot.runner.simulate import SimSetup
from flopshot.ui.hit_state import HitInputs, HitKind, HitState, hit_state
from flopshot.ui.tee_status import GATE_OPEN_TEXT, TeeIndicator, tee_indicator

HOLD_S = 120.0
LOST_TEXT = "The start of the watch frames was lost. Push Stop, then R."


def _opened(tmp_path: Path) -> TeeRig:
    """The gate is open with the ok ack."""
    t = _armed_and_watching(tmp_path)
    _open_gate(t)
    assert t.core.tee._gate_ok
    t.watch_stop()
    t.state(gate="open", watch=False)
    return t


def _now_s(t: TeeRig) -> float:
    return t.rig.clock.now_ns() / S


def _link_blip(t: TeeRig) -> None:
    """The link is lost and comes back (the same start of the controller)."""
    hello, relation = t.core.hello, t.core.relation(t.core.boot_id)
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "gone"))
    assert not t.tee_events()[-1].gate_known
    t.core.handle(LinkReady(t.rig.clock.now_ns(), hello, relation))  # type: ignore[arg-type]
    t.rig.run_jobs()


def _ready(t: TeeRig) -> None:
    """R: after a link loss, the arm is the app's arm again only after it (section 9.1)."""
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()


def _hold_over(t: TeeRig) -> None:
    t.tick(_now_s(t) + HOLD_S)


# ====================================================================== the fault


def test_a_tick_closes_the_gate_when_the_state_and_the_start_record_are_lost(
    tmp_path: Path,
) -> None:
    t = _opened(tmp_path)
    _hold_over(t)
    sent = t.sent()
    _link_blip(t)
    ev = t.tee_events()[-1]
    assert ev.gate == "open" and not ev.gate_known
    t.tick(_now_s(t) + 1.0)
    _tick_record(t)
    ev = t.tee_events()[-1]
    assert ev.gate == "closed" and ev.gate_known and ev.watch
    assert not t.core.tee._gate_ok
    # No result of the new watch frames: their start record (their schedule) was lost.
    assert ev.status is not None and ev.status.state == "stale" and not ev.lit
    _tick_record(t)
    t.tick(_now_s(t) + 1.0)
    assert t.sent() == sent  # the proof itself sends nothing
    assert not t.rig.of(out.TeeWatchProblem)


def test_a_tick_ends_the_doubt_about_a_closed_gate(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.watch_frames(0.5)
    _link_blip(t)
    ev = t.tee_events()[-1]
    assert ev.gate == "closed" and not ev.gate_known
    _tick_record(t)
    ev = t.tee_events()[-1]
    assert ev.gate == "closed" and ev.gate_known and ev.watch and ev.lit


# ====================================================================== a record of before


def test_a_tick_of_before_the_opening_does_not_close_the_gate(tmp_path: Path) -> None:
    """The ack of ``ball present`` comes to the core from the job thread, the records from the
    pump thread of the link: the core can get the last tick before the ack after the ack. Also
    when there was a link loss earlier in this arm."""
    t = _armed_and_watching(tmp_path)
    t.watch_frames(0.5)
    _link_blip(t)
    assert t.core.tee._gate_old
    _ready(t)
    _open_gate(t)  # the ok ack ends the doubt
    n = len(t.tee_events())
    _tick_record(t)
    t.watch_stop()
    t.state(gate="open", watch=False)
    assert t.core.tee.gate == "open" and t.core.tee._gate_ok
    assert all(e.gate == "open" and e.gate_known for e in t.tee_events()[n - 1 :])


# ====================================================================== the same work after it


def _after_the_hold_time(tmp_path: Path, state_record: bool) -> tuple[list[str], list, list]:
    """The link was lost at the end of the hold time. The commands, the events and the detector
    calls after it: with the ``state`` record of the closing, or without it."""
    t = _opened(tmp_path)
    _hold_over(t)
    _link_blip(t)
    n_sent, n_events, n_calls = len(t.sent()), len(t.tee_events()), len(t.w.calls)
    if state_record:
        t.state(gate="closed", watch=True)
    t.watch_start(_now_s(t) + 0.005)
    t.watch_frames(1.5)
    status = t.core.tee.status
    assert status is not None and status.state == "placed"  # the status operates again
    assert t.core.tee.gate == "closed" and t.core.tee.may_open() == ""
    assert t.sent()[n_sent:] == []  # after a link loss the app does not own the arm
    _ready(t)
    t.watch_frames(0.2)
    assert t.core.tee.gate == "open" and t.core.tee._gate_ok
    shown = [(e.gate, e.gate_known, e.watch) for e in t.tee_events()[n_events:]]
    changes = [k for i, k in enumerate(shown) if i == 0 or shown[i - 1] != k]
    calls = [c[0] if c[0] != "feed" else (c[1], c[3]) for c in t.w.calls[n_calls:]]
    return t.sent()[n_sent:], changes, calls


def test_the_work_after_the_proof_is_that_after_a_state_record(tmp_path: Path) -> None:
    """The status operates again, and a new ``ball present`` goes after R."""
    normal = _after_the_hold_time(tmp_path / "state", state_record=True)
    proof = _after_the_hold_time(tmp_path / "start", state_record=False)
    assert proof == normal
    assert [c.split()[0] for c in normal[0]] == ["ready", "ball"]
    assert normal[1] == [("closed", True, True), ("open", True, False)]


# ====================================================================== the normal paths


def test_the_other_ends_of_an_open_gate_do_not_change(tmp_path: Path) -> None:
    # A state record.
    t = _opened(tmp_path / "state")
    t.state(gate="closed", watch=True)
    assert t.core.tee.gate == "closed" and not t.core.tee._gate_ok
    # A shot.
    t = _opened(tmp_path / "shot")
    trigger_s = _now_s(t) + 0.5
    t.rig.at(trigger_s + 0.03)
    t.rig.feed(_shot_lines(t, trigger_s), at_s=trigger_s + 0.2)
    assert t.core.tee.gate == "closed" and t.core.tee.gone is not None
    info = t.core.tee.record_tee(1)
    assert info is not None and info.gate == "open"
    # The end of the arm time (a state record), Stop, a restart: no gate.
    t = _opened(tmp_path / "idle")
    t.rig.feed([dumps_record({"t": "state", "state": "idle", "reason": "The arm time ended."})])
    assert t.core.tee.gate is None
    t = _opened(tmp_path / "stop")
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    assert t.core.tee.gate is None and t.sent()[-1] == "stop"
    t = _opened(tmp_path / "restart")
    hello = make_hello(BOOT + 1, "0.5.0", 3)
    t.core.handle(ControllerRestart(t.rig.clock.now_ns(), BOOT, BOOT + 1, hello, 1))
    assert t.core.tee.gate is None


def test_a_raw_stream_has_no_watch_record_as_proof(tmp_path: Path) -> None:
    """Without watch frames there is no proof: the gate stays "not known" after a link loss."""
    t, _ = _stream_open(tmp_path)
    _link_blip(t)
    ev = t.tee_events()[-1]
    assert ev.gate == "open" and not ev.gate_known


# ====================================================================== the lost start record


def _shown(t: TeeRig) -> tuple[TeeIndicator, HitState]:
    """What the user sees for the last events of the core."""
    now = t.rig.clock.now_ns()
    arm = out.ArmState(now, True, "armed", "armed", arm_end_ns=now + 100 * S, can_arm=True)
    link = out.LinkStatus(now, True, True, "connected")
    cameras = {c: out.CameraStatus(now, c, True, "trigger", "ok") for c in ("a", "b")}
    calibration = out.CalibrationStatusEvent(now, "cam-1", False, "cal-1", "ok")
    live = out.LiveCalibrationStatus(now, "full")
    event = t.tee_events()[-1]
    state = hit_state(HitInputs(now, "running", link, cameras, arm, event, calibration, live))
    return tee_indicator(event, True), state


def _ticks(t: TeeRig, seconds: float) -> None:
    """Time without watch frames for the core, with a tick record each second."""
    for k in range(1, round(seconds * 10) + 1):
        t.tick(_now_s(t) + 0.1)
        if k % 10 == 0:
            _tick_record(t)


def _proof_without_start(tmp_path: Path) -> TeeRig:
    """The ``state`` and the ``watch`` start record of the closing were lost; the first tick."""
    t = _opened(tmp_path)
    _hold_over(t)
    _link_blip(t)
    t.tick(_now_s(t) + 1.0)
    _tick_record(t)
    assert t.core.tee.gate == "closed" and t.tee_events()[-1].gate_known
    return t


def _assert_text(t: TeeRig) -> None:
    ev = t.tee_events()[-1]
    assert ev.reason == LOST_TEXT and ev.status is not None and ev.status.state == "stale"
    badge, state = _shown(t)
    assert badge.text != GATE_OPEN_TEXT
    assert badge.hint == LOST_TEXT and LOST_TEXT in badge.detail
    assert state.kind is HitKind.NOT_READY and state.word == "NOT READY"
    assert state.action == LOST_TEXT


def test_a_lost_start_record_tells_the_user_what_to_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """For a long time, thus without the ``stop`` of the app (issue #594)."""
    monkeypatch.setattr(tee_mod, "START_LOST_STOP_S", 1e6)
    t = _proof_without_start(tmp_path)
    n = len(t.tee_events())
    _ticks(t, 1.0)
    assert t.tee_events()[-1].reason == ""  # not longer than a late start record
    _ticks(t, 1.0)
    _assert_text(t)
    _ticks(t, 10.0)
    _ready(t)  # R alone does not help
    _ticks(t, 2.0)
    _assert_text(t)
    assert all(e.gate == "closed" for e in t.tee_events()[n:])
    # A start record: the text goes away, and the status operates again.
    t.watch_start(_now_s(t) + 0.005)
    t.watch_frames(0.5)
    ev = t.tee_events()[-1]
    assert ev.reason == "" and ev.status is not None and LOST_TEXT not in ev.status.hint


def test_the_text_of_a_lost_start_record_ends_with_a_new_arm(tmp_path: Path) -> None:
    t = _proof_without_start(tmp_path)
    _ticks(t, 2.0)
    _assert_text(t)
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    assert t.tee_events()[-1].reason == ""
    n = len(t.tee_events())
    t.arm()
    t.state(gate="closed", watch=True)
    t.tick(_now_s(t) + 1.0)  # the start record is late
    t.watch_start(_now_s(t) + 0.005)
    t.watch_frames(2.0)
    assert t.core.tee.gate == "open"  # the ball on the tee opens the gate again
    assert not [e for e in t.tee_events()[n:] if e.reason]


def test_a_lost_first_start_record_of_an_arm_tells_it_too(tmp_path: Path) -> None:
    """No detector result in this arm yet, and no link loss."""
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.arm()
    t.state(gate="closed", watch=True)
    assert t.core.tee.status is None
    _ticks(t, 1.0)
    assert t.tee_events()[-1].reason == ""
    _ticks(t, 1.0)
    _assert_text(t)
    assert t.core.tee.status is None  # only the event has the text


def test_no_text_with_an_open_gate_or_a_gate_in_doubt(tmp_path: Path) -> None:
    t = _opened(tmp_path)
    n = len(t.tee_events())
    for _ in range(30):
        t.tick(_now_s(t) + 0.1)
    _link_blip(t)
    for _ in range(30):
        t.tick(_now_s(t) + 0.1)
    assert not [e for e in t.tee_events()[n:] if e.reason == LOST_TEXT]


def _commands(tmp_path: Path, lost: bool, r_too: bool) -> tuple[list[str], list[Any]]:
    """The commands after the link loss, up to the Stop, and the problems of the health check."""
    t = _opened(tmp_path)
    _hold_over(t)
    _link_blip(t)
    n = len(t.sent())
    if lost:
        t.tick(_now_s(t) + 1.0)
        _tick_record(t)
        _ticks(t, 4.0)
    else:
        t.watch_start(_now_s(t) + 0.005)
        t.watch_frames(5.0)
    if r_too:
        _ready(t)
        _ticks(t, 5.0)
    assert t.core.tee.gate == "closed"
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    return t.sent()[n:], t.rig.of(out.TeeWatchProblem)


def test_the_text_of_a_lost_start_record_changes_no_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the ``stop`` of the app after more time (tests/test_tee_start_lost_stop.py)."""
    monkeypatch.setattr(tee_mod, "START_LOST_STOP_S", 1e6)
    normal = _commands(tmp_path / "start", lost=False, r_too=False)
    assert _commands(tmp_path / "lost", lost=True, r_too=False) == normal == (["stop"], [])
    # With R in this state: the same commands as without the text.
    text = _commands(tmp_path / "text", lost=True, r_too=True)
    monkeypatch.setattr(tee_mod, "START_LOST_S", 1e6)
    assert _commands(tmp_path / "none", lost=True, r_too=True) == text
    assert not [c for c in text[0] if c.startswith("ball")] and text[0][-1] == "stop"


# ====================================================================== a late ok ack


def _held_ack(tmp_path: Path, earlier_loss: bool = False) -> tuple[TeeRig, JobDone]:
    """The gate opened, but the core does not have the job result of the ok ack yet."""
    t = _armed_and_watching(tmp_path)
    t.watch_frames(0.5)
    if earlier_loss:
        _link_blip(t)
        _ready(t)
        assert t.core.tee._gate_old
    k = 0
    while not t.rig.gate_jobs.queued:
        i = t.frame_i
        t.frame_i += 1
        ts = (t.start_us + i * PERIOD_US) / 1e6 + DELAY_S
        image, *_ = t.scene.image_for(i, 0, "lit" if i % 2 == 0 else "unlit")
        t.rig.clock.set_ns(round(ts * S))
        for camera in ("a", "b"):
            t.rig.frame(camera, ts, image=np.array(image))  # type: ignore[arg-type]
        for d in t.rig.tee_jobs.run():
            t.core.handle(d)
        k += 1
        assert k < 50
    (done,) = t.rig.gate_jobs.run()
    assert done.error is None
    return t, done


@pytest.mark.parametrize("state_record", [True, False], ids=["state", "no-state"])
@pytest.mark.parametrize("back", ["after", "before", "proof-before"])
def test_a_late_ok_ack_does_not_end_the_doubt_of_a_later_link_loss(
    tmp_path: Path, state_record: bool, back: str
) -> None:
    """The gate closes during the loss (its records are lost). ``back``: the result comes to the
    core before the link is back, after it, or after the first tick record too."""
    t, done = _held_ack(tmp_path)
    if state_record:
        t.watch_stop()
        t.state(gate="open", watch=False)
    hello, relation = t.core.hello, t.core.relation(t.core.boot_id)
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "gone"))
    ready = LinkReady(t.rig.clock.now_ns(), hello, relation)  # type: ignore[arg-type]
    if back == "after":
        t.core.handle(done)
        t.core.handle(ready)
    else:
        t.core.handle(ready)
        if back == "proof-before":
            _tick_record(t)
        t.core.handle(done)
    t.rig.run_jobs()
    ev = t.tee_events()[-1]
    assert ev.gate == "open" and not ev.gate_known
    _ticks(t, 3.0)
    ev = t.tee_events()[-1]
    assert ev.gate == "closed" and ev.gate_known and not t.core.tee._gate_ok


def test_an_ok_ack_ends_the_doubt_of_an_earlier_link_loss(tmp_path: Path) -> None:
    t, done = _held_ack(tmp_path, earlier_loss=True)
    t.core.handle(done)
    ev = t.tee_events()[-1]
    assert ev.gate == "open" and ev.gate_known and not t.core.tee._gate_old
    _tick_record(t)  # the last tick of before the opening
    assert t.core.tee.gate == "open" and t.core.tee._gate_ok


# ====================================================================== lost with the link up


def _late_tick(t: TeeRig, received_ns: int) -> None:
    """A tick record that the link client received at ``received_ns`` comes to the core now."""
    rec = {"t": "watch", "ev": "tick", "frames": t.frame_i, "flashes": t.frame_i // 2}
    line = dumps_record({**rec, "no_shutter": 0, "late": 0, "gated": 0})
    t.core.handle(LineReceived(received_ns, line, parse_line(line)))
    t.rig.run_jobs()


def _late_start(t: TeeRig, received_ns: int) -> None:
    """A ``watch`` start record that the link client received at ``received_ns`` comes now."""
    rec = {"t": "watch", "ev": "start", "start_us": received_ns // 1000 + 5000}
    line = dumps_record({**rec, "period_us": PERIOD_US, "flash_div": 2, "width_us": 12})
    t.core.handle(LineReceived(received_ns, line, parse_line(line)))
    t.rig.run_jobs()


def _ack_of(done: JobDone) -> Reply:
    reply = done.result
    assert isinstance(reply, Reply) and reply.ok and reply.sent_ns < reply.received_ns
    return reply


def test_a_tick_closes_the_gate_when_the_two_records_are_lost_without_a_link_loss(
    tmp_path: Path,
) -> None:
    """Issue #586: the app showed TEE READY with a closed gate."""
    t = _opened(tmp_path)
    _hold_over(t)
    sent = t.sent()
    assert t.tee_events()[-1].gate_known
    _ticks(t, 1.0)
    ev = t.tee_events()[-1]
    assert ev.gate == "closed" and ev.gate_known and ev.watch
    assert not t.core.tee._gate_ok
    assert ev.status is not None and ev.status.state == "stale" and not ev.lit
    _ticks(t, 2.0)
    _assert_text(t)  # the start record is lost too
    assert t.sent() == sent and not t.rig.of(out.TeeWatchProblem)


@pytest.mark.parametrize("lost", ["", "state", "start"])
def test_one_lost_record_of_the_closing(tmp_path: Path, lost: str) -> None:
    """With the start record, the status operates again, and the app opens the gate again for the
    ball that is still. Without it, the app sends ``stop`` after 3 s (issue #594)."""
    t = _opened(tmp_path)
    _hold_over(t)
    n = len(t.sent())
    n_events = len(t.tee_events())
    if lost != "state":
        t.state(gate="closed", watch=True)
    if lost != "start":
        t.watch_start(_now_s(t) + 0.005)
    ev = t.tee_events()[-1]
    assert ev.gate == "closed" and ev.gate_known and ev.watch
    if lost == "start":
        _ticks(t, 2.5)
        _assert_text(t)
        assert t.sent()[n:] == []
        _ticks(t, 0.6)
        assert t.sent()[n:] == ["stop"]
        return
    t.watch_frames(2.0)
    assert t.sent()[n:] == ["ball present"]
    assert t.core.tee.gate == "open" and t.core.tee._gate_ok
    shown = [(e.gate, e.gate_known) for e in t.tee_events()[n_events:]]
    assert shown[-1] == ("open", True) and all(known for _, known in shown)


@pytest.mark.parametrize("delay_s", [0.0, 1.6, 60.0])
def test_a_late_tick_of_before_the_ack_does_not_close_the_gate(
    tmp_path: Path, delay_s: float
) -> None:
    """The time in the queues has no limit: the receive time of the record counts, not the time
    when the core gets it. The link client reads the records and the acks in one thread."""
    t = _armed_and_watching(tmp_path)
    _open_gate(t)
    ack_ns = t.core.tee._gate_ok_ns
    n = len(t.tee_events())
    t.tick(_now_s(t) + delay_s)
    _late_tick(t, ack_ns - 1)
    _late_tick(t, ack_ns)  # the same time: the sequence is not known, the next tick decides
    t.watch_stop()
    t.state(gate="open", watch=False)
    assert t.core.tee.gate == "open" and t.core.tee._gate_ok
    assert all(e.gate == "open" and e.gate_known for e in t.tee_events()[n - 1 :])
    _late_tick(t, ack_ns + 1)  # after the ack: made after the closing
    assert t.core.tee.gate == "closed"


def test_a_tick_of_after_the_ack_that_comes_before_its_result(tmp_path: Path) -> None:
    """The job result with the ok ack is late: the gate closed again (its records were lost), and
    the first tick came to the core before the result. The next tick closes the gate, also when
    the link client received it before the core got the result."""
    t, done = _held_ack(tmp_path)
    t.tick(_now_s(t) + 1.0)
    _tick_record(t)
    received_ns = t.rig.clock.now_ns()
    t.tick(_now_s(t) + 1.0)
    t.core.handle(done)
    assert t.core.tee.gate == "open" and t.core.tee._gate_ok
    _late_tick(t, received_ns)
    ev = t.tee_events()[-1]
    assert ev.gate == "closed" and ev.gate_known


def test_a_tick_between_the_request_and_its_ack_does_not_close_the_gate(tmp_path: Path) -> None:
    """The watch frames run until the controller does ``ball present``: a tick can come after the
    send of the request. The receive time of the ack counts, not its send time."""
    t, done = _held_ack(tmp_path)
    ack = _ack_of(done)
    t.core.handle(done)
    n = len(t.tee_events())
    for received_ns in (ack.sent_ns + 1, (ack.sent_ns + ack.received_ns) // 2, ack.received_ns - 1):
        _late_tick(t, received_ns)
        assert t.core.tee.gate == "open" and t.core.tee._gate_ok
    assert all(e.gate == "open" and e.gate_known for e in t.tee_events()[n - 1 :])
    _late_tick(t, ack.received_ns + 1)
    assert t.core.tee.gate == "closed"


@pytest.mark.parametrize("before_ns", [2, 0])
def test_a_late_start_record_of_before_the_ack_does_not_remove_the_ack(
    tmp_path: Path, before_ns: int
) -> None:
    """The same rule for the start record: with the ack removed, a later old tick closed the
    open gate."""
    t, done = _held_ack(tmp_path)
    ack_ns = _ack_of(done).received_ns
    t.core.handle(done)
    n, sent = len(t.tee_events()), t.sent()
    _late_start(t, ack_ns - before_ns)
    assert t.core.tee.gate == "open" and t.core.tee._gate_ok
    _late_tick(t, ack_ns - min(before_ns, 1))
    assert t.core.tee.gate == "open" and t.core.tee._gate_ok
    t.watch_stop()
    t.state(gate="open", watch=False)
    assert all(e.gate == "open" and e.gate_known for e in t.tee_events()[n - 1 :])
    assert t.sent() == sent


def test_a_start_record_of_after_the_ack_closes_the_gate(tmp_path: Path) -> None:
    t, done = _held_ack(tmp_path)
    ack_ns = _ack_of(done).received_ns
    t.core.handle(done)
    _late_start(t, ack_ns + 1)
    ev = t.tee_events()[-1]
    assert ev.gate == "closed" and ev.gate_known and ev.watch
    assert not t.core.tee._gate_ok


# ====================================================================== the simulated controller


def test_a_link_loss_at_the_end_of_the_hold_time_with_the_simulator(
    tmp_path: Path, tee_sim_setup: SimSetup
) -> None:
    s = tee_sim_setup
    sim = s.server.controller
    app, events, _ = _start(tmp_path, s)
    try:
        app.command(cmd.Ready())
        events.wait(out.TeeEvent, pred=_gate("open"), timeout=15)
        # The ok ack was processed (the state record alone also shows the gate open).
        _wait(lambda: app.core is not None and app.core.tee._gate_ok, what="the ok ack")
        s.server.disconnect()
        sim._close_gate()  # the end of ball_hold_s: its records are lost
        _wait(lambda: sim.watch_on, what="the watch frames")
        events.wait(out.TeeEvent, pred=lambda e: e.gate == "open" and not e.gate_known)
        # The first tick record after the link is back.
        _wait(lambda: events.of(out.TeeEvent)[-1].gate == "closed", what="the proof")
        ev = events.of(out.TeeEvent)[-1]
        assert ev.gate_known and ev.watch and not sim.gate_open
        sent = _sent(app)
        assert sent.count("ball present") == 1 and "ball absent" not in sent
    finally:
        app.command(cmd.Stop())
        time.sleep(0.3)
        app.end()


@pytest.mark.parametrize("lost", [("state", "start"), ("state",)], ids=["both", "state"])
def test_lost_records_with_the_link_up_with_the_simulator(
    tmp_path: Path, tee_sim_setup: SimSetup, lost: tuple[str, ...]
) -> None:
    """Issue #586: the controller drops the records of the closing, and the link stays up."""
    s = tee_sim_setup
    sim = s.server.controller
    app, events, _ = _start(tmp_path, s)
    try:
        app.command(cmd.Ready())
        events.wait(out.TeeEvent, pred=_gate("open"), timeout=15)
        _wait(lambda: app.core is not None and app.core.tee._gate_ok, what="the ok ack")
        left = list(lost)

        def drop(kind: str, line: str) -> bool:
            what = "start" if '"ev":"start"' in line else kind
            if what not in left:
                return False
            left.remove(what)
            return True

        n_link, n_tee = len(events.of(out.LinkStatus)), len(events.of(out.TeeEvent))
        assert events.of(out.LinkStatus)[-1].connected
        s.server.faults.drop_filter = drop
        sim._close_gate()  # the end of ball_hold_s
        _wait(lambda: not left, what="the lost records")
        # Not only the last event: the app can open the gate again at once.
        _wait(lambda: any(map(_gate("closed"), events.of(out.TeeEvent)[n_tee:])), what="the proof")
        if "start" in lost:
            events.wait(out.TeeEvent, pred=lambda e: e.reason == LOST_TEXT)
            ev = events.of(out.TeeEvent)[-1]
            assert ev.gate == "closed" and ev.gate_known and not sim.gate_open
            assert _sent(app).count("ball present") == 1
        else:  # the ball is still there: the app opens the gate again
            _wait(lambda: _sent(app).count("ball present") == 2, what="the second opening")
            _wait(lambda: sim.gate_open, what="the open gate")
        assert "ball absent" not in _sent(app)
        assert all(e.connected for e in events.of(out.LinkStatus)[n_link:])
        assert not events.of(out.TeeWatchProblem)
    finally:
        s.server.faults.drop_filter = None
        app.command(cmd.Stop())
        time.sleep(0.3)
        app.end()
