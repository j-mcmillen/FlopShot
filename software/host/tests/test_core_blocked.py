"""The triggers that the closed ball gate blocked (issue #559; core/blocked.py, core/tee.py).

First the counter alone, then the flow in the core without threads (the rig of
test_tee_core.py), then the complete core with the simulated controller."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, S, make_hello
from integration_rig import session_folder
from test_tee_core import TeeRig
from test_tee_integration import _start

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import ArmNotSent
from flopshot.core.blocked import BLOCK_TEXTS, MAX_MOMENTS, TRIG_GATE_TEXT, BlockedTriggers, Moment
from flopshot.link.client import ControllerRestart, LinkError, Reply
from flopshot.link.protocol import Ack, dumps_record, parse_line
from flopshot.runner.simulate import SimSetup
from flopshot.sim.controller import REASON_GATE
from flopshot.storage.reader import read_session

FIRMWARE = Path(__file__).parents[2] / "firmware" / "main" / "shot.c"
BOTH: frozenset[out.TriggerSource] = frozenset({"radar", "mic"})


def _moment(
    reason: out.BlockReason = "no_ball",
    arm: str = "armed",
    sources: frozenset[out.TriggerSource] | None = BOTH,
) -> Moment:
    return Moment(reason, None, arm, sources)


def _counter(reason: out.BlockReason = "no_ball") -> BlockedTriggers:
    b = BlockedTriggers()
    b.started(100, 5)
    b.sample(_moment(reason))
    return b


# ====================================================================== the counter


def test_each_new_trigger_one_time() -> None:
    b = _counter()
    assert b.counted(200, "tick", 19, 0) == []
    [e] = b.counted(300, "tick", 38, 1)
    assert (e.t_ns, e.since_ns, e.count, e.source, e.reason) == (300, 200, 1, None, "no_ball")
    assert e.text == BLOCK_TEXTS["no_ball"] and e.reasons == ("no_ball",)
    assert b.counted(400, "tick", 57, 1) == []
    [e] = b.counted(450, "stop", 60, 3, "stop")
    assert (e.since_ns, e.t_ns, e.count) == (400, 450, 2)


def test_repeated_records_give_nothing() -> None:
    b = _counter()
    assert len(b.counted(200, "tick", 19, 1)) == 1
    assert b.counted(201, "tick", 19, 1) == []
    assert len(b.counted(300, "tick", 38, 2)) == 1
    b.started(301, 5)  # the start record of the same run again
    assert b.counted(302, "tick", 19, 1) == []  # an old record again
    assert b.counted(400, "stop", 40, 2, "stop") == []
    assert b.counted(401, "stop", 40, 2, "stop") == []


def test_a_lost_record_comes_with_the_next_one() -> None:
    b = _counter()
    b.counted(200, "tick", 19, 0)
    [e] = b.counted(900, "tick", 152, 3)
    assert (e.since_ns, e.count) == (200, 3)


def test_a_new_run_and_a_restart_start_at_zero() -> None:
    b = _counter()
    b.counted(200, "stop", 19, 4, "ball present")
    b.started(500, 77)
    b.sample(_moment("after_shot"))
    [e] = b.counted(600, "tick", 19, 4)
    assert (e.since_ns, e.count, e.reason) == (500, 4, "after_shot")
    b.restarted(700)
    b.started(800, 5)
    b.sample(_moment())
    [e] = b.counted(900, "tick", 19, 1)
    assert (e.since_ns, e.count) == (800, 1)


@pytest.mark.parametrize("gated", [1, 5])
def test_a_lost_start_record(gated: int) -> None:
    """Fewer frames, or a smaller count: other watch frames, and their count is new."""
    b = _counter()
    b.counted(200, "tick", 190, 3)
    [e] = b.counted(5000, "tick", 19, gated)
    assert (e.since_ns, e.count) == (200, gated)


def test_a_run_from_before_the_app_gives_no_old_trigger() -> None:
    b = BlockedTriggers()
    b.sample(_moment())
    assert b.counted(200, "tick", 500, 9) == []
    [e] = b.counted(300, "tick", 519, 10)
    assert e.count == 1


def test_a_record_without_the_count() -> None:
    assert _counter().counted(200, "tick", 19, None) == []


def test_the_state_of_the_time_before_the_change() -> None:
    b = _counter("no_status")
    b.sample(_moment("moving"))
    b.sample(_moment("just_placed"))
    b.sample(_moment("just_placed", arm="stopped"))
    [e] = b.counted(200, "stop", 19, 1, "ball present")
    assert (e.reason, e.arm_state) == ("moving", "armed")
    assert e.reasons == ("no_status", "moving", "just_placed")
    b = _counter("moving")  # the ball was there, then it was gone
    b.sample(_moment("no_ball"))
    [e] = b.counted(200, "tick", 19, 1)
    assert e.reason == "moving"
    [e] = b.counted(300, "tick", 38, 2)  # the next time starts with the last state
    assert e.reason == "no_ball" and e.reasons == ("no_ball",)


def test_a_calibration_in_the_time_comes_first() -> None:
    b = _counter("no_ball")
    b.sample(_moment("calibration"))
    [e] = b.counted(200, "tick", 19, 1)
    assert e.reason == "calibration"
    # The triggers during the calibration frames are in the count of the next watch frames.
    b.counted(300, "stop", 25, 1, "calibration")
    b.sample(_moment("no_ball"))
    b.started(900, 77)
    [e] = b.counted(1000, "tick", 19, 2)
    assert (e.since_ns, e.count, e.reason) == (300, 2, "calibration")


def test_calibration_frames_and_then_a_new_arm() -> None:
    b = _counter("calibration")
    b.counted(300, "stop", 25, 0, "calibration")
    b.arm_ended()
    b.started(900, 77)
    b.sample(_moment("no_ball"))
    [e] = b.counted(1000, "tick", 19, 1)
    assert (e.since_ns, e.reason) == (900, "no_ball")


def test_many_changes_keep_the_first_state() -> None:
    b = _counter("moving")
    for i in range(3 * MAX_MOMENTS):
        b.sample(_moment("no_ball" if i % 2 else "outside"))
    assert len(b._moments) == MAX_MOMENTS
    [e] = b.counted(200, "tick", 19, 1)
    assert e.reason == "moving"


def test_the_source_only_if_the_other_detector_was_off() -> None:
    def source(*sources: frozenset[out.TriggerSource] | None) -> object:
        b = BlockedTriggers()
        b.started(100, 5)
        for s in sources:
            b.sample(_moment(sources=s))
        return b.counted(200, "tick", 19, 1)[0].source

    radar: frozenset[out.TriggerSource] = frozenset({"radar"})
    mic: frozenset[out.TriggerSource] = frozenset({"mic"})
    assert source(radar) == "radar" and source(mic) == "mic"
    assert source(BOTH) is None and source(None) is None and source(frozenset()) is None
    assert source(radar, None) is None and source(radar, BOTH) is None
    assert source(radar, mic) is None


def test_the_manual_trigger() -> None:
    b = _counter()
    # The answer first, then the count.
    b.manual_sent()
    assert b.manual_done(150) == []
    [e] = b.counted(200, "tick", 19, 1)
    assert (e.source, e.count) == ("manual", 1)
    # The count first: the event waits for the answer.
    b.manual_sent()
    assert b.counted(300, "tick", 38, 3) == []
    first, second = b.manual_done(310)
    assert (first.source, first.count) == ("manual", 1)
    assert (second.source, second.count) == (None, 1)
    assert first.t_ns == second.t_ns == 300
    # Not blocked by the gate (IDLE, not sent, or stopped before its send).
    b.manual_sent()
    assert b.counted(400, "tick", 57, 4) == []
    [e] = b.manual_done(None)
    assert e.source is None


def test_a_manual_trigger_that_is_in_no_count_does_not_hide_a_later_trigger() -> None:
    b = _counter()
    b.manual_sent()
    b.manual_done(50)  # from before the start record
    assert b.counted(200, "tick", 19, 1)[0].source is None
    b.manual_sent()
    b.manual_done(250)
    assert b.counted(300, "tick", 38, 1) == []
    assert b.counted(400, "tick", 57, 1) == []
    assert b.counted(500, "tick", 76, 2)[0].source is None
    b.manual_sent()
    b.manual_done(550)
    b.started(600, 77)
    b.sample(_moment())
    assert b.counted(700, "tick", 19, 1)[0].source is None


def test_the_texts() -> None:
    assert TRIG_GATE_TEXT in REASON_GATE.lower()
    assert f'refused("{TRIG_GATE_TEXT[0].upper()}{TRIG_GATE_TEXT[1:]}' in FIRMWARE.read_text(
        encoding="utf-8"
    )
    for text in BLOCK_TEXTS.values():
        assert "hit" not in text


# ====================================================================== the core, no threads


class BlockRig(TeeRig):
    gated = 0

    def armed_watch(self) -> None:
        self.enable()
        self.arm()
        self.state(gate="closed", watch=True)
        self.gated = 0
        self.watch_start(self.now + 0.01)

    @property
    def now(self) -> float:
        return self.rig.clock.now_ns() / S

    def record(self, ev: str = "tick", more: int = 0, **extra: Any) -> None:
        self.gated += more
        rec = {"t": "watch", "ev": ev, "frames": self.frame_i, "flashes": 0, "no_shutter": 0}
        rec.update({"late": 0, "gated": self.gated, **extra})
        self.rig.feed([dumps_record(rec)])

    def blocked(self) -> list[out.TriggerBlocked]:
        return self.rig.of(out.TriggerBlocked)

    def trig(self, answer: object, run: bool = True) -> None:
        self.rig.link.replies["trig"] = answer
        self.core.handle(cmd.ManualTrigger())
        if run:
            self.rig.run_jobs()

    def refusal(self, text: str = REASON_GATE) -> Reply:
        ack = parse_line(
            dumps_record({"t": "ack", "req": 1, "cmd": "trig", "ok": False, "text": text})
        )
        assert isinstance(ack, Ack)
        now = self.rig.clock.now_ns()
        return Reply(ack, now, now)


@pytest.fixture
def rig(tmp_path: Path) -> BlockRig:
    r = BlockRig(tmp_path)
    r.scene.remove()
    r.armed_watch()
    return r


def test_no_ball(rig: BlockRig) -> None:
    rig.watch_frames(0.5)
    rig.record()
    before = rig.rig.clock.now_ns()
    rig.watch_frames(1.0)
    sent = rig.sent()
    rig.record(more=1)
    [e] = rig.blocked()
    assert (e.count, e.source, e.reason, e.arm_state) == (1, None, "no_ball", "armed")
    assert e.since_ns == before and e.t_ns == rig.rig.clock.now_ns()
    assert e.status is not None and e.status.state == "no_ball"
    assert rig.sent() == sent  # nothing goes to the controller
    rig.record()
    assert len(rig.blocked()) == 1
    rig.rig.writer.flush()
    lines = rig.rig.session.events_path.read_text(encoding="utf-8").splitlines()
    [line] = [x for x in map(json.loads, lines) if x["type"] == "trigger_blocked"]
    assert line["count"] == 1 and line["source"] is None and line["reason"] == "no_ball"
    assert line["reasons"] == ["no_ball"] and line["arm_state"] == "armed"
    assert line["since_utc"] < line["until_utc"]


def test_ball_placed_the_state_before_the_gate_opened(tmp_path: Path) -> None:
    r = BlockRig(tmp_path)
    r.armed_watch()
    r.watch_frames(0.6)
    r.record()
    assert r.core.tee.status is not None and r.core.tee.status.state == "moving"
    while "ball present" not in r.sent():
        r.watch_frames(0.1)
    r.record("stop", more=1, why="ball present")
    [e] = r.blocked()
    assert e.reason == "moving" and e.reasons == ("moving", "just_placed")
    assert e.status is not None and e.status.state == "moving" and e.arm_state == "armed"


def test_the_state_before_a_stop_of_the_user(rig: BlockRig) -> None:
    rig.watch_frames(1.0)
    rig.record()
    rig.core.handle(cmd.Stop())  # the arm state is "stopped" before the watch stop record
    rig.core.tick()
    rig.record("stop", more=1, why="stop")
    rig.rig.run_jobs()
    [e] = rig.blocked()
    assert (e.reason, e.arm_state) == ("no_ball", "armed")


def test_just_armed(rig: BlockRig) -> None:
    rig.record(more=1)
    assert rig.blocked()[0].reason == "no_status"


def test_during_a_calibration(rig: BlockRig) -> None:
    rig.watch_frames(1.0)
    rig.record()
    rig.core.calibration.session_cal_active = True
    rig.core.tick()
    rig.record(more=1)
    assert rig.blocked()[0].reason == "calibration"


def test_manual_trigger_refused(rig: BlockRig) -> None:
    rig.watch_frames(1.0)
    rig.trig(rig.refusal())
    assert rig.blocked() == []
    rig.record(more=1)
    assert [e.source for e in rig.blocked()] == ["manual"]


def test_manual_trigger_with_the_count_before_the_answer(rig: BlockRig) -> None:
    rig.watch_frames(1.0)
    rig.trig(rig.refusal(), run=False)
    rig.record(more=2)
    assert rig.blocked() == []
    rig.rig.run_jobs()
    assert [(e.source, e.count) for e in rig.blocked()] == [("manual", 1), (None, 1)]


@pytest.mark.parametrize(
    ("answer", "source"),
    [
        (LinkError("no ack"), "manual"),  # possibly blocked: never shown as a hit
        (ArmNotSent("a stop came"), None),
        ("Refused: The sequencer is IDLE.", None),
    ],
)
def test_other_ends_of_the_manual_trigger(rig: BlockRig, answer: Any, source: Any) -> None:
    rig.watch_frames(1.0)
    rig.trig(rig.refusal(answer) if isinstance(answer, str) else answer)
    rig.record(more=1)
    assert [e.source for e in rig.blocked()] == [source]


def test_a_stop_removes_a_manual_trigger_that_waits(rig: BlockRig) -> None:
    rig.watch_frames(1.0)
    rig.trig(rig.refusal(), run=False)
    rig.record(more=1)
    assert rig.blocked() == []
    rig.core.handle(cmd.Stop())
    assert [e.source for e in rig.blocked()] == [None]
    rig.rig.run_jobs()
    assert "trig" not in rig.sent()


def test_the_microphone_is_off(rig: BlockRig) -> None:
    rig.watch_frames(1.0)
    rig.record()
    rig.core.handle(cmd.ChangeSetting("mic_enable", 0))
    rig.record(more=1)  # the change is on its way: the detectors are not known
    rig.rig.run_jobs()
    rig.record(more=1)  # not known in a part of this time
    rig.record(more=1)
    assert [e.source for e in rig.blocked()] == [None, None, "radar"]
    rig.rig.link.replies["get"] = LinkError("no ack")
    rig.core.handle(cmd.ChangeSetting("mic_enable", 1))
    rig.rig.run_jobs()
    rig.record()
    rig.record(more=1)
    assert rig.blocked()[-1].source is None


def test_a_restart_of_the_controller(rig: BlockRig) -> None:
    rig.watch_frames(1.0)
    rig.record(more=3)
    hello = make_hello(BOOT + 1, "0.5.0", 3)
    rig.core.handle(ControllerRestart(rig.rig.clock.now_ns(), BOOT, BOOT + 1, hello, 1))
    rig.rig.run_jobs()
    assert len(rig.blocked()) == 1
    rig.record(more=0)  # a count of 3 after the restart is new
    assert rig.blocked()[-1].count == 3


def test_no_watch_frames_no_event(tmp_path: Path) -> None:
    """Stream mode without watch flashes: the firmware sends no ``watch`` record, so no count."""
    r = BlockRig(tmp_path, mode="stream")
    r.enable(lit=False)
    r.arm()
    r.trig(r.refusal())
    r.tick(r.now + 3)
    assert r.blocked() == []


# ====================================================================== the simulated controller


def test_simulated_controller(tmp_path: Path, tee_sim_setup: SimSetup) -> None:
    s = tee_sim_setup
    sim = s.server.controller
    assert s.scenes is not None
    for scene in s.scenes.values():
        scene.remove()  # no ball: the gate stays closed
    app, events, _ = _start(tmp_path, s)
    try:
        app.command(cmd.Ready())
        events.wait(
            out.TeeEvent, pred=lambda e: e.watch and e.status and e.status.state == "no_ball"
        )
        n0 = len(events.of(out.TriggerBlocked))
        assert n0 == 0
        t0 = app.clock.now_ns()
        assert not sim.inject_shot("radar")
        [e] = events.wait(out.TriggerBlocked, timeout=5.0)
        t1 = app.clock.now_ns()
        assert (e.count, e.source, e.arm_state) == (1, None, "armed")
        assert "no_ball" in e.reasons and e.since_ns <= t1 and t0 <= e.t_ns <= t1
        app.command(cmd.ManualTrigger())
        assert events.wait(out.TriggerBlocked, 2, timeout=5.0)[1].source == "manual"
        time.sleep(1.2)
        assert len(events.of(out.TriggerBlocked)) == 2 == sim.gated_triggers
        assert not events.of(out.ShotStarted)
        assert not sim.inject_shot("mic")
        app.command(cmd.Stop())  # the stop record has the last triggers
        assert events.wait(out.TriggerBlocked, 3, timeout=5.0)[2].arm_state == "armed"
    finally:
        app.command(cmd.Stop())
        app.end()
    data = read_session(session_folder(tmp_path))
    lines = [x for x in data.events if x["type"] == "trigger_blocked"]
    assert [x["source"] for x in lines] == [None, "manual", None]
    assert data.records == [] and data.orphans == []
