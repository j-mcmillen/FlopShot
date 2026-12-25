"""The end record of the calibration frames with a reason (issue #79, review finding C2): the app
solves the frames only when the arm of the controller continues. The rig of
``test_calibration_calframes.py``."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_calibration_calframes import CalRig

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
