"""Tests of the scene objects of task V2-T3 (issue #71): club head, legs and shoes, marked
ball, calibration fixture and calibration frames, flat target, background, watch frames, and
the options of a session."""

from __future__ import annotations

import dataclasses
import hashlib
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
from flopshot.synth.camera import StereoRig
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
    club_shot,
    covered_fraction,
    flashes_in_exposure,
    hand_of,
    impact,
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
from flopshot.synth.objects.club import CLUB_SHAPES, ClubHead
from flopshot.synth.objects.marked import DOT_DIRECTIONS
from flopshot.synth.objects.shapes import rotation
from flopshot.synth.render import union_rects
from flopshot.synth.session import (
    SessionSpec,
    record_mic_distance_m,
    strobe_latency_us,
    write_session,
)
from flopshot.synth.sets.manifest import platform_key
from flopshot.synth.sets.profiles import PROFILES, unit
from flopshot.synth.shot import build_scene, shot_truth
from flopshot.synth.truth import read_truth, truth_json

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


#: Club label: club speed (m/s), smash factor, VLA (degrees). TrackMan PGA Tour averages of a
#: driver, a 7-iron and a pitching wedge (the module text of ``objects.club``).
CLUB_CASES = {"DR": (45.0, 1.48, 10.9), "7i": (40.2, 1.33, 16.3), "PW": (37.1, 1.23, 24.2)}
#: The values of the module text: launch ratio and head mass of each kind.
KIND_VALUES = {"driver": (0.86, 0.198), "iron": (0.75, 0.265), "wedge": (0.73, 0.300)}


def club_case(label: str, *, hla_deg: float = 0.0, gravity: bool = True) -> ShotSpec:
    """The shot of ``CLUB_CASES`` with the contact phase of the club model."""
    v, smash, vla = CLUB_CASES[label]
    shot = shot_spec(
        ball_speed_mps=v * smash, vla_deg=vla, hla_deg=hla_deg, club_speed_mps=v, gravity=gravity
    )
    return club_shot(shot, ClubOptions(), label)


def travel_by_hand(s: float, e: float) -> tuple[float, float]:
    """``X(s)`` and ``F(s)`` of the Beta(2, 2/e) force shape (flight module text), by hand."""
    b = 2.0 / e
    q = 1.0 - s
    f = 1.0 - q**b * (1.0 + b * s)
    x = s - (1.0 - q ** (b + 1.0)) + b * (1.0 - q ** (b + 2.0)) / (b + 2.0)
    return x, f


@pytest.mark.parametrize("label", list(CLUB_CASES))
def test_the_impact_against_a_hand_calculation(label: str) -> None:
    """Loft, momentum, contact time and restitution of the module text of ``objects.club``."""
    v, smash, vla = CLUB_CASES[label]
    shot = shot_spec(ball_speed_mps=v * smash, vla_deg=vla, hla_deg=2.0, club_speed_mps=v)
    kind = club_kind(label)
    k, mass = KIND_VALUES[kind]
    imp = impact(shot, CLUB_SHAPES[kind], ClubOptions())
    assert imp.loft_deg == pytest.approx(vla / k)
    assert imp.face_angle_deg == pytest.approx(2.0 / k)
    lo, fa = math.radians(vla / k), math.radians(2.0 / k)
    n = np.array([math.cos(lo) * math.cos(fa), -math.cos(lo) * math.sin(fa), math.sin(lo)])
    assert imp.normal == pytest.approx(n)
    vb = v * smash
    vx = vb * math.cos(math.radians(vla)) * math.cos(math.radians(2.0))
    after = v - 0.04593 / mass * vx
    assert imp.speed_after_mps == pytest.approx(after)
    assert imp.contact_time_us == pytest.approx(446.0 * (44.7 / (v * n[0])) ** 0.2)
    v_ball = shot.v_target_mps()
    e = (float(v_ball @ n) - after * n[0]) / (v * n[0])
    assert imp.restitution_n == pytest.approx(e)
    assert imp.reference_m == pytest.approx(np.array([0.0, 0.0, 0.030]) - BALL_RADIUS_M * n)
    if kind == "driver":
        # The momentum gives the coefficient of restitution of the USGA limit (0.822).
        assert (vb - after) / v == pytest.approx(0.822, abs=0.01)
        assert after / v == pytest.approx(0.66, abs=0.01)
    assert 0.6 < after / v < 0.9
    # The shot of the club model: the impact is T e / (1 + e) before launch_us.
    cs = club_shot(shot, ClubOptions(), label)
    assert cs.contact_time_us == imp.contact_time_us and cs.contact_restitution == e
    assert cs.impact_us == pytest.approx(shot.launch_us - imp.contact_time_us * e / (1 + e))
    assert cs.separation_us == pytest.approx(cs.impact_us + imp.contact_time_us)
    assert 380.0 < imp.contact_time_us < 520.0


@pytest.mark.parametrize("label", list(CLUB_CASES))
def test_club_reference_point_against_a_hand_calculation(label: str) -> None:
    rig = stereo_rig(0.10, camera=HALF)
    g = place_unit(0.6)
    shot = club_case(label)
    big_t = shot.contact_time_us
    e = shot.contact_restitution
    # Flashes before the impact, in the contact phase and after it.
    first = round(shot.impact_us - 1500.0)
    offsets = (0, 1500 + round(0.4 * big_t), 3000 + round(big_t), 4500 + round(big_t))
    pat = FlashPattern(first_us=first, offsets_us=offsets, width_us=12)
    club = make_club(shot, g, ClubOptions(), label)
    truth = record_objects(SceneOptions(club=ClubOptions()), shot, g, rig, pat, club_label=label)
    t = truth.objects_truth["club"]
    v, v_after = t["club_speed_mps"], t["speed_after_mps"]
    assert t["kind"] == club_kind(label) and v == CLUB_CASES[label][0]
    assert t["contact_us"] == pytest.approx(shot.impact_us)
    assert t["separation_us"] == pytest.approx(shot.separation_us)
    assert t["contact_time_us"] == pytest.approx(big_t)
    path = club.path
    face0 = np.asarray(t["reference_fixture_m"])
    c = path.centre_fixture_m
    m = path.axis_fixture
    phases = []
    for f, ft in zip(pat.flashes(), t["flashes"], strict=True):
        tau = (f.t_us - shot.impact_us) * 1e-6
        tt = big_t * 1e-6
        if tau < 0:
            dist, speed = v * tau, v
            phases.append("before")
        elif tau < tt:
            x, ff = travel_by_hand(tau / tt, e)
            dist, speed = v * tau - (v - v_after) * tt * x, v - (v - v_after) * ff
            phases.append("contact")
        else:
            dist = (v - (v - v_after) / (1 + e)) * tt + v_after * (tau - tt)
            speed = v_after
            phases.append("after")
        th = dist / path.radius_m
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
        assert np.linalg.norm(ft["v_unit_mps"]) == pytest.approx(speed, rel=1e-9)
        for cam, t_b in (("a", np.zeros(3)), ("b", np.array([0.10, 0.0, 0.0]))):
            x_px, y_px = project(HALF, p_u - t_b)
            assert ft["cameras"][cam]["x_px"] == pytest.approx(x_px, abs=1e-9)
            assert ft["cameras"][cam]["y_px"] == pytest.approx(y_px, abs=1e-9)
        assert ft["before_impact"] == (tau < 0)
        assert ft["in_contact"] == (0 <= tau < tt)
    assert phases == ["before", "contact", "after", "after"]
    # The club comes from the left of the image (right-handed player, vision-frames 12).
    xs = [ft["cameras"]["a"]["x_px"] for ft in t["flashes"]]
    assert xs == sorted(xs)


@pytest.mark.parametrize("label", list(CLUB_CASES))
def test_the_ball_stays_on_the_face_during_the_contact(label: str) -> None:
    """The contact phase: the ball touches the face (compressed by ``c`` 0 to a few mm) from the
    impact to the separation; the position and the velocity are continuous at the separation;
    the free flight passes the ball at rest at ``launch_us`` (vision-design.md section 8.4 step
    5); the head speed follows Newton (the force on the head is the force on the ball)."""
    g = place_unit(0.6)
    shot = club_case(label, gravity=False)
    club = make_club(shot, g, ClubOptions(), label)
    path, imp = club.path, club.path.hit
    flight = shot.flight(g)
    ti, ts = shot.impact_us, shot.separation_us
    times = np.linspace(ti, ts, 41)
    ball = g.unit_to_fixture(flight.position_unit(times))
    gap = np.einsum("ij,ij->i", ball - path.face_fixture_m(times), path.normal_fixture(times))
    gap -= BALL_RADIUS_M
    comp = imp.compression_m((times - ti) / shot.contact_time_us)
    # The arc turns the face by approximately 0.5 degrees during the contact: 0.03 mm at most.
    assert gap == pytest.approx(-comp, abs=3e-5)
    assert gap[0] == pytest.approx(0.0, abs=1e-6) and gap[-1] == pytest.approx(0.0, abs=3e-5)
    assert 0.002 < imp.compression_max_m() < 0.008
    # After the separation the ball leaves the face along the normal.
    rate = imp.ball_n_mps - imp.speed_after_mps * imp.path_n
    later = g.unit_to_fixture(flight.position_unit(ts + 100.0))[0]
    gap_later = (later - path.face_fixture_m(ts + 100.0)[0]) @ path.normal_fixture(ts + 100.0)[0]
    assert gap_later - BALL_RADIUS_M == pytest.approx(rate * 100e-6, rel=0.02)
    # Continuity at the separation and the definition of launch_us.
    p1, v1 = flight.state_unit(np.array([ts - 1e-6, ts, ts + 1e-6]))
    assert np.max(np.abs(np.diff(p1, axis=0))) < 1e-9
    assert np.max(np.abs(np.diff(v1, axis=0))) < 1e-3
    v_unit = flight.v_unit_mps
    p_free = flight.position_unit(ts + 300.0)[0] - v_unit * (ts + 300.0 - shot.launch_us) * 1e-6
    assert p_free == pytest.approx(flight.p0_unit_m, abs=1e-12)
    assert flight.position_unit(ti)[0] == pytest.approx(flight.p0_unit_m, abs=1e-12)
    # Newton: m_head (V - V_head) = m_ball (v_ball . x).
    _, vel = flight.state_unit(times)
    v_ball_x = g.dir_to_fixture(vel)[:, 0]
    head = path.speed_at_mps(times)
    assert imp.head_mass_kg * (imp.speed_mps - head) == pytest.approx(0.04593 * v_ball_x, abs=1e-9)
    assert np.all(np.diff(head) <= 1e-12)


def test_a_shot_without_the_contact_phase() -> None:
    """``ClubOptions(contact_time_us=0)``: the impact is at ``launch_us`` (the model of issue
    #71) and ``times.impact_us`` of the truth is null."""
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    options = ClubOptions(contact_time_us=0.0)
    shot = club_shot(shot_spec(), options, "7i")
    assert shot.contact_time_us == 0.0 and shot.impact_us == shot.launch_us
    plain = shot_spec()
    assert np.array_equal(
        shot.flight(g).state_unit(np.array([shot.launch_us + 300.0]))[0],
        plain.flight(g).state_unit(np.array([plain.launch_us + 300.0]))[0],
    )
    pat = pattern_around_launch(shot.launch_us, before=1, after=2)
    club = make_club(shot, g, options, "7i")
    speed = club.path.speed_at_mps(np.array([shot.launch_us - 1.0, shot.launch_us + 1.0]))
    assert speed.tolist() == [38.0, club.path.speed_after_mps]
    st = shot_truth(shot, g, rig, pat)
    assert (
        truth_json(st, record=1, session_id="x", generator_version="0", seed=None)["times"][
            "impact_us"
        ]
        is None
    )
    with_contact = club_shot(shot_spec(), ClubOptions(), "7i")
    st = shot_truth(with_contact, g, rig, pat)
    times = truth_json(st, record=1, session_id="x", generator_version="0", seed=None)["times"]
    assert times["impact_us"] == pytest.approx(with_contact.impact_us)
    plain_json = truth_json(
        shot_truth(plain, g, rig, pat), record=1, session_id="x", generator_version="0", seed=None
    )
    assert [f["in_contact"] for f in plain_json["flashes"]] == [False, False, False]
    assert times["launch_us"] == with_contact.launch_us
    with pytest.raises(ValueError, match="use club_shot"):
        make_club(shot_spec(), g, ClubOptions(), "7i")


def _face_cover_by_hand(
    rig: StereoRig, cam: str, club: ClubHead, centre_unit: np.ndarray, t_us: float, n: int = 120
) -> float:
    """The part of the ball silhouette behind the face box, by hand: rays from the camera
    through a grid on the plane across the line of sight at the ball; a ray is covered if it
    passes the face plane in the face rectangle before it reaches the ball, or if it reaches the
    ball behind the face plane in the box (the compressed ball in the contact phase). The face
    is the front side of the face box (the head is behind it)."""
    g = club.geometry
    origin = g.unit_to_fixture(rig.pose(cam)[1])
    centre = g.unit_to_fixture(centre_unit)
    axis = centre - origin
    axis /= np.linalg.norm(axis)
    e1 = np.cross(axis, [0.0, 0.0, 1.0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(e1, axis)
    us = np.linspace(-BALL_RADIUS_M, BALL_RADIUS_M, n)
    gu, gv = np.meshgrid(us, us)
    pts = centre + gu.ravel()[:, None] * e1 + gv.ravel()[:, None] * e2
    d = pts - origin
    d /= np.linalg.norm(d, axis=1)[:, None]
    oc = origin - centre
    b = d @ oc
    disc = b * b - (oc @ oc - BALL_RADIUS_M**2)
    on_ball = disc >= 0
    t_ball = -b[on_ball] - np.sqrt(disc[on_ball])
    d = d[on_ball]
    rot = club.path.rotations(np.array([t_us]))[0]
    ref = club.path.face_fixture_m(np.array([t_us]))[0]
    nrm = rot @ club.path.hit.normal
    toe = rot @ club.parts.toe
    up = rot @ club.parts.up
    t_plane = ((ref - origin) @ nrm) / (d @ nrm)
    hit = origin + d * t_plane[:, None]
    s = (hit - ref) @ toe
    u = (hit - ref) @ up
    shape = club.shape
    u0 = club.parts.face_bottom_u_m
    half_w, h_face = shape.face_width_m / 2, shape.face_height_m
    inside = (np.abs(s) <= half_w) & (u >= u0) & (u <= u0 + h_face)
    covered = (t_plane > 0) & (t_plane < t_ball) & inside
    # In the contact phase the ball is compressed: the face cuts the sphere. A ball point
    # behind the face plane, in the face box, is covered too.
    q = origin + d * t_ball[:, None] - ref
    depth, qs, qu = q @ nrm, q @ toe, q @ up
    in_box = (depth < 0) & (depth > -shape.face_depth_m) & (np.abs(qs) <= half_w)
    covered |= in_box & (qu >= u0) & (qu <= u0 + h_face)
    return float(np.count_nonzero(covered)) / d.shape[0]


@pytest.mark.parametrize("label", list(CLUB_CASES))
def test_the_cover_against_a_hand_calculation(label: str) -> None:
    """The decided arrangement (study profile) with camera A 0.20 m behind the ball, at 0.5 m:
    the model covers the part of the ball image that the face rectangle covers by hand (the
    other parts of the head add a little). Camera B is in front of the face: only the
    compression of the ball (the face cuts the sphere) covers a few percent."""
    rig, g = unit(PROFILES["study"], 0.5, 0.25, -0.20)
    shot = club_case(label)
    club = make_club(shot, g, ClubOptions(shaft=False), label)
    # The same club with the face box only (the first part).
    face_only = make_club(shot, g, ClubOptions(shaft=False), label)
    object.__setattr__(
        face_only, "parts", dataclasses.replace(face_only.parts, head=face_only.parts.head[:1])
    )
    flight = shot.flight(g)
    big_t = shot.contact_time_us
    for t in (shot.impact_us + 0.3 * big_t, shot.separation_us + 100.0, shot.separation_us + 300.0):
        p = flight.position_unit(t)[0]
        by_hand = _face_cover_by_hand(rig, "a", club, p, t)
        face = covered_fraction(rig, "a", p, BALL_RADIUS_M, face_only, t)
        model = covered_fraction(rig, "a", p, BALL_RADIUS_M, club, t)
        assert face is not None and model is not None
        assert face == pytest.approx(by_hand, abs=0.02), (label, t)
        assert model >= face - 1e-9
        assert by_hand > 0.05
        face_b = covered_fraction(rig, "b", p, BALL_RADIUS_M, face_only, t)
        assert face_b == pytest.approx(_face_cover_by_hand(rig, "b", club, p, t), abs=0.02)
        model_b = covered_fraction(rig, "b", p, BALL_RADIUS_M, club, t)
        assert model_b is not None and model_b < 0.08
    # Never the full ball image (issue #166): less than 75 % at the closest distance.
    t_mid = shot.impact_us + 0.5 * big_t
    assert (
        covered_fraction(rig, "a", flight.position_unit(t_mid)[0], BALL_RADIUS_M, club, t_mid)
        < 0.75
    )


def test_the_club_covers_a_ball_image_and_the_fraction_agrees_with_a_pixel_count() -> None:
    """Camera A behind the ball (along the target line): in a flash in the contact phase the
    toe of the club head is on the line of sight to the ball (vision-design.md section 5,
    fact 2). Flashes of 1 us (no motion blur), flat light, a black club."""
    rig = stereo_rig(0.10, camera=HALF)
    g = place_unit(0.6, along_m=-0.30)
    shot = club_case("DR")
    first = round(shot.impact_us + 0.5 * shot.contact_time_us)
    pat = FlashPattern(first_us=first, offsets_us=(0, 1500), width_us=1)
    flashes = pat.flashes()
    club = make_club(shot, g, ClubOptions(shaft=False, head_albedo=0.0), "DR")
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
            rect = ball.bounds(rig, cam, f.start_us, f.end_us)
            assert rect is not None
            x0, y0, x1, y1 = rect
            a0 = float(alone.electrons[cam][y0:y1, x0:x1].sum())
            a1 = float(both.electrons[cam][y0:y1, x0:x1].sum())
            counted = 1.0 - a1 / a0
            assert counted == pytest.approx(truth, abs=0.01), (cam, f.flash)
    cover_a1, cover_a2, _cover_b1, cover_b2 = found
    assert cover_a1 > 0.3  # in the contact phase: a large part of the ball image
    assert cover_a2 == 0.0  # the later image is free: the ball is faster than the club
    assert cover_b2 == 0.0


def test_the_club_truth_has_the_covered_fraction_for_each_ball_image() -> None:
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6, along_m=-0.30)
    shot = club_case("7i")
    pat = pattern_around_launch(
        shot.impact_us, before=1, after=2, first_after_us=60, period_us=1500
    )
    t = record_objects(SceneOptions(club=ClubOptions()), shot, g, rig, pat, club_label="7i")
    club = t.objects_truth["club"]
    flashes = club["flashes"]
    covered = [f["cameras"]["a"]["ball_covered"] for f in flashes]
    assert covered[0] == 0.0 and covered[1] > 0.1 and covered[2] == 0.0
    assert [f["in_contact"] for f in flashes] == [False, True, False]
    assert flashes[1]["ball_gap_m"] < 0.0 < flashes[2]["ball_gap_m"]
    assert club["loft_deg"] == pytest.approx(16.3 / 0.75)
    for key in ("head_mass_kg", "restitution_normal", "compression_max_m", "normal_fixture"):
        assert key in club


def test_the_controller_hears_the_impact(tmp_path: Path) -> None:
    """The simulated controller records use the impact (the start of the contact phase) for
    the microphone time."""
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    shot = shot_spec(launch_us=20_000_000.0)
    pat = pattern_around_launch(shot.launch_us, before=1, after=2)
    rec = record_spec(
        shot, pat, SceneOptions(club=ClubOptions()), rig=rig, geometry=g, club="DR", noise=False
    )
    assert rec.shot.contact_time_us > 0.0
    spec = SessionSpec(rig, g, [rec], seed=3)
    written = write_session(spec, tmp_path)
    data = json.loads((written.records[0].path / "shot.json").read_text(encoding="utf-8"))
    # The microphone on the board of the unit (issue #335): 43.7 mm from the centre of the
    # baseline (0.10 m) toward camera A, 24.1 mm below it and 8.2 mm behind it.
    mic_unit_m = np.array([0.05 - 0.0437, 0.0241, -0.0082])
    ball_unit_m = g.R_unit_fixture @ np.array(rec.shot.ball_fixture_m) + g.t_unit_fixture
    delay = round(float(np.linalg.norm(ball_unit_m - mic_unit_m)) / 343.0 * 1_000_000)
    assert data["controller_record"]["mic_us"] == round(rec.shot.impact_us) + delay
    truth = read_truth(written.records[0].path)
    assert truth["times"]["impact_us"] == pytest.approx(rec.shot.impact_us)
    # A given distance of the microphone is used as it is.
    written = write_session(dataclasses.replace(spec, mic_distance_m=1.0), tmp_path / "given")
    data = json.loads((written.records[0].path / "shot.json").read_text(encoding="utf-8"))
    assert data["controller_record"]["mic_us"] == round(rec.shot.impact_us) + 2915


@pytest.mark.parametrize("profile", ["default", "study", "measured"])
@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_the_microphone_of_a_set_is_on_the_unit(profile: str, distance_m: float) -> None:
    """Issue #335: the sound delay of the sets agrees with the delay of the session calibration
    (``distance_m`` / 343 m/s) with the error of the real unit, not exactly and not 1.0 m."""
    from flopshot.synth.sets.build import jobs

    for name, limit_us in (("full-driver", 75.0), ("club-cover", 110.0)):
        (job,) = jobs(sets=[name], profiles=[profile], distances=[distance_m], size="ci")
        spec = job.spec()
        for rec in spec.items:
            real_us = record_mic_distance_m(spec, rec) / 343.0 * 1e6
            error_us = real_us - spec.geometry.distance_m / 343.0 * 1e6
            assert 1.0 < abs(error_us) < limit_us, name


#: SHA-256 of the two 8-bit frames of scenes without a club, taken on the base commit of issue
#: #166 (before the club model of issue #166), Linux x86_64: the first flash after the launch
#: 100 us and 300 us after it.
NO_CLUB_HASHES = {
    ("plain", 100.0): "93f75907ce36669af1df4195fe47fa3128d7e22b49b6e0dc62cb6ac410809c93",
    ("plain", 300.0): "c82c573097dc6b4131468f2ec0ad55a451dcbf32be6ae8b899a9983fa2f035b7",
    ("objects", 100.0): "8e16d7d0f45e231f03da0c6b247f2efd729491584b13893ab2047fc1e5f68d66",
    ("objects", 300.0): "c9e2081da7e05b8851e58f331953becbeb17d0ef039f0b12490a6609b8c18e39",
}


def test_scenes_without_a_club_give_the_same_bytes_as_before() -> None:
    """The contact phase, the impact time and the pieces of the renderer change nothing in a
    scene without a club (issue #166). The pixels can differ on another platform (manifest
    module text): the hashes are for Linux x86_64."""
    if platform_key() != "linux-x86_64":
        pytest.skip("the hashes were taken on linux-x86_64")
    rig = stereo_rig(0.10, camera=QUARTER)
    g = place_unit(0.6)
    shot = shot_spec()
    others = SceneOptions(
        player=PlayerOptions(sway_m=0.01),
        marked_ball=BallPattern("dots", size_m=0.005),
        background=BackgroundOptions(glare=True),
    )
    for first_after in (100.0, 300.0):
        pat = pattern_around_launch(shot.launch_us, before=2, after=3, first_after_us=first_after)
        frames = render_shot(shot, g, rig, pat, seed=5)
        data = b"".join(frames.images[c].tobytes() for c in "ab")
        assert hashlib.sha256(data).hexdigest() == NO_CLUB_HASHES[("plain", first_after)]
        objs = record_objects(others, shot, g, rig, pat)
        frames = render_shot(shot, g, rig, pat, seed=5, extra=objs.extra, ball=objs.ball)
        data = b"".join(frames.images[c].tobytes() for c in "ab")
        assert hashlib.sha256(data).hexdigest() == NO_CLUB_HASHES[("objects", first_after)]


def test_union_rects_cover_the_union_exactly() -> None:
    rng = np.random.default_rng(4)
    for _ in range(30):
        rects = []
        for _ in range(int(rng.integers(1, 7))):
            x0, y0 = (int(v) for v in rng.integers(0, 40, 2))
            w, h = (int(v) for v in rng.integers(1, 20, 2))
            rects.append((x0, y0, x0 + w, y0 + h))
        want = np.zeros((60, 60), dtype=int)
        for x0, y0, x1, y1 in rects:
            want[y0:y1, x0:x1] = 1
        got = np.zeros((60, 60), dtype=int)
        for x0, y0, x1, y1 in union_rects(rects):
            got[y0:y1, x0:x1] += 1
        assert np.array_equal(got, want)  # disjoint (no 2) and the same union


def test_the_pieces_of_the_club_give_the_image_of_one_region(monkeypatch) -> None:
    """The renderer casts the union of the pieces of the club (``bounds_pieces``) with a margin:
    the image is the image of one large region (the edge pixels can differ only at the border
    of the large region)."""
    rig, g = unit(PROFILES["study"], 0.5, 0.5, -0.20)
    shot = club_case("DR")
    pat = pattern_around_launch(shot.impact_us, before=1, after=2, first_after_us=200.0)
    club = make_club(shot, g, ClubOptions(), "DR")
    scene = build_scene(shot, g, extra=(club,))
    flashes = pat.flashes()
    r = Renderer(rig)
    for f in flashes:
        pieces = club.bounds_pieces(rig, "a", f.start_us, f.end_us)
        assert pieces and len(pieces) >= 2  # the head, and the shaft pieces in the image
    with_pieces = render_frames(scene, rig, flashes, seed=None, renderer=r)
    monkeypatch.setattr(ClubHead, "bounds_pieces", lambda *_a: None)
    one_region = render_frames(scene, rig, flashes, seed=None, renderer=r)
    for cam in ("a", "b"):
        a, b = with_pieces.electrons[cam], one_region.electrons[cam]
        assert np.allclose(a, b, rtol=1e-5, atol=0.1)
        assert np.count_nonzero(a != b) < 0.001 * a.size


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
