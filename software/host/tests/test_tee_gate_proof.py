"""The end of ``ball_hold_s`` during a link loss (issue #580): its records are lost. The next
``watch`` start or tick record shows that the ball gate is closed (firmware rule R13: watch frames
run only with the gate closed).

The rig of tests/test_tee_core.py: a manual clock, a fake link and the fake detector. One test
uses the real core with its threads and the simulated controller.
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
from flopshot.link.client import ControllerRestart, LinkDisconnected, LinkReady
from flopshot.link.protocol import dumps_record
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


def test_a_lost_start_record_tells_the_user_what_to_do(tmp_path: Path) -> None:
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


def test_the_lost_start_record_changes_no_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
