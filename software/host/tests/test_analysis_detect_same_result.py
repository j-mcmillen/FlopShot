"""The faster paths of the detector give the bits of the paths that they replace (issue #323).

Each test compares a faster function with the calculation that it replaces, bit for bit. The
comparison of full frames (Vision 4, Vision 8, the scenes with a club head, the core set) is
``tests/bench_detect_compare.py`` (``hash`` and ``same``).
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from flopshot.analysis.detect import DetectContext, classic, club, clublight, shading
from flopshot.analysis.detect.circlefit import circle_only, fit_circle
from flopshot.analysis.detect.regions import find_regions

H, W = 400, 640
CONTEXT = DetectContext("a", 0, 3, 32.0, 50.0)


def _same(a: np.ndarray, b: np.ndarray) -> bool:
    return a.shape == b.shape and a.tobytes() == b.tobytes()


def _ball_and_club() -> np.ndarray:
    """A lit ball, a club head with its shaft across it, a bright mat, and noise."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    u, v = (xx - 330.0) / 40.0, (yy - 230.0) / 40.0
    rr = u * u + v * v
    ball = 150.0 * np.maximum(-0.35 * u - 0.25 * v + 0.9 * np.sqrt(np.maximum(1 - rr, 0)), 0)
    img = 8.0 + ball * np.clip((1.0 - np.sqrt(rr)) * 40.0 + 0.5, 0.0, 1.0)
    img[240:330, 250:420] += 60.0
    shaft = np.zeros((H, W))
    cv2.line(shaft, (265, 240), (295, 0), 60.0, 12)
    img += shaft + np.maximum(yy - 340.0, 0.0) * 2.0
    img += np.random.default_rng(3).normal(0.0, 1.5, (H, W))
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def test_the_derivatives_of_an_earlier_light_are_those_of_a_new_calculation() -> None:
    # Steps 6a and 12: an accepted trial keeps its light, and the derivatives use it.
    lens = shading.Lens.of(None, (800, 1280))
    ys, xs = np.mgrid[342:460, 572:690].astype(np.float64)
    p = np.array([630.0, 400.0, 57.0, -0.2, -0.15, -0.1, 180.0, 12.0, 0.0, 0.0])
    samples = shading.make_samples(lens, xs.ravel(), ys.ravel(), p)
    work = shading.ShadeWork()
    later: list = []
    light = shading._shade_pixels(lens, samples, p, work=work, later=later)[0]
    jl, jg = later[0]()
    want = shading._shade_pixels(lens, samples, p, light_jac=True, geom_jac=True)
    assert _same(light, want[0])
    assert want[1] is not None and want[2] is not None
    for got, new in zip((*jl, *jg), (*want[1], *want[2]), strict=True):
        assert np.count_nonzero(got) > 1000
        assert _same(got, new)


def test_the_circle_without_its_uncertainty_is_the_circle_of_the_full_fit() -> None:
    rng = np.random.default_rng(5)
    for _ in range(20):
        a = rng.uniform(0.0, 5.0, 90)
        pts = np.stack([300.0 + 50.0 * np.cos(a), 200.0 + 50.0 * np.sin(a)], axis=1)
        pts += rng.normal(0.0, 0.8, pts.shape)
        pts[:9] += 12.0  # points of a different edge
        weights = rng.uniform(5.0, 40.0, 90)
        full = fit_circle(pts, weights)
        assert circle_only(pts, weights) == (full.x, full.y, full.r)
    for bad in (pts[:2], np.full((8, 2), np.nan)):
        with pytest.raises(ValueError):
            circle_only(bad)


@pytest.mark.parametrize("diameter", [3, 7, 24, 49])
def test_the_opening_of_a_mask_is_that_of_opencv(diameter: int) -> None:
    rng = np.random.default_rng(diameter)
    kern = club._disc(diameter)
    for k in range(12):
        mask = (rng.random((160, 220)) < 0.02).astype(np.uint8)
        for _ in range(k):  # large parts, also at the edges of the image
            centre = tuple(int(v) for v in rng.integers((-10, -10), (230, 170)))
            cv2.ellipse(mask, centre, (int(rng.integers(4, 60)), 25), 30.0 * k, 0, 360, 1, -1)
        want = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kern)
        assert _same(club.open_mask(mask, kern), want)


def test_one_search_gives_the_clubs_and_the_long_shaft() -> None:
    img = _ball_and_club()
    search = find_regions(img, CONTEXT)
    balls = classic.ClassicDetector().detect(img, CONTEXT).balls
    closed = club.closed_pixels(img, search, CONTEXT)
    before = closed.copy()
    for some in ((), balls):
        clubs, shaft = club.clubs_and_shaft(img, search, CONTEXT, some, closed)
        assert clubs == club.find_clubs(img, search, CONTEXT, some, ())
        assert clubs and shaft
        assert shaft == club.long_shaft(img, search, CONTEXT, some)
    assert _same(closed, before)  # the shared pixels do not change


def _candidates_search_all(
    edges: clublight.EdgePixels, r_min: float, r_max: float
) -> list[clublight.Candidate]:
    """``circle_candidates`` with a search of all the cells for each place."""
    cell = clublight.VOTE_CELL_PX
    nx, ny = int(W / cell) + 2, int(H / cell) + 2
    radii = np.arange(r_min, r_max + clublight.VOTE_RADIUS_STEP_PX, clublight.VOTE_RADIUS_STEP_PX)
    votes = np.zeros((len(radii) + 2, ny, nx), dtype=np.float32)
    for k, r in enumerate(radii):
        cx, cy = edges.x + edges.dx * r, edges.y + edges.dy * r
        ok = (cx >= 0.0) & (cy >= 0.0) & (cx <= W - 1) & (cy <= H - 1)
        index = np.rint(cy[ok] / cell).astype(np.intp) * nx + np.rint(cx[ok] / cell).astype(np.intp)
        plane = np.bincount(index, minlength=nx * ny).reshape(ny, nx).astype(np.float32)
        votes[k + 1] = cv2.GaussianBlur(plane, (0, 0), 1.0) / r
    votes = votes[:-2] + votes[1:-1] + votes[2:]
    n = max(1, round(clublight.SEPARATION_FRACTION * r_min / cell))
    out = []
    for _ in range(clublight.CANDIDATES_MAX):
        k, j, i = np.unravel_index(int(np.argmax(votes)), votes.shape)
        if votes[k, j, i] <= 0.0:
            break
        votes[:, max(0, j - n) : j + n + 1, max(0, i - n) : i + n + 1] = 0.0
        got = clublight._fit_near(edges, float(i) * cell, float(j) * cell, float(radii[k]))
        if got is not None and r_min <= got.r <= r_max:
            out.append(got)
    return out


def test_the_places_with_the_most_votes_are_those_of_a_full_search() -> None:
    img = _ball_and_club()
    edges = clublight.edge_pixels(img, find_regions(img, CONTEXT).labels != 0)
    got = clublight.circle_candidates(edges, img.shape, 32.0, 50.0)
    assert len(got) >= 3
    assert got == _candidates_search_all(edges, 32.0, 50.0)


def test_the_edge_pixels_have_the_same_bits_in_each_run() -> None:
    # cv2.magnitude gave other last bits for another place of its arrays in the memory: the same
    # frame gave different last digits in two runs of the first version of step 13.
    img = _ball_and_club()
    area = np.ones(img.shape, dtype=bool)
    rng = np.random.default_rng(7)
    seen = set()
    for _ in range(40):
        junk = [np.ones(int(n)) for n in rng.integers(1000, 400_000, 4)]
        e = clublight.edge_pixels(img, area)
        seen.add(b"".join(a.tobytes() for a in (e.x, e.y, e.dx, e.dy)))
        del junk
    assert len(seen) == 1


def test_the_pieces_of_a_large_region_have_their_box_area_and_centre() -> None:
    # Step 3a looks only at the box of each piece.
    img = _ball_and_club()
    img[300:, :] = np.maximum(img[300:, :], 120)  # a bright mat that touches the club head
    context = DetectContext("a", 0, 3, 18.0, 24.0)
    search = find_regions(img, context)
    pieces = [r for r in search.regions if r.piece]
    assert pieces
    for r in pieces:
        ys, xs = np.nonzero(search.mask(r))
        assert r.area_px == xs.size
        assert (r.box_x_min, r.box_x_max) == (xs.min() - 0.5, xs.max() + 0.5)
        assert (r.box_y_min, r.box_y_max) == (ys.min() - 0.5, ys.max() + 0.5)
        assert (r.x, r.y) == pytest.approx((xs.mean(), ys.mean()), abs=1e-9)
