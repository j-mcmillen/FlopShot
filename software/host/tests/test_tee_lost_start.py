"""Issue #585: in trigger mode, the frames of a watch run whose ``watch`` start record was lost are
not orphan frames. The frames of a shot whose records were lost stay orphan frames.

The rig of tests/test_tee_core.py; the last test uses the real core with its threads, the
simulated controller and the real storage writer.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, make_hello
from test_tee_core import DELAY_S, PERIOD_US, TeeRig, _armed_and_watching
from test_tee_gate_proof import _hold_over, _link_blip, _now_s, _opened, _ready
from test_tee_integration import _gate, _start, _wait
from test_tee_review_fixes import _shot_lines
from test_tee_review_fixes2 import _tick_record

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.tee import TeeManager
from flopshot.core.tee_lost import DOUBT_KEEP, LOST_TEXT
from flopshot.link.client import ControllerRestart, LinkDisconnected, LinkReady
from flopshot.link.protocol import dumps_record
from flopshot.runner.simulate import SimSetup

P = PERIOD_US / 1e6


def _unseen_start(t: TeeRig) -> None:
    """The controller starts watch frames now; the core gets no start record."""
    t.start_us, t.frame_i = round((_now_s(t) + 0.005) * 1e6), 0


def _lost_frames(t: TeeRig, seconds: float, ticks: bool = True) -> None:
    """The watch frames of the controller, with a tick record each second, and the expiry."""
    for _ in range(round(seconds / P)):
        t.watch_frames(P)
        if ticks and t.frame_i % 19 == 0:
            _tick_record(t)


def _expire(t: TeeRig) -> list[tuple[str, int]]:
    """All the frames leave the rings. The orphan frames: (camera, time)."""
    t.tick(_now_s(t) + 6.0)
    orphans = _orphans(t)
    t.tick(_now_s(t) + 10.0)
    return orphans


def _orphans(t: TeeRig) -> list[tuple[str, int]]:
    return [(o.camera, o.frame_utc) for o in t.rig.writer.orphans]


def _lost_messages(t: TeeRig) -> list[str]:
    end = LOST_TEXT.split("{n}")[1]
    return [m.text for m in t.rig.of(out.Message) if end in m.text]


def _frame_pair(t: TeeRig) -> list[tuple[str, int]]:
    """A frame of each camera, now."""
    frames = [t.rig.frame(c, _now_s(t)) for c in ("a", "b")]  # type: ignore[arg-type]
    t.rig.run_jobs()
    return [(f.camera, t.rig.clock.utc_text(f.t_ns)) for f in frames]  # type: ignore[misc]


# ====================================================================== the fault


@pytest.mark.parametrize("lost", ["start", "state and start"])
def test_the_frames_after_a_lost_start_record_are_not_orphans(tmp_path: Path, lost: str) -> None:
    t = _opened(tmp_path)
    _hold_over(t)
    if lost == "start":
        t.state(gate="closed", watch=True)
    _unseen_start(t)
    _lost_frames(t, 12.0)
    assert _orphans(t) == []
    assert _lost_messages(t) == []  # one message at the end, not one for each frame
    sent = t.sent()
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    assert _expire(t) == []
    n = 2 * t.frame_i
    assert _lost_messages(t) == [LOST_TEXT.format(n=n)] and n > 400
    assert t.sent() == [*sent, "stop"]  # no other command


def test_the_first_records_of_an_arm_are_lost(tmp_path: Path) -> None:
    """The ``state`` and the start record: the core does not know the gate."""
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    _unseen_start(t)
    _lost_frames(t, 8.0)
    assert t.core.tee.gate is None
    assert _expire(t) == []


def test_the_last_frames_after_stop_are_not_orphans(tmp_path: Path) -> None:
    """The last frame comes after the end of the arm (the camera delay). A frame that comes
    clearly after it is an orphan frame as before."""
    t = _opened(tmp_path)
    _hold_over(t)
    t.state(gate="closed", watch=True)
    _unseen_start(t)
    _lost_frames(t, 2.0)
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.watch_frames(P)
    t.tick(_now_s(t) + 0.5)
    later = _frame_pair(t)
    assert _expire(t) == later


# ====================================================================== the frames of a shot


@pytest.mark.parametrize("loss_s", [1.0, 8.0])
def test_a_shot_in_a_link_loss_keeps_its_frames(tmp_path: Path, loss_s: float) -> None:
    """All the records of the shot, and those of the watch frames after it, are lost."""
    t = _opened(tmp_path)
    t.tick(_now_s(t) + 3.0)
    hello, relation = t.core.hello, t.core.relation(t.core.boot_id)
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "gone"))
    t.tick(_now_s(t) + 0.5)
    shot = _frame_pair(t)
    t.tick(_now_s(t) + 0.6)  # the lock-out
    _unseen_start(t)
    _lost_frames(t, loss_s, ticks=False)
    t.core.handle(LinkReady(t.rig.clock.now_ns(), hello, relation))  # type: ignore[arg-type]
    t.rig.run_jobs()
    _tick_record(t)
    _lost_frames(t, 6.0)
    kept = _expire(t)
    assert kept[:2] == shot
    if loss_s < 5:  # the tick record came before the first frame left the rings
        assert kept == shot
    else:  # a limit: nobody could tell yet what these frames are
        assert len(kept) == 2 * DOUBT_KEEP


def test_a_link_loss_with_no_record_to_the_end_of_the_arm(tmp_path: Path) -> None:
    """The link does not come back: the number of files has a limit."""
    t = _opened(tmp_path)
    _hold_over(t)
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "gone"))
    _unseen_start(t)
    _lost_frames(t, 20.0, ticks=False)
    assert len(_expire(t)) == 2 * DOUBT_KEEP


def test_a_shot_frame_with_a_lost_shot_record_and_the_link_up(tmp_path: Path) -> None:
    t = _opened(tmp_path)
    t.tick(_now_s(t) + 3.0)
    shot = _frame_pair(t)
    t.tick(_now_s(t) + 0.6)
    t.state(gate="closed", watch=True)  # the start record is lost too
    _unseen_start(t)
    _lost_frames(t, 6.0)
    assert _expire(t) == shot


def test_a_tick_of_before_the_opening_drops_no_shot_frame(tmp_path: Path) -> None:
    """The core gets the last tick record after the ok ack, and the stop and the ``state`` record of
    the opening are lost: the gate is open, a shot is possible."""
    t = _armed_and_watching(tmp_path)
    while t.core.tee.gate != "open":
        t.watch_frames(P)
    rec = {"t": "watch", "ev": "tick", "frames": t.frame_i, "flashes": 0}
    _tick_at(t, rec, t.core.tee._gate_ok_ns - 1000)
    assert t.core.tee.gate == "open"
    t.tick(_now_s(t) + 3.0)
    shot = _frame_pair(t)
    assert _expire(t) == shot


def _tick_at(t: TeeRig, rec: dict[str, Any], received_ns: int) -> None:
    from flopshot.link.client import LineReceived
    from flopshot.link.protocol import parse_line

    line = dumps_record(rec)
    t.core.handle(LineReceived(received_ns, line, parse_line(line)))
    t.rig.run_jobs()


def test_a_late_shot_record_gets_its_frames(tmp_path: Path) -> None:
    """With an earlier lost start record in the session, and the shot record 0.9 s late."""
    t = _opened(tmp_path)
    _hold_over(t)
    t.state(gate="closed", watch=True)
    _unseen_start(t)
    _lost_frames(t, 3.0)
    t.watch_start(_now_s(t) + 0.02)  # the next start record comes
    while t.core.tee.gate != "open":
        t.watch_frames(P)
    t.watch_stop()
    t.state(gate="open", watch=False)
    trigger_s = _now_s(t) + 1.0
    t.tick(trigger_s + DELAY_S)
    _frame_pair(t)
    t.rig.feed(_shot_lines(t, trigger_s), at_s=trigger_s + 0.9)
    t.tick(trigger_s + 4.0)
    rec = t.rig.writer.records[-1]
    assert all(rec.cameras[c].frames[0].status == "ok" for c in ("a", "b"))
    assert _expire(t) == []


# ====================================================================== no lost record


def test_a_late_start_record_gives_no_lost_frames(tmp_path: Path) -> None:
    t = _opened(tmp_path)
    _hold_over(t)
    t.state(gate="closed", watch=True)
    _unseen_start(t)
    start_us, n = t.start_us, len(t.w.feeds("a"))
    _lost_frames(t, 0.8, ticks=False)
    assert len(t.w.feeds("a")) == n
    rec = {"t": "watch", "ev": "start", "start_us": start_us, "period_us": PERIOD_US}
    t.rig.feed([dumps_record({**rec, "flash_div": 2, "width_us": 12})])
    t.rig.run_jobs()
    assert len(t.w.feeds("a")) == n + t.frame_i  # the run took the frames of before it
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    assert _expire(t) == [] and _lost_messages(t) == []


def _normal(tmp_path: Path) -> tuple[Any, ...]:
    """The hold time ends with its records, a shot, Stop, a new arm, a restart."""
    t = _opened(tmp_path)
    _hold_over(t)
    _link_blip(t)
    t.state(gate="closed", watch=True)
    t.watch_start(_now_s(t) + 0.005)
    t.watch_frames(1.0)
    _tick_record(t)
    _ready(t)
    while t.core.tee.gate != "open":
        t.watch_frames(P)
    t.watch_stop()
    t.state(gate="open", watch=False)
    trigger_s = _now_s(t) + 0.5
    t.tick(trigger_s + DELAY_S)
    _frame_pair(t)
    t.rig.feed(_shot_lines(t, trigger_s), at_s=trigger_s + 0.2)
    t.tick(trigger_s + 0.65)
    t.state(gate="closed", watch=True)
    t.watch_start(_now_s(t) + 0.005)
    t.watch_frames(0.8)  # the ball did not lie still for its time yet
    assert t.core.tee.gate == "closed"
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.tick(_now_s(t) + 1.0)
    lone = _frame_pair(t)  # no records at all: an orphan frame
    t.tick(_now_s(t) + 0.5)
    t.arm()
    t.watch_start(_now_s(t) + 0.005)
    t.state(gate="closed", watch=True)
    t.watch_frames(0.5)
    hello = make_hello(BOOT + 1, "0.5.0", 3)
    t.core.handle(ControllerRestart(t.rig.clock.now_ns(), BOOT, BOOT + 1, hello, 1))
    orphans = _expire(t)
    assert orphans == lone and _lost_messages(t) == []
    return orphans, t.sent(), len(t.rig.writer.records), t.w.calls


def test_the_normal_trigger_mode_does_not_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = _normal(tmp_path / "now")
    monkeypatch.setattr(TeeManager, "drop_frame", TeeManager.is_watch_frame)  # as before #585
    before = _normal(tmp_path / "before")
    assert now[:3] == before[:3] and len(now[3]) == len(before[3])
    assert now[2] == 1


def test_stream_mode_writes_and_tells_nothing(tmp_path: Path) -> None:
    t = TeeRig(tmp_path, mode="stream")
    t.enable()
    t.tick(1.1)
    t.arm()
    t.state(gate="closed", watch=True)
    _unseen_start(t)
    _lost_frames(t, 7.0)
    assert _expire(t) == [] and _lost_messages(t) == []


# ====================================================================== the simulated controller


def test_a_lost_start_record_writes_no_files_with_the_simulator(
    tmp_path: Path, tee_sim_setup: SimSetup
) -> None:
    s = tee_sim_setup
    sim = s.server.controller
    app, events, _ = _start(tmp_path, s)
    try:
        app.command(cmd.Ready())
        events.wait(out.TeeEvent, pred=_gate("open"), timeout=15)
        _wait(lambda: app.core is not None and app.core.tee._gate_ok, what="the ok ack")
        time.sleep(0.6)  # the status of before the opening is old: no new ``ball present``
        n = sim.watch_frames_total
        s.server.faults.drop_filter = lambda kind, line: '"ev":"start"' in line
        sim._close_gate()  # the end of ball_hold_s
        _wait(lambda: sim.watch_frames_total >= n + 60, what="60 watch frames")
        assert app.session is not None
        folder = app.session.folder
    finally:
        s.server.faults.drop_filter = None
        app.command(cmd.Stop())
        time.sleep(0.5)
        app.end()
    assert [p.name for p in (folder / "orphans").iterdir() if p.suffix == ".png"] == []
    assert [m for m in events.of(out.Message) if "folder 'orphans'" in m.text]
