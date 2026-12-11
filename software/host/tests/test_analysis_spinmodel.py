"""Tests of the spin model (vision-design.md section 8.7.2; task V4-T8, issue #150).

- Every full-swing club of the club list (shot-record-format.md section 7, the clubs of the
  synthetic shot sets) gives a spin rate. The result is never ``measured``.
- The spin rate rises with the ball speed for each club, and with the VLA for the irons, the
  hybrids and the wedges. The VLA does not change the spin of the driver and the fairway woods.
  The spin stays in the physical range.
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
import subprocess
import sys
from dataclasses import replace

import numpy as np
import pytest

import flopshot.analysis.pipeline as pipeline
from flopshot.analysis import analyse_record, record_input
from flopshot.analysis.quality import quality, shot_value, with_spin
from flopshot.analysis.spinmodel import (
    CLUB_SPIN,
    MODEL_SIGMA_RATIO,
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
    """The reason for the rule above: at about the same VLA, the driver has about half the
    spin of the long irons and the hybrids. No estimate from the VLA alone can be within 50 %
    of both."""
    driver = CLUB_SPIN["DR"]
    near = [r for r in CLUB_SPIN.values() if r.club != "DR" and abs(r.vla_deg - 10.9) <= 0.6]
    assert len(near) >= 3
    for r in near:
        assert r.spin_rpm / driver.spin_rpm > 1.5


# ---------------------------------------------------------------- the speed and the VLA


WOODS = ("DR", "3W", "5W", "7W")


@pytest.mark.parametrize("club", SECTION_7_CLUBS)
def test_the_spin_rises_with_the_ball_speed_for_each_club(club):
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


def test_the_driver_spin_changes_with_the_fourth_root_of_the_speed():
    row = CLUB_SPIN["DR"]
    assert row.speed_exponent == 0.25
    slow = model_spin("DR", 0.6 * row.ball_speed_mps, row.vla_deg).spin_rate_rpm
    assert slow == pytest.approx(row.spin_rpm * 0.6**0.25)
    # A high and a low launch at 70 m/s give the same spin, a little below the tour average.
    low, high = (model_spin("DR", 70.0, a).spin_rate_rpm for a in (6.0, 18.0))
    assert low == pytest.approx(high)
    assert 0.95 * row.spin_rpm < low < row.spin_rpm
    # A slow driver (40 m/s) keeps a usual spin of more than 2000 RPM.
    assert 2000.0 < model_spin("DR", 40.0, 10.0).spin_rate_rpm < row.spin_rpm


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
        assert r.source in ("tour_average", "derived")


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
    club and does not depend on the speed or the VLA. The ranges come from the same tour
    averages, so this is not an independent check: it shows that the stated uncertainty (30 %)
    covers the spread of the synthetic truth."""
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
    within = float(np.mean([abs(r - 1.0) <= MODEL_SIGMA_RATIO for r in every]))
    print(f"\nall: n {len(every)}, rms relative error {rms:.3f}, within 1 sigma {within:.2f}")
    assert rms <= MODEL_SIGMA_RATIO
    assert within >= 0.68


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
    measured = SpinResult(6400.0, 150.0, 3.0, 1.0, method="pattern")
    monkeypatch.setattr(pipeline, "measured_spin", lambda _inp: measured)
    res = analyse_record(inp)
    assert res.spin is measured
    assert res.quality.values["spin_rate_rpm"].value == 6400.0
    assert res.quality.values["spin_rate_rpm"].method == "pattern"
    assert res.quality.values["spin_axis_deg"].value == 3.0


def test_the_spin_model_does_not_import_qt():
    code = (
        "import sys\n"
        "import flopshot.analysis.spinmodel\n"
        "qt = ('PySide6', 'shiboken6', 'pyqtgraph', 'PyQt')\n"
        "assert not any(m.startswith(qt) for m in sys.modules)\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


# ---------------------------------------------------------------- helpers


def _ok_quality() -> Quality:
    """A quality result with a measured ball speed and VLA (result ``ok``)."""
    values = {k: shot_value(k, None, None, None) for k in SHOT_KEYS}
    values["ball_speed_mps"] = shot_value("ball_speed_mps", 60.0, 0.1, "stereo")
    values["vla_deg"] = shot_value("vla_deg", 12.0, 0.1, "stereo")
    values["hla_deg"] = shot_value("hla_deg", 1.0, 0.1, "stereo")
    return Quality(flags=(), examined=(), values=values, result="ok")
