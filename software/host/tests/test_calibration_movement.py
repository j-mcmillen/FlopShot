"""Tests of the movement check (V3-T6, issue #80) for upright and turned images (finding F7 of
the review of pull request #202): the background region from the geometry, the rotation and the
image size of the reference, and the cases of the review."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from flopshot.analysis.calibration import CameraCalibration, SessionCalibration
from flopshot.calibration.movement import (
    FALLBACK_BACKGROUND_FRACTION,
    background_mask,
    check_movement,
    evaluate_record_movement,
    reference_geometry,
)
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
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

#: A turn of 180 degrees about the optical axis of camera A: the unit frame of the turned images.
_RZ = np.diag([-1.0, -1.0, 1.0])


def _turned(images: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """The images as the camera layer gives them with ``rotation`` 180 (a flip of both axes)."""
    return {c: np.ascontiguousarray(v[::-1, ::-1]) for c, v in images.items()}


def _turned_calibrations(
    cc: CameraCalibration, sc: SessionCalibration
) -> tuple[CameraCalibration, SessionCalibration]:
    """The calibrations of the turned images: the principal points flip, each camera frame turns
    by 180 degrees about its optical axis (also the unit frame, which is camera frame A)."""
    cams = {}
    for c, m in cc.cameras.items():
        k1, k2, p1, p2, k3 = m.dist
        cams[c] = replace(
            m,
            cx_px=m.width_px - 1 - m.cx_px,
            cy_px=m.height_px - 1 - m.cy_px,
            dist=(k1, k2, -p1, -p2, k3),
        )
    cc2 = CameraCalibration(
        cc.calibration_id,
        cams,
        _RZ @ cc.R_unit_cam_b @ _RZ,
        _RZ @ cc.t_unit_cam_b,
        dict(cc.rms_px),
    )
    sc2 = replace(
        sc,
        R_unit_fixture=_RZ @ sc.R_unit_fixture,
        t_unit_fixture=_RZ @ sc.t_unit_fixture,
        t_unit_cam_b=_RZ @ sc.t_unit_cam_b,
    )
    return cc2, sc2


def _texture(seed: int, h: int = 800, w: int = 1280) -> np.ndarray:
    """A dim random texture (below the foreground threshold), blurred to edges of some px."""
    import cv2

    rng = np.random.default_rng(seed)
    t = rng.normal(0.0, 1.0, (h // 8, w // 8)).astype(np.float32)
    t = cv2.resize(t, (w, h), interpolation=cv2.INTER_CUBIC)
    return np.clip(15.0 + 6.0 * t, 0, 30).astype(np.uint8)


# --- Fast tests: no render ------------------------------------------------------------------


def test_the_geometric_region_follows_a_turn_of_180_degrees() -> None:
    p = place(Arrangement(0.25, "toed"), 0.60)
    cc = synthetic_camera_calibration(p.rig)
    sc = synthetic_session_calibration(p.geometry, p.rig)
    cct, sct = _turned_calibrations(cc, sc)
    for cam in ("a", "b"):
        up = background_mask(cc, sc, cam, (1280, 800))
        tu = background_mask(cct, sct, cam, (1280, 800))
        assert up is not None and tu is not None
        # Upright: the top of the image is background, the bottom (the mat) is not.
        assert up[:300].all()
        assert not up[-200:].any()
        # Turned: the same region, turned (the grid of the mask gives at most 4 px at an edge).
        diff = np.mean(up != tu[::-1, ::-1])
        assert diff < 0.01, (cam, diff)
        assert tu[-300:].all()
        assert not tu[:200].any()


def test_the_geometric_region_needs_the_image_size_of_the_calibration() -> None:
    p = place(Arrangement(0.25, "toed"), 0.60)
    cc = synthetic_camera_calibration(p.rig)
    sc = synthetic_session_calibration(p.geometry, p.rig)
    assert background_mask(cc, sc, "a", (640, 400)) is None
    img = _texture(1, 400, 640)
    res = check_movement(
        {"a": img, "b": img}, {"a": img, "b": img}, camera_calibration=cc, session_calibration=sc
    )
    assert res.status.movement == "not_known"
    assert "calibration_size_mismatch_a" in res.reasons


def test_reference_geometry_records_the_rotation_and_the_size() -> None:
    img = np.zeros((800, 1280), np.uint8)
    rec = reference_geometry({"a": img, "b": img[:400, :640]}, {"a": 180})
    assert rec == {
        "a": {"rotation": 180, "width_px": 1280, "height_px": 800},
        "b": {"rotation": 0, "width_px": 640, "height_px": 400},
    }


@pytest.mark.parametrize("shift", [0, 12])
def test_another_rotation_gives_not_known_never_moved(shift: int) -> None:
    ref = _texture(3)
    cur = np.roll(ref, shift, axis=1)
    refs = {"a": ref, "b": ref}
    curs = {"a": cur, "b": cur}
    # Without the rotations: a shift of 12 px is "moved".
    plain = check_movement(refs, curs)
    assert plain.status.movement == ("moved" if shift else "not_moved")
    for rr, cr in (({"a": 0, "b": 0}, {"a": 180, "b": 0}), ({"a": 180, "b": 180}, {"b": 180})):
        res = check_movement(
            refs, curs, reference_rotations=rr, current_rotations=cr, session_calibration_id="s"
        )
        assert res.status.movement == "not_known"
        assert "rotation_mismatch_a" in res.reasons
        assert res.status.session_calibration_id == "s"
    same = check_movement(
        refs, curs, reference_rotations={"a": 180, "b": 180}, current_rotations={"a": 180, "b": 180}
    )
    assert same.status.movement == plain.status.movement
    assert same.reasons == ()


def test_another_size_gives_not_known_with_a_reason() -> None:
    ref = _texture(4)
    small = np.ascontiguousarray(ref[:400, :640])
    res = check_movement({"a": ref, "b": ref}, {"a": small, "b": ref})
    assert res.status.movement == "not_known"
    assert res.reasons == ("size_mismatch_a",)
    # The recorded size of the reference is compared too.
    res2 = check_movement(
        {"a": ref, "b": ref}, {"a": ref, "b": ref}, reference_sizes={"a": (640, 400)}
    )
    assert res2.status.movement == "not_known"
    assert res2.reasons == ("size_mismatch_a",)
    res3 = check_movement(
        {"a": ref, "b": ref}, {"a": ref, "b": ref}, reference_sizes={"a": (1280, 800)}
    )
    assert res3.status.movement == "not_moved"


def test_zero_frames_a_missing_camera_and_bad_values_give_no_exception() -> None:
    zero = np.zeros((800, 1280), np.uint8)
    tex = _texture(5)
    assert check_movement({"a": zero, "b": zero}, {"a": zero, "b": zero}).status.movement == (
        "not_known"
    )
    assert check_movement({"a": tex}, {"b": tex}).status.movement == "not_known"
    assert check_movement({}, {}).status.movement == "not_known"
    assert check_movement({"a": tex, "b": tex}, {"a": tex}).status.movement == "not_moved"
    res = check_movement(
        {"a": tex}, {"a": tex}, reference_rotations={"a": 90}, current_rotations={"a": 90}
    )
    assert res.status.movement == "not_known"
    assert res.reasons == ("rotation_mismatch_a",)
    res = check_movement({"a": tex}, {"a": tex}, reference_sizes={"a": "x"})
    assert res.status.movement == "not_known"
    colour = np.zeros((800, 1280, 3), np.uint8)
    assert check_movement({"a": colour}, {"a": colour}).status.movement == "not_known"
    assert (
        evaluate_record_movement({"a": tex}, {"a": [tex]}, current_rotations={"a": 0}).status
    ).movement == "not_moved"


def test_the_fixed_region_is_the_upper_part_of_the_image() -> None:
    """Without the geometry, a shift of texture below the fixed region is not seen."""
    ref = _texture(6)
    cur = ref.copy()
    y0 = int(round(FALLBACK_BACKGROUND_FRACTION * 800)) + 10
    cur[y0:] = np.roll(ref[y0:], 12, axis=1)
    res = check_movement({"a": ref}, {"a": cur})
    assert res.status.movement == "not_moved"
    assert res.region_by_cam == {"a": "fixed"}


# --- Rendered scenes (the cases of the review) ----------------------------------------------


@pytest.fixture(scope="module")
def scenes() -> dict[str, object]:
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
    cases: dict[str, tuple[str, dict[str, np.ndarray]]] = {}
    for seed in range(5):
        fr = render_frames(build_scene(shot, g0, extra=(bg0,)), rig, pat, seed=40 + seed)
        cases[f"still_seed{seed}"] = ("not_moved", fr.images)
    for dist in (0.55, 0.40):
        pl = make_player(shot, g0, PlayerOptions(distance_m=dist))
        fr = render_frames(build_scene(shot, g0, extra=(bg0, pl)), rig, pat, seed=50)
        cases[f"player_{dist:.2f}m"] = ("not_moved", fr.images)
    bg_mat = make_background(g0, BackgroundOptions(mat_edge_m=1.05))
    fr = render_frames(build_scene(shot, g0, extra=(bg_mat,)), rig, pat, seed=51)
    cases["mat_edge_5cm"] = ("not_moved", fr.images)
    for kind, deg in (("turn", 0.2), ("turn", 0.3), ("turn", 0.5), ("tilt", 0.3), ("tilt", 0.5)):
        gm = moved_geometry(g0, kind, deg)
        bgm = make_background(gm, BackgroundOptions())
        fr = render_frames(build_scene(shot, gm, extra=(bgm,)), rig, pat, seed=60)
        cases[f"{kind}_{deg}deg"] = ("moved", fr.images)
    cc = synthetic_camera_calibration(rig)
    sc = synthetic_session_calibration(g0, rig)
    return {"ref": ref, "cases": cases, "cc": cc, "sc": sc}


@pytest.mark.parametrize("orientation", ["upright", "turned"])
@pytest.mark.parametrize("region", ["geometry", "fixed"])
def test_the_cases_of_the_review(scenes: dict, orientation: str, region: str) -> None:
    """Upright and turned by 180 degrees (reference and current frames both turned, the unit not
    moved: the false alarm of finding F7). With the geometric region, and with the fixed region
    (the fixed region is valid only for upright images; this test shows that the shift
    measurement itself does not depend on the orientation)."""
    ref = scenes["ref"]
    cc, sc = scenes["cc"], scenes["sc"]
    rot = {"a": 0, "b": 0}
    if orientation == "turned":
        ref = _turned(ref)
        cc, sc = _turned_calibrations(cc, sc)
        rot = {"a": 180, "b": 180}
    kw = {"camera_calibration": cc, "session_calibration": sc} if region == "geometry" else {}
    wrong = []
    for name, (expected, images) in scenes["cases"].items():
        cur = _turned(images) if orientation == "turned" else images
        res = check_movement(
            ref,
            cur,
            session_calibration_id="sc-t",
            reference_rotations=rot,
            current_rotations=rot,
            **kw,
        )
        if res.status.movement != expected:
            wrong.append((name, res.status.movement, dict(res.shift_px_by_cam)))
        if expected == "not_moved":
            for dx, dy in res.shift_px_by_cam.values():
                assert np.hypot(dx, dy) <= 2.0, (name, res.shift_px_by_cam)
        assert set(res.region_by_cam.values()) <= {region}
        # The reference with the other rotation is never "moved".
        other = {"a": 180 - rot["a"], "b": 180 - rot["b"]}
        res_rot = check_movement(ref, cur, reference_rotations=other, current_rotations=rot, **kw)
        assert res_rot.status.movement == "not_known"
    assert not wrong, wrong


def test_a_reference_with_more_light_than_a_watch_flash(scenes: dict) -> None:
    """Issue #527: in stream mode the reference images have the light of 5 calibration flashes, and
    the lit frames of the tee watcher that of one watch flash. A unit that did not move is never
    "moved", and one that moved is never "not_moved"."""
    ref = {
        c: np.clip(im.astype(np.float32) * 5.0, 0, 255).astype(np.uint8)
        for c, im in scenes["ref"].items()
    }
    states = {}
    for name, (expected, images) in scenes["cases"].items():
        res = check_movement(
            ref, images, camera_calibration=scenes["cc"], session_calibration=scenes["sc"]
        )
        states[name] = expected, res.status.movement
    assert all(got in (expected, "not_known") for expected, got in states.values()), states
