"""Issue #585: in trigger mode, the frames of a watch run whose ``watch`` start record was lost are
not orphan frames. The frames of a shot whose records were lost stay orphan frames: thus the first
2 frames of each camera after the end of the watch frames always stay.

The rig of tests/test_tee_core.py; the last test uses the real core with its threads, the
simulated controller and the real storage writer.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, S, make_hello
from test_tee_core import DELAY_S, PERIOD_US, TeeRig, _armed_and_watching
from test_tee_gate_proof import _hold_over, _link_blip, _now_s, _opened, _ready
from test_tee_integration import _gate, _start, _wait
from test_tee_review_fixes import _shot_lines
from test_tee_review_fixes2 import _tick_record

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import tee as tee_mod
from flopshot.core.tee import TeeManager
from flopshot.core.tee_lost import DOUBT_KEEP, LOST_TEXT
from flopshot.link.client import (
    ControllerRestart,
    LinkDisconnected,
    LinkReady,
    RequestTimeout,
)
from flopshot.link.protocol import dumps_record
from flopshot.runner.simulate import SimSetup
from flopshot.storage.reader import read_events, read_session

P = PERIOD_US / 1e6
KEPT = 2  # the frames of each camera that always stay (not the constant: a change must fail)


@pytest.fixture(autouse=True)
def _no_stop_of_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests examine the frames of a long time. Without this, the app sends ``stop`` after
    3 s (issue #594; tests/test_tee_start_lost_stop.py examines that ``stop``)."""
    monkeypatch.setattr(tee_mod, "START_LOST_STOP_S", 1e6)
    monkeypatch.setattr(tee_mod, "START_LOST_NO_TICK_S", 1e6)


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


def _watch_utc(t: TeeRig, *index: int) -> list[tuple[str, int]]:
    """The watch frames of these numbers since the last start, as ``_orphans`` gives them."""
    times = [round(((t.start_us + i * PERIOD_US) / 1e6 + DELAY_S) * S) for i in index]
    return [(c, t.rig.clock.utc_text(n)) for n in times for c in ("a", "b")]  # type: ignore[misc]


def _same(got: list[tuple[str, int]], *want: list[tuple[str, int]]) -> bool:
    assert sorted(got) == sorted(x for part in want for x in part)
    return True


def _lost_messages(t: TeeRig) -> list[str]:
    return [m.text for m in t.rig.of(out.Message) if "folder 'orphans'" in m.text]


def _dropped_events(t: TeeRig) -> list[dict[str, Any]]:
    """The events of the dropped frames, without their time."""
    t.rig.written()
    events, bad = read_events(t.rig.session.folder / "events.jsonl")
    assert bad == 0
    found = [e for e in events if e["type"] == "watch_frames_dropped"]
    return [{k: v for k, v in e.items() if k not in ("utc", "type")} for e in found]


def _event(t: TeeRig, start_us: int, first: int, last: int) -> dict[str, Any]:
    """The event of the watch frames from number ``first`` to ``last``."""
    t0, t1 = (round(((start_us + i * PERIOD_US) / 1e6 + DELAY_S) * S) for i in (first, last))
    n, utc = last - first + 1, t.rig.clock.utc_text
    return {"count": {"a": n, "b": n}, "first_utc": utc(t0), "last_utc": utc(t1)}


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
    first = _watch_utc(t, 0, 1)
    assert _same(_orphans(t), first)
    assert _lost_messages(t) == []  # one message at the end, not one for each frame
    sent = t.sent()
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    assert _same(_expire(t), first)
    n = 2 * (t.frame_i - KEPT)
    assert _lost_messages(t) == [LOST_TEXT.format(n=n)] and n > 400
    assert t.sent() == [*sent, "stop"]  # no other command
    assert _dropped_events(t) == [_event(t, t.start_us, KEPT, t.frame_i - 1)]


def test_the_first_records_of_an_arm_are_lost(tmp_path: Path) -> None:
    """The ``state`` and the start record: the core does not know the gate before the first tick
    record (issue #594)."""
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    _unseen_start(t)
    _lost_frames(t, 0.9)
    assert t.core.tee.gate is None
    _lost_frames(t, 7.1)
    assert t.core.tee.gate == "closed"
    assert _same(_expire(t), _watch_utc(t, 0, 1))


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
    assert _same(_expire(t), _watch_utc(t, 0, 1), later)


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
        assert _same(kept, shot, _watch_utc(t, 0, 1))
    else:  # a limit: nobody could tell yet what these frames are
        assert len(kept) == 2 * (DOUBT_KEEP + KEPT)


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
    assert _same(_expire(t), shot, _watch_utc(t, 0, 1))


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


def _tick_record_only(t: TeeRig) -> None:
    """A tick record; the job runners do not run."""
    rec = {"t": "watch", "ev": "tick", "frames": t.frame_i, "flashes": 0}
    t.rig.feed([dumps_record(rec)])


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
    first = _watch_utc(t, 0, 1)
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
    assert _same(_expire(t), first)


def _pair_at(t: TeeRig, at_s: float) -> list[tuple[str, int]]:
    t.tick(at_s)
    return _frame_pair(t)


def _lost_shot(t: TeeRig, late_s: float, record: str) -> tuple[list[tuple[str, int]], list]:
    """A shot with the gate open; all its records and the start record after it are lost. Its frames
    come ``late_s`` after its trigger, the watch frames start 0.6 s after it. ``record``: what the
    core gets then. Returns the shot frames and all the orphan frames."""
    t.tick(_now_s(t) + 3.0)
    trigger_s = _now_s(t)
    t.start_us, t.frame_i = round((trigger_s + 0.6) * 1e6), 0
    if late_s < 0.6:
        shot = _pair_at(t, trigger_s + late_s)
    t.tick(trigger_s + 0.6)
    if record == "state":
        t.state(gate="closed", watch=True)
    if late_s >= 0.6:
        # The camera gives its frames in their sequence: those of the triggers before come late.
        shot = _pair_at(t, trigger_s + late_s)
        t.frame_i = round((late_s - 0.6) / P) + 1
    _lost_frames(t, 7.0, ticks=record == "tick")
    return shot, _expire(t)


@pytest.mark.parametrize("record", ["tick", "state"])
def test_a_shot_frame_that_comes_late_stays(tmp_path: Path, record: str) -> None:
    """Review of #585, finding 1: the frame has a time after the start of the watch frames."""
    t = _opened(tmp_path)
    shot, orphans = _lost_shot(t, 0.8, record)
    assert _same(orphans, shot, _watch_utc(t, 5))  # the first one that came after the shot frame


@pytest.mark.parametrize("known", [True, False])
@pytest.mark.parametrize("record", ["tick", "state"])
def test_a_shot_frame_just_before_the_start_does_not_count(
    tmp_path: Path, record: str, known: bool
) -> None:
    """The shot frame is before the calculated start, thus the first 2 watch frames stay too. An
    earlier start would count it. The start has the camera delay, if the core knows it."""
    t = _opened(tmp_path)
    if known:
        for c in ("a", "b"):
            t.core.tee._delays[c].append(round(DELAY_S * S))  # type: ignore[index]
    late_s = 0.6 - 0.002 + (DELAY_S - P / 4 if known else 0.0)
    if record == "tick":  # it came one camera delay after watch frame 18, its count is 19
        late_s += DELAY_S - P
    shot, orphans = _lost_shot(t, late_s, record)
    assert set(shot) <= set(orphans) and len(orphans) == 2 * (1 + KEPT)


def test_a_shot_frame_after_a_short_lock_out_stays(tmp_path: Path) -> None:
    """``lockout_ms`` 0, ``radar_post_ms`` 100 and a camera delay of 120 ms: the watch frames start
    before the shot frame comes. The records come again after a link loss of 1.5 s."""
    t = _opened(tmp_path)
    t.tick(_now_s(t) + 3.0)
    hello, relation = t.core.hello, t.core.relation(t.core.boot_id)
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "gone"))
    trigger_s = _now_s(t) + 0.2
    delay = 0.12
    frames = [trigger_s + delay]
    start_s = trigger_s + 0.105
    frames += [start_s + i * P + delay for i in range(140)]
    pairs = []
    for i, at in enumerate(frames):  # frame i is watch frame i - 1
        pairs.append(_pair_at(t, at))
        if i == 28:
            t.core.handle(LinkReady(t.rig.clock.now_ns(), hello, relation))  # type: ignore[arg-type]
        if i > 28 and i % 19 == 0:
            t.frame_i = i + round(delay / P)  # the triggers up to now
            _tick_record(t)
    orphans = _expire(t)
    assert set(pairs[0]) <= set(orphans) and len(orphans) == 2 * KEPT


def test_a_shot_after_a_lost_start_record_and_an_opening(tmp_path: Path) -> None:
    """The gate opens during a span: a shot frame directly after the end of the watch frames."""
    t = _opened(tmp_path)
    _hold_over(t)
    t.state(gate="closed", watch=True)
    _unseen_start(t)
    _lost_frames(t, 2.0)
    first = _watch_utc(t, 0, 1)
    t.state(gate="open", watch=False)
    shot = _pair_at(t, _now_s(t) + 0.02)
    assert _same(_expire(t), first, shot)


def test_a_shot_in_the_next_arm(tmp_path: Path) -> None:
    """Stop, then a new arm with a shot whose records are lost, and its lost start record: the
    count of the first frames starts again."""
    t = _opened(tmp_path)
    _hold_over(t)
    t.state(gate="closed", watch=True)
    _unseen_start(t)
    _lost_frames(t, 2.0)
    first = _watch_utc(t, 0, 1)
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.tick(_now_s(t) + 0.5)
    t.arm()
    t.watch_start(_now_s(t) + 0.005)
    t.state(gate="closed", watch=True)
    while t.core.tee.gate != "open":
        t.watch_frames(P)
    t.watch_stop()
    t.state(gate="open", watch=False)
    shot, orphans = _lost_shot(t, 0.7, "state")
    assert _same(orphans, first, shot, _watch_utc(t, 3))


def test_a_request_to_open_the_gate_starts_the_count_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``ball present`` goes out during a span and its ack is lost: the gate possibly opened. The
    records of the opening, of the shot and of the start after it are lost."""
    t = _opened(tmp_path)
    _hold_over(t)
    t.state(gate="closed", watch=True)
    _unseen_start(t)
    _lost_frames(t, 2.0)
    first = _watch_utc(t, 0, 1)
    t.rig.link.replies["ball present"] = RequestTimeout("no ack")
    n = t.sent().count("ball present")
    waiting: list[tuple[str, int]] = []
    with monkeypatch.context() as m:
        m.setattr(t.core, "tee_may_open", lambda: "")
        t.rig.at(_now_s(t) + 0.01)
        assert t.core.arm.gate_open_out  # the answer did not come yet
        _tick_record_only(t)  # the gate is not open yet
        for _ in range(3):  # the last watch frames before the opening
            t.rig.clock.set_ns(t.rig.clock.now_ns() + round(P * S))
            for c in ("a", "b"):
                f = t.rig.frame(c, _now_s(t))  # type: ignore[arg-type]
                waiting.append((c, t.rig.clock.utc_text(f.t_ns)))
        t.rig.run_jobs()
    assert t.sent().count("ball present") == n + 1
    shot = _pair_at(t, _now_s(t) + 0.5)
    t.tick(_now_s(t) + 0.6)
    _unseen_start(t)
    _lost_frames(t, 7.0)
    assert _same(_expire(t), first, waiting, shot, _watch_utc(t, 0, 1))


def test_the_span_starts_after_the_last_known_end(tmp_path: Path) -> None:
    """A tick record with a count that is too large: its calculated start is before Stop. The frames
    of a shot in the arm before Stop are not in the span, and they do not count."""
    t = _opened(tmp_path)
    t.tick(_now_s(t) + 3.0)
    shot = _frame_pair(t)
    t.tick(_now_s(t) + 0.5)
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.arm()
    _unseen_start(t)
    t.watch_frames(1.0)
    first = _watch_utc(t, 0, 1)
    t.frame_i += 500
    _tick_record(t)
    t.frame_i -= 500
    _lost_frames(t, 6.0)
    assert _same(_expire(t), shot, first)


def test_an_event_for_each_span_also_for_one_that_did_not_end(tmp_path: Path) -> None:
    """Stop ends the first span; the session ends in the second one."""
    t = _opened(tmp_path)
    _hold_over(t)
    want = []
    for _ in range(2):
        t.state(gate="closed", watch=True)
        _unseen_start(t)
        _lost_frames(t, 6.0)
        want.append(_event(t, t.start_us, KEPT, t.frame_i - 1))
        assert _dropped_events(t) == want[:-1]
        if len(want) == 1:
            t.core.handle(cmd.Stop())
            t.rig.run_jobs()
            _expire(t)
            assert _dropped_events(t) == want
            t.arm()
    t.tick(_now_s(t) + 5.5)  # all the frames left the rings, the span is open
    assert _dropped_events(t) == want[:1]
    t.core.tee.close(1.0)  # the session end
    assert _dropped_events(t) == want


@pytest.mark.parametrize("back", [False, True])
def test_a_link_loss_in_a_proved_span(tmp_path: Path, back: bool) -> None:
    """Finding 5: the records proved the span only up to the link loss. A frame 3 s after it stays,
    and the first 20 of each camera, as after each link loss."""
    t = _opened(tmp_path)
    _hold_over(t)
    t.state(gate="closed", watch=True)
    _unseen_start(t)
    _lost_frames(t, 6.0)
    first = _watch_utc(t, 0, 1)
    hello, relation = t.core.hello, t.core.relation(t.core.boot_id)
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "gone"))
    lone = _pair_at(t, _now_s(t) + 3.0)
    t.tick(_now_s(t) + 0.6)
    _unseen_start(t)
    if back:
        t.core.handle(LinkReady(t.rig.clock.now_ns(), hello, relation))  # type: ignore[arg-type]
        t.rig.run_jobs()
    _lost_frames(t, 7.0, ticks=back)
    more = _watch_utc(t, 0, 1) if back else _watch_utc(t, *range(DOUBT_KEEP - 1))
    assert DOUBT_KEEP == 20
    assert _same(_expire(t), first, lone, more)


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
    assert orphans == lone and _lost_messages(t) == [] and _dropped_events(t) == []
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
    names = sorted(p.stem[-1] for p in (folder / "orphans").iterdir() if p.suffix == ".png")
    assert names == ["a"] * KEPT + ["b"] * KEPT
    assert [m for m in events.of(out.Message) if "folder 'orphans'" in m.text]
    data = read_session(folder)  # a reader of the session accepts the new event
    [event] = [e for e in data.events if e["type"] == "watch_frames_dropped"]
    assert event["count"]["a"] >= 25 and event["count"]["b"] >= 25 and data.bad_event_lines == 0
