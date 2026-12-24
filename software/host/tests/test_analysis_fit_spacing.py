"""Tests of the other flash spacings of a fit of 2 positions (vision-design.md section 8.4,
issue #415).

Two positions have no residual, and the time between them comes only from their flash numbers.
The fit examines each other pair of flashes of the frame (``FitChecks.spacing_alternatives``).
The tests make the positions directly: a ball with a constant velocity along the target line
(no level, thus no gravity), 8 flashes with 1750 us between them.
"""

from __future__ import annotations

import numpy as np
import pytest

from flopshot.analysis.fit import fit
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    BallAtRest,
    BallFit,
    BallPosition,
    BallPositions,
    FitChecks,
    Flash,
    RadarValues,
)

PERIOD_US = 1750.0
START_US = 500_000.0
WIDTH_US = 20
SPEED_MPS = 34.4  # the ball speed of the reproduction of issue #415
LEAD_M = 0.009  # the path from the ball at rest to the first image
SIGMA_M = 1e-4
REST_M = np.array([0.0, 0.0, 0.7])
#: The direction of the ball: along the target line, 12 degrees up (unit frame: Y is down).
DIRECTION = np.array([np.cos(np.radians(12.0)), -np.sin(np.radians(12.0)), 0.0])
NOT_EXAMINED = FitChecks()


def _flashes(n: int = 8, *, times=None, frame: int = 0) -> tuple[Flash, ...]:
    times = [START_US + k * PERIOD_US for k in range(n)] if times is None else times
    return tuple(
        Flash(frame, k, round(t - WIDTH_US / 2), float(t), WIDTH_US) for k, t in enumerate(times)
    )


def _shot(
    true: tuple[int, ...],
    given: tuple[int, ...],
    *,
    speed: float = SPEED_MPS,
    lead_m: float = LEAD_M,
    flashes: tuple[Flash, ...] | None = None,
    rest: bool = True,
) -> tuple[BallPositions, float]:
    """(positions, true launch time): the ball is seen at the flashes ``true``, and the
    positions get the numbers and the times of the flashes ``given``."""
    flashes = flashes or _flashes()
    launch_us = flashes[true[0]].t_us - lead_m / speed * 1e6
    moving = tuple(
        BallPosition(
            flash=n,
            t_us=flashes[n].t_us,
            p_unit_m=REST_M + DIRECTION * speed * (flashes[k].t_us - launch_us) * 1e-6,
            p_unit_cov=np.eye(3) * SIGMA_M**2,
            method="stereo",
            reprojection_px=0.0,
            frame=flashes[n].frame,
        )
        for k, n in zip(true, given, strict=True)
    )
    at_rest = BallAtRest(
        p_unit_m=REST_M,
        p_unit_cov=np.eye(3) * SIGMA_M**2,
        p_fixture_m=None,
        status="measured",
        method="stereo",
        circles={"a": None, "b": None},
        flashes_at_rest=None,
    )
    return BallPositions(moving, at_rest if rest else None, "stereo", None), launch_us


def _spacing(f: BallFit) -> tuple:
    c = f.checks
    return (
        c.spacing_alternatives,
        c.spacing_speed_min_mps,
        c.spacing_speed_max_mps,
        c.spacing_evidence,
        c.spacing_ambiguous,
    )


def _assert_not_examined(f: BallFit) -> None:
    assert _spacing(f) == (None, None, None, (), None)


#: The reproduction: the true flashes 2 and 7 get the numbers 5 and 7, and the count of the
#: flashes at rest (5) comes from these numbers.
REPRODUCTION = {"rest_count_range": (5, 5), "rest_count_independent": False}


def test_the_reproduction_is_ambiguous_and_the_range_holds_the_true_speed():
    pos, _ = _shot((2, 7), (5, 7))
    f = fit(pos, flashes=_flashes(), **REPRODUCTION)
    # The fit agrees with the wrong flash numbers: the checks of the selected fit see nothing.
    assert f.ok and f.ball_speed_mps == pytest.approx(SPEED_MPS * 5 / 2)
    assert f.checks.launch_outside_window is False
    n, low, high, evidence, ambiguous = _spacing(f)
    # The spacings of 3 to 7 periods: 5 + 4 + 3 + 2 + 1 pairs. One period gives 172 m/s.
    assert n == 15 and ambiguous is True and evidence == ()
    assert low == pytest.approx(SPEED_MPS * 5 / 7)
    assert high == pytest.approx(SPEED_MPS * 5 / 2)
    assert low < SPEED_MPS < high


def test_the_last_two_flashes_with_an_independent_count_are_not_ambiguous():
    pos, _ = _shot((6, 7), (6, 7))
    f = fit(pos, flashes=_flashes(), rest_count_range=(6, 6))
    n, low, high, evidence, ambiguous = _spacing(f)
    assert n == 0 and ambiguous is False and evidence == ("rest_count",)
    assert low == high == f.ball_speed_mps == pytest.approx(SPEED_MPS)
