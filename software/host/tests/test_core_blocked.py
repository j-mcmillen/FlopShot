"""The triggers that the closed ball gate blocked (issue #559; core/blocked.py, core/tee.py).

First the counter alone, then the flow in the core without threads (the rig of
test_tee_core.py), then the complete core with the simulated controller."""

from __future__ import annotations

import dataclasses
import json
import time
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, S, make_hello
from integration_rig import session_folder, start_app
from test_tee_core import DELAY_S, PERIOD_US, TeeRig
from test_tee_integration import _config, _start, _wait
from test_tee_stream_flashes import StreamRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import ArmNotSent
from flopshot.core.blocked import BLOCK_TEXTS, TRIG_GATE_TEXT, BlockedTriggers, Moment
from flopshot.core.tee import make_tee_watcher
from flopshot.link.client import ControllerRestart, LinkError, Reply
from flopshot.link.protocol import Ack, dumps_record, parse_line
from flopshot.runner.simulate import SimSetup
from flopshot.sim.controller import REASON_GATE
from flopshot.storage.reader import read_session
from flopshot.teewatch.types import TeeStatus

FIRMWARE = Path(__file__).parents[2] / "firmware" / "main" / "shot.c"
BOTH: frozenset[out.TriggerSource] = frozenset({"radar", "mic"})


def _moment(
    reason: out.BlockReason = "no_ball",
    arm: str = "armed",
    sources: frozenset[out.TriggerSource] | None = BOTH,
    t: float | None = None,
) -> Moment:
    status = None if t is None else TeeStatus(t, "no_ball", {}, None, None, 0.0, "")
    return Moment(reason, status, arm, sources)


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


def test_many_changes_keep_the_first_state_and_the_source() -> None:
    radar: frozenset[out.TriggerSource] = frozenset({"radar"})

    def many(b: BlockedTriggers) -> out.TriggerBlocked:
        for i in range(200):
            b.sample(_moment("no_ball" if i % 2 else "outside", sources=radar))
        return b.counted(200, "tick", 19, 1)[0]

    b = BlockedTriggers()
    b.started(100, 5)
    b.sample(_moment("moving", sources=radar))
    e = many(b)
    assert (e.reason, e.source) == ("moving", "radar")
    assert e.reasons == ("moving", "outside", "no_ball")
    b.sample(_moment("calibration", sources=None))
    b.started(300, 6)
    b.sample(_moment("several", sources=radar))
    b.sample(_moment("calibration", sources=None))
    e = many(b)
    assert (e.reason, e.source) == ("calibration", None)  # not lost after many changes
    assert e.reasons == ("several", "calibration", "outside", "no_ball")


def test_no_result_yet_loses_against_a_result() -> None:
    def reason(*reasons: out.BlockReason) -> str:
        b = _counter(reasons[0])
        for x in reasons[1:]:
            b.sample(_moment(x))
        return b.counted(200, "tick", 19, 1)[0].reason

    assert reason("not_watched", "no_status", "no_ball", "moving") == "no_ball"
    assert reason("not_watched", "no_status") == "no_status"
    assert reason("no_status", "after_shot") == "after_shot"
    assert reason("no_frames", "no_ball") == "no_frames"
    assert reason("not_watched") == "not_watched"
    assert reason("no_ball", "not_watched", "no_status") == "no_ball"


def test_the_status_is_the_newest_of_its_state() -> None:
    b = _counter()
    for t in range(1, 30):
        b.sample(_moment(t=float(t)))
    assert b.counted(200, "tick", 19, 0) == []
    [e] = b.counted(300, "tick", 38, 1)
    assert e.status is not None and e.status.t == 29.0
    b.sample(_moment(t=30.0))
    b.sample(_moment("moving", t=31.0))
    b.sample(_moment(t=32.0))
    [e] = b.counted(400, "tick", 57, 2)
    assert e.status is not None and (e.reason, e.status.t) == ("no_ball", 30.0)


@pytest.mark.parametrize(("frames", "gated"), [(5, 1), (5, 3), (40, 2)])
def test_a_lost_start_record_after_a_stop_record(frames: int, gated: int) -> None:
    b = _counter()
    b.counted(200, "stop", frames, gated, "ball present")
    assert b.counted(201, "stop", frames, gated, "ball present") == []  # the same record again
    [e] = b.counted(5000, "tick", 19, 4)
    assert (e.since_ns, e.count) == (200, 4)
    [e] = b.counted(6000, "tick", 38, 5)
    assert e.count == 1


def test_the_same_numbers_after_a_stop_record_are_new() -> None:
    b = _counter()
    assert len(b.counted(200, "tick", 19, 1)) == 1
    b.counted(300, "stop", 25, 1, "ball present")
    [e] = b.counted(5000, "tick", 19, 1)  # its ``start`` record was lost
    assert e.count == 1


def test_a_lost_start_record_after_a_calibration() -> None:
    """The count of the calibration frames is used one time, not in the next watch frames too."""
    b = _counter("calibration")
    b.counted(200, "stop", 5, 0, "calibration")
    assert b.counted(300, "tick", 19, 1)[0].count == 1
    b.sample(_moment("no_ball"))
    b.started(900, 77)
    b.sample(_moment("no_ball"))
    [e] = b.counted(1000, "tick", 19, 1)
    assert (e.since_ns, e.reason) == (900, "no_ball")


def test_a_smaller_count_with_more_frames() -> None:
    b = _counter()
    b.counted(200, "tick", 19, 3)
    [e] = b.counted(5000, "tick", 38, 2)
    assert e.count == 2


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
    rig.core.handle(cmd.ChangeSetting("mic_enable", 0))
    rig.rig.run_jobs()
    rig.record()
    rig.record(more=3)
    assert [(e.count, e.source) for e in rig.blocked()] == [(3, "radar")]
    hello = make_hello(BOOT + 1, "0.5.0", 3)
    rig.core.handle(ControllerRestart(rig.rig.clock.now_ns(), BOOT, BOOT + 1, hello, 1))
    # The controller has its default settings again: the detectors are not known.
    rig.record(more=0)  # a count of 3 after the restart is new
    assert [(e.count, e.source) for e in rig.blocked()] == [(3, "radar"), (3, None)]


def _reason_of(rig: BlockRig) -> str:
    """The reason of a trigger in a time with only the state of now."""
    rig.core.tee.publish()
    rig.frame_i += 19
    rig.record()
    rig.record(more=1)
    return rig.blocked()[-1].reason


def test_the_reason_of_each_other_state(rig: BlockRig) -> None:
    rig.watch_frames(1.0)
    tee = rig.core.tee
    assert _reason_of(rig) == "no_ball"
    tee.flash_ok = False
    assert _reason_of(rig) == "watch_fault"
    tee._gate_old = True  # the link was lost
    assert _reason_of(rig) == "gate_not_known"
    assert tee.arm_prep is not None
    tee.arm_prep = dataclasses.replace(tee.arm_prep, on=False)
    assert _reason_of(rig) == "not_watched"
    rig.core.board.focus = True
    assert _reason_of(rig) == "calibration"


def test_after_a_shot(tmp_path: Path) -> None:
    r = BlockRig(tmp_path)
    r.armed_watch()
    r.watch_frames(1.5)
    assert r.core.tee.gate == "open"
    r.record("stop", why="ball present")
    r.state(gate="open", watch=False)
    trigger_s = r.now + 0.5
    lines = r.rig.lines(1, trigger_s)
    lines[0] = dumps_record({**json.loads(lines[0][1:]), "gate": "open"})
    r.rig.feed(lines, at_s=trigger_s + 0.2)
    r.tick(trigger_s + 0.25)
    r.gated = 0
    r.watch_start(trigger_s + 0.8)
    r.state(gate="closed", watch=True)
    r.watch_frames(0.2)
    r.record(more=1)
    assert r.blocked()[-1].reason == "after_shot"


def test_calibration_frames_through_the_records(rig: BlockRig) -> None:
    rig.watch_frames(1.0)
    rig.core.calibration.session_cal_active = True
    rig.core.tick()
    rig.record("stop", why="calibration")
    stop = rig.rig.clock.now_ns()
    rig.core.calibration.session_cal_active = False
    rig.tick(rig.now + 1.0)
    rig.gated = 0
    rig.watch_start(rig.now + 0.01)
    rig.watch_frames(0.5)
    rig.record(more=2)
    [e] = rig.blocked()
    assert (e.since_ns, e.count, e.reason) == (stop, 2, "calibration")
    # The end of the arm: the calibration frames are not in the counts of the next arm.
    rig.record("stop", why="calibration")
    rig.core.handle(cmd.Stop())
    rig.rig.run_jobs()
    rig.tick(rig.now + 0.1)
    rig.arm()
    rig.gated = 0
    rig.watch_start(rig.now + 0.01)
    start = rig.rig.clock.now_ns()
    rig.watch_frames(0.5)
    rig.record(more=1)
    assert (rig.blocked()[-1].since_ns, rig.blocked()[-1].reason) == (start, "no_ball")


def test_the_status_of_the_event_is_new(rig: BlockRig) -> None:
    for _ in range(5):
        rig.watch_frames(1.0)
        rig.record()
    since = rig.rig.clock.now_ns()
    rig.watch_frames(1.0)
    rig.record(more=1)
    [e] = rig.blocked()
    assert e.status is not None and since < e.status.t * S <= e.t_ns


def test_the_frames_stopped(rig: BlockRig) -> None:
    rig.watch_frames(1.0)
    rig.record()
    rig.rig.clock.set_ns(round((rig.now + 1.0) * S))  # no frame and no tick of the core
    rig.record(more=1)
    assert rig.blocked()[-1].reasons == ("no_ball", "no_frames")
    rig.record(more=1)
    e = rig.blocked()[-1]
    assert e.reason == "no_frames" and e.status is not None and e.status.state == "stale"


def _one_frame(rig: BlockRig, camera: str) -> None:
    """The next watch frame, of one camera only."""
    t = (rig.start_us + rig.frame_i * PERIOD_US) / 1e6 + DELAY_S
    image, *_ = rig.scene.image_for(rig.frame_i, 0, "lit")
    rig.rig.frame(camera, t, image=image)  # type: ignore[arg-type]
    rig.tick(t)


def test_the_first_moments_of_an_arm(tmp_path: Path) -> None:
    """The records come before the result of the arm command, and camera A before camera B."""
    r = BlockRig(tmp_path)
    r.scene.remove()
    r.enable()
    r.core.handle(cmd.Ready())
    r.rig.feed(
        [
            dumps_record(
                {"t": "state", "state": "ready", "mode": "normal", "seconds": 300}
                | {"gate": "closed", "watch": True}
            )
        ]
    )
    r.watch_start(r.now + 0.01)
    r.core.tick()
    r.record(more=1)
    assert r.blocked()[-1].reasons == ("no_status",)  # not "not_watched"
    r.rig.run_jobs()
    _one_frame(r, "a")
    assert r.core.tee.status is not None and r.core.tee.status.state == "stale"
    r.record(more=1)
    e = r.blocked()[-1]
    assert e.reasons == ("no_status",) and e.status is None  # not "no_frames"
    r.watch_frames(0.5)
    r.record(more=1)
    assert r.blocked()[-1].reason == "no_ball"
    assert r.blocked()[-1].reasons == ("no_status", "no_ball")


def test_new_watch_frames_without_a_shot(tmp_path: Path) -> None:
    """The status of the watch frames from before the opening of the gate does not count."""
    r = BlockRig(tmp_path)
    r.armed_watch()
    r.watch_frames(1.5)
    assert r.core.tee.gate == "open"
    r.record("stop", why="ball present")
    r.scene.remove()
    r.tick(r.now + 2.0)
    r.gated = 0
    r.watch_start(r.now + 0.01)
    r.state(gate="closed", watch=True)
    r.record(more=1)
    assert r.blocked()[-1].reasons == ("no_status",) and r.blocked()[-1].status is None
    r.watch_frames(0.5)
    r.record(more=1)
    assert r.blocked()[-1].reason == "no_ball"


@pytest.mark.parametrize("ball", [False, True])
def test_stream_mode_with_watch_flashes(tmp_path: Path, ball: bool) -> None:
    """The real detector in stream mode: the reason in the first second."""
    r = StreamRig(tmp_path, real=True)
    if not ball:
        r.scene.remove()
    r.watch_on()
    r.run(0.6)
    rec = {"t": "watch", "ev": "tick", "frames": 11, "flashes": 6, "no_shutter": 0, "late": 0}
    r.rig.feed([dumps_record({**rec, "gated": 1})])
    [e] = r.rig.of(out.TriggerBlocked)
    assert e.reason == ("moving" if ball else "no_ball"), e.reasons
    assert e.reasons[0] == "no_status" and e.status is not None
    assert "no_frames" not in e.reasons and "not_watched" not in e.reasons


@pytest.mark.parametrize("sent", [False, True])
def test_the_end_of_the_session_gives_the_events_that_wait(rig: BlockRig, sent: bool) -> None:
    """``sent``: the answer to ``trig`` did not come before the end."""
    rig.watch_frames(1.0)
    rig.record()
    rig.trig(rig.refusal(), run=False)
    if sent:
        rig.rig.link_jobs.queued.clear()
    rig.record(more=2)
    assert rig.blocked() == []
    rig.core.end_session()
    assert [(e.source, e.count) for e in rig.blocked()] == (
        [("manual", 1), (None, 1)] if sent else [(None, 2)]
    )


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


@pytest.mark.parametrize("ball", [False, True])
def test_simulated_controller_the_first_second(
    tmp_path: Path, tee_sim_setup: SimSetup, ball: bool
) -> None:
    """The reason of a hit in the first second of watch frames, with the real detector."""
    s = tee_sim_setup
    sim = s.server.controller
    assert s.scenes is not None
    if not ball:
        for scene in s.scenes.values():
            scene.remove()
    app, events = start_app(tmp_path, s, tee_factory=make_tee_watcher)
    result = ("moving", "just_placed") if ball else ("no_ball",)
    try:
        app.command(cmd.SetTeeWatch(True, _config()))
        events.wait(out.TeeEvent, pred=lambda e: e.enabled)
        arm: Any = app.core.arm  # type: ignore[union-attr]
        for n in range(1, 4):
            t0 = app.clock.now_ns()
            app.command(cmd.Ready())
            events.wait(
                out.TeeEvent,
                pred=lambda e, t0=t0: (
                    e.t_ns > t0 and e.watch and e.status is not None and e.status.state in result
                ),
            )
            assert not sim.inject_shot("mic")
            e = events.wait(out.TriggerBlocked, n, timeout=5.0)[n - 1]
            assert e.reason in result, e.reasons
            assert e.status is not None and e.status.t * S >= e.since_ns - 0.5 * S
            app.command(cmd.Stop())
            _wait(lambda: not sim.armed and arm.controller == "idle", what="stopped")
            # A frame of these watch frames that comes in the next ones gives them a wrong index
            # of the lit frames for some seconds ("dark", until the index test).
            time.sleep(0.5)
    finally:
        app.command(cmd.Stop())
        app.end()
