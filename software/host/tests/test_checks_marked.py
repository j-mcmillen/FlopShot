"""The ball finder of the checks and the check ``ball_seen`` with a marked ball (issue #135).

The ball finder of the checks (``flopshot.core.ballfind.find_balls``) and the check
``ball_seen`` (``flopshot.core.checks.check_ball_seen``: it decides the automatic extension of
the arm time) find each ball image in flight of a ball with dark dots on synthetic frames
(ball marking pattern, section 9; capture app design, section 13). These tests keep that
result. The finders do not know the ball type: the same code runs for a plain ball and for a
marked ball.

The frames come from the marking study (``flopshot.synth.study.marking.fragment``, read only):
the unit of the profile ``measured`` at 0.5 m and 0.7 m, both cameras, the shot of the study
(8 flashes, 2 before the impact). The definitions are those of the study: a finder found a
ball image if one of its positions is within 0.25 x the true radius of the true centre
(``fragment.match``). The frames have the noise of the study: they are the frames of its rows.

The cases: a small set that covers the worst cases of the study.

- Pattern ``a1`` (the selected pattern, provisional), mark albedo 0.08, 0.3 and 0.5: one random
  orientation (seed 102 of the study, a different one for each albedo) and the 3 worst
  orientations of the study (the most mark area in the centre, the smallest largest bright
  piece, the most mark area on the outline). A worst orientation applies to the moving image
  ``FLIGHT_WORST_IMAGE`` of camera A (as in the study); the other images of the frame turn with
  the spin. As in the study, the case examines that image in both cameras.
- Patterns ``a1-small`` and ``a1-12``, mark albedo 0.08 (the darkest mark): one random
  orientation and the worst orientations ``worst-pieces`` and ``worst-outline``.

Each case: each moving ball image that is fully inside the frame, in both cameras, and the check
``ball_seen`` on the full frame of both cameras. The ball at rest is not a case: the ball finder
of the checks does not find the plain ball at rest at 0.5 m either (the bright mat; a fault out
of the scope of issue #135).

All the frames are synthetic: the synthetic ball has no dimples and no gloss, and the contrast
of a real mark at 850 nm is not known until issue #134.
"""

from __future__ import annotations

from functools import cache

import numpy as np
import pytest

from flopshot.core.ballfind import find_balls
from flopshot.synth.camera import CAMERAS, Cam
from flopshot.synth.render import expose
from flopshot.synth.study.marking import fragment as fr

SEED = 102  # the seed of the study
RANDOM_COUNT = 8  # the random orientations of the study (seed 102)
DISTANCES_M = (0.5, 0.7)

#: (pattern, mark albedo, orientation): the orientation is ``random-NN`` or a worst name.
CASES: list[tuple[str, float, str]] = [
    *(
        ("a1", albedo, orientation)
        for i, albedo in enumerate((0.08, 0.3, 0.5))
        for orientation in (f"random-{i:02d}", "worst-centre", "worst-pieces", "worst-outline")
    ),
    *(
        (name, 0.08, orientation)
        for name in ("a1-small", "a1-12")
        for orientation in ("random-03", "worst-pieces", "worst-outline")
    ),
]


@cache
def unit(distance_m: float) -> fr.Unit:
    return fr.make_unit(distance_m)


@cache
def orientations(name: str) -> dict[str, np.ndarray]:
    """The orientations of the study for the pattern (the worst ones do not depend on the
    mark albedo: the search uses only the area of the marks)."""
    return dict(fr.orientation_set(fr.make_pattern(name, 0.08), SEED, RANDOM_COUNT))


def frames(
    distance_m: float, name: str, albedo: float, orientation: str
) -> tuple[fr.Unit, dict[Cam, np.ndarray], tuple[int, ...] | None]:
    """The 8-bit shot frames of the case, and the moving images to examine (None: all that
    are fully inside the frame; a worst orientation: only the image of the study)."""
    u = unit(distance_m)
    base = fr.make_pattern(name, albedo)
    rot = orientations(name)[orientation]
    worst = orientation.startswith("worst-")
    r0 = fr.flight_orientation(u, base, rot, fr.FLIGHT_WORST_IMAGE) if worst else rot
    electrons = fr.marked_shot(u, fr.with_orientation(base, r0))
    # The noise of the study (``fragment.pattern_rows``): the same frames as its rows.
    key = [SEED, DISTANCES_M.index(distance_m), list(orientations(name)).index(orientation)]
    if worst:
        key.append(1)
    images = {
        cam: expose(electrons[cam], u.rig.sensor(cam), np.random.default_rng([*key, 0, ci]))
        for ci, cam in enumerate(CAMERAS)
    }
    return u, images, (fr.FLIGHT_WORST_IMAGE,) if worst else None


@pytest.mark.parametrize("distance_m", DISTANCES_M)
@pytest.mark.parametrize(("name", "albedo", "orientation"), CASES)
def test_marked_ball_is_found_in_flight_and_seen(
    distance_m: float, name: str, albedo: float, orientation: str
) -> None:
    u, images, only = frames(distance_m, name, albedo, orientation)
    missed = []
    examined = 0
    for cam in CAMERAS:
        positions = [(x, y, None) for x, y in find_balls(images[cam]).positions]
        for k, truth in u.flight_images(cam):
            if only is not None and k not in only:
                continue
            examined += 1
            found, *_ = fr.match(positions, truth)
            if not found:
                missed.append((cam, k, len(positions)))
        seen = fr.ball_seen(images[cam], cam)
        assert seen.found, f"ball_seen_{cam}: {seen.state}"
    assert examined >= 1
    assert missed == [], f"ball images not found (camera, image, positions): {missed}"


def test_the_cases_cover_the_worst_orientations() -> None:
    """The set has each worst orientation of the study for the selected pattern and each mark
    albedo (a change of the list must keep the worst cases)."""
    a1 = {(albedo, o) for name, albedo, o in CASES if name == "a1"}
    for albedo in (0.08, 0.3, 0.5):
        for worst in ("worst-centre", "worst-pieces", "worst-outline"):
            assert (albedo, worst) in a1
    assert set(orientations("a1")) >= {"worst-centre", "worst-pieces", "worst-outline"}


@pytest.mark.parametrize("distance_m", DISTANCES_M)
@pytest.mark.parametrize("orientation", ["worst-centre", "worst-pieces", "worst-outline"])
def test_ball_seen_with_the_worst_orientation_at_rest(distance_m: float, orientation: str) -> None:
    """The rows ``frame`` of the study for a worst orientation: the worst orientation is that of
    the ball at rest, seen from camera A (``fragment.rest_orientation``). Pattern ``a1``, the
    darkest mark (albedo 0.08)."""
    u = unit(distance_m)
    base = fr.make_pattern("a1", 0.08)
    names = list(orientations("a1"))
    pattern = fr.with_orientation(base, fr.rest_orientation(u, orientations("a1")[orientation]))
    electrons = fr.marked_shot(u, pattern)
    key = [SEED, DISTANCES_M.index(distance_m), names.index(orientation)]
    for ci, cam in enumerate(CAMERAS):
        image = expose(electrons[cam], u.rig.sensor(cam), np.random.default_rng([*key, 0, ci]))
        seen = fr.ball_seen(image, cam)
        assert seen.found, f"ball_seen_{cam}: {seen.state}"
