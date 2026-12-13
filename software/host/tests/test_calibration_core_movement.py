"""The movement check in the core (join step of pull request #202, issues #80 and #81).

The core gives ``check_movement`` the record of the reference (rotation and size of each
reference image, ``reference_geometry``), the current rotation of each camera and the
calibrations (vision-design.md section 6.8). A shot record that goes through the core gets
``movement.json`` with the flag and the reasons (shot-record-format.md section 6.5).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import core_rig
import numpy as np
import pytest

from flopshot.calibration.movement import reference_geometry
from flopshot.calibration.store import save_camera_calibration, save_session_calibration
from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core.calibration import CalibrationManager
from flopshot.storage import names
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.camcal import exact_result
from flopshot.synth.flash import FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.objects import (
    BackgroundOptions,
    make_background,
    make_fixture,
    render_calibration_frames,
)
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.objects.player import PlayerOptions, make_player
from flopshot.synth.sets.build import moved_geometry
from flopshot.synth.shot import build_scene, render_frames
from flopshot.synth.study.arrangement import Arrangement, place

#: A turn of 180 degrees about the optical axis of camera A (the unit frame of turned images).
_RZ = np.diag([-1.0, -1.0, 1.0])
_CAM_S = 31e-6 + 0.03  # the frame time after the trigger (as test_core_app)


def _turned(images: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """The images as the camera layer gives them with ``rotation`` 180."""
    return {c: np.ascontiguousarray(v[::-1, ::-1]) for c, v in images.items()}


@pytest.fixture(scope="module")
def scenes() -> dict[str, Any]:
    """The fixture frame (the reference), a shot without a movement with a player at 0.40 m,
    a shot without a movement, and a shot after a turn of 0.5 degrees of the unit."""
    p = place(Arrangement(0.25, "toed"), 0.60)
    rig, g0 = p.rig, p.geometry
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    bg0 = make_background(g0, BackgroundOptions())
    ref = render_calibration_frames(
        make_fixture(g0, fdef),
        rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=10,
        extra=(bg0,),
    )[0].images
    pat = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    shot = ShotSpec(ball_speed_mps=45.0, vla_deg=15.0, hla_deg=0.0, launch_us=1_000_000.0)
    still = render_frames(build_scene(shot, g0, extra=(bg0,)), rig, pat, seed=41).images
    player = make_player(shot, g0, PlayerOptions(distance_m=0.40))
    with_player = render_frames(
        build_scene(shot, g0, extra=(bg0, player)), rig, pat, seed=50
    ).images
    gm = moved_geometry(g0, "turn", 0.5)
    moved = render_frames(
        build_scene(shot, gm, extra=(make_background(gm, BackgroundOptions()),)), rig, pat, seed=60
    ).images
    return {
        "p": p,
        "ref": dict(ref),
        "still": dict(still),
        "player": dict(with_player),
        "moved": dict(moved),
    }


def _connect(rig: core_rig.Rig, rotation: int) -> None:
    for c in ("a", "b"):
        # The camera layer reports the rotation in its settings: the core keeps them, and
        # each record has them in settings.cameras (shot-record-format.md section 5.4).
        rig.frames.controls[c]["rotation"] = rotation
        settings = {**(rig.frames.settings(c) or {}), "rotation": rotation}
        detail = {"device": {"name": c, "path": c, "serial": None}, "settings": settings}
        rig.core.handle(CameraEvent(c, "connected", 5, f"Camera {c} is connected.", detail))
    rig.run_jobs()


def _shot(rig: core_rig.Rig, number: int, t: float, images: dict[str, np.ndarray]) -> Path:
    """A shot record through the core with these images; returns its folder."""
    rig.frame("a", t + _CAM_S, image=images["a"])
    rig.frame("b", t + _CAM_S, image=images["b"])
    rig.feed(rig.lines(number, t), at_s=t + 0.2)
    rig.run_jobs()
    rig.writer.flush()
    return names.record_path(rig.session.folder, number, names.SHOT)


def _movement(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "movement.json").read_text(encoding="utf-8"))


def _moved_warnings(rig: core_rig.Rig) -> list[str]:
    return [m for m in rig.messages("warning") if "movement detected" in m.lower()]


def _turned_rig(tmp_path: Path, scenes: dict[str, Any], reference_rotation: int) -> core_rig.Rig:
    """A rig whose cameras report ``rotation`` 180, with the calibrations of the turned
    images, and a session calibration (saved as the core saves it) whose reference record has
    ``reference_rotation``. The app opens the session again: a new CalibrationManager reads
    the session calibration, its reference images and its record."""
    p = scenes["p"]
    cc = synthetic_camera_calibration(p.rig)
    sc = synthetic_session_calibration(p.geometry, p.rig)
    cams = {}
    from dataclasses import replace

    for c, m in cc.cameras.items():
        k1, k2, p1, p2, k3 = m.dist
        cams[c] = replace(
            m,
            cx_px=m.width_px - 1 - m.cx_px,
            cy_px=m.height_px - 1 - m.cy_px,
            dist=(k1, k2, -p1, -p2, k3),
        )
    cct = replace(
        cc,
        cameras=cams,
        R_unit_cam_b=_RZ @ cc.R_unit_cam_b @ _RZ,
        t_unit_cam_b=_RZ @ cc.t_unit_cam_b,
    )
    sct = replace(
        sc,
        R_unit_fixture=_RZ @ sc.R_unit_fixture,
        t_unit_fixture=_RZ @ sc.t_unit_fixture,
        t_unit_cam_b=_RZ @ sc.t_unit_cam_b,
        session_calibration_id="sc-2026-12-13-1",
    )
    store = tmp_path / "rig" / "calibrations"
    save_camera_calibration(exact_result(cct, rotation={"a": 180, "b": 180}), store, active=True)
    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    _connect(rig, 180)
    ref = _turned(scenes["ref"])
    geom = reference_geometry(ref, {"a": reference_rotation, "b": reference_rotation})
    save_session_calibration(
        rig.session.folder,
        sct,
        reference_images=ref,
        calibration_number=1,
        extra={"reference_geometry": geom},
        update_session_json=False,
    )
    rig.core.calibration = CalibrationManager(rig.core)
    mgr = rig.core.calibration
    assert mgr.session_calibration is not None
    assert mgr.reference_geometry == geom
    assert set(mgr.reference_images) == {"a", "b"}
    assert mgr.camera_calibration is not None and not mgr.camera_problem
    return rig


def test_cameras_at_rotation_180_and_the_unit_not_moved_give_no_warning(
    tmp_path: Path, scenes: dict[str, Any]
) -> None:
    """The false alarm of review F7: cameras with ``rotation`` 180, the unit not moved, a
    player near the unit. The core gives the rotations and the calibrations: no "UNIT MOVED"
    warning, and movement.json of the shot has "not_moved" with the geometric region."""
    rig = _turned_rig(tmp_path, scenes, 180)
    player = _turned(scenes["player"])
    t0 = rig.clock.now_ns()
    rig.core.on_lit_watch_images((("a", t0, player["a"]), ("b", t0, player["b"])))
    rig.run_jobs()
    assert _moved_warnings(rig) == []
    assert rig.core.calibration.movement_status.movement != "moved"

    folder = _shot(rig, 1, 5.0, player)
    mv = _movement(folder)
    assert mv["movement"] == "not_moved", mv
    assert mv["session_calibration_id"] == "sc-2026-12-13-1"
    assert mv["reasons"] == []
    assert mv["region_by_cam"] == {"a": "geometry", "b": "geometry"}
    assert _moved_warnings(rig) == []


def test_a_reference_of_another_rotation_gives_not_known_and_no_latch(
    tmp_path: Path, scenes: dict[str, Any]
) -> None:
    """The reference was made with rotation 0, the cameras now report 180: the check gives
    "not_known" with the reasons, never "moved", also for frames of a moved unit; no warning,
    no latch."""
    rig = _turned_rig(tmp_path, scenes, 0)
    moved = _turned(scenes["moved"])
    t0 = rig.clock.now_ns()
    rig.core.on_lit_watch_images((("a", t0, moved["a"]), ("b", t0, moved["b"])))
    rig.run_jobs()
    folder = _shot(rig, 1, 5.0, moved)
    mv = _movement(folder)
    assert mv["movement"] == "not_known", mv
    assert mv["reasons"] == ["rotation_mismatch_a", "rotation_mismatch_b"]
    assert _moved_warnings(rig) == []
    assert rig.core.calibration.movement_status.movement != "moved"


def _real_calibrated_rig(tmp_path: Path, scenes: dict[str, Any]) -> core_rig.Rig:
    """A rig with cameras at rotation 0 and a real session calibration of the core (fixture
    frames, the solver); the state is left (the fixture is removed)."""
    p = scenes["p"]
    cam_cal = exact_result(synthetic_camera_calibration(p.rig, calibration_id="cam-exact"))
    store = tmp_path / "rig" / "calibrations"
    save_camera_calibration(cam_cal, store, active=True)
    (store / "fixture.json").write_text(json.dumps(DEFAULT_FIXTURE_DEFINITION), encoding="utf-8")
    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    _connect(rig, 0)
    ref = scenes["ref"]
    rig.core.handle(
        cmd.RunSessionCalibration(level_reference="mat", frames_a=(ref["a"],), frames_b=(ref["b"],))
    )
    rig.run_jobs()
    rig.writer.flush()
    assert rig.core.calibration.session_calibration.status != "fail"
    rig.core.handle(cmd.SetSessionCalibrationState(False))
    rig.run_jobs()
    return rig


def test_a_shot_record_of_another_rotation_gives_not_known(
    tmp_path: Path, scenes: dict[str, Any]
) -> None:
    """Review R2-N3 (m8) of #202: the shot movement check takes the rotation of each camera
    from the record. A record with rotation 180 against a reference of rotation 0 gives
    "not_known" (the reasons), never a comparison of the images."""
    rig = _real_calibrated_rig(tmp_path, scenes)
    # The camera layer now reports rotation 180 in the settings of the record (the core
    # had no camera event: its present rotations stay 0).
    for c in ("a", "b"):
        rig.frames.controls[c]["rotation"] = 180
    mv = _movement(_shot(rig, 1, 5.0, scenes["still"]))
    assert mv["movement"] == "not_known", mv
    assert mv["reasons"] == ["rotation_mismatch_a", "rotation_mismatch_b"]


def test_a_shot_check_of_the_earlier_reference_is_dropped(
    tmp_path: Path, scenes: dict[str, Any]
) -> None:
    """Review R2-N7 of #202: a shot check that was queued against the reference of the
    earlier session calibration ends after the new one: it does not latch "moved" on the new
    calibration, gives no warning and writes no movement.json."""
    rig = _real_calibrated_rig(tmp_path, scenes)
    first = rig.core.calibration.session_calibration.session_calibration_id
    ref = scenes["ref"]
    rig.core.handle(
        cmd.RunSessionCalibration(level_reference="mat", frames_a=(ref["a"],), frames_b=(ref["b"],))
    )
    # A shot of a moved unit while the solve job waits: its check uses the first reference.
    moved = scenes["moved"]
    rig.frame("a", 5.0 + _CAM_S, image=moved["a"])
    rig.frame("b", 5.0 + _CAM_S, image=moved["b"])
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.run_jobs()  # the solve job, then the shot check of the first reference
    rig.writer.flush()
    mgr = rig.core.calibration
    assert mgr.session_calibration.session_calibration_id != first
    assert mgr.movement_status.movement == "not_moved"
    assert _moved_warnings(rig) == []
    folder = names.record_path(rig.session.folder, 1, names.SHOT)
    assert not (folder / "movement.json").exists()


def test_a_shot_record_gets_movement_json_with_the_flag(
    tmp_path: Path, scenes: dict[str, Any]
) -> None:
    """Issue #81: a shot record that goes through the core gets movement.json with the flag:
    "not_moved" for a shot of the unit as calibrated, "moved" after a turn of 0.5 degrees
    (with the warning), and "moved" (``reason`` "latched") for the next shot. The session
    calibration is a real one of the core (fixture frames, the solver)."""
    p = scenes["p"]
    cam_cal = exact_result(synthetic_camera_calibration(p.rig, calibration_id="cam-exact"))
    store = tmp_path / "rig" / "calibrations"
    save_camera_calibration(cam_cal, store, active=True)
    (store / "fixture.json").write_text(json.dumps(DEFAULT_FIXTURE_DEFINITION), encoding="utf-8")
    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    _connect(rig, 0)
    ref = scenes["ref"]
    rig.core.handle(
        cmd.RunSessionCalibration(level_reference="mat", frames_a=(ref["a"],), frames_b=(ref["b"],))
    )
    rig.run_jobs()
    rig.writer.flush()
    mgr = rig.core.calibration
    assert mgr.session_calibration is not None and mgr.session_calibration.status != "fail"
    sc_id = mgr.session_calibration.session_calibration_id
    # The reference record is in the result file and in session.json.
    geom = {c: {"rotation": 0, "width_px": 1280, "height_px": 800} for c in ("a", "b")}
    result = json.loads(
        (rig.session.folder / "calibrations" / f"{sc_id}.json").read_text(encoding="utf-8")
    )
    assert result["reference_geometry"] == geom
    assert mgr.reference_geometry == geom
    rig.core.handle(cmd.SetSessionCalibrationState(False))  # the fixture is removed
    rig.run_jobs()

    not_moved = _movement(_shot(rig, 1, 5.0, scenes["still"]))
    assert not_moved["movement"] == "not_moved", not_moved
    assert not_moved["session_calibration_id"] == sc_id
    assert not_moved["reasons"] == []
    assert _moved_warnings(rig) == []

    moved = _movement(_shot(rig, 2, 10.0, scenes["moved"]))
    assert moved["movement"] == "moved", moved
    assert len(_moved_warnings(rig)) == 1

    latched = _movement(_shot(rig, 3, 15.0, scenes["still"]))
    assert latched["movement"] == "moved" and latched["reason"] == "latched"
