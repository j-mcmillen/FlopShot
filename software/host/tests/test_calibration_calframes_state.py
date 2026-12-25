"""What the user and the record get of a session calibration with calibration frames (issue #79):
the field ``frames_running`` of the event, the texts of the ends, the start-up of the record, and
the rules for the records and the images that count. The rig of
``test_calibration_calframes.py``."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from core_rig import reply
from test_calibration_calframes import BUDGET, CALFRAMES, ENDS, RUN, CalRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.calibration import END_LATE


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


@pytest.mark.parametrize("phase", ["queue", "asked", "frames"])
@pytest.mark.parametrize("why", ENDS)
def test_the_event_after_each_end_of_the_arm(t: CalRig, why: str, phase: str) -> None:
    t.cal.publish()
    t.core.handle(RUN)
    if phase != "queue":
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
