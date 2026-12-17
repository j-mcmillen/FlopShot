"""Tests of the spin model (vision-design.md section 8.7.2; task V4-T8, issue #150; the sources
and the driver of issue #194).

- Every full-swing club of the club list (shot-record-format.md section 7, the clubs of the
  synthetic shot sets) gives a spin rate. The result is never ``measured``.
- The spin rate rises with the ball speed for each club except the driver, and with the VLA for
  the irons, the hybrids and the wedges. The VLA does not change the spin of the driver and the
  fairway woods; the ball speed does not change the spin of the driver. The spin stays in the
  physical range.
- Each row has a source with a citation. The driver agrees with the cited amateur data; the
  tour rows are the values of the cited tour table.
- No value: no club row, a ball speed or a VLA that is not a usable number. NaN, infinite,
  too large and negative inputs do not raise.
- The model against the truth of the synthetic shot sets (the plans only, no images): the
  evidence for the uncertainty. Only the test reads the truth; the model does not.
- ``analyse_record``: the spin of the model in the result, also from ``estimated`` values; no
  spin without a club row or without a ball speed; the seam of the measured spin (Vision 8).
  Two small synthetic records (scale 0.25); no test needs the full image size.
"""

from __future__ import annotations

import math
import re
from dataclasses import replace

import numpy as np
import pytest

import flopshot.analysis.pipeline as pipeline
from flopshot.analysis import analyse_record, record_input
from flopshot.analysis.quality import quality, shot_value, with_spin
from flopshot.analysis.spinmodel import (
    CLUB_SPIN,
    MODEL_SIGMA_RATIO,
    SOURCES,
    SPIN_RANGE_RPM,
    club_row,
    model_spin,
    select_spin,
)
from flopshot.analysis.types import SHOT_KEYS, AnalysisInput, Quality, SpinResult
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.sets.build import jobs, write_job
from flopshot.synth.sets.clubs import CHIP_CLUBS, CLUB_DATA, CLUB_GROUPS, MIXED_CLUBS
from flopshot.synth.sets.plan import plan_set

#: The full-swing clubs of shot-record-format.md section 7 (all names except ``PT``).
SECTION_7_CLUBS = (
    ["DR", "3W", "5W", "7W"]
    + [f"{n}H" for n in range(2, 7)]
    + [f"{n}i" for n in range(2, 10)]
    + ["PW", "GW", "SW", "LW"]
)


# ---------------------------------------------------------------- the club list


def test_the_table_has_a_row_for_each_full_swing_club_of_the_club_list():
    assert sorted(CLUB_SPIN) == sorted(SECTION_7_CLUBS) == sorted(CLUB_DATA)
    used = set(MIXED_CLUBS) | set(CHIP_CLUBS) | {c for g in CLUB_GROUPS.values() for c in g}
    assert used <= set(CLUB_SPIN)


@pytest.mark.parametrize("club", SECTION_7_CLUBS)
def test_each_club_gives_an_estimated_spin_rate_with_method_model(club):
    row = CLUB_SPIN[club]
    spin = model_spin(club, row.ball_speed_mps, row.vla_deg)
    assert spin.method == "model" and spin.model_club == club
    # At the reference shot the model gives the spin of the table.
    assert spin.spin_rate_rpm == pytest.approx(row.spin_rpm)
    assert spin.spin_rate_sigma_rpm == pytest.approx(MODEL_SIGMA_RATIO * row.spin_rpm)
    assert spin.spin_axis_deg is None and spin.spin_axis_sigma_deg is None
    assert spin.omega_target_radps is None and spin.orientations == ()
    # In the shot data: estimated, never measured; the spin axis has the status none.
    q = with_spin(_ok_quality(), spin)
    rate = q.values["spin_rate_rpm"]
    assert rate.status == "estimated" and rate.method == "model"
    assert rate.value == pytest.approx(row.spin_rpm)
    assert q.values["spin_axis_deg"].status == "none"
    assert q.values["spin_axis_deg"].value is None


def test_the_uncertainty_is_in_the_range_of_the_issue_and_inside_the_estimated_limit():
    assert 0.25 <= MODEL_SIGMA_RATIO <= 0.30
    spin = model_spin("7i", 50.0, 17.0)
    value = with_spin(_ok_quality(), spin).values["spin_rate_rpm"]
    # c_u of section 10.4 with sigma_m 5 % and sigma_e 50 %.
    expected = 1.0 - 0.5 * (MODEL_SIGMA_RATIO - 0.05) / (0.50 - 0.05)
    assert value.confidence == pytest.approx(expected)


def test_the_club_labels_of_the_user_interface_find_their_rows():
    # The default club list of the user interface uses other cases (``flopshot.ui.keys``).
    for label, club in [("Dr", "DR"), ("3w", "3W"), ("4h", "4H"), ("7I", "7i"), (" pw ", "PW")]:
        assert club_row(label) is CLUB_SPIN[club]
    assert club_row("Driver") is CLUB_SPIN["DR"]


@pytest.mark.parametrize("club", [None, "", "PT", "Putter", "60 degree", 7, b"DR", ["DR"]])
def test_no_club_row_gives_no_value(club):
    """Without a club row the ball speed and the VLA do not tell the spin well enough (see the
    module text): no value, also for the putter (full swings only)."""
    spin = model_spin(club, 60.0, 12.0)
    assert spin.method == "none" and spin.spin_rate_rpm is None
    assert spin.spin_rate_sigma_rpm is None and spin.model_club is None


def test_without_the_club_the_spin_is_ambiguous_by_more_than_the_estimated_limit():
    """The reason for the rule above: at about the same VLA, the driver has about 0.6 times the
    spin of the long irons and the hybrids. No estimate from the VLA alone can be within 50 %
    of both."""
    driver = CLUB_SPIN["DR"]
    near = [
        r for r in CLUB_SPIN.values() if r.club != "DR" and abs(r.vla_deg - driver.vla_deg) <= 0.6
    ]
    assert len(near) >= 3
    for r in near:
        assert r.spin_rpm / driver.spin_rpm > 1.5


# ---------------------------------------------------------------- the speed and the VLA


WOODS = ("DR", "3W", "5W", "7W")


@pytest.mark.parametrize("club", [c for c in SECTION_7_CLUBS if c != "DR"])
def test_the_spin_rises_with_the_ball_speed_for_each_club_except_the_driver(club):
    row = CLUB_SPIN[club]
    speeds = np.linspace(0.2, 1.5, 27) * row.ball_speed_mps
    by_speed = [model_spin(club, v, row.vla_deg).spin_rate_rpm for v in speeds]
    assert all(b >= a for a, b in zip(by_speed, by_speed[1:], strict=False))
    assert by_speed[-1] > by_speed[0]


@pytest.mark.parametrize("club", [c for c in SECTION_7_CLUBS if c not in WOODS])
def test_the_spin_of_the_irons_hybrids_and_wedges_rises_with_the_vla(club):
    row = CLUB_SPIN[club]
    angles = np.linspace(-5.0, 2.5 * row.vla_deg, 31)
    by_vla = [model_spin(club, row.ball_speed_mps, a).spin_rate_rpm for a in angles]
    assert all(b >= a for a, b in zip(by_vla, by_vla[1:], strict=False))
    assert by_vla[-1] > by_vla[0]


@pytest.mark.parametrize("club", WOODS)
def test_the_spin_of_the_driver_and_the_woods_does_not_change_with_the_vla(club):
    """From a tee a higher launch comes from a hit up and high on the face, with less spin:
    the model does not use the VLA for these clubs (section 8.7.2)."""
    row = CLUB_SPIN[club]
    assert row.vla_exponent == 0.0
    for v in (0.6 * row.ball_speed_mps, row.ball_speed_mps):
        rates = [model_spin(club, v, a).spin_rate_rpm for a in (-5.0, 6.0, 12.0, 18.0, 30.0)]
        assert rates == pytest.approx([rates[0]] * len(rates))


def test_a_faster_and_higher_shot_of_one_club_has_more_spin_by_the_square_roots():
    row = CLUB_SPIN["7i"]
    slow = model_spin("7i", 0.8 * row.ball_speed_mps, row.vla_deg).spin_rate_rpm
    high = model_spin("7i", row.ball_speed_mps, 1.21 * row.vla_deg).spin_rate_rpm
    assert slow == pytest.approx(row.spin_rpm * math.sqrt(0.8))
    assert high == pytest.approx(row.spin_rpm * 1.1)


def test_the_driver_spin_does_not_change_with_the_ball_speed_or_the_vla():
    """Issue #194: the amateur data of the driver give a nearly flat spin over the ball speed.
    The model gives the spin of the reference group at all speeds and angles."""
    row = CLUB_SPIN["DR"]
    assert row.speed_exponent == 0.0 and row.vla_exponent == 0.0
    for v in (20.0, 40.0, 59.0, 70.0, 77.0, 100.0):
        for a in (-5.0, 6.0, 12.6, 18.0):
            assert model_spin("DR", v, a).spin_rate_rpm == pytest.approx(row.spin_rpm)


#: The TrackMan Combine averages of the driver (ball speed mph, launch angle degrees, spin rate
#: rpm), TrackMan articles of 23 September 2024 (``SOURCES["amateur_average"]``).
TRACKMAN_COMBINE_DRIVER = {
    "male scratch or better": (161.0, 11.2, 2896.0),
    "male handicap 5": (147.0, 11.2, 2987.0),
    "male handicap 10": (138.0, 11.9, 3192.0),
    "male average golfer (handicap 14.5)": (133.0, 12.6, 3275.0),
    "male bogey golfer": (131.0, 12.1, 3127.0),
    "female scratch or better": (131.0, 12.7, 2831.0),
    "female handicap 5": (125.0, 12.0, 3027.0),
    "female handicap 10": (119.0, 12.4, 3207.0),
    "female handicap 15": (111.0, 13.6, 3287.0),
}


def test_the_driver_is_the_amateur_reference_group_and_agrees_with_all_amateur_groups():
    row = CLUB_SPIN["DR"]
    assert row.source == "amateur_average"
    mph, vla, spin = TRACKMAN_COMBINE_DRIVER["male average golfer (handicap 14.5)"]
    assert row.ball_speed_mps == pytest.approx(mph * 0.44704)
    assert (row.vla_deg, row.spin_rpm) == (vla, spin)
    ratios = {}
    for group, (mph, vla, spin) in TRACKMAN_COMBINE_DRIVER.items():
        ratios[group] = model_spin("DR", mph * 0.44704, vla).spin_rate_rpm / spin
    print("\n" + "\n".join(f"{g}: model / data {r:.3f}" for g, r in ratios.items()))
    # The tolerance: each group mean is within the stated uncertainty of the model.
    assert all(abs(r - 1.0) <= MODEL_SIGMA_RATIO for r in ratios.values())
    # The present values, as the documents give them (vision-design.md section 8.7.2): the
    # input values are fixed cited numbers, thus these are exact records, not limits.
    assert min(ratios.values()) == pytest.approx(0.996, abs=0.0005)  # female handicap 15
    assert max(ratios.values()) == pytest.approx(1.157, abs=0.0005)  # female scratch or better
    # Near tour speeds the model is high (the user is an amateur): 22 % above the old PGA Tour
    # average (167 mph, 2686 rpm), 28.7 % above the average of 2023 (171 mph, 2545 rpm).
    assert model_spin("DR", 167.0 * 0.44704, 10.9).spin_rate_rpm / 2686.0 == pytest.approx(
        1.219, abs=0.001
    )
    assert model_spin("DR", 171.0 * 0.44704, 10.4).spin_rate_rpm / 2545.0 == pytest.approx(
        1.287, abs=0.001
    )


def test_the_spin_rises_from_the_driver_to_the_lob_wedge_at_the_reference_shots():
    order = ["DR", "3W", "5W", "3i", "4i", "5i", "6i", "7i", "8i", "9i", "PW", "GW", "SW", "LW"]
    rates = [CLUB_SPIN[c].spin_rpm for c in order]
    assert rates == sorted(rates)
    for c in ("2H", "3H", "4H", "5H", "6H"):
        assert CLUB_SPIN["DR"].spin_rpm < CLUB_SPIN[c].spin_rpm < CLUB_SPIN["PW"].spin_rpm


@pytest.mark.parametrize("club", SECTION_7_CLUBS)
def test_the_spin_stays_in_the_physical_range_for_extreme_inputs(club):
    lo, hi = SPIN_RANGE_RPM
    for v in (0.1, 5.0, 30.0, 90.0, 500.0):
        for a in (-30.0, 0.0, 5.0, 45.0, 89.0):
            rate = model_spin(club, v, a).spin_rate_rpm
            assert rate is not None and lo <= rate <= hi, (club, v, a, rate)


def test_the_table_values_are_physical():
    for r in CLUB_SPIN.values():
        assert 2000.0 <= r.spin_rpm <= 11000.0
        assert 35.0 <= r.ball_speed_mps <= 80.0
        assert 8.0 <= r.vla_deg <= 35.0


#: The TrackMan PGA Tour averages of the table before May 2024 (ball speed mph, launch angle
#: degrees, spin rate rpm; ``SOURCES["tour_average"]``). The "hybrid" row is ``3H``.
TRACKMAN_TOUR_BEFORE_2024 = {
    "3W": (158.0, 9.2, 3655.0),
    "5W": (152.0, 9.4, 4350.0),
    "3H": (146.0, 10.2, 4437.0),
    "3i": (142.0, 10.4, 4630.0),
    "4i": (137.0, 11.0, 4836.0),
    "5i": (132.0, 12.1, 5361.0),
    "6i": (127.0, 14.1, 6231.0),
    "7i": (120.0, 16.3, 7097.0),
    "8i": (115.0, 18.1, 7998.0),
    "9i": (109.0, 20.4, 8647.0),
    "PW": (102.0, 24.2, 9304.0),
}


def test_each_row_has_a_source_with_a_citation_and_the_tour_rows_are_the_cited_values():
    """Issue #194: a reader sees the source of each row. Only the driver has a usable amateur
    source; the tour rows are the values of the cited table; the other rows are derived."""
    kinds = {c: r.source for c, r in CLUB_SPIN.items()}
    assert {c for c, k in kinds.items() if k == "amateur_average"} == {"DR"}
    assert {c for c, k in kinds.items() if k == "tour_average"} == set(TRACKMAN_TOUR_BEFORE_2024)
    derived = {"7W", "2H", "4H", "5H", "6H", "2i", "GW", "SW", "LW"}
    assert {c for c, k in kinds.items() if k == "derived"} == derived
    assert set(SOURCES) == {"amateur_average", "tour_average", "derived"}
    months = "January|February|March|April|May|June|July|August|September|October|November|December"
    for kind in ("amateur_average", "tour_average"):
        # Each cited source has an address and a date (a month and a year).
        assert "TrackMan" in SOURCES[kind]
        assert re.search(r"https://[\w.-]+\.[a-z]{2,}/\S+", SOURCES[kind]), kind
        assert re.search(rf"\b({months}) (19|20)\d\d\b", SOURCES[kind]), kind
    for club, (mph, vla, spin) in TRACKMAN_TOUR_BEFORE_2024.items():
        row = CLUB_SPIN[club]
        assert row.ball_speed_mps == pytest.approx(mph * 0.44704)
        assert (row.vla_deg, row.spin_rpm) == (vla, spin)
        assert row.speed_exponent == 0.5


# ---------------------------------------------------------------- no value


@pytest.mark.parametrize(
    ("speed", "vla"),
    [
        (math.nan, 15.0),
        (math.inf, 15.0),
        (-math.inf, 15.0),
        (-50.0, 15.0),
        (0.0, 15.0),
        (50.0, math.nan),
        (50.0, math.inf),
        (None, 15.0),
        (50.0, None),
        ("50", 15.0),
        (True, 15.0),
        (np.float64(math.nan), 15.0),
        (10**400, 15.0),
        (50.0, 10**400),
        (-(10**400), 15.0),
    ],
)
def test_an_unusable_speed_or_vla_gives_no_value_without_an_exception(speed, vla):
    spin = model_spin("7i", speed, vla)
    assert spin == SpinResult()
    q = with_spin(_ok_quality(), spin)
    assert q.values["spin_rate_rpm"].status == "none"
    assert q.values["spin_axis_deg"].status == "none"


def test_a_negative_vla_gives_a_value_at_the_lower_limit_of_the_vla_ratio():
    row = CLUB_SPIN["5i"]
    low = model_spin("5i", row.ball_speed_mps, -3.0).spin_rate_rpm
    assert low == pytest.approx(row.spin_rpm * math.sqrt(0.5))
    assert model_spin("5i", np.float32(row.ball_speed_mps), np.int64(-3)).spin_rate_rpm == (
        pytest.approx(low, rel=1e-6)
    )


# ---------------------------------------------------------------- the seam of Vision 8


def test_a_measured_spin_takes_precedence_over_the_model():
    model = model_spin("7i", 50.0, 17.0)
    measured = SpinResult(6500.0, 160.0, -2.0, 1.0, method="pattern")
    assert select_spin(measured, model) is measured
    assert select_spin(SpinResult(method="none"), model) is model
    assert select_spin(None, model) is model
    assert select_spin(None, None) is None
    q = with_spin(_ok_quality(), select_spin(measured, model))
    assert q.values["spin_rate_rpm"].status == "measured"
    assert q.values["spin_rate_rpm"].method == "pattern"
    assert q.values["spin_axis_deg"].status == "measured"


def test_a_measured_top_spin_is_estimated_at_best():
    """Section 8.7.1: a spin axis of more than 90 degrees from back spin (a top spin) is not
    possible for a full swing or a chip; its two values are ``estimated`` at best."""
    for axis in (120.0, -95.0, 180.0):
        q = with_spin(_ok_quality(), SpinResult(3000.0, 20.0, axis, 0.5, method="pattern"))
        assert q.values["spin_rate_rpm"].status == "estimated"
        assert q.values["spin_axis_deg"].status == "estimated"
    q = with_spin(_ok_quality(), SpinResult(3000.0, 20.0, 89.0, 0.5, method="pattern"))
    assert q.values["spin_rate_rpm"].status == "measured"
    assert q.values["spin_axis_deg"].status == "measured"


def test_the_model_status_is_never_measured_even_with_a_small_uncertainty():
    """Rule 3 of section 10.3: the method ``model`` is not a measurement."""
    small = SpinResult(7000.0, 10.0, method="model")
    q = with_spin(_ok_quality(), small)
    assert q.values["spin_rate_rpm"].status == "estimated"
    assert q.values["spin_axis_deg"].status == "none"
    rng = np.random.default_rng(150)
    clubs = list(CLUB_SPIN)
    for _ in range(500):
        club = clubs[int(rng.integers(len(clubs)))]
        spin = model_spin(club, rng.uniform(-10.0, 100.0), rng.uniform(-20.0, 60.0))
        value = with_spin(_ok_quality(), spin).values["spin_rate_rpm"]
        assert value.status in ("estimated", "none")


def test_with_spin_keeps_the_other_values_and_the_result_word():
    base = _ok_quality()
    q = with_spin(base, model_spin("DR", 70.0, 12.0))
    for k in SHOT_KEYS:
        if k not in ("spin_rate_rpm", "spin_axis_deg"):
            assert q.values[k] == base.values[k]
    assert q.result == base.result == "ok"
    assert with_spin(base, None) is base
    assert with_spin(base, SpinResult()) is base
    # The quality step alone gives no spin (no fit here: a failed result).
    assert quality(None, None, None, None).values["spin_rate_rpm"].status == "none"


# ---------------------------------------------------------------- against the synthetic truth


def test_the_model_against_the_truth_of_the_synthetic_full_swing_sets():
    """The ratio model / truth for each club over the full-swing sets at the size ``full``
    (500 planned shots, no images). The truth spin of the sets is random in a range for each
    club and does not depend on the speed or the VLA. The ranges come partly from the same tour
    averages, so this is not an independent check: it shows that the stated uncertainty (30 %)
    covers the spread of the synthetic truth. Measured (issue #194): RMS of the relative error
    21.7 %, 85.6 % of the shots within 30 % of the truth (83 % within the stated uncertainty,
    30 % of the model value); the driver set alone: RMS 32.6 %, 73 % within 30 % of the truth
    (72 % within the stated uncertainty), the worst ratio 1.7995.

    The limits of the RMS and of the part within 30 % come from the stated uncertainty. The
    limits of the mean ratio (0.75 to 1.25) and of the worst ratio (0.4 to 1.8) are not
    tolerances: they record the present state of a fixed plan (the seeds of the sets do not
    change). The worst driver ratio 1.7995 is just below 1.8: the constant 3275 rpm against the
    lowest truth of the set, 1820 rpm. A truth of the generator range below 1819 rpm would go
    over the limit. A change of the plan or of the table that goes over a limit must be
    examined, not hidden with a wider limit."""
    ratios: dict[str, list[float]] = {}
    for name in ("full-driver", "full-woods", "full-hybrids", "full-irons", "full-wedges"):
        for session in plan_set(name, "full"):
            for s in session.shots:
                spin = model_spin(s.club, s.ball_speed_mps, s.vla_deg)
                assert spin.method == "model"
                ratios.setdefault(s.club, []).append(spin.spin_rate_rpm / s.spin_rate_rpm)
    assert set(ratios) == set(CLUB_SPIN)
    every = [r for rs in ratios.values() for r in rs]
    for club, rs in ratios.items():
        mean = float(np.mean(rs))
        worst = max(rs, key=lambda r: abs(math.log(r)))
        print(f"\n{club}: n {len(rs)}, mean ratio {mean:.2f}, worst ratio {worst:.2f}")
        assert 0.75 <= mean <= 1.25, club
        assert 0.4 <= worst <= 1.8, club
    rms = math.sqrt(float(np.mean([(r - 1.0) ** 2 for r in every])))
    # Within 30 % of the truth (the method of task V4-T8): |model - truth| <= 0.3 truth.
    within = float(np.mean([abs(r - 1.0) <= MODEL_SIGMA_RATIO for r in every]))
    # Within the stated uncertainty: |model - truth| <= 0.3 model.
    within_sigma = float(np.mean([abs(1.0 - 1.0 / r) <= MODEL_SIGMA_RATIO for r in every]))
    print(
        f"\nall: n {len(every)}, rms relative error {rms:.3f}, within 30 % of the truth"
        f" {within:.3f}, within the stated uncertainty {within_sigma:.3f}"
    )
    assert rms <= MODEL_SIGMA_RATIO
    assert within >= 0.68 and within_sigma >= 0.68


# ---------------------------------------------------------------- in analyse_record


@pytest.fixture(scope="module")
def analysed(tmp_path_factory: pytest.TempPathFactory) -> list[tuple[AnalysisInput, object]]:
    """Two small synthetic records (size ``ci``, scale 0.25) through ``record_input`` with the
    synthetic calibration and ``analyse_record``."""
    root = tmp_path_factory.mktemp("spinmodel")
    provider = SyntheticCalibrationProvider()
    out = []
    for job in jobs(sets=["full-irons"], profiles=["study"], distances=[0.7], size="ci", count=2):
        folder = write_job(job, root).folder
        session = read_session(folder)
        for ref in session.records:
            record = read_shot(ref.path, load_images=True)
            inp = record_input(session, ref.path, record, provider)
            out.append((inp, analyse_record(inp)))
    return out


def test_analyse_record_gives_the_model_spin_from_the_club_label(analysed):
    counted = 0
    for inp, res in analysed:
        values = res.quality.values
        if values["ball_speed_mps"].status == "none" or values["vla_deg"].status == "none":
            continue
        counted += 1
        expected = model_spin(
            inp.labels.club, values["ball_speed_mps"].value, values["vla_deg"].value
        )
        assert inp.labels.club in CLUB_SPIN
        assert isinstance(res.spin, SpinResult) and res.spin.method == "model"
        assert res.spin.model_club == inp.labels.club
        rate = values["spin_rate_rpm"]
        assert rate.status == "estimated" and rate.method == "model"
        assert rate.value == pytest.approx(expected.spin_rate_rpm)
        assert rate.uncertainty == pytest.approx(MODEL_SIGMA_RATIO * rate.value)
        assert values["spin_axis_deg"].status == "none"
        assert values["spin_axis_deg"].value is None
    assert counted >= 1


def test_analyse_record_gives_the_spin_also_from_estimated_values(analysed):
    """Without a session calibration the VLA is ``estimated`` (nominal orientation): the model
    still runs."""
    inp, _ = analysed[0]
    res = analyse_record(replace(inp, session_calibration=None))
    values = res.quality.values
    assert values["vla_deg"].status == "estimated"
    assert values["spin_rate_rpm"].status == "estimated"
    assert values["spin_rate_rpm"].method == "model"


@pytest.mark.parametrize("club", [None, "PT", "unknown club"])
def test_analyse_record_without_a_club_row_gives_no_spin(analysed, club):
    inp, first = analysed[0]
    res = analyse_record(replace(inp, labels=replace(inp.labels, club=club)))
    assert res.spin is not None and res.spin.method == "none"
    assert res.quality.values["spin_rate_rpm"].status == "none"
    assert res.quality.values["ball_speed_mps"] == first.quality.values["ball_speed_mps"]
    assert res.quality.result == first.quality.result


def test_analyse_record_without_a_ball_speed_gives_no_spin(analysed):
    inp, _ = analysed[0]
    res = analyse_record(replace(inp, record=replace(inp.record, cameras={})))
    assert res.quality.values["ball_speed_mps"].status == "none"
    assert res.spin is None
    assert res.quality.values["spin_rate_rpm"].status == "none"
    assert res.quality.result == "failed"
    # Labels that are not a ``Labels`` object do not raise.
    res = analyse_record(replace(inp, labels="DR"))  # type: ignore[arg-type]
    assert res.spin is not None and res.spin.method == "none"


def test_a_measured_spin_takes_precedence_in_analyse_record(analysed, monkeypatch):
    inp, _ = analysed[0]
    from flopshot.analysis.spin import SpinMeasurement

    measured = SpinResult(6400.0, 150.0, 3.0, 1.0, method="pattern")
    monkeypatch.setattr(pipeline, "measured_spin", lambda _inp, **_kw: SpinMeasurement(measured))
    # Only a marked ball (``labels.ball``) gets the measured spin.
    inp = replace(inp, labels=replace(inp.labels, ball="marked"))
    res = analyse_record(inp)
    assert res.spin is measured
    assert res.quality.values["spin_rate_rpm"].value == 6400.0
    assert res.quality.values["spin_rate_rpm"].method == "pattern"
    assert res.quality.values["spin_axis_deg"].value == 3.0


# ---------------------------------------------------------------- helpers


def _ok_quality() -> Quality:
    """A quality result with a measured ball speed and VLA (result ``ok``)."""
    values = {k: shot_value(k, None, None, None) for k in SHOT_KEYS}
    values["ball_speed_mps"] = shot_value("ball_speed_mps", 60.0, 0.1, "stereo")
    values["vla_deg"] = shot_value("vla_deg", 12.0, 0.1, "stereo")
    values["hla_deg"] = shot_value("hla_deg", 1.0, 0.1, "stereo")
    return Quality(flags=(), examined=(), values=values, result="ok")
