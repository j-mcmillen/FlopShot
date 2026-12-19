"""Tests of the spin step with rendered scenes: the image reason ``few_marks``, and the club head
in the scene (Vision 8, issue #310; vision-design.md section 8.7.1 step 1).

The scenes are rendered records, not changed inputs: the analysis sees the images as they are.

- ``few_marks``: the shots of ``spin-placed`` at 0.7 m with the images at half the size (640 x
  400 px). The ball image has a radius of approximately 20 px; a dot of the pattern ``a1`` then
  covers few pixels, and fewer than ``marks_min`` dots cover ``mark_pixels_min`` used pixels in
  some images.
- The club head: two shots of ``spin-placed`` (a wood and an iron, 0.5 m) with the club head,
  the first flash 450 us to 650 us after the impact (at the end of the contact phase). The test
  proves only that the club head in the scene does not break the spin of the marked ball: the
  club detector finds the club head in each shot, each shot has a correct spin or a reason of
  the spin step, and at least one shot has a measured spin. The image reason ``club`` does not
  occur in these rendered scenes: with the club head in the frame the detector gives almost no
  ball observation (issue #327), thus no ball image that a club box covers comes to the spin
  step. The reason ``club`` has only the test with a club observation added to the detections
  (``tests/test_analysis_spin_records.py``).

For each shot the spin is correct (a measured spin within 10 % and 3 degrees of the truth) or
the shot has a reason of the spin step and the spin of the spin model. The sessions are not in
``SETS`` or in ``SPIN_SETS``: the manifest and the hashes of the sets do not change. The
analysis does not read ``truth.json``; the tests compare with it.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from flopshot.analysis import analyse_record, record_input
from flopshot.analysis.spin import SPIN_REASONS, SpinSettings
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.session import write_session
from flopshot.synth.sets import build, jobs, write_job
from flopshot.synth.sets import plan as plans

RATE_LIMIT_PCT = 10.0
AXIS_LIMIT_DEG = 3.0


def _analyse(folder: Path) -> list[tuple[Any, dict]]:
    """Analyses each record of the session: (result, truth)."""
    session = read_session(folder)
    provider = SyntheticCalibrationProvider()
    out = []
    for ref in session.records:
        record = read_shot(ref.path, load_images=True)
        res = analyse_record(record_input(session, ref.path, record, provider))
        truth = json.loads((ref.path / "truth.json").read_text(encoding="utf-8"))
        out.append((res, truth))
    return out


def _spin_is_correct_or_has_a_reason(res: Any, truth: dict) -> str:
    """``measured`` (a measured spin within the limits) or ``model`` (a reason and the spin of
    the spin model). Else the assertion fails."""
    m = res.spin_measurement
    assert m is not None
    sr = res.quality.values["spin_rate_rpm"]
    sa = res.quality.values["spin_axis_deg"]
    if sr.method == "pattern":
        t_rate = float(truth["shot"]["spin_rate_rpm"])
        t_axis = float(truth["shot"]["spin_axis_deg"])
        assert abs(sr.value - t_rate) < RATE_LIMIT_PCT / 100.0 * t_rate, (sr.value, t_rate)
        assert abs(sa.value - t_axis) < AXIS_LIMIT_DEG, (sa.value, t_axis)
        return "measured"
    assert m.reason in SPIN_REASONS, m.reason
    assert sr.method == "model" and sr.status == "estimated"
    return "model"


@pytest.fixture(scope="module")
def small(tmp_path_factory: pytest.TempPathFactory) -> list[tuple[Any, dict]]:
    """The first 2 shots of ``spin-placed`` at 0.7 m, profile ``measured``, half size."""
    (job,) = jobs(sets=["spin-placed"], profiles=["measured"], distances=[0.7], count=2, scale=0.5)
    session = write_job(job, tmp_path_factory.mktemp("spin-small"))
    return _analyse(session.folder)


def test_a_small_ball_image_gives_few_marks(small) -> None:
    st = SpinSettings()
    reasons = [im.reason for res, _ in small for im in res.spin_measurement.images]
    assert reasons.count("few_marks") >= 2
    for res, truth in small:
        for im in res.spin_measurement.images:
            if im.reason == "few_marks":
                # The fit does not use the image.
                assert im.residual_deg is None and im.sigma_deg is None
        _spin_is_correct_or_has_a_reason(res, truth)
    # The rule: fewer than 2 marks of 15 used pixels or more.
    assert (st.marks_min, st.mark_pixels_min) == (2, 15)
    # At least one shot has a measured spin from the other images.
    assert any(r.quality.values["spin_rate_rpm"].method == "pattern" for r, _ in small)


@pytest.fixture(scope="module")
def club(tmp_path_factory: pytest.TempPathFactory) -> list[tuple[Any, dict]]:
    """The second and the fourth shot of ``spin-placed`` (3W, 5i) at 0.5 m, profile
    ``measured``, with the club head; the first flash 450 us to 650 us after the impact."""
    sp = plans.plan_set("spin-placed", "full", count=4)[0]
    sp = dataclasses.replace(
        sp, shots=(sp.shots[1], sp.shots[3]), objects="club", window_us=(450.0, 650.0)
    )
    seed = build.session_seed("spin-placed", "measured", 0.5, 0)
    spec = build.session_spec(
        "spin-placed", sp, profile="measured", distance_m=0.5, scale=1.0, seed=seed
    )
    folder = write_session(spec, tmp_path_factory.mktemp("spin-club")).folder
    return _analyse(folder)


def test_the_club_head_does_not_break_the_spin_of_a_marked_ball(club) -> None:
    """The club head in the scene does not break the spin of the marked ball. The test does not
    prove the image reason ``club``: it does not occur in these scenes (issue #327, see the
    module text). ``tests/test_analysis_spin_records.py`` has the test of that reason."""
    assert len(club) == 2
    for res, _ in club:
        # The scene has the club head: the club detector finds it in each shot.
        assert sum(len(d.clubs) for d in res.detections) >= 1
    kinds = [_spin_is_correct_or_has_a_reason(res, truth) for res, truth in club]
    for res, _ in club:
        assert res.quality.values["spin_rate_rpm"].method in ("pattern", "model")
    assert "measured" in kinds
