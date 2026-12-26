"""Tests of the quality flags and the confidence (vision-design.md sections 8.8 and 10.1 to
10.4; task V4-T5, issue #87).

Each flag of section 10.1 (and each flag that task V4-T5 adds) is tested set and not set, with
its best status, its factor of the confidence, its keys and its ``value``. The shot is a perfect
shot of the synthetic rig (``associate_rig``: the truth circles with 0.25 px of noise, the
position step, the fit and the reference step); each test changes one input.

The test of the condition of issue #87 on the difficult sets is in
``test_analysis_quality_difficult.py``.
"""

from __future__ import annotations

import math
from dataclasses import asdict, replace

import associate_rig as rig
import numpy as np
import pytest
from test_analysis_position import _association

from flopshot.analysis import analyse_record, pipeline, record_input
from flopshot.analysis.calibration import MovementStatus
from flopshot.analysis.fit import fit
from flopshot.analysis.geometry import ball_circles
from flopshot.analysis.position import camera_lenses, position
from flopshot.analysis.quality import (
    FLAG_NAMES,
    LAUNCH_KEY,
    LIMITS,
    SPACING_CAUSE,
    FlagResult,
    ambiguity_reasons,
    club_overlap_flashes,
    count_independent,
    flags_of,
    quality,
    shot_value,
    with_club,
    with_flags,
    with_spin,
)
from flopshot.analysis.reference import reference
from flopshot.analysis.result import to_json
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    FLASH_SPACING_REASON,
    SHOT_KEYS,
    ClubObservation,
    ClubResult,
    FitChecks,
    FrameDetections,
    RadarValues,
    RivalCheck,
    SpinResult,
)
from flopshot.output.shotvalues import REFUSE_STATUS, ValueRules, decide_shot
from flopshot.storage.model import AppInfo
from flopshot.storage.reader import read_session, read_shot
from flopshot.storage.results import check_analysis_object
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import write_session
from flopshot.synth.sets import profiles

BS, VLA, HLA, CS, SR, SA = SHOT_KEYS
S = AnalysisSettings()
NOT_MOVED = MovementStatus("not_moved")


@pytest.fixture(scope="module")
def shot():
    """(association, positions, fit, angles, flashes, cal, session) of one perfect shot: the
    study profile at 0.7 m, 60 m/s, VLA 12 degrees, HLA 3 degrees."""
    prof = profiles.PROFILES["study"]
    t, flashes, cal, session = rig.truth(
        rig.Shot("study", 0.7, 60.0, 12.0, 3.0, 700.0, prof.before)
    )
    assoc = _association(t, cal, rng=np.random.default_rng(1), noise=0.25)
    assoc = replace(assoc, flashes=flashes)
    pos = position(assoc, cal, session)
    pos = replace(pos, at_rest=replace(pos.at_rest, flashes_at_rest=prof.before))
    f = fit(
        pos,
        session.R_unit_fixture[:, 2],
        R_unit_fixture=session.R_unit_fixture,
        flashes=flashes,
        scale_sigma_ratio=0.0,
    )
    assert f.ok and f.method == "stereo" and f.n_positions >= 3
    # A calibration whose level was set with the spirit level: no flag of the calibration.
    session = replace(session, level_reference="spirit_level_adjusted", reasons=())
    return assoc, pos, f, reference(f, session), flashes, cal, session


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
    q = quality(assoc, p, fit_, angles if fit_.ok else None)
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
    q1 = quality(shot[0], shot[1], replace(f, method="radius", radius_camera="a"), shot[3])
    assert q1.values[key].status == "estimated"
    assert any(c.name == "one_camera" and key in c.keys for c in q1.causes)


def test_a_one_camera_shot_below_the_measured_limits_has_no_measured_ball_value(shot):
    # A constructed one-camera shot: the association of the clean shot without the images of
    # camera B, then the real position and fit steps (the radius method). Its VLA uncertainty is
    # below the measured limit: before the second correction of pull request #227 the VLA was
    # "measured" (the fault of the benchmark of #235: study-7, 0.7 m, full-wedges, record 63).
    assoc, _, _, _, flashes, cal, session = shot
    one = replace(assoc, moving={"a": assoc.moving["a"], "b": ()}, pairs=())
    pos = position(one, cal, session)
    # A known scale uncertainty (0): thus no other rule limits the ball speed either.
    f = fit(
        pos,
        session.R_unit_fixture[:, 2],
        R_unit_fixture=session.R_unit_fixture,
        flashes=flashes,
        scale_sigma_ratio=0.0,
    )
    assert f.ok and f.method == "radius" and f.radius_camera == "a"
    angles = reference(f, session)
    q = quality(one, pos, f, angles)
    flags = _flags(shot, association=one, positions=pos, fit=f, angles=angles)
    q = with_flags(q, flags)
    names = {x.name for x in flags}
    assert "one_camera" in names
    for key in (BS, VLA, HLA):
        v = q.values[key]
        assert v.status == "estimated", (key, v)
    # The VLA is below its measured limit, and only one_camera limits it.
    vla = q.values[VLA]
    assert vla.uncertainty < LIMITS[VLA].bounds(vla.value)[0]
    assert [x.name for x in flags if VLA in x.limits] == ["one_camera"]
    assert q.result == "partial"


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


def test_few_ball_images_by_the_number_of_positions_and_by_ambiguous(shot):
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
    amb = replace(shot[0], ambiguous=True)
    flag = _named(_flags(shot, association=amb), "few_ball_images")
    assert flag is not None and flag.value == f.n_positions
    assert flag.limits == dict.fromkeys((BS, VLA, HLA), "estimated")
    flag = _named(_flags(shot, positions=replace(shot[1], ambiguous=True)), "few_ball_images")
    assert flag is not None
    assert _named(_flags(shot), "few_ball_images") is None


# ---------------------------------------------------------------- the flash spacing (issue #415)


def _spacing(f, ambiguous: bool | None = True):
    """The fit ``f`` with 2 positions and the examination of the other flash spacings (section
    8.4): the ball speeds of the case of issue #415 (34.4 m/s, numbered as 86.1 m/s)."""
    checks = replace(
        f.checks,
        spacing_alternatives=None if ambiguous is None else 3 * ambiguous,
        spacing_speed_min_mps=None if ambiguous is None else 34.42,
        spacing_speed_max_mps=None if ambiguous is None else 86.06,
        spacing_ambiguous=ambiguous,
    )
    return replace(f, n_positions=2, checks=checks)


#: A club speed that is ``measured`` without a limit.
_CLUB = ClubResult(club_speed_mps=40.0, club_speed_sigma_mps=0.2, method="stereo")


def test_an_ambiguous_flash_spacing_gives_no_ball_speed_and_no_launch_time(shot):
    assoc, pos, f, angles = shot[:4]
    clean = quality(assoc, pos, replace(f, n_positions=2), angles)
    q = quality(assoc, pos, _spacing(f), angles)
    cause, club = [c for c in q.causes if c.name == SPACING_CAUSE]
    assert cause.best == "none" and set(cause.keys) == {BS, LAUNCH_KEY, SR, SA}
    assert club.best == "estimated" and club.keys == (CS,)
    assert "34.4 m/s to 86.1 m/s" in cause.text and club.text == cause.text
    assert q.values[BS].status == "none" and q.values[BS].value is None
    assert q.launch_status == "none" and clean.launch_status == "measured"
    # The places of the positions give the direction: VLA and HLA keep their status.
    for k in (VLA, HLA):
        assert q.values[k] == clean.values[k] and q.values[k].status == "measured"
    assert q.result == "partial"


def test_few_ball_images_with_an_ambiguous_flash_spacing(shot):
    f = _spacing(shot[2])
    flag = _named(_flags(shot, fit=f), "few_ball_images")
    assert flag is not None and flag.value == 2
    assert flag.limits == dict.fromkeys((BS, SR, SA), "none")
    assert flag.factors == dict.fromkeys((BS, VLA, HLA, SR, SA), 0.9)
    assert "34.4 m/s to 86.1 m/s" in flag.text
    # The flag gives the same limit as the cause, also for a quality without the cause.
    q = _q(shot, (flag,))
    assert q.values[BS].status == q.values[SR].status == "none"
    assert q.values[VLA].status == q.values[HLA].status == "measured"
    assert q.values[VLA].confidence == pytest.approx(0.9)
    # With an ambiguous association the limit of VLA and HLA stays as before.
    amb = replace(shot[0], ambiguous=True, reasons=("no-line",))
    flag = _named(_flags(shot, fit=f, association=amb), "few_ball_images")
    assert flag.limits == {BS: "none", VLA: "estimated", HLA: "estimated", SR: "none", SA: "none"}
    assert "34.4 m/s to 86.1 m/s" in flag.text
    # The club speed only when the club step gave one: it keeps its value.
    flag = _named(_flags(shot, fit=f, club=_CLUB), "few_ball_images")
    assert flag.limits[CS] == "estimated" and CS in flag.flag().keys
    assert CS not in _named(_flags(shot, fit=f, club=ClubResult()), "few_ball_images").limits
    # Without the range of the speeds the text has no number.
    no_range = replace(f, checks=FitChecks(spacing_ambiguous=True))
    text = _named(_flags(shot, fit=no_range), "few_ball_images").text
    assert "None" not in text and not any(c.isdigit() for c in text)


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


def test_a_ball_speed_that_contradicts_the_radar_with_no_other_flash_spacing(shot):
    assoc, pos, f, angles = shot[:4]
    g = _radar_only(f)
    q = quality(assoc, pos, g, angles)
    assert {c.name for c in q.causes} >= {SPACING_CAUSE, "radar_disagrees"}
    flags = _flags(shot, fit=g)
    few, radar = _named(flags, "few_ball_images"), _named(flags, "radar_disagrees")
    assert few.limits[BS] == "none"
    assert "53.6 m/s" in few.text and "contradicts the radar" in few.text
    assert " to " not in few.text and "are possible" not in few.text
    assert next(c for c in q.causes if c.name == SPACING_CAUSE).text == few.text
    # The two flags apply: the lower limit decides, and the radar flag stays as information.
    assert radar.limits == {BS: "estimated"} and radar.value == pytest.approx(1.34)
    out = with_flags(q, flags)
    assert out.values[BS].status == "none" and out.values[BS].value is None
    assert out.values[BS].confidence is None and out.launch_status == "none"
    assert out.values[VLA].status == out.values[HLA].status == "measured"
    assert ambiguity_reasons(assoc, g) == (FLASH_SPACING_REASON,)


@pytest.mark.parametrize("ambiguous", [None, False])
def test_a_flash_spacing_that_is_not_ambiguous_changes_nothing(shot, ambiguous):
    assoc, pos, f, angles = shot[:4]
    two, examined = replace(f, n_positions=2), _spacing(f, ambiguous)
    spin = SpinResult(spin_rate_rpm=3000.0, spin_rate_sigma_rpm=300.0, method="model")
    for a in (assoc, replace(assoc, ambiguous=True, reasons=("rival",))):
        out = []
        for g in (two, examined):
            flags = _flags(shot, fit=g, association=a, club=_CLUB, spin=spin)
            q = with_spin(quality(a, pos, g, angles), spin)
            q = with_club(q, _CLUB, nominal_lens=False, scale_known=True, settings=S)
            out.append((flags, asdict(with_flags(q, flags)), ambiguity_reasons(a, g)))
        assert out[0] == out[1]
        assert out[0][2] == tuple(a.reasons)


def test_the_check_of_the_rivals_does_not_clear_an_ambiguous_flash_spacing(shot):
    # Issue #231: the values of the rivals agree, thus ``rival`` does not limit the values. The
    # rivals are the assignments of the associate step, not the other flash spacings.
    assoc, pos, f, angles = shot[:4]
    amb = replace(assoc, ambiguous=True, reasons=("rival",), rivals=(assoc,))
    agree = RivalCheck(1, 0, {BS: 0.0, VLA: 0.0, HLA: 0.0}, True)
    assert count_independent(amb, pos, agree)
    before = quality(amb, pos, replace(f, n_positions=2), angles, agree)
    assert before.values[BS].status == "measured"
    g = _spacing(f)
    q = quality(amb, pos, g, angles, agree)
    assert q.values[BS].status == "none" and q.launch_status == "none"
    assert q.values[VLA].status == q.values[HLA].status == "measured"
    flag = _named(_flags(shot, fit=g, association=amb, rival_check=agree), "few_ball_images")
    assert flag.limits[BS] == "none" and VLA not in flag.limits
    assert "34.4 m/s to 86.1 m/s" in flag.text


def test_no_spin_and_an_estimated_club_speed_with_an_ambiguous_flash_spacing(shot):
    assoc, pos, f, angles = shot[:4]
    q = quality(assoc, pos, _spacing(f), angles)
    for spin in (
        SpinResult(spin_rate_rpm=3000.0, spin_rate_sigma_rpm=300.0, method="model"),
        _pattern(),
    ):
        out = with_spin(q, spin)
        assert out.values[SR].status == out.values[SA].status == "none"
    clean = with_club(
        quality(assoc, pos, f, angles), _CLUB, nominal_lens=False, scale_known=True, settings=S
    )
    assert clean.values[CS].status == "measured"
    # The club speed keeps its value and its method (the club images give it).
    out = with_club(q, _CLUB, nominal_lens=False, scale_known=True, settings=S)
    flagged = with_flags(out, _flags(shot, fit=_spacing(f), club=_CLUB))
    for v in (out.values[CS], flagged.values[CS]):
        assert v.status == "estimated" and v.method == "stereo"
        assert v.value == clean.values[CS].value and v.uncertainty == clean.values[CS].uncertainty
    # A club step without a value stays ``none``.
    out = with_club(q, ClubResult(), nominal_lens=False, scale_known=True, settings=S)
    assert out.values[CS].status == "none"


def test_the_ambiguity_reasons_of_the_result(shot):
    assoc, _, f, *_ = shot
    amb = replace(assoc, ambiguous=True, reasons=("rival", "no-line"))
    g = _spacing(f)
    assert ambiguity_reasons(assoc, f) == ()
    assert ambiguity_reasons(amb, f) == ambiguity_reasons(amb, None) == ("rival", "no-line")
    assert ambiguity_reasons(assoc, g) == ambiguity_reasons(None, g) == (FLASH_SPACING_REASON,)
    assert ambiguity_reasons(amb, g) == ("rival", "no-line", FLASH_SPACING_REASON)
    twice = replace(amb, reasons=(FLASH_SPACING_REASON,))
    assert ambiguity_reasons(twice, g) == (FLASH_SPACING_REASON,)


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
    rejected = replace(f, status="rejected", reason="chi2")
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
    q = with_flags(with_spin(quality(assoc, sat, f, angles), measured), flags)
    assert q.values[SR].status == "measured" and q.values[SA].status == "measured"
    assert q.values[SR].method == "pattern"
    plain = with_flags(with_spin(quality(assoc, sat, f, angles), measured), ())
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
    q = with_flags(with_spin(quality(assoc, pos, f, angles), two), (flag,))
    assert q.values[SR].status == "estimated" and q.values[SA].status == "estimated"
    assert q.values[BS].status == "measured"
    # 3 flashes: no flag; the spin stays "measured".
    assert _named(_flags(shot, spin=_pattern(3)), "spin_few_flashes") is None
    q = with_flags(with_spin(quality(assoc, pos, f, angles), _pattern(3)), _flags(shot))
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
    rejected = replace(f, status="rejected", reason="chi2", chi2_per_dof=12.5)
    flags = _flags(shot, fit=rejected)
    flag = _named(flags, "fit_rejected")
    assert flag is not None and flag.value == pytest.approx(12.5)
    assert flag.limits == dict.fromkeys((BS, VLA, HLA, SR, SA), "none")
    q = _q(shot, flags, f=rejected)
    assert all(q.values[k].status == "none" for k in (BS, VLA, HLA, SR, SA))
    speed = replace(f, status="rejected", reason="speed", chi2_per_dof=None)
    assert _named(_flags(shot, fit=speed), "fit_rejected").value is None
    none = replace(f, status="none", reason="few_positions")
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
        "radius_contradiction": (
            FitChecks(radius_contradictions=2, rest_radius_contradiction=True),
            3,
            dict.fromkeys((BS, VLA, HLA), "estimated"),
            dict.fromkeys((BS, VLA, HLA), 0.5),
        ),
        "launch_outside_window": (
            FitChecks(launch_outside_window=True, launch_window_z=12.0),
            12.0,
            {BS: "estimated"},
            {BS: 0.5},
        ),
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
        rejected = replace(f, checks=checks, status="rejected", reason="chi2")
        assert _named(_flags(shot, fit=rejected), name) is None
    rest_only = replace(f, checks=FitChecks(rest_radius_contradiction=True))
    assert _named(_flags(shot, fit=rest_only), "radius_contradiction").value == 1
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
    checks = FitChecks(radius_contradictions=1, launch_outside_window=True, mic_contradiction=True)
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
    assert len(names) == 10
    q = _q(shot, flags)
    assert set(names) <= set(q.examined)
    for flag in q.flags:
        assert flag.keys and set(flag.keys) <= set(SHOT_KEYS) and flag.text
    # Each value keeps a confidence in 0 to 1 and its status is not better than "estimated".
    for k in (BS, VLA, HLA):
        v = q.values[k]
        assert v.status == "estimated" and 0.0 < v.confidence < 0.2, (k, v)
        assert math.isfinite(v.confidence)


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
    assert q.examined == FLAG_NAMES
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


def test_the_pipeline_sends_no_shot_with_an_ambiguous_flash_spacing(small, monkeypatch):
    # Issue #415: the real sequence of the pipeline (quality, spin model, club, flags). Only the
    # examination of the fit is replaced.
    inp, before = small
    assert before.quality.values[BS].status != "none" and before.quality.values[SR].status != "none"
    real_fit = pipeline.fit
    monkeypatch.setattr(pipeline, "fit", lambda *a, **kw: _spacing(real_fit(*a, **kw)))
    res = analyse_record(inp)
    q = res.quality
    assert {k for k in SHOT_KEYS if q.values[k].status != "none"} == {VLA, HLA}
    assert q.values[VLA].status == before.quality.values[VLA].status
    assert res.spin is None or res.spin.spin_rate_rpm is None  # the model did not run
    assert res.club.impact_us is None

    def decide(result):
        obj = to_json(
            result,
            run=1,
            origin="live",
            record_number=1,
            session_id="test",
            created_utc="2026-12-24T12:00:00.000Z",
            app=AppInfo("0.1.0", None),
        )
        assert check_analysis_object(obj) == []
        # ``spin_if_none`` "zero": only the ball speed can refuse this shot.
        return obj, decide_shot(obj, ValueRules(allow_estimated=True, spin_if_none="zero"))

    assert decide(before)[1].result is not None
    obj, decision = decide(res)
    assert decision.result is None and decision.refusal == REFUSE_STATUS
    assert decision.key == BS and decision.status == "none"
    assert obj["times"]["launch_us"] is None


def test_a_microphone_time_that_is_possibly_late_is_not_evidence(small, monkeypatch):
    # Open item 8 (vision-design.md section 14): mic_blank_us before mic_us.
    inp, _ = small
    seen: dict[str, list] = {"associate": [], "fit": [], "club": []}
    real_associate, real_fit, real_club = pipeline.associate, pipeline.fit, pipeline.club

    def associate(*args, **kwargs):
        seen["associate"].append(kwargs.get("impact_us"))
        return real_associate(*args, **kwargs)

    def fit_spy(*args, **kwargs):
        seen["fit"].append(kwargs.get("mic_impact_us"))
        return real_fit(*args, **kwargs)

    def club_spy(*args, **kwargs):
        seen["club"].append(kwargs.get("mic_impact_us"))
        return real_club(*args, **kwargs)

    monkeypatch.setattr(pipeline, "associate", associate)
    monkeypatch.setattr(pipeline, "fit", fit_spy)
    monkeypatch.setattr(pipeline, "club", club_spy)
    rec = dict(inp.record.controller_record or {})
    mic = 1_000_000.0
    # The setting ``mic_hint`` off (the default): only the club step gets the time.
    record = replace(inp.record, controller_record={**rec, "mic_us": mic, "mic_blank_us": None})
    analyse_record(replace(inp, record=record, sound_delay_us=2915.0))
    assert seen["associate"] == [None] and set(seen["fit"]) == {None}
    assert seen["club"] == [mic - 2915.0]
    hint = replace(inp.settings, mic_hint=True)
    for blank, late in ((mic - 500.0, True), (mic + 500.0, False), (None, False)):
        record = replace(
            inp.record, controller_record={**rec, "mic_us": mic, "mic_blank_us": blank}
        )
        assert pipeline.mic_possibly_late(record) is late
        first_fit = len(seen["fit"])
        analyse_record(replace(inp, record=record, sound_delay_us=2915.0, settings=hint))
        expected = None if late else mic - 2915.0
        assert seen["associate"][-1] == expected
        # The first fit of a record is the fit of the selected assignment. The fits of the
        # rival assignments (issue #231) come after it and get no microphone time.
        assert seen["fit"][first_fit] == expected
        assert seen["club"][-1] == mic - 2915.0
    assert pipeline.mic_possibly_late(None) is False
    bad = replace(inp.record, controller_record={"mic_us": "x", "mic_blank_us": 1})
    assert pipeline.mic_possibly_late(bad) is False
