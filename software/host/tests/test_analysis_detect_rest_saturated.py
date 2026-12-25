"""A very bright ball at rest beside a saturated mat (issue #318, the render ``x12`` of the review
of pull request #312): the detector gives no wrong circle for it (vision-design.md section 7.3,
step 6a)."""

from __future__ import annotations

import dataclasses
import math
from functools import lru_cache
from typing import Any

import core_set
import numpy as np
import pytest
import test_analysis_detect_synth as synth

from flopshot.analysis.detect import classic
from flopshot.analysis.detect.shading import ShadedCircle, refine_circle
from flopshot.synth import camera_rng, expose, render_shot


@lru_cache(maxsize=1)
def _x12() -> tuple[Any, np.ndarray, dict[str, Any], Any]:
    """The scene, the electrons, the truth of the ball at rest and the context of camera B."""
    s = core_set.shot_setup(
        {
            "profile": "study",
            "distance_m": 0.5,
            "speed_mps": 62.0,
            "vla_deg": 11.0,
            "hla_deg": 2.0,
            "phase": 0.85,
            "marked": True,
            "strobe_e_per_us": 4000.0,
        }
    )
    frames = render_shot(
        s.shot,
        s.geometry,
        s.rig,
        s.pattern,
        seed=1050,
        strobe=s.strobe,
        extra=s.extra,
        ball=s.ball,
    )
    truth = core_set._shot_truth(s)["cameras"]["b"]["at_rest"]
    context = synth._context(s.rig, s.geometry, "b", len(s.pattern.flashes()))
    return s, frames.electrons["b"], truth, context


def _moving() -> list[dict[str, Any]]:
    """The truth of the moving ball images of camera B."""
    return core_set._shot_truth(_x12()[0])["cameras"]["b"]["moving"]


def _frame(strobe: float, seed: int) -> np.ndarray:
    s, electrons, _, _ = _x12()
    return expose(electrons * (strobe / 4000.0), s.rig.sensor("b"), camera_rng(seed, "b"))


# Detector 1.9.0 gives for these frames a refined circle 2.4 px to 4 px wrong; for the strobe 5000
# its uncertainty is 0.2 px.
@pytest.mark.parametrize(
    ("strobe", "seed"), [(4000.0, 0), (4000.0, 212), (4000.0, 312), (4000.0, 4050), (5000.0, 0)]
)
def test_no_wrong_circle_of_a_ball_at_rest_beside_a_saturated_mat(strobe: float, seed: int) -> None:
    _, _, t, context = _x12()
    balls = classic.ClassicDetector().detect(_frame(strobe, seed), context).balls
    # The expected result: no circle of the ball at rest (a refinement cannot give the true one),
    # and the moving ball images of the same frame are found.
    assert not [b for b in balls if math.hypot(b.x - t["x"], b.y - t["y"]) < 0.5 * t["r"]]
    moving = [m for m in _moving() if m["visible"]]
    assert len(moving) >= 3
    for m in moving:
        assert min(math.hypot(b.x - m["x"], b.y - m["y"]) for b in balls) <= 1.0


def test_the_ball_at_rest_with_the_light_of_the_rig_is_found() -> None:
    """The strobe energy of the design (700 e/us) and 2.5 times it: the mat is not saturated."""
    _, _, t, context = _x12()
    for strobe in (700.0, 1750.0):
        balls = classic.ClassicDetector().detect(_frame(strobe, 0), context).balls
        assert min(math.hypot(b.x - t["x"], b.y - t["y"]) for b in balls) < 0.3


def test_the_rule_needs_a_saturated_disc_a_saturated_mat_and_a_bad_background() -> None:
    _, _, t, context = _x12()
    image = _frame(4000.0, 312)
    c = refine_circle(image, t["x"], t["y"], t["r"], camera_model=context.camera_model)
    assert isinstance(c, ShadedCircle)
    c = dataclasses.replace(c, outside_rms_dn=classic.SATURATED_RING_RMS_DN + 1.0)
    assert classic._background_saturated(image, c)
    # The background fits, or its residuals are not known.
    for rms in (classic.SATURATED_RING_RMS_DN - 1.0, math.nan):
        other = dataclasses.replace(c, outside_rms_dn=rms)
        assert not classic._background_saturated(image, other)
    yy, xx = np.mgrid[0 : image.shape[0], 0 : image.shape[1]]
    inside = np.hypot(xx - c.x, yy - c.y) <= c.r
    # The mat is not saturated.
    assert not classic._background_saturated(np.where(inside, image, 100), c)
    # The saturated pixels are the next ball image (one side only), or the tee (below the ball).
    for other in (xx > c.x, np.abs(xx - c.x) < 0.2 * c.r):
        near = np.where(inside | other, image, 100)
        assert not classic._background_saturated(near, c)
    # The ball is not saturated.
    assert not classic._background_saturated(np.where(inside, 200, image), c)
    # A circle outside the frame has no ring.
    away = dataclasses.replace(c, x=-1000.0)
    assert not classic._background_saturated(image, away)
