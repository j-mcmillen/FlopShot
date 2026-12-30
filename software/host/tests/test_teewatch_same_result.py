"""The faster steps of the tee watcher (issue #604) give exactly the result of the slow steps.

The tee watcher decides if the strobe may arm, thus a faster step must not change a spot, a level
or a state. Each test compares with a reference: the step as it was before issue #604.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
import pytest

from flopshot.teewatch import TeeWatcher, finder, watcher
from flopshot.teewatch.types import TeeWatchConfig, TeeZone


@pytest.fixture(autouse=True)
def same_distances(monkeypatch: pytest.MonkeyPatch) -> None:
    """One result of ``cv2.distanceTransform`` for the same input: OpenCV gives values that differ
    by up to 1e-6 from run to run (capture-app-design.md, 18.2), which can change the sequence of
    two discs of the same size."""
    real = cv2.distanceTransform
    kept: dict[tuple[object, ...], np.ndarray] = {}

    def distances(src: np.ndarray, kind: int, size: int) -> np.ndarray:
        key = (src.shape, src.tobytes(), kind, size)
        if key not in kept:
            kept[key] = real(src, kind, size)
        return kept[key].copy()

    monkeypatch.setattr(cv2, "distanceTransform", distances)


# --- the dark image --------------------------------------------------------------------------


def _slow_find_spots(image: np.ndarray, r_min: float, r_max: float) -> finder.FindResult:
    """``find_spots`` before issue #604: all its steps, also for a dark image."""

    def bright_somewhere(*_: object) -> tuple[float, float, tuple[int, int], tuple[int, int]]:
        return 0.0, 256.0, (0, 0), (0, 0)

    real = cv2.minMaxLoc
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cv2, "minMaxLoc", lambda a: bright_somewhere() if a is image else real(a))
        patch.setattr(cv2, "countNonZero", lambda _: 1)
        patch.setattr(finder, "_dents_can_give_a_ball", _slow_dents_can_give_a_ball)
        return finder.find_spots(image, r_min, r_max)


def test_the_box_filter_gives_no_value_above_the_maximum() -> None:
    """All sums of 9 pixels: the rounded mean never decreases with the sum, and 9 equal pixels
    give their value. Thus a mean of pixels up to M is M at most."""
    k = finder.TEE_BLUR_PX
    sums = np.arange(9 * 255 + 1)
    tiles = np.zeros((k, k * sums.size), np.uint8)
    for i in range(k * k):  # the pixels of tile n have the sum n
        tiles[i // k, i % k :: k] = (sums + i) // (k * k)
    means = cv2.blur(tiles, (k, k))[1, 1::k].astype(int)
    assert (np.diff(means) >= 0).all()
    assert (means[::9] == np.arange(256)).all()
    rng = np.random.default_rng(1)
    for h, w in [(1, 1), (1, 2), (2, 1), (1, 40), (40, 1), (2, 2), (3, 3), (17, 33), (40, 70)]:
        for high in (1, 20, 21, 50, 128, 255):
            image = rng.integers(0, high + 1, (h, w), dtype=np.uint8)
            assert cv2.blur(image, (k, k)).max() <= image.max()


def test_the_edge_of_a_region_does_not_use_the_pixels_outside_it() -> None:
    """The search image is a part of the camera image: bright pixels beside it do not count."""
    whole = np.full((60, 80), 255, np.uint8)
    whole[10:50, 20:60] = 5
    part = whole[10:50, 20:60]
    assert cv2.blur(part, (3, 3)).max() == 5
    assert finder.find_spots(part, 6.0, 60.0) == finder.FindResult((), 5.0, 35)


@pytest.mark.parametrize("background", [0, 5, 40, 220, 224, 225, 226, 255])
def test_the_levels_at_the_threshold(background: int) -> None:
    """A disc one grey level below, at and above the threshold, also with one bright pixel."""
    threshold = finder.find_spots(np.full((80, 90), background, np.uint8), 6.0, 60.0).threshold
    for level in range(max(0, threshold - 2), min(255, threshold + 2) + 1):
        for radius in (0, 1, 7, 12):
            image = np.full((80, 90), background, np.uint8)
            cv2.circle(image, (44, 38), radius, level, thickness=-1)
            fast = finder.find_spots(image, 6.0, 60.0)
            assert fast == _slow_find_spots(image, 6.0, 60.0)
            if radius != 7:  # the blur makes the smallest ball image too small at some levels
                ball = level >= threshold and radius == 12 and threshold < 255
                assert bool(fast.spots) == ball


def _drawn(rng: np.random.Generator) -> np.ndarray:
    """A random scene: noise, and discs, squares, tees and dark dots with random levels."""
    h, w = (int(v) for v in rng.integers(40, 150, 2))
    base = int(rng.choice([0, 0, 4, 12, 60, 215, 224, 230]))
    image = np.full((h, w), float(base))
    for _ in range(int(rng.integers(0, 5))):
        x, y, r = int(rng.integers(0, w)), int(rng.integers(0, h)), int(rng.integers(1, 26))
        level = float(rng.choice([base + 28, base + 30, base + 32, base + 90, 255]))
        if rng.random() < 0.7:
            cv2.circle(image, (x, y), r, level, thickness=-1)
            if rng.random() < 0.5:
                cv2.rectangle(image, (x - r // 5, y), (x + r // 5, y + 2 * r), level, -1)
            for _ in range(int(rng.integers(0, 4))):
                dx, dy = (int(v) for v in rng.integers(-r, r + 1, 2))
                cv2.circle(image, (x + dx, y + dy), max(1, r // 7), base, thickness=-1)
        else:
            cv2.rectangle(image, (x, y), (x + r, y + int(rng.integers(1, 30))), level, -1)
    image += rng.normal(0.0, float(rng.choice([0.0, 1.0, 3.0, 12.0])), (h, w))
    return np.clip(np.rint(image), 0, 255).astype(np.uint8)


def test_random_scenes_give_the_same_spots() -> None:
    rng = np.random.default_rng(604)
    dark = balls = 0
    for _ in range(300):
        image = _drawn(rng)
        r_min = float(rng.choice([2.0, 6.0, 9.7]))
        r_max = r_min + float(rng.choice([6.0, 50.0]))
        fast = finder.find_spots(image, r_min, r_max)
        assert fast == _slow_find_spots(image, r_min, r_max)
        dark += int(image.max() < fast.threshold)
        balls += bool(fast.spots)
    assert dark > 30 and balls > 30  # the scenes have the two cases


# --- the hull test before the dent fill ------------------------------------------------------


def _slow_dents_can_give_a_ball(
    holes: np.ndarray, dist: np.ndarray, r_min: float, r_max: float
) -> bool:
    """``_dents_can_give_a_ball`` before issue #604."""
    if float(dist.max()) > r_max + 1.0:
        return False
    contours, _ = cv2.findContours(holes, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if len(contours) != 1:
        return True
    hull = np.zeros_like(holes)
    cv2.fillConvexPoly(hull, cv2.convexHull(contours[0]), 1)
    hull_max = float(cv2.distanceTransform(hull, cv2.DIST_L2, cv2.DIST_MASK_PRECISE).max())
    return hull_max + 1.0 >= r_min - 0.5


def test_the_hull_test_is_skipped_only_when_its_answer_is_known() -> None:
    """Each region of random scenes, with radius limits at, just below and just above the limit of
    the skip. The filled hull contains each pixel of the region."""
    rng = np.random.default_rng(604)
    answers = {True: 0, False: 0}
    for i in range(150):
        if i % 3:
            mask = (_drawn(rng) >= 100).astype(np.uint8)
        else:  # clumps of a few pixels
            mask = (rng.random((12, 14)) < rng.choice([0.1, 0.3, 0.6])).astype(np.uint8)
        n, labels = cv2.connectedComponents(mask, connectivity=8)
        for label in range(1, min(n, 8)):
            region = np.pad((labels == label).astype(np.uint8), 1)
            dist = cv2.distanceTransform(region, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
            contours, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            hull = np.zeros_like(region)
            cv2.fillConvexPoly(hull, cv2.convexHull(contours[0]), 1)
            assert (hull >= region).all()
            limit = float(dist.max()) + 1.5  # the test passes at r_min <= limit
            for r_min in (limit - 1.0, limit - 0.001, limit, limit + 1e-6, limit + 1.0, limit + 5):
                for r_max in (float(dist.max()) - 1.5, r_min + 50.0):
                    fast = finder._dents_can_give_a_ball(region, dist, r_min, r_max)
                    assert fast == _slow_dents_can_give_a_ball(region, dist, r_min, r_max)
                    answers[fast] += 1
    assert min(answers.values()) > 100


# --- the strobe light level --------------------------------------------------------------------


def _slow_light(a: np.ndarray, b: np.ndarray, zone_mask: np.ndarray) -> float:
    """``_light`` before issue #604 (``zone_mask``: that of the region)."""
    count = np.count_nonzero(zone_mask)
    step = max(1, math.ceil(math.sqrt(count / watcher.LIGHT_MAX_SAMPLES)))
    mask = zone_mask[::step, ::step] != 0
    diff = a[::step, ::step].astype(np.int16) - b[::step, ::step].astype(np.int16)
    values = diff[mask]
    if values.size == 0:
        return 0.0
    percent = watcher.LIGHT_PERCENTILE
    high, low = np.percentile(values, (percent, 100.0 - percent))
    return float(high) + min(float(low), 0.0)


def _region(zone: TeeZone, shape: tuple[int, int]) -> watcher._Region | None:
    tee = TeeWatcher(TeeWatchConfig(zones={"a": zone}, ball_r_max_px=20.0))
    return tee._region(tee._cams["a"], shape)


def _pair(rng: np.random.Generator, shape: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
    kind = int(rng.integers(0, 5))
    if kind == 0:
        a, b = rng.integers(0, 256, (2, *shape))
    elif kind == 1:  # saturated and black: differences of 255
        a, b = 255 * rng.integers(0, 2, (2, *shape))
    elif kind == 2:  # all pixels equal, or one level
        a, b = (np.full(shape, int(v)) for v in rng.integers(0, 256, 2))
    else:  # dark noise, possibly with light on a part
        a, b = rng.normal(8.0, float(rng.choice([0.6, 2.0, 5.0])), (2, *shape))
        if kind == 4:
            a[: shape[0] // 2] += float(rng.integers(1, 200))
    return tuple(np.clip(np.rint(v), 0, 255).astype(np.uint8) for v in (a, b))  # type: ignore


def test_the_light_level_is_that_of_the_percentiles() -> None:
    """Zones of one pixel up to zones with a step of 2 pixels, also cut by the image edge."""
    rng = np.random.default_rng(604)
    shape = (330, 400)
    steps = set()
    sizes = set()
    for i in range(300):
        r = float(rng.choice([0.3, 0.8, 1.5, 6.0, 25.3, 40.0, 78.0, 81.0, 120.0]))
        zone = TeeZone(float(rng.integers(0, 400)), float(rng.integers(0, 330)), r)
        region = _region(zone, shape)
        assert region is not None
        frames = _pair(rng, shape)
        a, b = (f[region.y0 : region.y1, region.x0 : region.x1] for f in frames)
        up, down = _slow_light(a, b, region.zone_mask), _slow_light(b, a, region.zone_mask)
        assert watcher._light(a, b, region) == up, (i, zone)
        counts = watcher._light_counts(b, a, region)
        assert watcher._light_level(counts) == down, (i, zone)
        assert watcher._light_level(counts[::-1]) == up, (i, zone)  # the opposite direction
        steps.add(region.light_box[0].step)
        sizes.add(min(region.light_index.size, 3))
    assert {1, 2} <= steps and {1, 3} <= sizes


def test_a_zone_without_a_sample_has_no_light() -> None:
    """The step can go past a zone of one pixel row at an odd position: the level is 0."""
    inside = np.zeros((9, 9), bool)
    inside[3] = True
    box, index = watcher._light_samples(inside, 2)
    empty = watcher._Region((9, 9), 0, 0, 9, 9, inside.astype(np.uint8), box, index)
    image = np.full((9, 9), 200, np.uint8)
    assert index.size == 0
    assert watcher._light(image, np.zeros_like(image), empty) == 0.0


def test_the_percentile_of_the_counts_is_that_of_numpy() -> None:
    rng = np.random.default_rng(1)
    for n in [*range(1, 45), 5027, 20001]:
        for span in (1, 3, 511):
            values = rng.integers(-255, -255 + span, n)
            cumulative = np.cumsum(np.bincount(values + 255, minlength=511))
            for p in (0.0, 5.0, 37.5, 50.0, 95.0, 100.0):
                got = finder.percentile_of_counts(cumulative, p, 255)
                assert got == float(np.percentile(values.astype(np.int16), p)), (n, p)


# --- the states ------------------------------------------------------------------------------


class _SlowCounts:
    """In place of the counts of ``_light_counts``: the two images, and in the opposite direction
    for ``[::-1]``."""

    def __init__(self, a: np.ndarray, b: np.ndarray, region: watcher._Region) -> None:
        self.a, self.b, self.region = a, b, region

    def __getitem__(self, _: slice) -> _SlowCounts:
        return _SlowCounts(self.b, self.a, self.region)


def _views(cases: list[tuple[float, np.ndarray, bool | None]]) -> list[tuple[object, ...]]:
    """The view, the status and the room light changes after each frame."""
    tee = TeeWatcher(
        TeeWatchConfig(zones={"a": TeeZone(70.0, 60.0, 22.0)}, ball_r_max_px=20.0, still_s=0.5)
    )
    return [
        (tee.feed("a", t, image, lit), tee.status(t), tuple(tee._cams["a"].ambient))
        for t, image, lit in cases
    ]


def test_a_sequence_of_frames_gives_the_same_states(monkeypatch: pytest.MonkeyPatch) -> None:
    """Watch frames and stream frames with a ball that comes, moves, stays and goes, a flash that
    fails and room light that flickers: the same views and the same status after each frame."""
    rng = np.random.default_rng(604)
    cases: list[tuple[float, np.ndarray, bool | None]] = []
    for i in range(400):
        part = i // 40  # each part of the sequence: 40 frames
        lit = None if part % 5 == 4 else bool(i % 2)
        image = np.full((130, 140), 6.0 + (12.0 * rng.random() if part in (3, 6) else 0.0))
        flash = lit is not False and part != 5
        if part not in (0, 7):
            x = 70 + (int(rng.integers(-9, 10)) if part in (2, 8) else 3)
            cv2.circle(image, (x, 62), 11, 120.0 if flash else 9.0, thickness=-1)
        if part == 8:
            cv2.circle(image, (52, 75), 11, 110.0 if flash else 9.0, thickness=-1)
        image += (5.0 if flash else 0.0) + rng.normal(0.0, 1.5, image.shape)
        frame = np.clip(np.rint(image), 0, 255).astype(np.uint8)
        cases.append((1.0 + 0.026 * i, frame, lit))
    fast = _views(cases)

    with monkeypatch.context() as patch:
        patch.setattr(watcher, "_light_counts", _SlowCounts)
        patch.setattr(watcher, "_light_level", lambda c: _slow_light(c.a, c.b, c.region.zone_mask))
        patch.setattr(watcher, "find_spots", _slow_find_spots)
        slow = _views(cases)
    assert fast == slow
    assert {view.state for view, _, _ in fast} == {"dark", "no_ball", "several", "moving", "still"}
    assert {status.state for _, status, _ in fast} >= {"dark", "no_ball", "moving", "placed"}
    assert {view.flash_seen for view, _, _ in fast} == {True, False, None}


@pytest.mark.parametrize("levels", [(10, 60), (60, 10)])
def test_the_room_light_change_uses_the_two_directions(levels: tuple[int, int]) -> None:
    """Room light that goes on or off between two unlit frames: the change is the same."""
    tee = TeeWatcher(TeeWatchConfig(zones={"a": TeeZone(70.0, 60.0, 22.0)}, ball_r_max_px=20.0))
    for i, level in enumerate(levels):
        tee.feed("a", 1.0 + 0.05 * i, np.full((130, 140), level, np.uint8), False)
    assert [change for _, change in tee._cams["a"].ambient] == [50.0]
