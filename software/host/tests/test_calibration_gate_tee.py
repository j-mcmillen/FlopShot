"""The ball gate lock of the state "session calibration" with the tee watcher (review R1-N2
of pull request #202): the tee rig of ``test_tee_core.py`` sees a still ball, so its own
rules let ``ball present`` go. Only the lock of the core (``Core.tee_may_open``) stops it."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_tee_core import _armed_and_watching

import flopshot.core.calibration as core_calibration
from flopshot.core import commands as cmd


def test_the_state_stops_ball_present_and_its_end_lets_it_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The fixture is seen while the state is active (B1 near the tee): "present".
    seen = {"value": "present"}
    monkeypatch.setattr(core_calibration, "fixture_presence", lambda *a, **k: seen["value"])
    t = _armed_and_watching(tmp_path)
    t.core.handle(cmd.SetSessionCalibrationState(True))
    t.rig.run_jobs()
    t.watch_frames(2.0)  # a still ball for more than 1 s: the tee watcher would open the gate
    assert "ball present" not in t.sent()
    assert t.core.tee.may_open() == ""  # the tee rules alone let it go
    assert t.core.tee_may_open() != ""

    # The fixture is removed: the presence check gives "absent", the state ends, and the
    # tee watcher opens the gate with the next frames.
    seen["value"] = "absent"
    t.watch_frames(1.5)
    assert t.core.calibration.session_cal_active is False
    assert "ball present" in t.sent()
