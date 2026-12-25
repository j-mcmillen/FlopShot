"""The end record of the calibration frames with a reason (issue #79, review finding C2): the app
solves the frames only when the arm of the controller continues. The rig of
``test_calibration_calframes.py``."""

from __future__ import annotations

from pathlib import Path

import pytest
from firmware_source import FirmwareSource, read_texts
from test_calibration_calframes import ALL, CalRig

from flopshot.core.calibration import ARM_CONTINUES, END_LATE, END_REFUSED
from flopshot.sim import calframes as sim
from flopshot.sim.controller import REASON_DISARM, REASON_STOP

STOP = "The command 'stop' was given."
DISARM = "The strobe is disarmed (the arm time ended, or a disarm occurred)."
FAULT = "FAULT: The bank voltage is low."


@pytest.fixture
def t(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CalRig:
    return CalRig(tmp_path, monkeypatch)


@pytest.mark.parametrize("reason", [STOP, DISARM, FAULT, "A reason that the app does not know."])
@pytest.mark.parametrize("frames", [3, 8])
def test_no_solve_when_the_idle_line_does_not_come(t: CalRig, reason: str, frames: int) -> None:
    """The end record tells the cause: the app does not need the ``state`` line ``idle``."""
    t.run()
    t.frames(t.start(), frames)
    t.end(frames, reason)
    t.wait(0.3)
    t.failed(reason[1:])
    t.wait(1.5)
    assert t.solves == []
    rec = t.calibration_record()
    assert reason[1:] in rec["error"] and "can be used" not in rec["error"]


@pytest.mark.parametrize("reason", [END_LATE, END_REFUSED])
def test_an_idle_line_after_the_end_record_gives_no_solve(t: CalRig, reason: str) -> None:
    """The arm continues after these two reasons, but only the controller state decides."""
    t.run()
    t.frames(t.start(), 3)
    t.end(3, reason)
    t.wait(0.1)
    assert t.solves == [] and t.cal._run is not None
    t.record("state", state="idle", reason=DISARM, fault=False)
    t.wait(0.3)
    t.failed(reason[1:])


@pytest.mark.parametrize("reason", [END_LATE, END_REFUSED])
def test_the_arm_continues(t: CalRig, reason: str) -> None:
    t.run()
    t.frames(t.start(), 3)
    t.end(3, reason)
    t.wait(0.2)
    assert t.solves == []
    t.wait(0.1)
    assert t.solves == [(1, [0, 1, 2], [0, 1, 2])]


def test_an_end_record_with_no_reason_and_all_the_frames(t: CalRig) -> None:
    t.run()
    t.frames(t.start())
    t.end()
    assert t.solves == [ALL]


def test_the_texts_are_those_of_the_firmware_and_of_the_simulated_controller() -> None:
    """The names of the firmware: ``cal_logic.h`` and ``shot.c``."""
    fw = FirmwareSource(read_texts())
    late, refused = fw.string_define("CAL_TEXT_LATE"), fw.string_define("CAL_TEXT_REFUSED")
    assert (END_LATE, END_REFUSED) == (late, refused) == (sim.END_LATE, sim.END_REFUSED)
    assert (STOP, DISARM) == (REASON_STOP, REASON_DISARM)
    assert {STOP, DISARM} <= fw.all_strings()
    others = {STOP, DISARM, sim.END_NOT_READY, fw.string_define("CAL_TEXT_NOT_READY")}
    assert not others & ARM_CONTINUES
