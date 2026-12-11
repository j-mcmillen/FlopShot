"""Tests of the scene objects of task V2-T3 (issue #71): club head, legs and shoes, marked
ball, calibration fixture and calibration frames, flat target, background, watch frames, and
the options of a session."""

from __future__ import annotations

import json
import logging
import math
import time
import warnings
from pathlib import Path

import cv2
import numpy as np
import pytest

from flopshot.storage import read_record, read_session
from flopshot.synth import (
    BALL_RADIUS_M,
    Ball,
    CameraModel,
    FlashPattern,
    Renderer,
    RenderSettings,
    Scene,
    SceneObject,
    ShotSpec,
    Strobe,
    pattern_around_launch,
    place_unit,
    render_frames,
    render_shot,
    stereo_rig,
)
from flopshot.synth import cli as synth_cli
from flopshot.synth.objects import (
    DEFAULT_FIXTURE_DEFINITION,
    BackgroundOptions,
    BallPattern,
    Chessboard,
    CircleGrid,
    ClubOptions,
    Exposure,
    FixtureOptions,
    PlayerOptions,
    SceneOptions,
    TargetOptions,
    WatchBall,
    WatchSettings,
    calibration_pattern,
    club_kind,
    covered_fraction,
    flashes_in_exposure,
    hand_of,
    make_club,
    make_fixture,
    make_marked_ball,
    make_target,
    record_objects,
    record_spec,
    render_calibration_frames,
    render_target_frame,
    session_frames,
    target_pose,
    watch_frames,
)
from flopshot.synth.objects.marked import DOT_DIRECTIONS
from flopshot.synth.objects.shapes import rotation
from flopshot.synth.session import SessionSpec, strobe_latency_us, write_session
from flopshot.synth.truth import read_truth

FLAT = RenderSettings(shading="flat")
E_REF = Strobe().e_per_us_at_ref


def camera(scale: float) -> CameraModel:
    w, h = round(1280 * scale), round(800 * scale)
    f = 1333.3 * scale
    return CameraModel(
        fx_px=f, fy_px=f, cx_px=(w - 1) / 2, cy_px=(h - 1) / 2, width_px=w, height_px=h
    )


#: 640 x 400: the view of the nominal camera.
HALF = camera(0.5)
#: 320 x 200.
QUARTER = camera(0.25)


def project(m: CameraModel, p_cam: np.ndarray) -> tuple[float, float]:
    """The pinhole projection by hand (no distortion)."""
    return m.fx_px * p_cam[0] / p_cam[2] + m.cx_px, m.fy_px * p_cam[1] / p_cam[2] + m.cy_px


def shot_spec(**kw) -> ShotSpec:
    values = dict(
        ball_speed_mps=50.0,
        vla_deg=15.0,
        hla_deg=1.0,
        launch_us=1_000_000.0,
        spin_rate_rpm=6000.0,
        spin_axis_deg=5.0,
        club_speed_mps=38.0,
    )
    values.update(kw)
    return ShotSpec(**values)  # type: ignore[arg-type]


ALL_ON = SceneOptions(
    club=ClubOptions(),
    player=PlayerOptions(sway_m=0.01),
    marked_ball=BallPattern("dots", size_m=0.005),
    background=BackgroundOptions(glare=True),
)


# ---------------------------------------------------------------- on and off


def test_each_object_off_gives_the_base_image() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    shot = shot_spec()
    pat = pattern_around_launch(shot.launch_us, before=1, after=2)
    objs = record_objects(SceneOptions(), shot, g, rig, pat, club_label="7i")
    assert objs.extra == () and objs.ball is None and objs.objects_truth == {}
    base = render_shot(shot, g, rig, pat, seed=5)
    off = render_shot(shot, g, rig, pat, seed=5, extra=objs.extra, ball=objs.ball)
    for cam in ("a", "b"):
        assert base.images[cam].tobytes() == off.images[cam].tobytes()
    assert SceneOptions().json() == dict.fromkeys(
        ("club", "player", "marked_ball", "background", "fixture", "target", "watch"), False
    )


def _rects_mask(obj: SceneObject, rig, cam, flashes, shape) -> np.ndarray:
    mask = np.zeros(shape, dtype=bool)
    for f in flashes:
        r = obj.bounds(rig, cam, f.start_us, f.end_us)
        if r is not None:
            x0, y0, x1, y1 = r
            mask[max(0, y0 - 3) : y1 + 3, max(0, x0 - 3) : x1 + 3] = True
    return mask


@pytest.mark.parametrize("which", ["club", "player", "marked_ball", "background"])
def test_each_object_on_changes_the_image_where_expected(which: str) -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    shot = shot_spec()
    pat = pattern_around_launch(shot.launch_us, before=1, after=2)
    options = SceneOptions(**{which: getattr(ALL_ON, which)})
    objs = record_objects(options, shot, g, rig, pat, club_label="7i")
    assert list(objs.objects_truth) == [which]
    json.dumps(objs.objects_truth)
    base = render_shot(shot, g, rig, pat, seed=None)
    on = render_shot(shot, g, rig, pat, seed=None, extra=objs.extra, ball=objs.ball)
    flashes = pat.flashes()
    for cam in ("a", "b"):
        diff = on.electrons[cam] != base.electrons[cam]
        assert np.count_nonzero(diff) > 50, cam
        if which == "marked_ball":
            obj = objs.ball
            assert obj is not None
            expected = _rects_mask(obj, rig, cam, flashes, diff.shape)
        elif which == "background":
            # The background is far, on the side of the player: the lower part of the
            # image (the mat near the unit) does not change.
            expected = np.ones(diff.shape, dtype=bool)
            expected[int(0.6 * diff.shape[0]) :, :] = False
        else:
            expected = _rects_mask(objs.extra[0], rig, cam, flashes, diff.shape)
        assert not np.any(diff & ~expected), cam


# ---------------------------------------------------------------- club head


def test_club_kind_from_the_club_names() -> None:
    assert [club_kind(c) for c in ("DR", "3W", "4H", "7i", "PW", "SW", None)] == [
        "driver",
        "driver",
        "driver",
        "iron",
        "wedge",
        "wedge",
        "iron",
    ]


def test_club_reference_point_against_a_hand_calculation() -> None:
    rig = stereo_rig(0.10, camera=HALF)
    g = place_unit(0.6)
    shot = shot_spec(club_speed_mps=40.0)
    pat = pattern_around_launch(shot.launch_us, before=2, after=2)
    club = make_club(shot, g, ClubOptions(), "7i")
    truth = record_objects(SceneOptions(club=ClubOptions()), shot, g, rig, pat, club_label="7i")
    t = truth.objects_truth["club"]
    assert t["kind"] == "iron" and t["club_speed_mps"] == 40.0
    assert t["speed_after_mps"] == pytest.approx(32.0)
    path = club.path
    face0 = np.array([-BALL_RADIUS_M, 0.0, 0.030])
    assert path.face_impact_fixture_m == pytest.approx(face0)
    c = path.centre_fixture_m
    m = path.axis_fixture
    for f, ft in zip(pat.flashes(), t["flashes"], strict=True):
        tau = (f.t_us - shot.launch_us) * 1e-6
        v = 40.0 if tau < 0 else 32.0
        th = v * tau / path.radius_m
        a = face0 - c
        # Rodrigues by hand.
        p_f = (
            c
            + a * math.cos(th)
            + np.cross(m, a) * math.sin(th)
            + m * float(m @ a) * (1 - math.cos(th))
        )
        assert ft["p_fixture_m"] == pytest.approx(p_f, abs=1e-12)
        p_u = g.R_unit_fixture @ p_f + g.t_unit_fixture
        assert ft["p_unit_m"] == pytest.approx(p_u, abs=1e-12)
        assert np.linalg.norm(ft["v_unit_mps"]) == pytest.approx(v, rel=1e-12)
        for cam, t_b in (("a", np.zeros(3)), ("b", np.array([0.10, 0.0, 0.0]))):
            x, y = project(HALF, p_u - t_b)
            assert ft["cameras"][cam]["x_px"] == pytest.approx(x, abs=1e-9)
            assert ft["cameras"][cam]["y_px"] == pytest.approx(y, abs=1e-9)
        assert ft["before_impact"] == (f.t_us < shot.launch_us)
    # The club comes from the left of the image (right-handed player, vision-frames 12).
    xs = [ft["cameras"]["a"]["x_px"] for ft in t["flashes"]]
    assert xs == sorted(xs)


def test_the_club_covers_a_ball_image_and_the_fraction_agrees_with_a_pixel_count() -> None:
    """Camera A behind the ball (along the target line): in the first flash after the impact
    the toe of the club head is on the line of sight to the ball (vision-design.md section 5,
    fact 2). Flashes of 1 us (no motion blur), flat light, a black club."""
    rig = stereo_rig(0.10, camera=HALF)
    g = place_unit(0.6, along_m=-0.30)
    shot = shot_spec(club_speed_mps=40.0)
    pat = FlashPattern(
        first_us=int(shot.launch_us) + 60, offsets_us=(0, 1500), width_us=1
    )  # 60 us and 1560 us after the impact
    flashes = pat.flashes()
    club = make_club(shot, g, ClubOptions(shaft=False, head_albedo=0.0), "7i")
    ball = Ball(shot.flight(g))
    r = Renderer(rig, FLAT)
    alone = render_frames(Scene((ball,)), rig, flashes, seed=None, renderer=r)
    both = render_frames(Scene((ball, club)), rig, flashes, seed=None, renderer=r)
    flight = shot.flight(g)
    found = []
    for cam in ("a", "b"):
        for f in flashes:
            p = flight.position_unit(np.array([f.t_us]))[0]
            truth = covered_fraction(rig, cam, p, BALL_RADIUS_M, club, f.t_us)
            found.append(truth)
        # Pixel count: the area of each ball image without and with the club. The images
        # of the two flashes are apart: count in a window around each.
        for f, truth in zip(flashes, found[-2:], strict=True):
            p = flight.position_unit(np.array([f.t_us]))[0]
            rect = ball.bounds(rig, cam, f.start_us, f.end_us)
            assert rect is not None
            x0, y0, x1, y1 = rect
            a0 = float(alone.electrons[cam][y0:y1, x0:x1].sum())
            a1 = float(both.electrons[cam][y0:y1, x0:x1].sum())
            counted = 1.0 - a1 / a0
            assert counted == pytest.approx(truth, abs=0.01), (cam, f.flash)
    cover_a1, cover_a2, cover_b1, cover_b2 = found
    assert cover_a1 > 0.10  # the first image after the impact is covered in part
    assert cover_a2 == 0.0  # the later image is free: the ball is faster than the club
    assert cover_b2 == 0.0


def test_the_club_truth_has_the_covered_fraction_for_each_ball_image() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6, along_m=-0.30)
    shot = shot_spec(club_speed_mps=40.0)
    pat = pattern_around_launch(
        shot.launch_us, before=1, after=2, first_after_us=60, period_us=1500
    )
    t = record_objects(SceneOptions(club=ClubOptions()), shot, g, rig, pat, club_label="7i")
    flashes = t.objects_truth["club"]["flashes"]
    covered = [f["cameras"]["a"]["ball_covered"] for f in flashes]
    assert covered[0] == 0.0 and covered[1] > 0.1 and covered[2] == 0.0


def test_the_club_needs_a_club_speed() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    shot = shot_spec(club_speed_mps=None)
    pat = pattern_around_launch(shot.launch_us)
    with pytest.raises(ValueError, match="club_speed_mps"):
        record_objects(SceneOptions(club=ClubOptions()), shot, g, rig, pat)


# ---------------------------------------------------------------- hand of the player


def test_the_side_of_the_player_comes_from_the_hand() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    for hand, sign in (("right", 1.0), ("left", -1.0)):
        g = place_unit(0.6, hand=hand)
        assert hand_of(g) == hand
        shot = shot_spec()
        pat = pattern_around_launch(shot.launch_us, before=1, after=2)
        t = record_objects(ALL_ON, shot, g, rig, pat, club_label="DR").objects_truth
        assert t["player"]["hand"] == hand and t["club"]["hand"] == hand
        assert all(f[1] * sign > 0.3 for f in t["player"]["feet_fixture_m"])
        assert t["background"]["wall"]["y_fixture_m"] * sign > 0
        assert t["club"]["arc"]["centre_fixture_m"][1] * sign > 0
        xs = [f["cameras"]["a"]["x_px"] for f in t["club"]["flashes"]]
        # Left-handed: the club goes from the right to the left of the image (section 13).
        assert xs == sorted(xs, reverse=hand == "left")


def test_the_player_is_behind_the_ball_and_moves_slowly() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    shot = shot_spec()
    pat = pattern_around_launch(shot.launch_us, before=1, after=2)
    opts = SceneOptions(player=PlayerOptions(sway_m=0.02, sway_hz=0.5))
    objs = record_objects(opts, shot, g, rig, pat)
    player = objs.extra[0]
    assert player.static  # slow: one render, the light of all the flashes
    t = objs.objects_truth["player"]
    assert t["moves"] is True
    off = [f["offset_fixture_m"][0] for f in t["flashes"]]
    expected = [0.02 * math.sin(2 * math.pi * 0.5 * f.t_us * 1e-6) for f in pat.flashes()]
    assert off == pytest.approx(expected, abs=1e-12)
    # Behind the ball: a ray to the ball centre hits the ball before the legs.
    p0 = shot.p0_unit_m(g)
    origin = np.zeros(3)
    d = (p0 / np.linalg.norm(p0))[None, :]
    hit = player.intersect(origin, d, np.array([shot.launch_us]))
    assert not np.isfinite(hit.dist_m[0]) or hit.dist_m[0] > np.linalg.norm(p0)


# ---------------------------------------------------------------- marked ball


def test_the_pattern_turns_with_the_spin_between_two_flashes() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    shot = shot_spec(spin_rate_rpm=7000.0, spin_axis_deg=-12.0)
    pat = pattern_around_launch(shot.launch_us, before=1, after=3)
    ball = make_marked_ball(shot, g, BallPattern("dots"))
    t = record_objects(SceneOptions(marked_ball=BallPattern("dots")), shot, g, rig, pat)
    truth = t.objects_truth["marked_ball"]
    w_unit = g.R_unit_fixture @ shot.omega_target_radps()
    assert truth["omega_unit_radps"] == pytest.approx(w_unit, abs=1e-12)
    rs = [np.array(f["R_unit_ball"]) for f in truth["flashes"]]
    flashes = pat.flashes()
    assert rs[0] == pytest.approx(np.eye(3))  # at rest
    for k in (1, 2):
        dt = (flashes[k + 1].t_us - flashes[k].t_us) * 1e-6
        rel = rs[k + 1] @ rs[k].T
        angle = math.acos(max(-1.0, min(1.0, (np.trace(rel) - 1) / 2)))
        assert angle == pytest.approx(np.linalg.norm(w_unit) * dt, rel=1e-9)
        axis = np.array([rel[2, 1] - rel[1, 2], rel[0, 2] - rel[2, 0], rel[1, 0] - rel[0, 1]])
        assert axis / np.linalg.norm(axis) == pytest.approx(
            w_unit / np.linalg.norm(w_unit), abs=1e-9
        )
        assert rel == pytest.approx(rotation(w_unit, np.linalg.norm(w_unit) * dt), abs=1e-12)
    # The rendered albedo: a ray to a dot at the time of a flash sees the mark.
    origin = np.zeros(3)
    for f in flashes[1:]:
        r = ball.orientation(f.t_us)
        c = shot.flight(g).position_unit(np.array([f.t_us]))[0]
        seen = 0
        for n_b in DOT_DIRECTIONS:
            n_u = r @ n_b
            p = c + n_u * BALL_RADIUS_M
            if n_u @ (origin - p) <= 0.2 * np.linalg.norm(origin - p):
                continue  # the dot is not well in view
            seen += 1
            d = (p - origin) / np.linalg.norm(p - origin)
            hit = ball.intersect(origin, d[None, :], np.array([f.t_us]))
            assert hit.albedo[0] == pytest.approx(ball.pattern.mark_albedo)
        assert seen >= 1


@pytest.mark.parametrize("kind", ["dots", "line", "logo"])
def test_each_pattern_marks_a_part_of_the_ball(kind: str) -> None:
    rng = np.random.default_rng(1)
    n = rng.normal(size=(20000, 3))
    n /= np.linalg.norm(n, axis=1)[:, None]
    marked = BallPattern(kind).marked(n, BALL_RADIUS_M)
    assert 0.002 < marked.mean() < 0.4


# ---------------------------------------------------------------- calibration fixture


def test_the_fixture_balls_are_at_the_positions_of_the_specification() -> None:
    g = place_unit(0.6)
    # Design positions of calibration-fixture-spec.md section 5.1 (mm).
    design = {"B1": (0, 0, 32), "B2": (130, 0, 32), "B3": (35, 80, 90), "B4": (95, 80, 115)}
    fx = make_fixture(g)
    d = fx.definition
    assert d.fixture_id == DEFAULT_FIXTURE_DEFINITION["fixture_id"]
    for n, p in design.items():
        assert d.design_positions_m[n] == pytest.approx(np.array(p) / 1000.0)
        # The measured positions of the example of section 13.3 are used (section 13.2).
        assert fx.balls_fixture_m[n] == pytest.approx(
            DEFAULT_FIXTURE_DEFINITION["measured_positions_m"][n]
        )
    # Without the measured positions: the design positions and the nominal radius.
    data = dict(DEFAULT_FIXTURE_DEFINITION, measured_positions_m=None, measurement=None)
    fx2 = make_fixture(g, data)
    for n, p in design.items():
        assert fx2.balls_fixture_m[n] == pytest.approx(np.array(p) / 1000.0)
        assert fx2.radii_m[n] == BALL_RADIUS_M
    # Seats (section 8.1): the top face of B1 is 12.80 mm, of B3 70.80 mm, of B4 95.80 mm.
    from flopshot.synth.objects.shapes import Cylinder

    tops = sorted(
        round((s.base[2] + s.length_m) * 1000, 2) for s in fx2.obj.shapes if isinstance(s, Cylinder)
    )
    assert tops == [12.8, 12.8, 70.8, 95.8]
    # Errors of the real ball positions.
    fx3 = make_fixture(g, position_errors_m={"B3": (0.0005, -0.001, 0.0)})
    assert fx3.balls_fixture_m["B3"] - fx.balls_fixture_m["B3"] == pytest.approx(
        [0.0005, -0.001, 0.0]
    )
    with pytest.raises(ValueError):
        make_fixture(g, position_errors_m={"B9": (0, 0, 0)})
    with pytest.raises(ValueError):
        make_fixture(g, dict(DEFAULT_FIXTURE_DEFINITION, format="other"))


def test_calibration_frames_show_the_fixture_balls_at_the_truth() -> None:
    rig = stereo_rig(0.10, camera=HALF)
    g = place_unit(0.6)
    fx = make_fixture(g, position_errors_m={"B2": (0.001, 0.0, 0.0)})
    frames = render_calibration_frames(
        fx, rig, first_us=7_000_000, frames=2, frame_interval_us=250_000, seed=4
    )
    assert [f.index for f in frames] == [0, 1]
    assert frames[1].flashes[0].start_us - frames[0].flashes[0].start_us == 250_000
    for fr in frames:
        assert fr.truth["flash_us"] == [7_000_000 + 250_000 * fr.index]
        assert fr.exposure.open_us < fr.flashes[0].start_us
        for b in fr.truth["fixture"]["balls"]:
            p_f = np.array(b["position_fixture_m"])
            assert b["position_unit_m"] == pytest.approx(g.fixture_to_unit(p_f), abs=1e-12)
            for cam, t_b in (("a", np.zeros(3)), ("b", np.array([0.10, 0.0, 0.0]))):
                c = b["cameras"][cam]
                x, y = project(HALF, np.array(b["position_unit_m"]) - t_b)
                assert c["centre_x_px"] == pytest.approx(x, abs=1e-9)
                assert c["centre_y_px"] == pytest.approx(y, abs=1e-9)
                img = fr.images[cam]
                assert img[round(c["y"]), round(c["x"])] > 60  # a white ball
                # The body under the far balls is dark (calibration-fixture-spec.md 7.1).
            assert b["error_fixture_m"] == pytest.approx(
                [0.001, 0, 0] if b["name"] == "B2" else [0, 0, 0]
            )
    b3 = frames[0].truth["fixture"]["balls"][2]
    post = fx.geometry.fixture_to_unit(np.array([0.035, 0.08, 0.04]))
    x, y = project(HALF, post)
    assert frames[0].images["a"][round(y), round(x)] < 20
    assert b3["name"] == "B3"


def test_calibration_flashes_one_long_flash_equals_two_short_flashes() -> None:
    """Issue #132: the fixture does not move, thus a longer flash and more flashes in one
    exposure give the same image."""
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    fx = make_fixture(g)
    r = Renderer(rig)
    one = render_calibration_frames(
        fx, rig, first_us=1_000_000, count=1, width_us=16, seed=None, renderer=r
    )
    two = render_calibration_frames(
        fx, rig, first_us=1_000_000, count=2, width_us=8, period_us=1000, seed=None, renderer=r
    )
    for cam in ("a", "b"):
        assert two[0].electrons[cam] == pytest.approx(one[0].electrons[cam], rel=1e-5, abs=1e-3)
    with pytest.raises(ValueError, match="40"):
        calibration_pattern(0, width_us=41)
    with pytest.raises(ValueError):
        calibration_pattern(0, count=17)
    assert calibration_pattern(0, count=16, width_us=40).count == 16


def test_a_flash_outside_the_exposure_gives_no_light() -> None:
    flashes = FlashPattern(first_us=1000, count=3, period_us=1000, width_us=20).flashes()
    lit = flashes_in_exposure(flashes, Exposure(1000, 2010))
    assert [(f.flash, f.start_us, f.width_us) for f in lit] == [(0, 1000, 20), (1, 2000, 10)]
    assert lit[1].t_us == 2005.0
    assert flashes_in_exposure(flashes, None) == flashes


# ---------------------------------------------------------------- flat target


def test_chessboard_points_against_the_projection_and_the_corner_finder() -> None:
    rig = stereo_rig(0.10, camera=HALF)
    layout = Chessboard(cols=9, rows=6, square_m=0.025)
    target = make_target(layout, *target_pose(0.45, tilt_y_deg=20, tilt_x_deg=-10, layout=layout))
    flashes = FlashPattern(first_us=1000, count=1, width_us=12).flashes()
    tf = render_target_frame(target, rig, flashes, seed=2)
    pts = tf.truth["points"]
    assert len(pts) == 8 * 5
    r_ut = np.array(tf.truth["R_unit_target"])
    t_ut = np.array(tf.truth["t_unit_target"])
    for p in pts:
        p_u = r_ut @ np.array(p["p_target_m"]) + t_ut
        assert p["p_unit_m"] == pytest.approx(p_u, abs=1e-12)
        x, y = project(HALF, p_u)
        assert p["cameras"]["a"]["x_px"] == pytest.approx(x, abs=1e-9)
        assert p["cameras"]["a"]["y_px"] == pytest.approx(y, abs=1e-9)
    # OpenCV finds the corners at the truth (sub-pixel).
    for cam in ("a", "b"):
        img = tf.images[cam]
        ok, corners = cv2.findChessboardCorners(img, (8, 5))
        assert ok, cam
        corners = cv2.cornerSubPix(
            img,
            corners,
            (5, 5),
            (-1, -1),
            (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 1e-4),
        ).reshape(-1, 2)
        truth = np.array([[p["cameras"][cam]["x_px"], p["cameras"][cam]["y_px"]] for p in pts])
        if np.linalg.norm(corners[0] - truth[0]) > np.linalg.norm(corners[0] - truth[-1]):
            corners = corners[::-1]
        err = np.linalg.norm(corners - truth, axis=1)
        assert err.max() < 0.15, (cam, err.max())


def test_circle_grid_points_against_the_circle_finder() -> None:
    rig = stereo_rig(0.10, camera=HALF)
    layout = CircleGrid(cols=7, rows=5, spacing_m=0.030, radius_m=0.008)
    target = make_target(layout, *target_pose(0.45, tilt_y_deg=10, layout=layout))
    flashes = FlashPattern(first_us=1000, count=1, width_us=12).flashes()
    tf = render_target_frame(target, rig, flashes, seed=2)
    img = tf.images["a"]
    ok, centres = cv2.findCirclesGrid(img, (7, 5), flags=cv2.CALIB_CB_SYMMETRIC_GRID)
    assert ok
    centres = centres.reshape(-1, 2)
    truth = np.array(
        [[p["cameras"]["a"]["x_px"], p["cameras"]["a"]["y_px"]] for p in tf.truth["points"]]
    )
    # The order of OpenCV can start at a different corner: match each truth to the nearest.
    d = np.linalg.norm(truth[:, None, :] - centres[None, :, :], axis=2)
    assert d.min(axis=1).max() < 0.3
    asym = CircleGrid(asymmetric=True)
    p = asym.points_target_m()
    assert p[7] == pytest.approx([0.015, 0.015, 0.0])  # row 1 moves by half the spacing


# ---------------------------------------------------------------- background


def test_far_objects_are_dim_with_the_inverse_square_falloff() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    shot = shot_spec()
    pat = pattern_around_launch(shot.launch_us, before=1, after=2)
    opts = SceneOptions(background=BackgroundOptions(edges=False, round_objects=()))
    objs = record_objects(opts, shot, g, rig, pat)
    strobe = Strobe()
    fr = render_shot(shot, g, rig, pat, seed=None, extra=objs.extra, tee=False, strobe=strobe)
    wall_y = objs.objects_truth["background"]["wall"]["y_fixture_m"]
    # A pixel that sees the wall: the point of the wall 0.4 m above the mat.
    p_f = np.array([0.0, wall_y, 0.4])
    p_u = g.fixture_to_unit(p_f)
    x, y = project(QUARTER, p_u)
    xi, yi = round(x), round(y)
    d = rig.rays_unit("a", np.array([float(xi)]), np.array([float(yi)]))[0]
    n_u = g.dir_to_unit(np.array([0.0, -1.0, 0.0]))
    t = float((g.fixture_to_unit(np.array([0.0, wall_y, 0.0])) @ n_u) / (d @ n_u))
    p = d * t
    to_l = strobe.position_unit_m - p
    dist = float(np.linalg.norm(to_l))
    cos = max(0.0, float(n_u @ to_l) / dist)
    energy = sum(f.width_us for f in pat.flashes())
    expected = 0.35 * cos * strobe.e_per_us_at_ref * (strobe.ref_distance_m / dist) ** 2 * energy
    assert fr.electrons["a"][yi, xi] == pytest.approx(expected, rel=1e-4)
    # About 3 m from the strobe: less than 3 % of the light at 0.5 m.
    assert (strobe.ref_distance_m / dist) ** 2 < 0.03


def test_the_round_objects_and_glare_patches_are_in_the_truth_and_the_image() -> None:
    rig = stereo_rig(0.10, camera=HALF)
    g = place_unit(0.6)
    shot = shot_spec()
    pat = pattern_around_launch(shot.launch_us, before=1, after=2)
    opts = SceneOptions(background=BackgroundOptions(glare=True))
    objs = record_objects(opts, shot, g, rig, pat)
    t = objs.objects_truth["background"]
    assert len(t["round_objects"]) == 2 and len(t["glare_patches"]) == 2
    base = render_shot(shot, g, rig, pat, seed=None)
    fr = render_shot(shot, g, rig, pat, seed=None, extra=objs.extra)
    for obj in t["round_objects"]:
        c = obj["cameras"]["a"]
        assert c["visible"]
        assert (
            fr.electrons["a"][round(c["y"]), round(c["x"])]
            > base.electrons["a"][round(c["y"]), round(c["x"])]
        )
    g0 = t["glare_patches"][0]
    p_u = g.fixture_to_unit(np.array(g0["centre_fixture_m"]))
    x, y = project(HALF, p_u)
    assert fr.images["a"][round(y), round(x)] == 255  # the glare saturates


# ---------------------------------------------------------------- watch frames


def test_watch_frames_lit_and_unlit_with_the_ball_on_the_tee() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    w = WatchSettings()
    frames = watch_frames(g, rig, start_us=2_000_000, count=5, seed=3)
    assert w.period_us == 52631
    assert [f.lit for f in frames] == [True, False, True, False, True]
    assert [f.trigger_us for f in frames] == [2_000_000 + i * 52631 for i in range(5)]
    for f in frames:
        if f.lit:
            (flash,) = f.flashes
            assert flash.start_us == f.trigger_us + strobe_latency_us(200)
            assert flash.width_us == 12
            b = f.truth["ball"]
            assert b["on_tee"] and not b["moving"]
            x, y = project(QUARTER, np.array(b["position_unit_m"]))
            assert b["cameras"]["a"]["centre_x_px"] == pytest.approx(x, abs=1e-9)
            assert f.images["a"][round(b["cameras"]["a"]["y"]), round(b["cameras"]["a"]["x"])] > 60
        else:
            assert f.flashes == ()
            assert float(f.electrons["a"].max()) == 0.0  # only strobe light: dark


def test_watch_frames_ball_absent_and_a_ball_that_arrives() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    on = watch_frames(g, rig, start_us=0, count=1, seed=None)[0]
    absent = watch_frames(g, rig, start_us=0, count=1, seed=None, ball=WatchBall("absent"))[0]
    c = on.truth["ball"]["cameras"]["a"]
    assert absent.truth["ball"] == {"state": "absent", "present": False}
    assert on.electrons["a"][round(c["y"]), round(c["x"])] > 5 * (
        absent.electrons["a"][round(c["y"]), round(c["x"])] + 1
    )
    ball = WatchBall("arriving", move_start_us=0.0, move_end_us=300_000.0)
    frames = watch_frames(g, rig, start_us=0, count=9, seed=None, ball=ball)
    xs = [f.truth["ball"]["cameras"]["a"]["centre_x_px"] for f in frames if f.lit]
    assert xs == sorted(xs) and xs[0] < xs[-1] - 10  # it rolls toward the target side
    last = frames[-1].truth["ball"]
    assert last["on_tee"] and not last["moving"]
    assert frames[2].truth["ball"]["moving"]
    with pytest.raises(ValueError):
        WatchSettings(watch_hz=20, watch_flash_div=2)  # lit frames 100 ms apart (refused)


@pytest.mark.parametrize(
    ("state", "final"), [("on_tee", "placed"), ("absent", "no_ball"), ("arriving", "placed")]
)
def test_the_tee_watcher_reads_the_watch_frames(state: str, final: str) -> None:
    """The detector of the tee watcher (``flopshot.teewatch``) gets the watch frames as the
    core gives them (``feed(camera, t, image, lit)``)."""
    from flopshot.teewatch import TeeWatchConfig, TeeWatcher, TeeZone

    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    r = Renderer(rig)
    ball = (
        WatchBall("arriving", move_start_us=0.0, move_end_us=300_000.0)
        if state == "arriving"
        else WatchBall(state)  # type: ignore[arg-type]
    )
    frames = watch_frames(g, rig, start_us=0, count=32, ball=ball, seed=1, renderer=r)
    tee = watch_frames(g, rig, start_us=0, count=1, seed=None, renderer=r)[0]
    cams = tee.truth["ball"]["cameras"]
    zones = {c: TeeZone(cams[c]["x"], cams[c]["y"], 20.0) for c in ("a", "b")}
    watcher = TeeWatcher(TeeWatchConfig(zones=zones))
    states = []
    for f in frames:
        for c in ("a", "b"):
            watcher.feed(c, f.trigger_us * 1e-6, f.images[c], f.lit)
        states.append(watcher.status(f.trigger_us * 1e-6).state)
    assert states[-1] == final, states
    if final == "placed":
        assert "placed" not in states[:19]  # still for 1 s first


# ---------------------------------------------------------------- determinism and session


def test_the_same_seed_gives_the_same_bytes_with_all_objects() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    shot = shot_spec()
    pat = pattern_around_launch(shot.launch_us, before=1, after=2)
    a = record_objects(ALL_ON, shot, g, rig, pat, club_label="DR")
    b = record_objects(ALL_ON, shot, g, rig, pat, club_label="DR")
    assert json.dumps(a.objects_truth) == json.dumps(b.objects_truth)
    fa = render_shot(shot, g, rig, pat, seed=9, extra=a.extra, ball=a.ball)
    fb = render_shot(shot, g, rig, pat, seed=9, extra=b.extra, ball=b.ball, renderer=Renderer(rig))
    for cam in ("a", "b"):
        assert fa.images[cam].tobytes() == fb.images[cam].tobytes()
    fx = make_fixture(g)
    c1 = render_calibration_frames(fx, rig, first_us=0, seed=3)[0]
    c2 = render_calibration_frames(fx, rig, first_us=0, seed=3)[0]
    assert c1.images["a"].tobytes() == c2.images["a"].tobytes()
    w1 = watch_frames(g, rig, start_us=0, count=2, seed=3)
    w2 = watch_frames(g, rig, start_us=0, count=2, seed=3)
    assert [f.images["b"].tobytes() for f in w1] == [f.images["b"].tobytes() for f in w2]
    assert w1[0].images["b"].tobytes() != w1[1].images["b"].tobytes()


def test_a_session_with_all_objects_opens_with_valid_truth(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    items = []
    for k, club in enumerate(("DR", "7i")):
        shot = shot_spec(launch_us=20_000_000.0 + k * 15_000_000.0)
        pat = pattern_around_launch(shot.launch_us, before=1, after=2)
        items.append(record_spec(shot, pat, ALL_ON, rig=rig, geometry=g, club=club, player="Synth"))
    written = write_session(SessionSpec(rig, g, items, seed=11), tmp_path)
    caplog.set_level(logging.WARNING)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        data = read_session(written.folder)
        records = [read_record(ref.path, load_images=True) for ref in data.records]
    assert not caplog.records
    assert [r.verdict for r in records] == ["pass", "pass"]
    for ref, item in zip(data.records, items, strict=True):
        truth = read_truth(ref.path)
        assert truth["scene"]["ball"] == "marked_ball"
        assert truth["scene"]["extra"] == ["club", "player", "background"]
        assert set(truth["objects"]) == {"club", "player", "marked_ball", "background"}
        assert truth["objects"] == json.loads(json.dumps(item.objects_truth))
        club = truth["objects"]["club"]
        assert len(club["flashes"]) == len(truth["flashes"])
        assert truth["shot"]["club_speed_mps"] == club["club_speed_mps"]


def test_the_command_switches_the_objects(tmp_path: Path) -> None:
    args = [
        "session",
        str(tmp_path),
        "--shots",
        "1",
        "--scale",
        "0.25",
        "--club-head",
        "--player",
        "--player-sway",
        "10",
        "--marked-ball",
        "logo",
        "--background",
        "--glare",
    ]
    assert synth_cli.main(args) == 0
    (rec,) = sorted(tmp_path.glob("*/records/0001_shot"))
    truth = read_truth(rec)
    assert set(truth["objects"]) == {"club", "player", "marked_ball", "background"}
    assert truth["objects"]["marked_ball"]["pattern"]["kind"] == "logo"
    assert truth["objects"]["player"]["sway_m"] == pytest.approx(0.01)
    assert synth_cli.main(["session", str(tmp_path / "x"), "--glare"]) == 2
    plain = synth_cli.build_parser().parse_args(["session", str(tmp_path)])
    assert synth_cli.scene_options(plain) == SceneOptions()


def test_session_frames_follow_the_options() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    off = session_frames(SceneOptions(), g, rig, start_us=0, seed=1)
    assert off.calibration == () and off.target == () and off.watch == ()
    layout = Chessboard()
    opts = SceneOptions(
        fixture=FixtureOptions(frames=2),
        target=TargetOptions(layout, poses=(target_pose(0.45, layout=layout),)),
        watch=WatchSettings(),
        background=BackgroundOptions(),
    )
    on = session_frames(opts, g, rig, start_us=1_000_000, seed=1, watch_count=3)
    assert len(on.calibration) == 2 and len(on.target) == 1 and len(on.watch) == 3
    assert on.calibration[0].flashes[0].start_us == 1_000_000
    assert on.target[0].flashes[0].start_us > on.calibration[-1].flashes[-1].end_us
    assert on.watch[0].trigger_us > on.target[0].flashes[0].start_us
    assert len(on.target[0].truth["points"]) == 8 * 5


def test_speed_with_all_objects() -> None:
    """One 640 x 400 stereo shot with 4 flashes and all the record objects (the time goes to
    the test output; a generous limit)."""
    rig = stereo_rig(0.10, camera=HALF)
    g = place_unit(0.6)
    shot = shot_spec()
    pat = pattern_around_launch(shot.launch_us, before=1, after=3)
    r = Renderer(rig)
    t0 = time.perf_counter()
    render_shot(shot, g, rig, pat, seed=1, renderer=r)
    base_s = time.perf_counter() - t0
    objs = record_objects(ALL_ON, shot, g, rig, pat, club_label="7i")
    t0 = time.perf_counter()
    render_shot(shot, g, rig, pat, seed=1, extra=objs.extra, ball=objs.ball, renderer=r)
    all_s = time.perf_counter() - t0
    print(f"640 x 400, 4 flashes: base {base_s:.2f} s, all objects {all_s:.2f} s")
    assert all_s < 30.0
