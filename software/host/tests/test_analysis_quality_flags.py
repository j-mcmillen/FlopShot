"""Tests of the quality flags and the confidence (vision-design.md sections 8.8 and 10.1 to
10.4; task V4-T5, issue #87).

Each flag of section 10.1 (and each flag that task V4-T5 adds) is tested set and not set, with
its best status, its factor of the confidence, its keys and its ``value``. The shot is a perfect
shot of the synthetic truth (``perfect_shot``); each test changes one input.

The test of the condition of issue #87 on the difficult sets is in
``test_analysis_quality_difficult.py``.
"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest
from perfect_shot import perfect_shot

from flopshot.analysis import analyse_record, pipeline, record_input
from flopshot.analysis.calibration import MovementStatus
from flopshot.analysis.geometry import ball_circles
from flopshot.analysis.lenses import camera_lenses
from flopshot.analysis.quality import (
    FLAG_NAMES,
    LIMITS,
    RADAR_DISAGREES,
    FlagResult,
    club_overlap_flashes,
    flags_of,
    quality,
    shot_value,
    with_club,
    with_flags,
    with_spin,
)
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    SHOT_KEYS,
    ClubObservation,
    ClubResult,
    FitChecks,
    FrameDetections,
    RadarValues,
    SpinResult,
)
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import write_session

BS, VLA, HLA, CS, SR, SA = SHOT_KEYS
S = AnalysisSettings()
NOT_MOVED = MovementStatus("not_moved")


@pytest.fixture(scope="module")
def shot():
    """(association, positions, fit, angles, flashes, cal, session) of one perfect shot: the
    study profile at 0.7 m, 60 m/s, VLA 12 degrees, HLA 3 degrees."""
    p = perfect_shot()
    assert p.fit.ok and p.fit.method == "stereo" and p.fit.n_positions >= 3
    return p.association, p.positions, p.fit, p.angles, p.flashes, p.cal, p.session


def _flags(shot, **changes):
    assoc, pos, f, angles, _, _, session = shot
    kw = dict(
        association=assoc,
        positions=pos,
        fit=f,
        angles=angles,
        club=None,
        session_calibration=session,
        movement=NOT_MOVED,
        radar=None,
        settings=S,
    )
    kw.update(changes)
    return flags_of(**kw)


def _named(flags, name) -> FlagResult | None:
    found = [f for f in flags if f.name == name]
    assert len(found) <= 1
    return found[0] if found else None


def _q0(shot, *, f=None, pos=None):
    """The quality before ``with_flags``."""
    assoc, p, fit_, angles, _, _, session = shot
    fit_ = fit_ if f is None else f
    p = p if pos is None else pos
    q = quality(p, fit_, angles if fit_.ok else None)
    return with_spin(q, SpinResult(spin_rate_rpm=3000.0, spin_rate_sigma_rpm=300.0, method="model"))


def _q(shot, flags=(), *, f=None, pos=None):
    return with_flags(_q0(shot, f=f, pos=pos), tuple(flags))


# ---------------------------------------------------------------- the clean shot


def test_a_clean_shot_has_no_flag_and_its_values_are_measured(shot):
    flags = _flags(shot)
    assert flags == ()
    q = _q(shot, flags)
    assert q.examined == FLAG_NAMES and q.flags == ()
    for k in (BS, VLA, HLA):
        v = q.values[k]
        assert v.status == "measured", k
        assert v.confidence == pytest.approx(1.0)
    assert q.result == "ok"


def test_with_flags_multiplies_the_factors_and_only_lowers_the_status(shot):
    _, _, f, _, _, _, _ = shot
    q0 = _q0(shot)
    a = FlagResult("x", None, "", {BS: "estimated"}, {BS: 0.5, VLA: 0.8})
    b = FlagResult("y", None, "", {VLA: "none"}, {BS: 0.5})
    q = with_flags(q0, (a, b))
    assert q.values[BS].status == "estimated"
    assert q.values[BS].confidence == pytest.approx(q0.values[BS].confidence * 0.25)
    assert q.values[VLA].status == "none" and q.values[VLA].confidence is None
    assert q.values[HLA] == q0.values[HLA]
    assert [x.name for x in q.flags] == ["x", "y"]
    assert q.flags[0].keys == (BS, VLA) and q.flags[1].keys == (BS, VLA)
    # A limit "measured" or "estimated" never raises an estimated value.
    sr = q0.values[SR]
    assert sr.status == "estimated"
    q2 = with_flags(q0, (FlagResult("z", None, "", {SR: "measured"}),))
    assert q2.values[SR].status == "estimated"
    # The worked example of section 10.4: c_u 1 and the factors 0.95 and 0.95 give 0.9025.
    v = shot_value(HLA, 3.0, 0.245, "stereo")
    assert v.confidence == 1.0
    q3 = with_flags(
        replace(q0, values={**q0.values, HLA: v}),
        (
            FlagResult("movement_not_known", None, "", {}, {HLA: 0.95}),
            FlagResult("level_not_confirmed", None, "", {}, {HLA: 0.95}),
        ),
    )
    assert q3.values[HLA].confidence == pytest.approx(0.9025)
    assert f.ok


def test_with_flags_refuses_a_second_call(shot):
    # A second call would multiply the factors again (review N4): it is refused.
    q = with_flags(_q0(shot), (FlagResult("movement_not_known", None, "", {}, {VLA: 0.95}),))
    assert q.values[VLA].confidence == pytest.approx(_q0(shot).values[VLA].confidence * 0.95)
    with pytest.raises(ValueError, match="already applied"):
        with_flags(q, ())


@pytest.mark.parametrize("factor", [math.nan, math.inf, -0.1, 1.5, None, "0.5"])
def test_with_flags_refuses_a_factor_that_is_not_in_0_to_1(shot, factor):
    q0 = _q0(shot)
    with pytest.raises(ValueError, match="not in 0 to 1"):
        with_flags(q0, (FlagResult("x", None, "", {}, {BS: factor}),))
    # The limits 0 and 1 are factors.
    q = with_flags(q0, (FlagResult("x", None, "", {}, {BS: 0.0, VLA: 1.0}),))
    assert q.values[BS].confidence == 0.0
    assert q.values[VLA].confidence == pytest.approx(q0.values[VLA].confidence)


# ---------------------------------------------------------------- each flag


def test_ball_not_found(shot):
    assoc = shot[0]
    one = {cam: imgs[:1] for cam, imgs in assoc.moving.items()}
    flags = _flags(shot, association=replace(assoc, moving=one))
    flag = _named(flags, "ball_not_found")
    assert flag is not None and flag.value == 1
    assert {k: flag.limits[k] for k in (BS, VLA, HLA, SR, SA)} == dict.fromkeys(
        (BS, VLA, HLA, SR, SA), "none"
    )
    assert flag.limits[CS] == "estimated" and flag.flag().keys == SHOT_KEYS
    q = with_flags(_q0(shot), flags)
    assert all(q.values[k].status == "none" for k in (BS, VLA, HLA, SR, SA))
    assert q.result == "failed"
    assert _named(_flags(shot), "ball_not_found") is None
    # Without an association: no image, the flag is set.
    assert _named(_flags(shot, association=None), "ball_not_found").value == 0


def test_one_camera_for_the_ball_and_for_the_club(shot):
    f = shot[2]
    radius = replace(f, method="radius", radius_camera="b")
    flags = _flags(shot, fit=radius)
    flag = _named(flags, "one_camera")
    assert flag is not None and flag.value == "b"
    # Owner decision of 12 December 2026 (section 10.3): BS, VLA and HLA estimated at best.
    assert flag.limits == dict.fromkeys((BS, VLA, HLA), "estimated")
    assert flag.factors == {BS: 0.8, VLA: 0.8}
    q = _q(shot, flags)
    assert all(q.values[k].status == "estimated" for k in (BS, VLA, HLA))
    assert q.values[BS].confidence == pytest.approx(0.8)
    club = ClubResult(
        club_speed_mps=40.0, club_speed_sigma_mps=0.4, method="ball_depth", camera="a"
    )
    flag = _named(_flags(shot, club=club), "one_camera")
    assert flag.limits == {CS: "estimated"} and flag.factors == {} and flag.value == "a"
    assert flag.flag().keys == (CS,)
    assert _named(_flags(shot), "one_camera") is None
    stereo_club = replace(club, method="stereo", camera=None)
    assert _named(_flags(shot, club=stereo_club), "one_camera") is None


@pytest.mark.parametrize("key", [BS, VLA, HLA])
def test_one_camera_makes_a_measured_ball_value_estimated(shot, key):
    # The second correction of pull request #227: before it, the flag limited only the HLA, and
    # a one-camera VLA (or BS) below its measured limit stayed "measured".
    f = shot[2]
    q0 = _q0(shot)
    assert q0.values[key].status == "measured"
    flag = _named(_flags(shot, fit=replace(f, method="radius", radius_camera="a")), "one_camera")
    assert flag is not None and flag.limits[key] == "estimated"
    q = with_flags(q0, (flag,))
    v, v0 = q.values[key], q0.values[key]
    assert v.status == "estimated"
    # The value and the uncertainty do not change.
    assert (v.value, v.uncertainty, v.method) == (v0.value, v0.uncertainty, v0.method)
    # The cause of the first quality step gives the same best status.
    q1 = quality(shot[1], replace(f, method="radius", radius_camera="a"), shot[3])
    assert q1.values[key].status == "estimated"
    assert any(c.name == "one_camera" and key in c.keys for c in q1.causes)


def test_no_camera_calibration(shot):
    pos = replace(shot[1], nominal_lens=True)
    flag = _named(_flags(shot, positions=pos), "no_camera_calibration")
    assert flag is not None and flag.value is None
    keys = (BS, VLA, HLA, CS)
    assert flag.limits == dict.fromkeys(keys, "estimated")
    assert flag.factors == dict.fromkeys(keys, 0.5)
    q = _q(shot, (flag,))
    assert all(q.values[k].status == "estimated" for k in (BS, VLA, HLA))
    assert _named(_flags(shot), "no_camera_calibration") is None


def test_few_ball_images_by_the_number_of_positions(shot):
    f = shot[2]
    two = replace(f, n_positions=2)
    flag = _named(_flags(shot, fit=two), "few_ball_images")
    assert flag is not None and flag.value == 2 and flag.limits == {}
    assert flag.factors == dict.fromkeys((BS, VLA, HLA, SR, SA), 0.9)
    q = _q(shot, (flag,))
    assert q.values[BS].status == "measured" and q.values[BS].confidence == pytest.approx(0.9)
    assert q.values[SR].confidence == pytest.approx(
        shot_value(SR, 3000.0, 300.0, "model").confidence * 0.9
    )
    three = replace(f, n_positions=3)
    assert _named(_flags(shot, fit=three), "few_ball_images") is None
    assert _named(_flags(shot), "few_ball_images") is None


# ---------------------------------------------------------------- the flash spacing (issue #415)


#: A club speed that is ``measured`` without a limit.
_CLUB = ClubResult(club_speed_mps=40.0, club_speed_sigma_mps=0.2, method="stereo")


def _radar_only(f):
    """The fit ``f`` with 2 positions, no other possible flash spacing, and a ball speed that
    contradicts the radar (section 8.4)."""
    checks = replace(
        f.checks,
        radar_ball_difference=1.34,
        radar_ball_z=22.9,
        radar_contradiction=True,
        spacing_alternatives=0,
        spacing_speed_min_mps=53.62,
        spacing_speed_max_mps=53.62,
        spacing_evidence=("radar",),
        spacing_ambiguous=True,
    )
    return replace(f, n_positions=2, checks=checks)


def _detection(cam, frame, boxes, confidence=0.9):
    clubs = tuple(ClubObservation(cam, frame, 0.0, 0.0, *b, confidence) for b in boxes)
    return FrameDetections(cam, frame, "ok", (), clubs, 0.0, "test", "0")


def test_club_overlap_from_the_projected_ball(shot):
    _, pos, f, _, flashes, cal, session = shot
    lenses = camera_lenses(cal, session)
    after = [fl for fl in flashes if fl.t_us > f.launch_us]
    assert after
    first = after[0]
    p = f.p_unit_m + f.v_unit_mps * (first.t_us - f.t0_us) * 1e-6
    model, pose = lenses["a"]
    x, y, r = ball_circles(model, pose, p[None, :])[0]
    # A box over the left half of the ball image of the first flash after the launch: covered.
    half = (x - 2 * r, y - 2 * r, x, y + 2 * r)
    n = club_overlap_flashes(f, flashes, [_detection("a", first.frame, [half])], lenses, S)
    assert n == 1
    # A box that covers less than 20 %: a band of 0.3 r at the edge (about 10 %), with the
    # margin of 2 px.
    edge = (x - 2 * r, y - 2 * r, x - 0.7 * r - 2.0, y + 2 * r)
    assert club_overlap_flashes(f, flashes, [_detection("a", first.frame, [edge])], lenses, S) == 0
    # A box far away, a box of low confidence, a box in another frame, no fit: no cover.
    far = (x + 10 * r, y, x + 12 * r, y + r)
    assert club_overlap_flashes(f, flashes, [_detection("a", first.frame, [far])], lenses, S) == 0
    low = [_detection("a", first.frame, [half], confidence=0.1)]
    assert club_overlap_flashes(f, flashes, low, lenses, S) == 0
    other = [_detection("a", first.frame + 1, [half])]
    assert club_overlap_flashes(f, flashes, other, lenses, S) == 0
    rejected = replace(f, status="rejected", reason="image_mismatch")
    hit = [_detection("a", first.frame, [half])]
    assert club_overlap_flashes(rejected, flashes, hit, lenses, S) == 0
    # A box that covers all the images of the shot in the two cameras: each flash counts once.
    big = [_detection(c, first.frame, [(-1e4, -1e4, 1e4, 1e4)]) for c in ("a", "b")]
    assert club_overlap_flashes(f, flashes, big, lenses, S) == len(after)
    flag = _named(_flags(shot, club_overlap=2), "club_overlap")
    assert flag is not None and flag.value == 2 and flag.limits == {}
    assert flag.factors == dict.fromkeys(SHOT_KEYS, 0.9)
    assert _named(_flags(shot), "club_overlap") is None
    assert pos.method == "stereo"


def test_saturated(shot):
    pos, f = shot[1], shot[2]

    def with_sat(sat):
        moving = tuple(
            replace(
                p,
                images={
                    c: replace(im, obs=replace(im.obs, saturated_fraction=sat))
                    for c, im in p.images.items()
                },
            )
            for p in pos.moving
        )
        return replace(pos, moving=moving)

    flag = _named(_flags(shot, positions=with_sat(0.3)), "saturated")
    assert flag is not None and flag.value == pytest.approx(0.3)
    assert flag.limits == {SR: "estimated", SA: "estimated"}
    assert flag.factors == dict.fromkeys((BS, VLA, HLA), 0.9)
    assert _named(_flags(shot, positions=with_sat(0.1)), "saturated") is None
    assert _named(_flags(shot), "saturated") is None
    # Only the positions that the fit used count: a removed position does not.
    first = pos.moving[0]
    one = replace(
        pos,
        moving=(
            replace(
                first,
                images={
                    c: replace(im, obs=replace(im.obs, saturated_fraction=0.5))
                    for c, im in first.images.items()
                },
            ),
            *pos.moving[1:],
        ),
    )
    assert _named(_flags(shot, positions=one), "saturated") is not None
    assert (
        _named(_flags(shot, positions=one, fit=replace(f, removed=(first.flash,))), "saturated")
        is None
    )


def _pattern(flashes_used: int | None = 6) -> SpinResult:
    """A measured spin of a marked ball (method ``pattern``) with small uncertainties."""
    return SpinResult(
        spin_rate_rpm=5000.0,
        spin_rate_sigma_rpm=40.0,
        spin_axis_deg=3.0,
        spin_axis_sigma_deg=0.5,
        method="pattern",
        flashes_used=flashes_used,
    )


def _saturated_positions(pos, sat=0.3):
    moving = tuple(
        replace(
            p,
            images={
                c: replace(im, obs=replace(im.obs, saturated_fraction=sat))
                for c, im in p.images.items()
            },
        )
        for p in pos.moving
    )
    return replace(pos, moving=moving)


def test_saturated_does_not_limit_a_measured_spin(shot):
    """Issue #307: with a measured spin (method ``pattern``) the flag ``saturated`` keeps its
    factor 0.9 for BS, VLA and HLA, but it does not limit the spin rate and the spin axis: its
    keys in the file are BS, VLA and HLA. With the spin of the spin model it is as before."""
    assoc, pos, f, angles = shot[:4]
    sat = _saturated_positions(pos)
    measured = _pattern()
    flags = _flags(shot, positions=sat, spin=measured)
    flag = _named(flags, "saturated")
    assert flag is not None and flag.value == pytest.approx(0.3)
    assert flag.limits == {}
    assert flag.factors == dict.fromkeys((BS, VLA, HLA), 0.9)
    assert flag.flag().keys == (BS, VLA, HLA)
    assert _named(flags, "spin_few_flashes") is None
    q = with_flags(with_spin(quality(sat, f, angles), measured), flags)
    assert q.values[SR].status == "measured" and q.values[SA].status == "measured"
    assert q.values[SR].method == "pattern"
    plain = with_flags(with_spin(quality(sat, f, angles), measured), ())
    for k in (BS, VLA, HLA):
        assert q.values[k].confidence == pytest.approx(0.9 * plain.values[k].confidence)
    # The spin model (and no spin): the flag limits the spin rate and the spin axis.
    model = SpinResult(spin_rate_rpm=3000.0, spin_rate_sigma_rpm=300.0, method="model")
    for spin in (model, None):
        flag = _named(_flags(shot, positions=sat, spin=spin), "saturated")
        assert flag is not None and flag.limits == {SR: "estimated", SA: "estimated"}
        assert flag.flag().keys == (BS, VLA, HLA, SR, SA)
    q = with_flags(_q0(shot, pos=sat), _flags(shot, positions=sat, spin=model))
    assert q.values[SR].status == "estimated" and q.values[SR].method == "model"


def test_spin_few_flashes(shot):
    """Issue #307: a measured spin from the images of fewer than ``spin_flashes_min`` (3)
    flashes is ``estimated`` at best; 3 flashes or more give no flag; the spin model and no
    spin give no flag. The value is the number of flashes."""
    assoc, pos, f, angles = shot[:4]
    assert S.spin_flashes_min == 3
    two = _pattern(2)
    flag = _named(_flags(shot, spin=two), "spin_few_flashes")
    assert flag is not None and flag.value == 2
    assert flag.limits == {SR: "estimated", SA: "estimated"} and flag.factors == {}
    assert flag.flag().keys == (SR, SA)
    assert "2 flashes" in flag.text
    q = with_flags(with_spin(quality(pos, f, angles), two), (flag,))
    assert q.values[SR].status == "estimated" and q.values[SA].status == "estimated"
    assert q.values[BS].status == "measured"
    # 3 flashes: no flag; the spin stays "measured".
    assert _named(_flags(shot, spin=_pattern(3)), "spin_few_flashes") is None
    q = with_flags(with_spin(quality(pos, f, angles), _pattern(3)), _flags(shot))
    assert q.values[SR].status == "measured" and q.values[SA].status == "measured"
    # The number of flashes is not known: the flag applies.
    flag = _named(_flags(shot, spin=_pattern(None)), "spin_few_flashes")
    assert flag is not None and flag.value is None
    # The threshold is a setting.
    four = replace(S, spin_flashes_min=4)
    assert _named(_flags(shot, spin=_pattern(3), settings=four), "spin_few_flashes") is not None
    # The spin model and no spin: no flag.
    model = SpinResult(spin_rate_rpm=3000.0, spin_rate_sigma_rpm=300.0, method="model")
    assert _named(_flags(shot, spin=model), "spin_few_flashes") is None
    assert _named(_flags(shot), "spin_few_flashes") is None
    assert FLAG_NAMES[-1] == "spin_few_flashes"


def test_fit_rejected(shot):
    f = shot[2]
    rejected = replace(f, status="rejected", reason="image_mismatch", chi2_per_dof=12.5)
    flags = _flags(shot, fit=rejected)
    flag = _named(flags, "fit_rejected")
    assert flag is not None and flag.value == pytest.approx(12.5)
    assert flag.limits == dict.fromkeys((BS, VLA, HLA, SR, SA), "none")
    q = _q(shot, flags, f=rejected)
    assert all(q.values[k].status == "none" for k in (BS, VLA, HLA, SR, SA))
    speed = replace(f, status="rejected", reason="speed", chi2_per_dof=None)
    assert _named(_flags(shot, fit=speed), "fit_rejected").value is None
    none = replace(f, status="none", reason="no_path")
    assert _named(_flags(shot, fit=none), "fit_rejected") is None
    assert _named(_flags(shot), "fit_rejected") is None


def test_no_session_calibration(shot):
    flags = _flags(shot, session_calibration=None)
    flag = _named(flags, "no_session_calibration")
    assert flag is not None and flag.value is None
    assert flag.limits == {VLA: "estimated", HLA: "none", SA: "estimated"}
    assert flag.factors == dict.fromkeys((VLA, HLA, SA), 0.5)
    # A known aim of the nominal orientation gives the HLA "estimated".
    s = replace(S, nominal_aim_sigma_deg=2.0)
    flag = _named(_flags(shot, session_calibration=None, settings=s), "no_session_calibration")
    assert flag.limits[HLA] == "estimated"
    # Without a session calibration the flags of the session calibration are not set.
    names = {f.name for f in flags}
    assert not names & {"movement_not_known", "level_not_confirmed", "calibration_scale_warning"}
    q = _q(shot, flags)
    assert q.values[VLA].status == "estimated" and q.values[HLA].status == "none"
    assert q.values[VLA].confidence == pytest.approx(0.5)
    assert _named(_flags(shot), "no_session_calibration") is None


def test_unit_moved_and_movement_not_known(shot):
    moved = _flags(shot, movement=MovementStatus("moved"))
    flag = _named(moved, "unit_moved")
    assert flag is not None and flag.value is None
    assert flag.limits == dict.fromkeys((VLA, HLA, SA), "estimated")
    assert flag.factors == dict.fromkeys((VLA, HLA, SA), 0.5)
    assert _named(moved, "movement_not_known") is None
    for value in ("not_known", "not_run"):
        flags = _flags(shot, movement=MovementStatus(value))
        flag = _named(flags, "movement_not_known")
        assert flag is not None and flag.value == value and flag.limits == {}
        assert flag.factors == dict.fromkeys((VLA, HLA, SA), 0.95)
        assert _named(flags, "unit_moved") is None
        # Without a session calibration the movement is not relative to one: no flag.
        none = _flags(shot, movement=MovementStatus(value), session_calibration=None)
        assert _named(none, "movement_not_known") is None
    # An input that is not a MovementStatus: not known.
    assert _named(_flags(shot, movement=None), "movement_not_known").value is None
    assert _named(_flags(shot), "unit_moved") is None
    assert _named(_flags(shot), "movement_not_known") is None


def test_calibration_scale_warning(shot):
    session = shot[6]
    for reasons, first in (
        (("scale_corrected",), "scale_corrected"),
        (("other", "scale_check_weak", "fixture_not_measured"), "scale_check_weak"),
        (("fixture_not_measured",), "fixture_not_measured"),
    ):
        flag = _named(
            _flags(shot, session_calibration=replace(session, reasons=reasons)),
            "calibration_scale_warning",
        )
        assert flag is not None and flag.value == first
        assert flag.limits == {BS: "estimated", CS: "estimated"}
        assert flag.factors == {BS: 0.7, CS: 0.7}
    other = replace(session, reasons=("aim_weak",))
    assert _named(_flags(shot, session_calibration=other), "calibration_scale_warning") is None
    assert _named(_flags(shot), "calibration_scale_warning") is None


def test_radar_disagrees_for_the_ball_and_for_the_club(shot):
    f = shot[2]
    checks = replace(f.checks, radar_contradiction=True, radar_ball_difference=-0.2)
    flag = _named(_flags(shot, fit=replace(f, checks=checks)), "radar_disagrees")
    assert flag is not None and flag.value == pytest.approx(-0.2)
    assert flag.limits == {BS: "estimated"} and flag.factors == {BS: 0.7}
    club = ClubResult(club_speed_mps=40.0, club_speed_sigma_mps=0.4, method="stereo")
    far = RadarValues(club_speed_mps=30.0, club_speed_sigma_mps=0.5)
    flag = _named(_flags(shot, club=club, radar=far), "radar_disagrees")
    assert flag.limits == {CS: "estimated"} and flag.value == pytest.approx(1.0 / 3.0)
    both = _named(
        _flags(shot, fit=replace(f, checks=checks), club=club, radar=far), "radar_disagrees"
    )
    assert both.flag().keys == (BS, CS) and both.value == pytest.approx(1.0 / 3.0)
    near = RadarValues(club_speed_mps=39.0, club_speed_sigma_mps=0.5)
    assert _named(_flags(shot, club=club, radar=near), "radar_disagrees") is None
    assert _named(_flags(shot), "radar_disagrees") is None


def test_level_not_confirmed(shot):
    session = shot[6]
    for level in ("mat", None):
        flag = _named(
            _flags(shot, session_calibration=replace(session, level_reference=level)),
            "level_not_confirmed",
        )
        assert flag is not None and flag.value == level and flag.limits == {}
        assert flag.factors == dict.fromkeys((VLA, HLA, SA), 0.95)
    assert _named(_flags(shot), "level_not_confirmed") is None


def test_the_flags_of_the_checks_of_the_fit(shot):
    f = shot[2]
    cases = {
        "mic_disagrees": (
            FitChecks(mic_contradiction=True, mic_launch_z=-5.5),
            -5.5,
            {BS: "estimated"},
            {BS: 0.5},
        ),
    }
    for name, (checks, value, limits, factors) in cases.items():
        flags = _flags(shot, fit=replace(f, checks=checks))
        flag = _named(flags, name)
        assert flag is not None and flag.value == value, name
        assert flag.limits == limits and flag.factors == factors, name
        assert [x.name for x in flags] == [name]
        # The same checks on a rejected fit give no flag: the values are "none".
        rejected = replace(f, checks=checks, status="rejected", reason="image_mismatch")
        assert _named(_flags(shot, fit=rejected), name) is None
    for name in cases:
        assert _named(_flags(shot), name) is None


def test_calibration_scale_not_known(shot):
    f = shot[2]
    flag = _named(
        _flags(shot, fit=replace(f, scale_sigma_ratio=None)), "calibration_scale_not_known"
    )
    assert flag is not None and flag.limits == {BS: "estimated"} and flag.factors == {BS: 0.8}
    club = ClubResult(club_speed_mps=40.0, club_speed_sigma_mps=0.4, method="stereo")
    flag = _named(_flags(shot, club=club, club_scale_known=False), "calibration_scale_not_known")
    assert flag.limits == {CS: "estimated"}
    assert _named(_flags(shot, club=club), "calibration_scale_not_known") is None
    assert _named(_flags(shot), "calibration_scale_not_known") is None


def test_club_not_found_only_with_a_club_observation(shot):
    failed = ClubResult(
        method="none", reason="few_club_images", text="2 club images.", club_images={"a": 3, "b": 0}
    )
    flag = _named(_flags(shot, club=failed), "club_not_found")
    assert flag is not None and flag.value == "few_club_images" and flag.text == "2 club images."
    assert flag.limits == {CS: "none"} and flag.factors == {}
    no_club = replace(failed, club_images={"a": 0, "b": 0})
    assert _named(_flags(shot, club=no_club), "club_not_found") is None
    ok = ClubResult(club_speed_mps=40.0, club_speed_sigma_mps=0.4, method="stereo")
    assert _named(_flags(shot, club=ok), "club_not_found") is None


def test_the_flags_come_in_the_sequence_of_the_table_and_each_is_examined(shot):
    f = shot[2]
    checks = FitChecks(mic_contradiction=True)
    flags = _flags(
        shot,
        fit=replace(f, checks=checks, n_positions=2, method="radius", radius_camera="a"),
        positions=replace(shot[1], nominal_lens=True),
        session_calibration=replace(shot[6], level_reference="mat", reasons=("scale_corrected",)),
        movement=MovementStatus("not_known"),
        club_overlap=1,
    )
    names = [x.name for x in flags]
    assert names == [n for n in FLAG_NAMES if n in names]
    assert len(names) == 8
    q = _q(shot, flags)
    assert set(names) <= set(q.examined)
    for flag in q.flags:
        assert flag.keys and set(flag.keys) <= set(SHOT_KEYS) and flag.text
    # Each value is "estimated" at best, and its confidence is the product of the factors.
    few, overlap, lens = 0.9, 0.9, 0.5
    want = {
        BS: 0.8 * lens * few * overlap * 0.7 * 0.5,  # one_camera, the scale, the microphone
        VLA: 0.8 * lens * few * overlap * 0.95 * 0.95,  # the movement and the level
        HLA: lens * few * overlap * 0.95 * 0.95,
    }
    for k, confidence in want.items():
        v = q.values[k]
        assert v.status == "estimated", k
        assert v.confidence == pytest.approx(confidence), k


def test_with_club_and_the_flags_agree(shot):
    # The causes of with_club (task V6-T2) and the flags give the same status for the club speed.
    q = _q0(shot)
    club = ClubResult(
        club_speed_mps=40.0, club_speed_sigma_mps=0.4, method="ball_depth", camera="a"
    )
    q2 = with_club(q, club, nominal_lens=False, scale_known=True, settings=S)
    flags = _flags(shot, club=club)
    q3 = with_flags(q2, flags)
    assert q2.values[CS].status == q3.values[CS].status == "estimated"


# ---------------------------------------------------------------- the pipeline


@pytest.fixture(scope="module")
def small(tmp_path_factory: pytest.TempPathFactory):
    """(input, result) of one shot of a small synthetic session (320 x 200)."""
    root = tmp_path_factory.mktemp("flags-small")
    session = write_session(
        full_swing_session(seed=21, shots=1, scale=0.25, distance_m=0.6, name="flags"), root
    )
    data = read_session(session.folder)
    ref = data.records[0]
    inp = record_input(data, ref.path, read_shot(ref.path), SyntheticCalibrationProvider())
    return inp, analyse_record(inp)


def test_the_pipeline_writes_the_flags_and_the_confidence(small):
    _, res = small
    q = res.quality
    assert q.examined == (*FLAG_NAMES, "ball_bounced", "ball_images_disagree")
    names = [f.name for f in q.flags]
    # The synthetic calibration: a session calibration on the mat, the movement check not run.
    assert "movement_not_known" in names and "level_not_confirmed" in names
    for k, v in q.values.items():
        if v.status == "none":
            assert v.confidence is None
            continue
        factor = 1.0
        for f in q.flags:
            if k in f.keys and f.name in ("movement_not_known", "level_not_confirmed"):
                factor *= 0.95
        assert 0.0 < v.confidence <= factor + 1e-12, k


def test_a_microphone_time_that_is_possibly_late_is_not_evidence(small, monkeypatch):
    # Open item 8 (vision-design.md section 14): mic_blank_us before mic_us.
    inp, _ = small
    seen: dict[str, list] = {"fit": [], "checks": [], "club": []}
    real_fit, real_checks, real_club = pipeline.fit_flight, pipeline.with_checks, pipeline.club

    def fit_spy(*args, **kwargs):
        seen["fit"].append(kwargs["impact_us"])
        return real_fit(*args, **kwargs)

    def checks_spy(fit, mic_us, *args):
        seen["checks"].append(mic_us)
        return real_checks(fit, mic_us, *args)

    def club_spy(*args, **kwargs):
        seen["club"].append(kwargs.get("mic_impact_us"))
        return real_club(*args, **kwargs)

    monkeypatch.setattr(pipeline, "fit_flight", fit_spy)
    monkeypatch.setattr(pipeline, "with_checks", checks_spy)
    monkeypatch.setattr(pipeline, "club", club_spy)
    rec = dict(inp.record.controller_record or {})
    mic = 1_000_000.0
    # The setting ``mic_hint`` off (the default): only the club step gets the time.
    record = replace(inp.record, controller_record={**rec, "mic_us": mic, "mic_blank_us": None})
    analyse_record(replace(inp, record=record, sound_delay_us=2915.0))
    assert seen == {"fit": [None], "checks": [None], "club": [mic - 2915.0]}
    hint = replace(inp.settings, mic_hint=True)
    for blank, late in ((mic - 500.0, True), (mic + 500.0, False), (None, False)):
        record = replace(
            inp.record, controller_record={**rec, "mic_us": mic, "mic_blank_us": blank}
        )
        assert pipeline.mic_possibly_late(record) is late
        analyse_record(replace(inp, record=record, sound_delay_us=2915.0, settings=hint))
        expected = None if late else mic - 2915.0
        assert seen["fit"][-1] == expected and seen["checks"][-1] == expected
        assert seen["club"][-1] == mic - 2915.0
    assert pipeline.mic_possibly_late(None) is False
    bad = replace(inp.record, controller_record={"mic_us": "x", "mic_blank_us": 1})
    assert pipeline.mic_possibly_late(bad) is False


# ---------------------------------------------------------------- the radar and two positions


def _radar(f, contradiction, *, n=2, **changes):
    checks = replace(
        f.checks, radar_contradiction=contradiction, radar_ball_difference=1.34, radar_ball_z=12.0
    )
    return replace(f, n_positions=n, checks=checks, **changes)


def _with_radar(shot, g):
    """The quality with the spin model, a club speed and the flags for the fit ``g``."""
    _, pos, _, angles, _, _, _ = shot
    spin = SpinResult(spin_rate_rpm=3000.0, spin_rate_sigma_rpm=300.0, method="model")
    club = ClubResult(club_speed_mps=40.0, club_speed_sigma_mps=0.1, method="stereo")
    q = with_spin(quality(pos, g, angles), spin)
    q = with_club(q, club, nominal_lens=False, scale_known=True, settings=S)
    flags = _flags(shot, fit=g, club=club, spin=spin)
    return with_flags(q, flags), flags


def test_a_ball_speed_from_two_positions_that_contradicts_the_radar_is_none(shot):
    """Issue #415: the radar tells that the time between the two images is wrong."""
    q, flags = _with_radar(shot, _radar(shot[2], True))
    cause = next(c for c in q.causes if c.name == RADAR_DISAGREES)
    assert cause.best == "none" and cause.text == _named(flags, RADAR_DISAGREES).text
    for key in (BS, SR, SA):
        assert q.values[key].status == "none" and q.values[key].value is None, key
    assert q.launch_status == "none" and q.values[CS].status == "estimated"
    # The places of the positions give the angles.
    assert q.values[VLA].status != "none" and q.values[HLA].status != "none"
    flag = _named(flags, RADAR_DISAGREES)
    assert flag.limits == {BS: "none", SR: "none", SA: "none", CS: "estimated"}
    assert flag.value == pytest.approx(1.34)


@pytest.mark.parametrize("contradiction", [None, False])
def test_a_radar_that_agrees_or_has_no_value_keeps_the_speed_of_two_positions(shot, contradiction):
    q, flags = _with_radar(shot, _radar(shot[2], contradiction))
    assert q.values[BS].status != "none" and q.values[SR].status != "none"
    assert _named(flags, RADAR_DISAGREES) is None


def test_a_radar_that_contradicts_three_positions_gives_an_estimated_speed(shot):
    q, flags = _with_radar(shot, _radar(shot[2], True, n=3))
    assert q.values[BS].status == "estimated" and q.values[SR].status != "none"
    assert _named(flags, RADAR_DISAGREES).limits == {BS: "estimated"}


def test_the_radar_does_not_remove_the_speed_after_a_bounce(shot):
    f = shot[2]
    g = _radar(f, True, model="bounce", bounce_us=f.launch_us + 2000.0)
    q, _ = _with_radar(shot, g)
    assert q.values[BS].status == "estimated"


def test_the_status_limits_and_the_confidence_of_the_uncertainty():
    lim = LIMITS[VLA]
    assert shot_value(VLA, 10.0, lim.measured, "stereo").status == "measured"
    v = shot_value(VLA, 10.0, (lim.measured + lim.estimated) / 2, "stereo")
    assert v.status == "estimated" and v.confidence == pytest.approx(0.75)
    v = shot_value(VLA, 10.0, lim.estimated, "stereo")
    assert v.status == "estimated" and v.confidence == pytest.approx(0.5)
    assert shot_value(VLA, 10.0, lim.estimated * 1.01, "stereo").status == "none"
    # The ball speed limits are relative: 0.5 % and 3 %.
    assert shot_value(BS, 60.0, 0.30, "stereo").status == "measured"
    assert shot_value(BS, 60.0, 0.31, "stereo").status == "estimated"
    assert shot_value(BS, 60.0, 1.81, "stereo").status == "none"
    for bad in (float("nan"), float("inf"), -1.0, None):
        assert shot_value(VLA, 10.0, bad, "stereo").status == "none"
    for bad in (float("nan"), float("inf"), None):
        assert shot_value(VLA, bad, 0.1, "stereo").status == "none"
    assert shot_value(HLA, -1.0, 0.1, "stereo").status == "measured"
    assert shot_value(VLA, 10.0, 0.1, "stereo", best="none").status == "none"
