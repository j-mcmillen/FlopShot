"""The end of the state "session calibration" uses only a presence result of this state and
of its own session calibration (review R1-N1 of pull request #202).

The fixture is placed again at a second pose (turned 5 degrees, moved 6 cm or 10 cm) and
calibrated again with the watch frames. The presence check must not use the result of the
first session calibration (the balls at the old positions): the state stays while the
fixture is on the mat, and ends when the fixture is removed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import core_rig
import numpy as np
import pytest
from test_calibration_integration import _absent_frames, _fixture_scene, _write_test_fixture

import flopshot.core.calibration as core_calibration
from flopshot.calibration.store import save_camera_calibration
from flopshot.core import commands as cmd
from flopshot.core.calibration import CalibrationManager
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects import (
    BackgroundOptions,
    make_background,
    make_fixture,
    render_calibration_frames,
)
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.sets.build import moved_geometry

FRAME_NS = 100_000_000  # 10 lit watch frames in 1 s


@pytest.fixture(scope="module")
def base() -> dict[str, Any]:
    p, cam_cal, fix1 = _fixture_scene()
    return {"p": p, "cam_cal": cam_cal, "fix1": dict(fix1.images), "absent": _absent_frames(p)}


def _pose_frames(p: Any, pose: str) -> dict[str, np.ndarray]:
    """The fixture frames at a second pose of the fixture (the unit does not move)."""
    g = p.geometry
    if pose == "turn5":
        g2 = moved_geometry(g, "turn", 5.0)
    else:
        shift = {"shift6": 0.06, "shift10": 0.10}[pose]
        g2 = SessionGeometry(g.R_unit_fixture, g.t_unit_fixture + g.R_unit_fixture[:, 0] * shift)
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    fr = render_calibration_frames(
        make_fixture(g2, fdef),
        p.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=11,
        extra=(make_background(g2, BackgroundOptions()),),
    )[0]
    return dict(fr.images)


def _rig(tmp_path: Path, base: dict[str, Any]) -> core_rig.Rig:
    store = tmp_path / "rig" / "calibrations"
    save_camera_calibration(base["cam_cal"], store, active=True)
    _write_test_fixture(store)
    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    return rig


def _feed(rig: core_rig.Rig, images: dict[str, np.ndarray], n: int) -> None:
    """``n`` lit watch frames, 0.1 s apart, ending at the time of the clock (no jobs run)."""
    t_end = rig.clock.now_ns()
    for k in range(n):
        tk = t_end - (n - 1 - k) * FRAME_NS
        rig.core.on_lit_watch_images((("a", tk, images["a"]), ("b", tk, images["b"])))


def _calibrate_first_pose(rig: core_rig.Rig, base: dict[str, Any]) -> None:
    fix1 = base["fix1"]
    rig.core.handle(
        cmd.RunSessionCalibration(
            level_reference="mat", frames_a=(fix1["a"],), frames_b=(fix1["b"],)
        )
    )
    rig.run_jobs()
    rig.writer.flush()
    assert rig.core.calibration.session_calibration.status != "fail"


def _locked(rig: core_rig.Rig) -> bool:
    return rig.core.calibration.session_cal_active and rig.core.tee_may_open() != ""


@pytest.mark.parametrize("pose", ["turn5", "shift6", "shift10"])
def test_a_new_pose_keeps_the_state_until_the_fixture_is_removed(
    tmp_path: Path, base: dict[str, Any], pose: str
) -> None:
    rig = _rig(tmp_path, base)
    _calibrate_first_pose(rig, base)
    assert _locked(rig)
    fix2 = _pose_frames(base["p"], pose)

    # The fixture is moved to the second pose while the state of the first calibration is
    # active (3 watch frames: no presence job yet). The new session calibration uses the
    # watch frames of the last 3 s.
    rig.at(60.0)
    _feed(rig, fix2, 3)
    rig.core.handle(cmd.RunSessionCalibration(level_reference="mat"))
    assert _locked(rig)
    # The watch frames continue during the solve (the fixture is still on the mat). A
    # presence job here would use the result of the first calibration.
    rig.at(61.0)
    _feed(rig, fix2, 10)
    rig.run_jobs()
    rig.writer.flush()
    assert _locked(rig), "the state ended with the fixture on the mat"
    # After the solve: the presence check with the result of this state.
    rig.at(62.0)
    _feed(rig, fix2, 10)
    rig.run_jobs()
    assert _locked(rig), "the state ended with the fixture on the mat"
    assert "ball present" not in rig.link.commands

    # The fixture is removed: the state ends.
    rig.at(70.0)  # the earlier frames are out of the window of 2 s
    _feed(rig, base["absent"], 10)
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False


def test_a_presence_job_of_the_earlier_calibration_is_not_used(
    tmp_path: Path, base: dict[str, Any]
) -> None:
    """A presence job starts in the state of the first calibration (with its result) and
    ends after the new session calibration started: its result is not used."""
    rig = _rig(tmp_path, base)
    _calibrate_first_pose(rig, base)
    fix2 = _pose_frames(base["p"], "turn5")
    rig.at(60.0)
    _feed(rig, fix2, 10)  # a presence job with the result of the first calibration
    rig.core.handle(cmd.RunSessionCalibration(level_reference="mat"))
    rig.run_jobs()  # the presence job ends first, then the solve job
    rig.writer.flush()
    assert _locked(rig), "the state ended with the fixture on the mat"
    rig.at(70.0)
    _feed(rig, base["absent"], 10)
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False


def test_a_restart_with_the_state_active_does_not_use_the_restored_result(
    tmp_path: Path, base: dict[str, Any]
) -> None:
    """The state is active after a restart, but the restored result can be of an older pose:
    the presence check uses the rule without a result."""
    rig = _rig(tmp_path, base)
    _calibrate_first_pose(rig, base)
    fix2 = _pose_frames(base["p"], "turn5")
    rig.core.calibration = CalibrationManager(rig.core)  # the app opens the session again
    assert rig.core.calibration.session_cal_active is True
    assert rig.core.calibration.session_calibration is not None  # the restored result
    rig.at(60.0)
    _feed(rig, fix2, 10)
    rig.run_jobs()
    assert _locked(rig)
    rig.at(70.0)  # the earlier frames are out of the window of 2 s
    _feed(rig, base["absent"], 10)
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False


def test_a_solve_that_fails_with_an_error_keeps_the_state_with_the_fixture(
    tmp_path: Path, base: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The solve job raises: the state stays (the rule without a result sees the fixture),
    and ends when the fixture is removed."""
    rig = _rig(tmp_path, base)

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("test: the solver failed")

    monkeypatch.setattr(core_calibration, "solve_fixture", broken)
    fix1 = base["fix1"]
    rig.at(60.0)
    _feed(rig, fix1, 3)
    rig.core.handle(cmd.RunSessionCalibration(level_reference="mat"))
    rig.run_jobs()
    assert any("Session calibration failed" in m for m in rig.messages("error"))
    rig.at(61.0)
    _feed(rig, fix1, 10)
    rig.run_jobs()
    assert _locked(rig)
    rig.at(70.0)  # the earlier frames are out of the window of 2 s
    _feed(rig, base["absent"], 10)
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False


def test_two_session_calibrations_in_one_state(tmp_path: Path, base: dict[str, Any]) -> None:
    """Two session calibrations at two poses without the end of the state: the presence check
    uses the result of the second one only."""
    rig = _rig(tmp_path, base)
    _calibrate_first_pose(rig, base)
    fix2 = _pose_frames(base["p"], "shift6")
    rig.core.handle(
        cmd.RunSessionCalibration(
            level_reference="mat", frames_a=(fix2["a"],), frames_b=(fix2["b"],)
        )
    )
    rig.run_jobs()
    rig.at(60.0)
    _feed(rig, fix2, 10)
    rig.run_jobs()
    assert _locked(rig)
    rig.at(70.0)  # the earlier frames are out of the window of 2 s
    _feed(rig, base["absent"], 10)
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False
