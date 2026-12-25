"""The jackknife sigma of the camera calibration has the correct factor (issue #401).

An archived script gave ``np.std`` of the leave-one-out baselines as the uncertainty of the
baseline. These calculations have almost all the pictures in common, thus this spread is too
small: the jackknife value is ``sqrt(k - 1)`` times larger for ``k`` calculations (4.36 for 20).
``flopshot.calibration.solve._jackknife`` leaves out one group of pictures at a time (10 groups
by default). These tests compare its sigma with

- the standard error of a mean, which the jackknife gives exactly;
- the spread of the baseline of many synthetic calibrations with different noise.
"""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from flopshot.calibration import solve
from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.solve import CalibrationSettings, Picture, calibrate
from flopshot.synth.camcal import board_poses, calibration_rig, truth_pictures

#: The calibrations of the Monte Carlo test, and those of them with a jackknife.
TRIALS = 60
WITH_SIGMA = 12

SIZES = {"a": (1280, 800), "b": (1280, 800)}


def _turn(deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def _jackknife_of_a_mean(
    monkeypatch: pytest.MonkeyPatch, values: np.ndarray, groups: int
) -> tuple[dict[str, float], dict[str, float]]:
    """``_jackknife`` with a calibration that is only the mean of one number for each picture:
    the turn of camera B (degrees) and the effects are that mean. The position of camera B (mm)
    is 1, 2 and 3 times the mean in x, y and z, thus the baseline is ``sqrt(14)`` times it."""
    names = [f"pair_{k:04d}" for k in range(len(values))]
    value_of = dict(zip(names, values, strict=True))
    detection = {n: SimpleNamespace(name=n, accepted=True) for n in names}
    pictures: Any = [Picture(n, {"a": detection[n], "b": detection[n]}) for n in names]
    lens: Any = SimpleNamespace(k=np.eye(3), dist=np.zeros(5))

    def result(mean: float) -> dict[str, np.ndarray]:
        t = mean / 1000.0 * np.array([1.0, 2.0, 3.0])
        return {"R_unit_cam_b": _turn(mean), "t_unit_cam_b": t}

    def stereo_of(_pts: Any, pairs: Any, *_a: Any) -> dict[str, np.ndarray]:
        return result(float(np.mean([value_of[p.name] for p in pairs])))

    def effects_of(full: Any, other: Any) -> Any:
        d = 1000.0 * float(other.t_unit_cam_b[0] - full.t_unit_cam_b[0])
        return SimpleNamespace(speed_pct=d, vla_deg=-2.0 * d, hla_deg=3.0 * d)

    monkeypatch.setattr(solve, "_calibrate_lens", lambda *_a: lens)
    monkeypatch.setattr(solve, "_stereo", stereo_of)
    monkeypatch.setattr(solve, "effects", effects_of)
    return solve._jackknife(
        DEFAULT_BOARD,
        pictures,
        set(),
        {c: list(detection.values()) for c in "ab"},
        SIZES,
        CalibrationSettings(board_shape="flat", jackknife_groups=groups),
        {"a": lens, "b": lens},
        SimpleNamespace(**result(float(np.mean(values)))),  # type: ignore[arg-type]
        np.zeros(3),
    )


@pytest.mark.parametrize(("count", "groups"), [(20, 20), (10, 10), (20, 10), (40, 10)])
def test_the_jackknife_of_a_mean_is_its_standard_error(
    monkeypatch: pytest.MonkeyPatch, count: int, groups: int
) -> None:
    """The jackknife of a mean is exactly ``s / sqrt(k)``: ``s`` is the standard deviation of
    the ``k`` group means (of the values, with one picture in each group)."""
    values = np.random.default_rng(401).normal(250.0, 1.0, count)
    sigma, budget = _jackknife_of_a_mean(monkeypatch, values, groups)
    means = np.array([values[i::groups].mean() for i in range(groups)])
    expected = float(means.std(ddof=1)) / math.sqrt(groups)
    length = math.sqrt(14.0)
    assert sigma["baseline_mm"] == pytest.approx(length * expected, rel=1e-6)
    assert sigma["t_x_mm"] == pytest.approx(expected, rel=1e-6)
    assert sigma["t_y_mm"] == pytest.approx(2.0 * expected, rel=1e-6)
    assert sigma["t_z_mm"] == pytest.approx(3.0 * expected, rel=1e-6)
    assert sigma["rotation_deg"] == pytest.approx(expected, rel=1e-4)
    assert budget["speed_pct"] == pytest.approx(expected, rel=1e-6)
    assert budget["vla_deg"] == pytest.approx(2.0 * expected, rel=1e-6)
    assert budget["hla_deg"] == pytest.approx(3.0 * expected, rel=1e-6)
    # The value of the archived script: the plain spread of the leave-one-out baselines.
    left_out = np.array([length * np.delete(means, i).mean() for i in range(groups)])
    factor = sigma["baseline_mm"] / float(np.std(left_out))
    assert factor == pytest.approx(math.sqrt(groups - 1), rel=1e-6)


def test_the_jackknife_agrees_with_the_spread_of_many_calibrations() -> None:
    """Calibrations of the same 20 poses with different corner noise (0.1 px).

    The spread of ``TRIALS`` baselines has a relative error of ``1 / sqrt(2 (TRIALS - 1))`` =
    9 %. One jackknife sigma of 10 groups has 30 % (200 trials, run by hand), thus the mean of
    ``WITH_SIGMA`` has 9 %. Together 13 %. The jackknife sigma of the baseline is a little
    too large for this calibration (measured ratio 1.2 to 1.3). The limits are 1.2 with 3 times
    the error. A sigma without the factor ``sqrt(k - 1)`` = 3 gives a ratio of approximately 0.4.
    With the ratio of this test (1.13), a wrong factor from 0.62 to 1.50 passes here: the test of
    the mean finds such a fault exactly."""
    rig = calibration_rig()
    poses = board_poses(20)
    settings = CalibrationSettings(board_shape="flat")
    baselines, sigmas = [], []
    for k in range(TRIALS):
        pictures = truth_pictures(rig, poses, seed=1000 + k)
        r = calibrate(pictures, DEFAULT_BOARD, settings=settings, jackknife=k < WITH_SIGMA)
        assert r.stereo is not None
        baselines.append(1000.0 * r.stereo.baseline_m)
        if k < WITH_SIGMA:
            sigmas.append(r.stereo.sigma["baseline_mm"])
    ratio = float(np.mean(sigmas) / np.std(baselines, ddof=1))
    assert 0.7 < ratio < 1.7, ratio
