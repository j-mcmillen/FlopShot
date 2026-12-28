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
import core_set
import numpy as np
import pytest
from test_calibration_integration import _absent_frames, _fixture_scene, _write_test_fixture

import flopshot.core.calibration as core_calibration
from flopshot.calibration.store import save_camera_calibration
from flopshot.core import commands as cmd
from flopshot.core.calibration import PRESENCE_INTERVAL_NS, CalibrationManager
from flopshot.synth.flash import FlashPattern
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects import make_fixture, render_calibration_frames
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.scene import Mat, Scene, Strobe
from flopshot.synth.shot import render_frames

FRAME_NS = 100_000_000  # 10 lit watch frames in 1 s


@pytest.fixture(scope="module")
def base() -> dict[str, Any]:
    p, cam_cal, fix1 = _fixture_scene()
    return {"p": p, "cam_cal": cam_cal, "fix1": dict(fix1.images), "absent": _absent_frames(p)}


def _pose_frames(p: Any, pose: str) -> dict[str, np.ndarray]:
    """The fixture frames at a second pose of the fixture (the unit does not move)."""
    # From the core set of frames (tests/core_set.py): the scenes ``fixture-room-<pose>``
    # have the rig of ``_fixture_scene``, the room behind the mat and the seed 11.
    return dict(core_set.scene(f"fixture-room-{pose}").images)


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


def _run(rig: core_rig.Rig, images: dict[str, np.ndarray]) -> None:
    """The command of a session calibration, with these frames."""
    a, b = (images[c] for c in ("a", "b"))
    rig.core.handle(cmd.RunSessionCalibration(level_reference="mat", frames_a=(a,), frames_b=(b,)))


def _calibrate_first_pose(rig: core_rig.Rig, base: dict[str, Any]) -> None:
    _run(rig, base["fix1"])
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
    # active (3 watch frames: no presence job yet).
    rig.at(60.0)
    _feed(rig, fix2, 3)
    _run(rig, fix2)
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
    _run(rig, fix2)
    rig.run_jobs()  # the presence job ends first, then the solve job
    rig.writer.flush()
    assert _locked(rig), "the state ended with the fixture on the mat"
    assert not rig.core.calibration._fixture_seen  # its "present" does not count
    rig.at(65.0)
    _feed(rig, fix2, 10)
    rig.run_jobs()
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
    _run(rig, fix1)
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


@pytest.mark.parametrize("pose", ["turn5", "shift6", "shift10", "shift_pos12", "shift_neg12"])
def test_moving_calibrated_fixture_keeps_gate_locked_without_recalibration(
    tmp_path: Path, base: dict[str, Any], pose: str
) -> None:
    """Issue #247 (finding F5 d): after calibration, moving or turning the fixture WITHOUT
    re-calibrating keeps ``session_cal_active`` True and stops ``ball present``, until the
    fixture is removed."""
    rig = _rig(tmp_path, base)
    assert rig.core.calibration.session_cal_active is False
    _calibrate_first_pose(rig, base)
    assert _locked(rig)

    if pose in ("turn5", "shift6", "shift10"):
        fix2 = _pose_frames(base["p"], pose)
    else:
        shift_m = 0.12 if pose == "shift_pos12" else -0.12
        geom0 = base["p"].geometry
        geom2 = SessionGeometry(
            geom0.R_unit_fixture,
            geom0.t_unit_fixture + geom0.R_unit_fixture[:, 0] * shift_m,
        )
        fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
        fix2 = dict(
            render_calibration_frames(
                make_fixture(geom2, fdef),
                base["p"].rig,
                first_us=1_000_000,
                frames=1,
                count=1,
                width_us=16,
                seed=11,
            )[0].images
        )

    rig.at(60.0)
    _feed(rig, fix2, 10)
    rig.run_jobs()
    assert _locked(rig), f"gate unlocked with moved fixture ({pose}) on mat"
    assert "ball present" not in rig.link.commands

    # Removing the fixture (empty mat or single ball on tee) ends the state.
    rig.at(70.0)
    _feed(rig, base["absent"], 10)
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False


def test_pre_lock_empty_frames_do_not_unlock_newly_locked_gate(
    tmp_path: Path, base: dict[str, Any]
) -> None:
    """Empty frames received BEFORE locking the gate must not immediately clear a newly
    locked calibration state when the next single empty frame arrives."""
    rig = _rig(tmp_path, base)
    p = base["p"]
    empty = dict(
        render_frames(
            Scene((Mat(p.geometry),), Strobe()),
            p.rig,
            FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes(),
            seed=12,
        ).images
    )
    rig.at(50.0)
    _feed(rig, empty, 12)
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False

    # User locks the gate before putting the fixture on the mat.
    rig.core.handle(cmd.SetSessionCalibrationState(True))
    rig.run_jobs()
    assert _locked(rig)

    # One post-lock empty frame arrives within 2 s of the pre-lock frames: must stay locked.
    rig.at(50.2)
    _feed(rig, empty, 1)
    rig.run_jobs()
    assert _locked(rig)

    # Fixture goes onto the mat: 10 lit frames keep it locked.
    rig.at(52.0)
    _feed(rig, base["fix1"], 10)
    rig.run_jobs()
    assert _locked(rig)

    # Fixture is removed: 10 post-lock frames without fixture end the state.
    rig.at(60.0)
    _feed(rig, empty, 10)
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False


def test_failed_reload_preserves_state_camera_calibration_f3(
    tmp_path: Path, base: dict[str, Any]
) -> None:
    """F3: a failed ReloadCameraCalibration() must not clear the cam_cal for the active state."""
    rig = _rig(tmp_path, base)
    _calibrate_first_pose(rig, base)
    assert _locked(rig)

    # Corrupt active.json and reload -> _camera_values clears, _state_cam_cal remains.
    active_file = rig.core.calibration.calibration_root / "active.json"
    active_file.write_text("{not-json", encoding="utf-8")
    rig.core.handle(cmd.ReloadCameraCalibration(None))
    rig.run_jobs()
    assert rig.core.calibration._camera_values is None

    # Cam-B-only B4 ball must still match non_tee_targets and keep the gate locked.
    p = base["p"]
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    flashes = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    empty = dict(render_frames(Scene((Mat(p.geometry),), Strobe()), p.rig, flashes, seed=12).images)
    from flopshot.synth.flight import ShotSpec
    from flopshot.synth.shot import build_scene

    b4_pos = fdef.positions_m()["B4"]
    shot_b4 = ShotSpec(
        ball_speed_mps=45.0,
        vla_deg=15.0,
        hla_deg=0.0,
        launch_us=1_000_000.0,
        ball_fixture_m=tuple(float(v) for v in b4_pos),
    )
    fr_b4 = dict(render_frames(build_scene(shot_b4, p.geometry), p.rig, flashes, seed=12).images)
    rig.at(60.0)
    _feed(rig, {"a": empty["a"], "b": fr_b4["b"]}, 10)
    rig.run_jobs()
    assert _locked(rig)

    # Empty mat unlocks cleanly.
    rig.at(70.0)
    _feed(rig, empty, 10)
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False


def test_pre_lock_queued_feed_batch_does_not_unlock_gate_f4(
    tmp_path: Path, base: dict[str, Any]
) -> None:
    """F4: a TAG_FEED batch queued before lock and delivered after lock must not unlock."""
    from test_tee_core import TeeRig

    from flopshot.teewatch.types import TeeWatchConfig, TeeZone

    t = TeeRig(tmp_path / "tee")
    store = tmp_path / "tee" / "calibrations"
    save_camera_calibration(base["cam_cal"], store, active=True)
    _write_test_fixture(store)
    t.core.calibration = CalibrationManager(t.core, calibration_root=store)

    p = base["p"]
    flashes = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    empty = dict(render_frames(Scene((Mat(p.geometry),), Strobe()), p.rig, flashes, seed=12).images)
    zones = {"a": TeeZone(251.0, 562.0, 75.0), "b": TeeZone(280.0, 544.0, 75.0)}
    t.core.handle(
        cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones, lit=True, flash_min_delta=2.0))  # type: ignore[arg-type]
    )
    t.rig.run_jobs()
    t.tick(1.1)
    t.arm()
    t.watch_start(2.0, flash_div=1)
    t.state(gate="closed", watch=True)

    # Push 10 pre-lock lit empty frames into the rings and queue one TAG_FEED batch before lock.
    from flopshot.cameras.interface import Frame

    period_us = 1_000_000 // 19
    for k in range(10):
        t_s = (t.start_us + k * period_us) / 1e6 + 0.03
        t_ns = round(t_s * 1_000_000_000)
        for cam in ("a", "b"):
            img = np.array(empty[cam])
            h, w = img.shape
            t.rig.frames.push(Frame(cam, k, t_ns, img, "png-gray8", w, h))
    t.rig.clock.set_ns(round(((t.start_us + 9 * period_us) / 1e6 + 0.03) * 1_000_000_000))
    t.core.tee.collect()
    assert len(t.rig.tee_jobs.queued) == 1

    # Advance clock past the captured frames, lock the gate, then drain the queued TAG_FEED.
    t.rig.at(3.0)
    t.core.handle(cmd.SetSessionCalibrationState(True))
    t.rig.run_jobs()
    assert t.core.calibration.session_cal_active is True
    assert t.core.tee_may_open() != ""


def test_out_of_order_and_zero_timestamps_in_presence_watch_f4(
    tmp_path: Path, base: dict[str, Any]
) -> None:
    """F4: newest frames win even when older frames arrive later, and t_ns == 0 works."""
    rig = _rig(tmp_path, base)
    _calibrate_first_pose(rig, base)

    # 5 newer fixture frames followed by 10 older post-lock empty frames -> stay locked.
    rig.at(50.0)
    rig.core.handle(cmd.SetSessionCalibrationState(True))
    rig.run_jobs()
    p = base["p"]
    flashes = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    empty = dict(render_frames(Scene((Mat(p.geometry),), Strobe()), p.rig, flashes, seed=12).images)
    fix1 = base["fix1"]

    for k in range(5):
        tk = round((51.5 + 0.1 * k) * 1_000_000_000)
        rig.core.on_lit_watch_images((("a", tk, fix1["a"]), ("b", tk, fix1["b"])))
    for k in range(10):
        tk = round((50.5 + 0.1 * k) * 1_000_000_000)
        rig.core.on_lit_watch_images((("a", tk, empty["a"]), ("b", tk, empty["b"])))
    rig.run_jobs()
    assert _locked(rig)

    # t_ns == 0 frames are accepted when entered at clock == 0.
    rig2 = _rig(tmp_path / "zero", base)
    rig2.at(0.0)
    rig2.core.handle(cmd.SetSessionCalibrationState(True))
    rig2.run_jobs()
    assert _locked(rig2)

    def feed(t_ns: int, images: dict[str, Any]) -> None:
        for _ in range(10):
            rig2.core.on_lit_watch_images((("a", t_ns, images["a"]), ("b", t_ns, images["b"])))
            rig2.run_jobs()

    feed(0, fix1)
    assert _locked(rig2) and rig2.core.calibration._fixture_seen  # "present" from these frames
    # The pause between two checks (issue #532) delays the check of the removal, it does not
    # lose it: the first frame after the pause starts it.
    feed(PRESENCE_INTERVAL_NS - 1, empty)
    assert _locked(rig2)
    feed(PRESENCE_INTERVAL_NS, empty)
    assert rig2.core.calibration.session_cal_active is False


def test_absent_ends_the_state_only_after_present(tmp_path: Path, base: dict[str, Any]) -> None:
    """Review of pull request 529: the fixture was never seen in the watch light of this state,
    thus "absent" does not end it. The app tells the user the button, one time."""
    rig = _rig(tmp_path, base)
    rig.core.handle(cmd.SetSessionCalibrationState(True))
    for t_s in (60.0, 70.0):
        rig.at(t_s)
        _feed(rig, base["absent"], 10)
        rig.run_jobs()
        assert _locked(rig)
    told = [m for m in rig.messages("warning") if "Leave calibration state" in m]
    assert len(told) == 1 and "did not see the fixture" in told[0]
    # The fixture in the watch light, then its removal: the state ends by itself.
    for t_s, images in ((80.0, base["fix1"]), (90.0, base["absent"])):
        assert _locked(rig)
        rig.at(t_s)
        _feed(rig, images, 10)
        rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False
    # The next state starts without this knowledge.
    rig.core.handle(cmd.SetSessionCalibrationState(True))
    rig.at(100.0)
    _feed(rig, base["absent"], 10)
    rig.run_jobs()
    assert _locked(rig)
