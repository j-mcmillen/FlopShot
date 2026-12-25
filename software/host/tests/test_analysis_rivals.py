"""The check of the rival assignments of the flash numbers (issue #231, vision-design.md
section 8.8): ``quality.rival_check``, ``quality.count_independent`` and their effect on the
status of BS, VLA and HLA and on the flag ``few_ball_images``.

The shot: a perfect study shot at 0.5 m (the truth circles with 0.25 px of noise, the rig of
``tests/associate_rig.py``). A rival is the same images with other flash numbers: shifted by
one flash (one more flash at rest), or with a spacing error (the flash numbers 2, 4, 6, ...).
"""

from __future__ import annotations

import math
from dataclasses import replace

import associate_rig as rig
import numpy as np
import pytest
from test_analysis_position import _association

from flopshot.analysis.associate import associate
from flopshot.analysis.fit import fit
from flopshot.analysis.pipeline import rival_positions
from flopshot.analysis.position import position
from flopshot.analysis.quality import (
    LAUNCH_KEY,
    count_independent,
    flags_of,
    quality,
    rival_check,
    with_flags,
)
from flopshot.analysis.reference import reference
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import SHOT_KEYS, RivalCheck, StereoPair

BS, VLA, HLA, CS, SR, SA = SHOT_KEYS
S = AnalysisSettings()


def _renumber(assoc, flashes, mapping):
    """``assoc`` with the flash numbers of the moving images changed by ``mapping`` (old flash
    to new flash; an image whose flash is not in ``mapping`` is left out)."""
    times = {f.flash: f.t_us for f in flashes}
    moving = {}
    for cam, imgs in assoc.moving.items():
        moving[cam] = tuple(
            replace(m, flash=mapping[m.flash], t_us=times[mapping[m.flash]])
            for m in imgs
            if m.flash in mapping
        )
    by = {cam: {m.flash: m for m in moving[cam]} for cam in moving}
    pairs = tuple(
        StereoPair(0, j, times[j], by["a"][j], by["b"][j], 0.0)
        for j in sorted(by["a"].keys() & by["b"].keys())
    )
    return replace(assoc, moving=moving, pairs=pairs, ambiguous=True, reasons=("rival",))


@pytest.fixture(scope="module")
def study():
    """(association, flashes, cal, session, flash numbers of the moving images) of a perfect
    study shot at 0.5 m, 45 m/s, VLA 14 degrees, HLA -2 degrees."""
    t, flashes, cal, session = rig.truth(rig.Shot("study", 0.5, 45.0, 14.0, -2.0, 700.0, 2))
    assoc = _association(t, cal, rng=np.random.default_rng(7), noise=0.25)
    assoc = replace(assoc, flashes=flashes)
    session = replace(session, level_reference="spirit_level_adjusted", reasons=())
    numbers = sorted({m.flash for m in assoc.moving["a"]} & {m.flash for m in assoc.moving["b"]})
    assert len(numbers) >= 5
    return assoc, flashes, cal, session, numbers


def _values(assoc, cal, session):
    pos = position(assoc, cal, session)
    # The true count of the flashes at rest (2), for the launch window of the fit.
    pos = replace(pos, at_rest=replace(pos.at_rest, flashes_at_rest=2))
    f = fit(
        pos,
        session.R_unit_fixture[:, 2],
        R_unit_fixture=session.R_unit_fixture,
        flashes=assoc.flashes,
        scale_sigma_ratio=0.0,
    )
    return pos, f, reference(f, session)


def _selected_and_shift(study, shift=1):
    """The selected association (the images without the last flash, as when the last image is
    outside the frame) and the rival with the flash numbers shifted by ``shift``."""
    assoc, flashes, cal, session, numbers = study
    kept = numbers[:-shift]
    selected = _renumber(assoc, flashes, {n: n for n in kept})
    rival = _renumber(assoc, flashes, {n: n + shift for n in kept})
    return selected, rival


# ---------------------------------------------------------------- rival_check


def test_a_shift_of_the_flash_numbers_gives_the_same_values(study):
    # A shift of all flash numbers changes the time of each position by one period: the path in
    # space and its time scale stay, thus the values at the launch point are the same.
    _, _, cal, session, _ = study
    selected, rival = _selected_and_shift(study)
    _, f, angles = _values(selected, cal, session)
    _, rf, ra = _values(rival, cal, session)
    assert f.ok and rf.ok
    check = rival_check(f, angles, [(rf, ra)], S)
    assert check.rivals == 1 and check.rejected == 0 and check.agree
    assert check.differences[BS] < 1e-6 * f.ball_speed_mps
    assert check.differences[VLA] < 1e-6 and check.differences[HLA] < 1e-6
    # The launch time is one period later: the count of flashes at rest is not the same.
    period = selected.flashes[1].t_us - selected.flashes[0].t_us
    assert rf.launch_us - f.launch_us == pytest.approx(period, abs=1.0)


def test_a_spacing_error_gives_other_values(study):
    # The same images numbered 2, 4, 6, ...: the speed is half. The rival does not agree.
    assoc, flashes, cal, session, numbers = study
    first = numbers[0]
    mapping = {n: first + 2 * (n - first) for n in numbers if first + 2 * (n - first) < 8}
    rival = _renumber(assoc, flashes, mapping)
    selected = _renumber(assoc, flashes, {n: n for n in mapping})
    _, f, angles = _values(selected, cal, session)
    _, rf, ra = _values(rival, cal, session)
    check = rival_check(f, angles, [(rf, ra)], S)
    assert not check.agree
    assert check.differences[BS] == pytest.approx(0.5 * f.ball_speed_mps, rel=0.02)


def test_one_image_more_or_less_on_the_same_path(study):
    # A rival with one image less (the last one), the same flash numbers: the same path from
    # fewer positions. Its values differ by the noise of one position. Measured on this shot
    # (0.25 px of noise): BS 0.004 %, VLA 0.017 degrees, HLA 0.094 degrees. The HLA difference
    # is more than 0.05 degrees: the rule does not accept it (the value depends on the images
    # that the assignment uses).
    assoc, flashes, cal, session, numbers = study
    selected = _renumber(assoc, flashes, {n: n for n in numbers})
    less = _renumber(assoc, flashes, {n: n for n in numbers[:-1]})
    _, f, angles = _values(selected, cal, session)
    _, lf, la = _values(less, cal, session)
    check = rival_check(f, angles, [(lf, la)], S)
    assert check.differences[BS] < 0.001 * f.ball_speed_mps
    assert check.differences[VLA] < 0.05 < check.differences[HLA] < 0.15
    assert not check.agree
    # The other way (the selected fit has one image less): the same differences.
    back = rival_check(lf, la, [(f, angles)], S)
    assert back.differences[HLA] == pytest.approx(check.differences[HLA])
    assert not back.agree


@pytest.mark.parametrize(
    ("key", "inside"),
    [(BS, True), (BS, False), (VLA, True), (VLA, False), (HLA, True), (HLA, False)],
)
def test_the_limit_of_the_agreement(study, key, inside):
    # The limit is ``rival_agreement_part`` of the measured limit of section 10.2: 0.1 % for
    # BS, 0.05 degrees for VLA and HLA.
    _, _, cal, session, _ = study
    selected, _ = _selected_and_shift(study)
    _, f, angles = _values(selected, cal, session)
    limit = S.rival_agreement_part * (0.005 * f.ball_speed_mps if key == BS else 0.25)
    d = limit * (0.999 if inside else 1.001)
    if key == BS:
        rf, ra = replace(f, ball_speed_mps=f.ball_speed_mps + d), angles
    elif key == VLA:
        rf, ra = f, replace(angles, vla_deg=angles.vla_deg - d)
    else:
        rf, ra = f, replace(angles, hla_deg=angles.hla_deg + d)
    check = rival_check(f, angles, [(rf, ra)], S)
    assert check.agree is inside
    assert check.differences[key] == pytest.approx(d)


def test_a_rival_whose_fit_is_rejected_is_not_a_possible_assignment(study):
    _, _, cal, session, _ = study
    selected, rival = _selected_and_shift(study)
    _, f, angles = _values(selected, cal, session)
    _, rf, ra = _values(rival, cal, session)
    bad = replace(rf, ball_speed_mps=0.5 * rf.ball_speed_mps, status="rejected", reason="chi2")
    check = rival_check(f, angles, [(rf, ra), (bad, None)], S)
    assert check.rivals == 2 and check.rejected == 1 and check.agree
    # All rivals rejected: only the selected assignment is possible.
    check = rival_check(f, angles, [(bad, None)], S)
    assert check.rejected == 1 and check.agree and check.differences[BS] == 0.0


def test_a_rival_without_a_velocity_does_not_agree(study):
    # A rival with one image in each camera has no velocity (status "none", few_positions): its
    # values are not known. It is not rejected, and the values do not agree (measured on the
    # kept sessions: full-wedges, study, 0.5 m, record 39 has 36 such rivals).
    assoc, flashes, cal, session, numbers = study
    selected, _ = _selected_and_shift(study)
    _, f, angles = _values(selected, cal, session)
    one = _renumber(assoc, flashes, {numbers[0]: numbers[0] + 1})
    _, of, oa = _values(one, cal, session)
    assert of.status == "none" and of.reason == "few_positions"
    check = rival_check(f, angles, [(of, oa)], S)
    assert check.rejected == 0 and not check.agree


def test_a_rival_without_a_ball_at_rest_is_compared_at_the_same_point(study):
    # Review of #235, F2. A rival without a ball at rest: its fit gives the values at its first
    # position, not at the launch point. The VLA then differs by the turn by gravity between
    # the two points (0.0085 degrees on this shot at 45 m/s). ``rival_positions`` gives the
    # rival the selected ball at rest: the values are at the same point, and a shift gives the
    # same values again.
    _, _, cal, session, _ = study
    selected, rival = _selected_and_shift(study)
    pos, f, angles = _values(selected, cal, session)
    alone = replace(position(rival, cal, session), at_rest=None)

    def values(p):
        rf = fit(
            p,
            session.R_unit_fixture[:, 2],
            R_unit_fixture=session.R_unit_fixture,
            flashes=rival.flashes,
            scale_sigma_ratio=0.0,
        )
        return rf, reference(rf, session)

    rf, ra = values(alone)
    assert rf.ok and rf.launch_us is None
    turn = rival_check(f, angles, [(rf, ra)], S)
    assert turn.differences[VLA] > 0.005 and turn.differences[HLA] < 1e-6
    rf, ra = values(rival_positions(alone, pos))
    same = rival_check(f, angles, [(rf, ra)], S)
    assert same.agree
    assert same.differences[BS] < 1e-6 * f.ball_speed_mps
    assert same.differences[VLA] < 1e-6 and same.differences[HLA] < 1e-6
    # Without a usable selected ball at rest the rival keeps its own positions.
    assert rival_positions(alone, replace(pos, at_rest=None)) is alone


@pytest.mark.parametrize(("longer_us", "agree"), [(0.0, True), (4.0, True), (4.5, False)])
def test_unequal_flash_intervals(study, longer_us, agree):
    # Review of #235, F4. The rule compares real fits: it does not assume equal intervals. One
    # interval (after the second moving image) longer by ``longer_us``: a shift then moves the
    # images to other intervals, and the values differ. Measured on this shot: the HLA
    # difference is 0.0118 degrees for each microsecond, thus the limit (0.05 degrees) is at
    # about 4.25 us. A small difference agrees and goes into the uncertainty; a large one
    # does not agree.
    assoc, flashes, cal, session, numbers = study
    flashes = tuple(
        replace(f, t_us=f.t_us + (longer_us if f.flash > numbers[1] else 0.0)) for f in flashes
    )
    assoc = replace(assoc, flashes=flashes)
    kept = numbers[:-1]
    selected = _renumber(assoc, flashes, {n: n for n in kept})
    rival = _renumber(assoc, flashes, {n: n + 1 for n in kept})
    _, f, angles = _values(selected, cal, session)
    _, rf, ra = _values(rival, cal, session)
    check = rival_check(f, angles, [(rf, ra)], S)
    assert check.agree is agree
    if longer_us > 0.0:
        assert check.differences[HLA] == pytest.approx(0.0118 * longer_us, rel=0.05)


def test_a_rival_without_an_angle_does_not_agree(study):
    _, _, cal, session, _ = study
    selected, rival = _selected_and_shift(study)
    _, f, angles = _values(selected, cal, session)
    _, rf, _ = _values(rival, cal, session)
    check = rival_check(f, angles, [(rf, None)], S)
    assert not check.agree and math.isinf(check.differences[VLA])
    assert not rival_check(f, angles, [], S).agree  # no rival: nothing to check


# ---------------------------------------------------------------- the status and the flag


def _status_and_flag(study, assoc_change=None, check=None, fit_change=None):
    _, _, cal, session, _ = study
    selected, rival = _selected_and_shift(study)
    pos, f, angles = _values(selected, cal, session)
    _, rf, ra = _values(rival, cal, session)
    if fit_change:
        f = replace(f, **fit_change)
    assoc = replace(selected, rivals=(rival,))
    if assoc_change:
        assoc = replace(assoc, **assoc_change)
    pos = replace(pos, ambiguous=True, ambiguous_reasons=tuple(assoc.reasons))
    check = check or rival_check(f, angles, [(rf, ra)], S)
    q = quality(assoc, pos, f, angles, check)
    flags = flags_of(
        association=assoc,
        positions=pos,
        fit=f,
        angles=angles,
        club=None,
        session_calibration=session,
        movement=None,
        radar=None,
        settings=S,
        rival_check=check,
    )
    return assoc, pos, check, with_flags(q, flags)


def test_values_that_do_not_depend_on_the_flash_numbers_are_measured(study):
    assoc, pos, check, q = _status_and_flag(study)
    assert count_independent(assoc, pos, check)
    for k in (BS, VLA, HLA):
        assert q.values[k].status == "measured", k
    # The flag stays (the flash numbers are not certain): its factor, no limit of the status.
    flag = next(f for f in q.flags if f.name == "few_ball_images")
    assert "do not depend" in flag.text
    assert q.values[BS].confidence == pytest.approx(0.9)
    # The launch time depends on the count: it stays estimated.
    assert q.launch_status == "estimated"
    (cause,) = [c for c in q.causes if c.name == "few_ball_images"]
    assert cause.keys == (LAUNCH_KEY,)


@pytest.mark.parametrize(
    "change",
    [
        {"reasons": ("rival", "unused-on-path")},
        {"reasons": ("launch-at-flash",)},
        {"rivals_complete": False},
        {"rivals": ()},
    ],
)
def test_other_reasons_or_an_incomplete_list_keep_the_limit(study, change):
    assoc, pos, check, q = _status_and_flag(study, change)
    assert not count_independent(assoc, pos, check)
    for k in (BS, VLA, HLA):
        assert q.values[k].status == "estimated", k
    (cause,) = [c for c in q.causes if c.name == "few_ball_images"]
    assert cause.keys == (BS, VLA, HLA, LAUNCH_KEY)


def test_rivals_that_do_not_agree_keep_the_limit(study):
    disagree = RivalCheck(1, 0, {BS: 1.0, VLA: 0.0, HLA: 0.0}, False)
    assoc, pos, check, q = _status_and_flag(study, check=disagree)
    assert not count_independent(assoc, pos, check)
    assert all(q.values[k].status == "estimated" for k in (BS, VLA, HLA))


def test_the_rule_also_applies_to_a_one_camera_result(study):
    # Review of #235, F5. The rule does not look at the number of cameras, but for a result of
    # one camera (the method ``radius``) the flag ``one_camera`` keeps BS, VLA and HLA
    # ``estimated`` (section 10.3, the second correction of #227). Thus a one-camera result
    # whose only reason is ``rival`` has no ``measured`` ball value.
    assoc, pos, check, q = _status_and_flag(
        study, fit_change={"method": "radius", "radius_camera": "a"}
    )
    assert count_independent(assoc, pos, check)
    assert all(q.values[k].status == "estimated" for k in (BS, VLA, HLA))
    assert {f.name for f in q.flags} >= {"one_camera", "few_ball_images"}


def test_a_real_list_of_more_than_six_rivals_is_not_complete():
    # Review of #235, F5. The associate step itself gives the list: a study shot at 0.5 m,
    # 40 m/s, the ball at rest not found and 2 moving images in each camera (as the slow wedge
    # of the benchmark, full-wedges, study, 0.5 m, record 39, with 36 rivals). More than
    # ``rival_check_max`` (6) rivals: no rival is given, and the list is not complete. Then the
    # flash numbers limit the values.
    t, flashes, cal, _ = rig.truth(rig.Shot("study", 0.5, 40.0, 14.0, 0.0, 700.0, 2))
    sizes = {c: (cal.cameras[c].width_px, cal.cameras[c].height_px) for c in ("a", "b")}
    drop = {}
    for c in ("a", "b"):
        w, h = sizes[c]
        seen = [
            f.flash.flash
            for f in t.flashes
            if not f.at_rest
            and 0 <= f.images[c].outline_x_px < w
            and 0 <= f.images[c].outline_y_px < h
        ]
        drop[c] = set(seen[:-2])
    dets, _ = rig.perfect(t, cal, rest=False, drop=drop, rng=np.random.default_rng(1), noise=0.25)
    result = associate(dets, flashes, cal, image_sizes=sizes)
    assert all(len(result.moving[c]) == 2 for c in ("a", "b"))
    assert "rival" in result.reasons
    assert not result.rivals_complete and result.rivals == ()
    # The same shot with 6 rivals at most permitted, and with 100: the list is complete only
    # with the larger limit, thus it has more than 6 rivals.
    more = associate(
        dets, flashes, cal, image_sizes=sizes, settings=replace(S, rival_check_max=100)
    )
    assert more.rivals_complete and len(more.rivals) > S.rival_check_max
    # Issue #415: a rival has no count of the flashes at rest, thus no independent count.
    assert not any(a.flashes_at_rest_independent for a in more.rivals)


def test_the_difference_to_the_rivals_is_in_the_uncertainty(study):
    _, _, cal, session, _ = study
    selected, _ = _selected_and_shift(study)
    pos, f, angles = _values(selected, cal, session)
    check = RivalCheck(1, 0, {BS: 0.02, VLA: 0.03, HLA: 0.04}, True)
    assoc = replace(selected, rivals=(selected,))
    pos = replace(pos, ambiguous=True, ambiguous_reasons=("rival",))
    q = quality(assoc, pos, f, angles, check)
    assert q.values[BS].uncertainty == pytest.approx(math.hypot(f.ball_speed_sigma_mps, 0.02))
    assert q.values[VLA].uncertainty == pytest.approx(math.hypot(angles.vla_sigma_deg, 0.03))
    assert q.values[HLA].uncertainty == pytest.approx(math.hypot(angles.hla_sigma_deg, 0.04))


# ---------------------------------------------------------------- rendered shots (size ci)

#: The rendered shots: the size ``ci`` (320 x 200), 2 shots of each set, 0.5 m, both profiles.
#: The drivers and the woods have a saturated ball at rest and the last images outside the
#: image: the flag ``rival``.
CI_SETS = ["full-driver", "full-woods"]
#: Measured (issue #231, analysis 0.5.0): 8 shots, 8 with the reason ``rival`` only, 8 with
#: values that agree; 5 with BS and VLA ``measured`` (0 with analysis 0.4.0). The other 3 are
#: ``estimated`` by their uncertainty at this small size. The minimum is one less.
CI_MEASURED = 5


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    from flopshot.analysis import analyse_record, record_input
    from flopshot.storage.reader import read_session, read_shot
    from flopshot.synth.calibration import SyntheticCalibrationProvider
    from flopshot.synth.sets.build import jobs, write_job
    from flopshot.synth.truth import read_truth

    root = tmp_path_factory.mktemp("rivals")
    provider = SyntheticCalibrationProvider()
    out = []
    for job in jobs(
        sets=CI_SETS, profiles=["study", "study-7"], distances=[0.5], size="ci", count=2
    ):
        session = read_session(write_job(job, root / job.key.replace("/", "_")).folder)
        for ref in session.records:
            inp = record_input(session, ref.path, read_shot(ref.path, load_images=True), provider)
            # Without the impact time of the microphone the flash numbers can have a rival
            # (issue #335: ``record_input`` gives the sound delay).
            res = analyse_record(replace(inp, sound_delay_us=None))
            where = f"{job.key} {ref.number}"
            out.append((where, res, analyse_record(inp), read_truth(ref.path)))
    return out


def test_rendered_rival_shots_have_values_that_agree_and_no_measured_value_outside(rendered):
    """Without the impact time of the microphone (no session calibration, or no microphone
    time)."""
    measured = 0
    for where, res, _with_mic, record_truth in rendered:
        truth = record_truth["shot"]
        q = res.quality.values
        if res.association.reasons == ("rival",) and res.fit.ok:
            check = res.rival_check
            assert check is not None and check.agree, where
            # A shift of the flash numbers: the same values.
            assert check.differences[BS] <= 1e-6 * res.fit.ball_speed_mps, where
            assert check.differences[VLA] <= 1e-6 and check.differences[HLA] <= 1e-6, where
            assert res.quality.launch_status == "estimated", where
            if q[BS].status == "measured" and q[VLA].status == "measured":
                measured += 1
        # No measured value outside the limit of the benchmark (1 %, 0.5 degrees).
        for key, limit in ((BS, None), (VLA, 0.5), (HLA, 0.5)):
            v = q[key]
            if v.status != "measured":
                continue
            if key == BS:
                assert abs(v.value - truth[key]) <= 0.01 * truth[key], where
            else:
                assert abs(v.value - truth[key]) <= limit, where
    print(f"\n{len(rendered)} shots, {measured} rival shots with BS and VLA measured")
    assert measured >= CI_MEASURED - 1


def test_the_impact_time_of_the_microphone_removes_the_rivals_of_the_rendered_shots(rendered):
    """Issue #335: the same shots with the sound delay of the session calibration. The impact
    time selects the correct flash numbers: no rival, the launch time of the truth, and the same
    values of the ball."""
    checked = 0
    for where, res, with_mic, truth in rendered:
        if res.association.reasons != ("rival",) or not res.fit.ok:
            continue
        checked += 1
        assert with_mic.association.reasons == (), where
        assert with_mic.fit.checks.mic_contradiction is False, where
        # The smallest flash interval of the two profiles is 1750 us.
        assert abs(with_mic.fit.launch_us - truth["times"]["launch_us"]) < 100.0, where
        assert with_mic.quality.launch_status == "measured", where
        for key in (BS, VLA, HLA):
            a, b = res.quality.values[key], with_mic.quality.values[key]
            assert b.value == pytest.approx(a.value, rel=1e-6, abs=1e-6), where
            assert b.status == a.status, where
    print(f"\n{checked} shots with a rival without the microphone")
    assert checked >= CI_MEASURED - 1
