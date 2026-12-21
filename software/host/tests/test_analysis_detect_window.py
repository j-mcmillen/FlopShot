"""The masks of the refinement made only in a window (issue #372): the same pixels and the same
results, bit for bit, as with the masks of the full frame.

The frames are drawn (no render): a lit sphere with dark marks, a second sphere beside it (one
region or two regions), a bar at an edge point of the sphere, and the edge of the image.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from flopshot.analysis.detect import DetectContext, classic, find_regions, overlap, shading
from flopshot.analysis.detect.circlefit import CircleFit

SHAPE = (300, 420)
R = 40.0
#: The centre of the sphere: inside the frame, and cut by the left and by the upper edge.
CENTRES = [(150.3, 140.6), (28.4, 150.2), (200.7, 25.1)]


def drawn(x: float, y: float, gap: float = 6.0) -> np.ndarray:
    """A lit sphere at ``(x, y)`` with marks and a bar, and a sphere ``gap`` px to the right."""
    ys, xs = np.mgrid[: SHAPE[0], : SHAPE[1]].astype(np.float64)
    img = np.full(SHAPE, 12.0)
    for cx in (x, x + 2.0 * R + gap):
        q = 1.0 - ((xs - cx) ** 2 + (ys - y) ** 2) / R**2
        z = np.sqrt(np.maximum(q, 0.0))
        light = 90.0 + 130.0 * np.clip(0.8 * z - 0.6 * (xs - cx) / R, 0.0, 1.0)
        img = np.where(q > 0.0, light, img)
    for dx, dy in ((5.0, 10.0), (-14.0, -8.0), (12.0, -20.0), (20.0, 14.0)):
        img[(xs - x - dx) ** 2 + (ys - y - dy) ** 2 < 6.0**2] = 25.0
    img[(np.abs(xs - x) < 5.0) & (ys > y + 0.9 * R) & (ys < y + 1.5 * R)] = 150.0
    noise = np.random.default_rng(3).normal(0.0, 1.0, SHAPE)
    return np.clip(np.rint(img + noise), 0, 255).astype(np.uint8)


def circle(
    x: float, y: float, r: float, removed: list[int]
) -> tuple[classic.EdgePoints, CircleFit]:
    """A circle fit that removed the edge points ``removed`` of 90."""
    angles = np.linspace(0.0, 2.0 * math.pi, 90, endpoint=False)
    pts = np.stack([x + r * np.cos(angles), y + r * np.sin(angles)], axis=1)
    inliers = np.ones(90, dtype=bool)
    inliers[removed] = False
    fit = CircleFit(x, y, r, np.zeros(90), inliers, 0.3, 90 - len(removed), 350.0, 0.05, 0.05)
    return classic.EdgePoints(pts, np.full(90, 50.0), angles), fit


def full_mask(image, search, region, edges, fit, exclude) -> np.ndarray:
    """The mask of step 6a for the full frame, from its definition (vision-design.md section
    7.3): the code of detector 1.8.0 before issue #372."""
    h, w = image.shape
    ys, xs = np.arange(h, dtype=np.float64)[:, None], np.arange(w, dtype=np.float64)[None, :]
    use = (search.labels == 0) | (search.labels == region.label)
    reach = fit.r + shading.WINDOW_OUT_PX + 1.0
    box = np.zeros(image.shape, dtype=bool)
    box[
        max(0, math.floor(fit.y - reach)) : math.ceil(fit.y + reach) + 1,
        max(0, math.floor(fit.x - reach)) : math.ceil(fit.x + reach) + 1,
    ] = True
    dx, dy = xs - fit.x, ys - fit.y
    ang = np.arctan2(dy, dx)
    half = math.radians(180.0 / classic.EDGE_RAYS + shading.SECTOR_HALF_DEG)
    for a in edges.angles[~fit.inliers]:
        near = np.abs((ang - a + math.pi) % (2.0 * math.pi) - math.pi) <= half
        use &= ~(box & near & (dx * dx + dy * dy > (shading.SECTOR_INNER * fit.r) ** 2))
    marks = classic.mark_pixels(image, fit.x, fit.y, fit.r, search.background_level)
    assert marks is not None
    x0, y0, dark = marks
    use[y0 : y0 + dark.shape[0], x0 : x0 + dark.shape[1]] &= ~dark
    for c in exclude:
        r = c.r + classic.MERGED_MASK_MARGIN_PX
        use &= ~((xs - c.x) ** 2 + (ys - c.y) ** 2 <= r * r)
    return use


@pytest.mark.parametrize("gap", [6.0, -4.0])
@pytest.mark.parametrize(("x", "y"), CENTRES)
def test_the_mask_of_a_window_is_the_mask_of_the_full_frame(x: float, y: float, gap: float) -> None:
    image = drawn(x, y, gap)
    search = find_regions(image, DetectContext("a", 0, 1, 25.0, 60.0))
    region = min(search.regions, key=lambda g: math.hypot(g.x - x, g.y - y))
    edges, fit = circle(x + 0.7, y - 0.4, R - 0.3, [20, 21, 60])
    other = circle(x + 2.0 * R + gap, y, R, [])[1]
    h, w = image.shape
    mask = classic._FitMask(image, region, search, edges, fit)
    for exclude in ([], [other]):
        full = full_mask(image, search, region, edges, fit, exclude)
        assert not full.all()
        # The full frame, windows of one refinement of this circle and of a moved circle (also
        # farther than the reach of the sectors), and windows with no pixel of the circle.
        windows = [(0, w, 0, h), (300, 420, 200, 300), (0, 5, 0, 5)]
        for cx, cy, reach in ((x, y, 44.0), (x + 12.0, y - 9.0, 56.0), (x - 30.0, y + 30.0, 9.0)):
            x0, y0 = max(0, math.floor(cx - reach)), max(0, math.floor(cy - reach))
            x1, y1 = min(w, math.ceil(cx + reach) + 1), min(h, math.ceil(cy + reach) + 1)
            windows.append((x0, x1, y0, y1))
        for x0, x1, y0, y1 in windows:
            got = mask.window(x0, x1, y0, y1, exclude)
            assert got.dtype == bool
            np.testing.assert_array_equal(got, full[y0:y1, x0:x1])


@pytest.mark.parametrize(("x", "y"), CENTRES)
def test_a_refinement_with_the_mask_of_its_window_is_the_same(x: float, y: float) -> None:
    image = drawn(x, y)
    search = find_regions(image, DetectContext("a", 0, 1, 25.0, 60.0))
    region = min(search.regions, key=lambda g: math.hypot(g.x - x, g.y - y))
    edges, fit = circle(x + 0.7, y - 0.4, R - 0.3, [20, 21])
    mask = classic._FitMask(image, region, search, edges, fit)
    full = full_mask(image, search, region, edges, fit, [])
    # From the circle, and from a circle that is moved and larger (a second run).
    for start in ((fit.x, fit.y, fit.r), (fit.x + 0.2 * R, fit.y + 0.1 * R, 1.2 * R)):
        a = shading.refine_circle(image, *start, use=full, background=12.0)
        b = shading.refine_circle(image, *start, use=mask.window, background=12.0)
        assert a is not None
        assert a == b


@pytest.mark.parametrize(("x", "y"), CENTRES)
def test_an_overlap_fit_with_the_box_of_the_region_is_the_same(x: float, y: float) -> None:
    image = drawn(x, y, -10.0)
    search = find_regions(image, DetectContext("a", 0, 2, 25.0, 60.0))
    (region,) = search.regions
    x0, x1, y0, y1 = classic._pixel_box(region)
    area = search.mask(region)
    assert area[y0:y1, x0:x1].sum() == area.sum() == region.area_px
    use = (search.labels == 0) | area
    kwargs = {"r_min": 25.0, "r_max": 60.0, "n_max": 3, "background": 12.0}
    a = overlap.fit_overlap(image, area, use=use, **kwargs)
    b = overlap.fit_overlap(
        image,
        area[y0:y1, x0:x1],
        box=(x0, x1, y0, y1),
        use=lambda ux0, ux1, uy0, uy1: use[uy0:uy1, ux0:ux1],
        **kwargs,
    )
    assert a is not None and len(a.balls) >= 2
    assert a == b


def test_the_overlap_fit_refuses_a_mask_that_is_not_the_box() -> None:
    image = drawn(*CENTRES[0])
    with pytest.raises(ValueError, match="shape of the box"):
        overlap.fit_overlap(
            image, np.ones((9, 10), dtype=bool), box=(0, 9, 0, 10), r_min=25, r_max=60, n_max=2
        )
    with pytest.raises(ValueError, match="shape of the image"):
        overlap.fit_overlap(image, np.ones((9, 10), dtype=bool), r_min=25, r_max=60, n_max=2)


@pytest.mark.parametrize(("x", "y"), CENTRES)
def test_the_window_of_the_filled_region_contains_each_sample_of_step_4(x: float, y: float) -> None:
    image = drawn(x, y)
    search = find_regions(image, DetectContext("a", 0, 1, 25.0, 60.0))
    region = min(search.regions, key=lambda g: math.hypot(g.x - x, g.y - y))
    reach = classic.EDGE_OUTER_FACTOR * R + 2.0
    x0, y0, mask = classic.filled_region(search, region, region.x, region.y, reach)
    # The window in an image of the full frame (false outside it, as before issue #372).
    full = np.zeros(image.shape, dtype=bool)
    full[y0 : y0 + mask.shape[0], x0 : x0 + mask.shape[1]] = mask
    a = classic.edge_points(image, region.x, region.y, R, inside=full)
    b = classic.edge_points(image, region.x, region.y, R, inside=mask, inside_origin=(x0, y0))
    np.testing.assert_array_equal(a.points, b.points)
    np.testing.assert_array_equal(a.gradients, b.gradients)
    # The marks of the sphere have an effect: the test uses ``inside``.
    c = classic.edge_points(image, region.x, region.y, R)
    assert a.points.shape != c.points.shape or np.any(a.points != c.points)
