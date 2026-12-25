"""The camera delay that the calibration frames of a command show (issue #79, review finding C1):
it is measured again for each command, so a delay that changes during a session (for example with
another exposure) does not stop the next session calibrations. The rig of
``test_calibration_calframes.py``; the images come at each camera delay of the test."""

from __future__ import annotations

from pathlib import Path

import pytest
import test_calibration_calframes as calframes_rig
import test_tee_core as tee_rig
from test_calibration_calframes import CAL_PERIOD_S, CalRig


def set_delay(monkeypatch: pytest.MonkeyPatch, delay_s: float) -> None:
    """The images of the rig come this time after their camera triggers (all kinds)."""
    monkeypatch.setattr(tee_rig, "DELAY_S", delay_s)
    monkeypatch.setattr(calframes_rig, "DELAY_S", delay_s)


def next_run(t: CalRig, seconds: float = 0.6) -> None:
    """The controller starts the watch frames again after the frames of a command."""
    t.state(gate="closed", watch=True)
    t.watch_start(t.rig.clock.now_ns() / 1e9 + 0.1)
    t.watch_frames(seconds)
    t.now = t.rig.clock.now_ns() / 1e9


def calibrate(t: CalRig, cal: int) -> None:
    """A complete command, number ``cal``."""
    t.run()
    first = t.start(cal)
    for k in range(8):
        t.frame(k, first + k * CAL_PERIOD_S, cal=cal)
    t.end(cal=cal)
    t.wait(1.1)


@pytest.mark.parametrize(("before_ms", "after_ms"), [(70, 60), (60, 70)])
def test_a_camera_delay_that_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before_ms: int, after_ms: int
) -> None:
    """A delay of more than one watch period (52.6 ms) comes only from the calibration frames.
    After a change of the delay, with new watch frames, each session calibration is correct."""
    set_delay(monkeypatch, before_ms / 1e3)
    t = CalRig(tmp_path, monkeypatch)
    calibrate(t, 1)
    assert t.calibration_record(1)["status"] == "ok"
    set_delay(monkeypatch, after_ms / 1e3)
    for cal in (2, 3, 4):
        next_run(t)
        calibrate(t, cal)
        rec = t.calibration_record(cal)
        assert (rec["status"], rec["error"]) == ("ok", None)
        delays = {f["frame_delay_ms"] for c in "ab" for f in rec["cameras"][c]["frames"]}
        assert all(d == pytest.approx(after_ms, abs=0.01) for d in delays)
    frames = list(range(8))
    assert t.solves == [(n, frames, frames) for n in (1, 2, 3, 4)]
