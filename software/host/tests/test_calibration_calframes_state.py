"""What the user and the record get of a session calibration with calibration frames (issue #79):
the field ``frames_running`` of the event, the texts of the ends, the start-up of the record, and
the rules for the records and the images that count. The rig of
``test_calibration_calframes.py``."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from core_rig import reply
from test_calibration_calframes import (
    ALL,
    BUDGET,
    CAL_PERIOD_S,
    CALFRAMES,
    ENDS,
    RUN,
    SYNC,
    SYNC_BACK,
    CalRig,
    _restart,
    queue_command,
)

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.calibration import END_LATE, END_REFUSED, STILL_FLASHES
from flopshot.link.client import RequestTimeout
from flopshot.storage.model import ClockInfo


@pytest.fixture
def t(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CalRig:
    return CalRig(tmp_path, monkeypatch)


def running(t: CalRig) -> list[bool]:
    """``frames_running`` of each event, without the repetitions."""
    values = [e.frames_running for e in t.rig.of(out.CalibrationStatusEvent)]
    return [v for i, v in enumerate(values) if i == 0 or v != values[i - 1]]


# ====================================================================== frames_running


def test_the_event_tells_that_the_frames_run(t: CalRig) -> None:
    t.cal.publish()
    assert running(t) == [False]
    t.core.handle(RUN)
    assert running(t)[-1] is True  # before the answer of the controller
    t.rig.run_jobs()
    t.frames(t.start())
    assert running(t)[-1] is True
    t.end()
    assert len(t.solves) == 1 and running(t) == [False, True, False]


def test_the_event_while_the_gate_closes(t: CalRig) -> None:
    t.state(gate="open", watch=False)
    t.cal.publish()
    t.run()
    assert t.number() == 0 and running(t) == [False, True]
    t.wait(3.1)
    assert t.cal._run is None and running(t) == [False, True, False]


@pytest.mark.parametrize("phase", ["sync", "queue", "asked", "frames"])
@pytest.mark.parametrize("why", ENDS)
def test_the_event_after_each_end_of_the_arm(t: CalRig, why: str, phase: str) -> None:
    t.cal.publish()
    if phase == "sync":
        t.core.handle(RUN)
    else:
        queue_command(t)
    if phase in ("asked", "frames"):
        t.rig.run_jobs()
    if phase == "frames":
        t.frames(t.start(), 3)
    assert running(t) == [False, True]
    ENDS[why][0](t)
    t.wait(0.05)
    t.wait(0.3)
    assert t.cal._run is None and running(t) == [False, True, False]


def _refused(t: CalRig) -> None:
    t.rig.link.replies[CALFRAMES] = reply("calframes", ok=False, text=BUDGET)
    t.run()


def _no_start(t: CalRig) -> None:
    t.run()
    t.wait(2.1)


def _no_end(t: CalRig) -> None:
    t.run()
    t.frames(t.start(), 3)
    t.wait(6.0)


def _early_end(t: CalRig) -> None:
    t.run()
    t.frames(t.start(), 3)
    t.end(3, END_LATE)
    t.wait(0.3)


def _leave(t: CalRig) -> None:
    t.run()
    t.frames(t.start(), 3)
    t.core.handle(cmd.SetSessionCalibrationState(False))


def _session_end(t: CalRig) -> None:
    t.run()
    t.frames(t.start(), 3)
    t.core.handle(cmd.EndSession())


def _error(t: CalRig) -> None:
    t.run()
    t.cal._take_frames = lambda *a: 1 / 0  # type: ignore[method-assign, assignment, return-value]
    t.start()


OTHER_ENDS = (_refused, _no_start, _no_end, _early_end, _leave, _session_end, _error)


@pytest.mark.parametrize("end", OTHER_ENDS, ids=lambda f: f.__name__[1:])
def test_the_event_after_each_other_end(t: CalRig, end: Callable[[CalRig], None]) -> None:
    t.cal.publish()
    end(t)
    assert t.cal._run is None and running(t) == [False, True, False]


def test_a_refusal_before_the_start_does_not_run(t: CalRig) -> None:
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.run()
    assert "not started" in t.text() and running(t) == [False]


# ====================================================================== the user leaves the state


@pytest.mark.parametrize("phase", ["gate", "sync", "queue", "asked", "no answer", "frames", "end"])
def test_leave_tells_that_flashes_can_still_come(t: CalRig, phase: str) -> None:
    """Review finding S4: only when a command went to the controller. The app only sets
    ``camera_sync`` back."""
    if phase == "gate":
        t.state(gate="open", watch=False)
    if phase == "no answer":
        t.rig.link.replies[CALFRAMES] = RequestTimeout("no ack")
    if phase in ("gate", "sync"):
        t.core.handle(RUN)
    else:
        queue_command(t)
    if phase not in ("sync", "queue"):
        t.rig.run_jobs()
    if phase in ("frames", "end"):
        t.frames(t.start(), 3)
    if phase == "end":
        t.end(3, END_LATE)
    assert t.cal._run is not None
    sent = t.sent()
    t.core.handle(cmd.SetSessionCalibrationState(False))
    can_flash = phase in ("asked", "no answer", "frames")
    assert t.text() == "Session calibration idle." + (f" {STILL_FLASHES}" if can_flash else "")
    assert "Push Stop (Esc)" in STILL_FLASHES and "approximately 2 s" in STILL_FLASHES
    t.wait(0.05)
    after = {"gate": [], "sync": [SYNC, SYNC_BACK]}.get(phase, [SYNC_BACK])
    assert t.sent() == [*sent, *after] and t.solves == []


def test_leave_while_the_command_is_on_its_way(t: CalRig) -> None:
    queue_command(t)
    t.rig.arm_jobs.queued.clear()  # the job runs: it is not in the queue, and no answer came
    t.core.handle(cmd.SetSessionCalibrationState(False))
    assert STILL_FLASHES in t.text()


def test_leave_without_calibration_frames(t: CalRig) -> None:
    t.core.handle(cmd.SetSessionCalibrationState(True))
    t.core.handle(cmd.SetSessionCalibrationState(False))
    assert t.text() == "Session calibration idle."


# ====================================================================== the texts


def test_the_causes_of_a_late_frame(t: CalRig) -> None:
    """Review findings C7 and C10."""
    t.run()
    t.frames(t.start(), 1)
    t.end(1, END_LATE)
    t.wait(0.3)
    t.failed("Each camera needs 4 or more")
    error = t.calibration_record()["error"]
    warnings = " ".join(t.rig.messages("warning"))
    for part in ("62500 us late", "cal_flash_count x cal_flash_period_us", "300 ms", "Missed shot"):
        assert part in error and part in warnings


def test_another_reason_has_no_causes(t: CalRig) -> None:
    t.run()
    t.frames(t.start(), 1)
    t.end(1, END_REFUSED)
    t.wait(0.3)
    assert "Possible causes" not in t.calibration_record()["error"]


def test_a_camera_without_frames(t: CalRig) -> None:
    """Review finding C8."""
    t.rig.link.replies[CALFRAMES] = reply("calframes", ok=False, text=BUDGET)
    t.run()
    cameras = t.calibration_record()["cameras"]
    assert [cameras[c]["error"] for c in "ab"] == ["no calibration frame was made"] * 2


@pytest.mark.parametrize("kind", ["calframe", "end"])
def test_only_the_start_record_is_lost(t: CalRig, kind: str) -> None:
    """Review finding C9: the frames are not used, nothing goes again, and the message tells that
    the command possibly ran."""
    t.run()
    first = t.now + 0.005
    if kind == "calframe":
        t.frames(first, 7)
    else:
        t.end(8)
    assert t.cal._run is not None
    t.wait(2.1)
    t.failed("the start record", "was lost", "possibly ran", "16 calibration sequences in 60 s")
    assert "did not start" not in t.text() and t.number() == 1


def test_the_records_of_an_earlier_command_are_not_a_lost_start(t: CalRig) -> None:
    t.run()
    t.frames(t.start())
    t.end()
    t.run()
    t.record("calframe", cal=1, frame=7, of=8, camera_us=round(t.now * 1e6), flash_us=[], flags={})
    t.wait(2.1)
    assert "did not start the calibration frames in 2 s" in t.text()


# ====================================================================== the start-up of the record


def test_a_restart_during_the_frames_does_not_mix_the_start_ups(t: CalRig) -> None:
    """Review finding C6: ``controller`` and ``clock`` are of the start-up of the frames."""
    assert t.core.hello is not None
    boot = t.core.hello.boot
    relation = t.core.relation(boot)
    assert relation is not None
    clock = ClockInfo.from_relation(relation, t.core.clock_for_records()).to_json()
    t.run()
    first = t.start()
    t.frames(first, 3)
    _restart(t)
    assert t.core.hello.boot == 9 != boot
    t.failed("the controller restarted")
    rec = t.calibration_record()
    assert rec["controller"]["boot"] == boot
    assert rec["clock"] == clock
    assert rec["cameras"]["a"]["frames"][0]["trigger_us"] == round(first * 1e6)


# ============================================================ records and images that count


def test_the_records_of_another_command_do_not_count(t: CalRig) -> None:
    """Review finding C4: the field ``cal`` of the ``calframe`` record and of the end record."""
    t.run()
    first = t.start(cal=1)
    t.frame(0, first)
    trigger = round((first + CAL_PERIOD_S) * 1e6)
    for frame in (1, 7):  # another command: another time for the same frames
        t.record(
            "calframe",
            cal=2,
            frame=frame,
            of=8,
            camera_us=trigger - 100_000,
            flash_us=[trigger],
            flags={},
        )
    assert t.cal._run is not None and sorted(t.cal._run.slots) == [0]
    t.end(8, cal=2)
    assert t.cal._run is not None and t.cal._run.phase == "frames"
    for k in range(1, 8):
        t.frame(k, first + k * CAL_PERIOD_S)
    assert t.solves == []
    t.end()
    assert t.solves == [ALL] and t.calibration_record()["status"] == "ok"
