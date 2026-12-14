"""Tee watcher: regression tests of the app review (app-ui findings M1, M2, M3, m1, m2, m3).

The scenes are those of the reviewer (review-tw/app-ui): watch frames at 19 Hz with a watch
flash on every 2nd frame, a ball of 18 px radius.
"""

from __future__ import annotations

import functools
import math
from collections.abc import Callable

import core_set
import cv2
import numpy as np
import pytest
from tee_scenes import BALL_R, IN_ZONE, ZONE, H, W, _noise, config, scene

from flopshot.teewatch import TeeWatchConfig, TeeWatcher, TeeZone
from flopshot.teewatch.finder import find_spots
from flopshot.teewatch.hints import HINT_HAND, HINT_MOVING, HINT_NO_BALL
from flopshot.teewatch.limits import checked_config

#: The scenes of tee_scenes are kept for the module (tests/conftest.py).
pytestmark = pytest.mark.usefixtures("cached_tee_scenes")
#: The scenes of the core set of frames come from their files (tests/core_set.py).
STORED_TEE_SCENES = core_set.tee_image

P = 1 / 19  # watch frames at 19 Hz (contract section 7)
#: The strobe light of a dark mat in the difference image (reviewer: mat 6).
DARK_MAT = 6
REF = {"a": float(BALL_R), "b": float(BALL_R)}

Frames = Callable[[int, bool], np.ndarray]


def _fin(img: np.ndarray) -> np.ndarray:
    """8-bit grey of the float image ``img`` (changes ``img``: rounded and clipped in place)."""
    np.rint(img, out=img)
    np.clip(img, 0, 255, out=img)
    return img.astype(np.uint8)


def _base(i: int, lit: bool, mat: float = 15.0) -> np.ndarray:
    # The same values as full(4.0) + light + noise, with fewer temporary arrays.
    return _noise(i % 4) + (4.0 + (mat if lit else 0.0))


def _feed(
    w: TeeWatcher, frames: Frames, pairs: int = 20, t0: float = 0.0
) -> tuple[list[str], list[bool | None], float]:
    """Feed (unlit, lit) pairs to both cameras. The states after each pair, the flash_seen of
    the lit frames of camera A and the time of the next frame."""
    t, states, seen = t0, [], []
    for i in range(pairs):
        for lit in (False, True):
            img = frames(i, lit)
            for c in "ab":
                view = w.feed(c, t, img, lit)
                if lit and c == "a":
                    seen.append(view.flash_seen)
            t += P
        states.append(w.status(t - P).state)
    return states, seen, t


# ---------------------------------------------------------------- M1: dark mat


def _dark_mat(balls: tuple[tuple[float, float], ...] = ()) -> Frames:
    return lambda i, lit: scene(balls, lit=lit, seed=i, mat_strobe=DARK_MAT)


def test_empty_tee_on_a_dark_mat_shows_the_flash_and_no_ball() -> None:
    w = TeeWatcher(config())
    states, seen, _ = _feed(w, _dark_mat())
    assert seen[0] is None  # the first lit frame: the room light change is not known yet
    assert set(seen[1:]) == {True}
    assert set(states) == {"no_ball"}
    assert w.status(0.0).hint == HINT_NO_BALL


def test_ball_on_a_dark_mat_is_placed() -> None:
    w = TeeWatcher(config())
    states, seen, _ = _feed(w, _dark_mat((IN_ZONE,)))
    assert states[-1] == "placed"
    assert set(seen[1:]) == {True}


def test_gone_check_works_on_a_dark_mat() -> None:
    w = TeeWatcher(config())
    _feed(w, _dark_mat((IN_ZONE,)))
    before = w.status(20 * 2 * P)
    assert before.state == "placed"
    w.reset()
    _feed(w, _dark_mat(), pairs=5, t0=10.0)
    assert w.gone(before).state == "gone"
    w.reset()
    _feed(w, _dark_mat((IN_ZONE,)), pairs=5, t0=20.0)
    assert w.gone(before).state == "still_there"


def test_no_strobe_light_at_all_is_still_dark() -> None:
    w = TeeWatcher(config())
    states, seen, _ = _feed(w, lambda i, lit: scene([], lit=lit, seed=i, mat_strobe=0))
    assert set(seen[1:]) == {False}
    assert set(states[1:]) == {"dark"}


# ---------------------------------------------------------------- m1: flicker


def _flicker(t: float, depth: float, freq: float = 120.0) -> float:
    return 1.0 - depth * 0.5 * (1.0 + math.cos(2.0 * math.pi * freq * t))


@pytest.mark.parametrize("freq", [100.0, 120.0])
@pytest.mark.parametrize(("ambient", "depth"), [(40, 0.2), (100, 0.3), (150, 0.5), (100, 1.0)])
def test_flicker_without_strobe_never_shows_the_flash(
    freq: float, ambient: float, depth: float
) -> None:
    def frames(i: int, lit: bool) -> np.ndarray:
        t = (2 * i + (1 if lit else 0)) * P
        return _fin(_noise(i % 4) + ambient * _flicker(t, depth, freq))

    _, seen, _ = _feed(TeeWatcher(config()), frames, pairs=40)
    assert True not in seen


def test_flicker_on_a_ball_lit_by_room_light_without_strobe() -> None:
    def frames(i: int, lit: bool) -> np.ndarray:
        k = _flicker((2 * i + (1 if lit else 0)) * P, 0.5)
        img = _noise(i % 4) + 10 * k
        cv2.circle(img, (645, 417), BALL_R, 150 * k, -1, cv2.LINE_AA)
        return _fin(img)

    states, seen, _ = _feed(TeeWatcher(config()), frames, pairs=40)
    assert True not in seen
    assert "placed" not in states


def test_flicker_with_a_working_strobe_and_a_ball() -> None:
    def frames(i: int, lit: bool) -> np.ndarray:
        k = _flicker((2 * i + (1 if lit else 0)) * P, 0.3)
        img = _noise(i % 4) + (60 * k + (15 if lit else 0))
        cv2.circle(img, (645, 417), BALL_R, 60 * k + (150 if lit else 0), -1, cv2.LINE_AA)
        return _fin(img)

    states, seen, _ = _feed(TeeWatcher(config()), frames)
    assert set(seen[1:]) == {True}
    assert states[-1] == "placed"


# ---------------------------------------------------------------- M2: small objects


def _object(draw: Callable[[np.ndarray, bool], None]) -> Frames:
    def frames(i: int, lit: bool) -> np.ndarray:
        img = _base(i, lit)
        draw(img, lit)
        return _fin(img)

    return frames


def _kept(frames: Frames) -> Frames:
    """``frames`` of a still object (``_object``): its frame changes only with the noise
    (``i % 4``) and the light. Each of the 8 frames is made one time. The frames are read-only:
    a write raises an error, which ``TeeWatcher.feed`` logs and changes into the state "dark"."""

    @functools.lru_cache(maxsize=8)
    def kept(noise_seed: int, lit: bool) -> np.ndarray:
        frame = frames(noise_seed, lit)
        frame.flags.writeable = False
        return frame

    return lambda i, lit: kept(i % 4, lit)


def _disc(r: int) -> Frames:
    return _object(
        lambda img, lit: cv2.circle(img, (650, 425), r, 10 + (150 if lit else 0), -1, cv2.LINE_AA)
    )


def _square(side: int) -> Frames:
    a, b = 640 - side // 2, 640 - side // 2 + side - 1
    c, d = 420 - side // 2, 420 - side // 2 + side - 1
    return _object(
        lambda img, lit: cv2.rectangle(img, (a, c), (b, d), 10 + (150 if lit else 0), -1)
    )


def _tee_head(wide: int, high: int) -> Frames:
    def draw(img: np.ndarray, lit: bool) -> None:
        level = 10 + (110 if lit else 0)
        cv2.rectangle(img, (637, 430), (643, 475), level, -1)
        cv2.ellipse(img, (640, 428), (wide // 2, high // 2), 0, 0, 360, level, -1)

    return _object(draw)


SMALL_OBJECTS: list[tuple[str, Frames]] = [
    *[(f"disc r {r}", _disc(r)) for r in (6, 7, 9, 12)],
    *[(f"square {s}", _square(s)) for s in (13, 15, 17, 21, 25, 27)],
    ("tee cup 14x6", _tee_head(14, 6)),
    ("tee cup 18x14", _tee_head(18, 14)),
]


@pytest.mark.parametrize(("name", "frames"), SMALL_OBJECTS, ids=[n for n, _ in SMALL_OBJECTS])
def test_small_objects_are_not_a_ball_with_a_reference_radius(name: str, frames: Frames) -> None:
    states, _, _ = _feed(TeeWatcher(config(ball_r_ref_px=REF)), _kept(frames))
    assert "placed" not in states, name
    assert "moving" not in states, name


@pytest.mark.parametrize("side", [13, 15, 17, 21, 25, 27, 31, 37, 41])
def test_squares_fail_the_ring_test_also_without_a_reference(side: int) -> None:
    states, _, _ = _feed(TeeWatcher(config()), _kept(_square(side)))
    assert "placed" not in states


def test_ball_with_a_reference_radius_is_placed() -> None:
    states, _, _ = _feed(
        TeeWatcher(config(ball_r_ref_px=REF)), lambda i, lit: scene([IN_ZONE], lit=lit, seed=i)
    )
    assert states[-1] == "placed"


def test_reference_radius_limits_the_ball_size() -> None:
    w = TeeWatcher(config(ball_r_ref_px={"a": 12.0, "b": 12.0}))
    assert w.radius_range("a") == pytest.approx((9.0, 15.6))
    assert w.radius_range("b") == pytest.approx((9.0, 15.6))
    states, _, _ = _feed(w, lambda i, lit: scene([IN_ZONE], lit=lit, seed=i))
    assert "placed" not in states  # an 18 px ball is too large for a 12 px reference
    only_a = TeeWatcher(config(ball_r_ref_px={"a": 12.0}))
    assert only_a.radius_range("b") == (6.0, 60.0)  # no reference: the global range


@pytest.mark.parametrize("r", [8, 12, 18, 30, 40])
def test_ball_on_a_thin_tee_passes_the_ring_test(r: int) -> None:
    img = np.full((240, 240), 10, np.uint8)
    half = max(1, round(0.15 * r))
    # The tee shows 1.5 R below the ball (a longer stem is not a tee: final check finding F4).
    cv2.rectangle(img, (120 - half, 120), (120 + half, 120 + r + round(1.5 * r)), 100, -1)
    cv2.circle(img, (120 * 16 + 3, 120 * 16 - 2), r * 16, 160, -1, cv2.LINE_AA, 4)
    spots = find_spots(img, 6.0, 60.0).spots
    assert len(spots) == 1
    assert spots[0].r == pytest.approx(r, abs=1.2)
    assert spots[0].extra == 0  # the tee is not counted as extra bright area


@pytest.mark.parametrize("r", [18, 30])
def test_two_balls_that_touch_are_two_spots(r: int) -> None:
    img = np.full((200, 200), 10, np.uint8)
    cv2.circle(img, (100 - r, 100), r, 160, -1, cv2.LINE_AA)
    cv2.circle(img, (100 + r, 100), r, 160, -1, cv2.LINE_AA)
    assert len(find_spots(img, 6.0, 60.0).spots) == 2


# ---------------------------------------------------------------- M3: hand on the ball


def _fingers(n: int, width: int = 10, tremble: bool = True) -> Frames:
    rng = np.random.default_rng(5)
    shake = {i: rng.uniform(-3, 3, 2 * n) for i in range(60)}

    def frames(i: int, lit: bool) -> np.ndarray:
        img = _base(i, lit)
        bx, by = IN_ZONE
        for k in range(n):
            dx, dy = (shake[i][2 * k], shake[i][2 * k + 1]) if tremble else (0.0, 0.0)
            a = math.radians(-60 + 25 * k)
            p0 = (round(bx + 17 * math.cos(a) + dx), round(by + 17 * math.sin(a) + dy))
            p1 = (round(bx + 90 * math.cos(a) + dx), round(by + 90 * math.sin(a) + dy))
            cv2.line(img, p0, p1, 10 + (120 if lit else 0), width)
        centre = (round(bx * 16), round(by * 16))
        cv2.circle(img, centre, BALL_R * 16, 10 + (150 if lit else 0), -1, cv2.LINE_AA, 4)
        return _fin(img)

    return frames


HANDS = [
    ("one finger", _fingers(1)),
    ("two fingers", _fingers(2)),
    ("two fingers that do not move", _fingers(2, tremble=False)),
    ("one thin finger", _fingers(1, width=6)),
]


@pytest.mark.parametrize("ref", [{}, REF], ids=["global", "reference"])
@pytest.mark.parametrize(("name", "frames"), HANDS, ids=[n for n, _ in HANDS])
def test_a_hand_on_the_ball_is_not_placed(name: str, frames: Frames, ref: dict[str, float]) -> None:
    w = TeeWatcher(config(ball_r_ref_px=ref))
    states, _, t = _feed(w, frames, pairs=25)
    assert "placed" not in states, name
    status = w.status(t - P)
    assert status.state == "moving"
    assert status.hint == HINT_HAND


def test_placed_one_still_time_after_the_hand_goes() -> None:
    w = TeeWatcher(config())
    _, _, t = _feed(w, _fingers(2), pairs=10)
    ball: Frames = lambda i, lit: scene([IN_ZONE], lit=lit, seed=i)  # noqa: E731
    states, _, t = _feed(w, ball, pairs=10, t0=t)
    assert "placed" not in states
    assert w.status(t - P).hint in (HINT_HAND, HINT_MOVING)
    states, _, _ = _feed(w, ball, pairs=2, t0=t)
    assert states[-1] == "placed"


def test_something_that_moves_near_a_still_ball_stops_the_still_time() -> None:
    def frames(i: int, lit: bool) -> np.ndarray:
        img = scene([IN_ZONE], lit=lit, seed=i).astype(np.float64)
        x = 560 + 6 * i  # a club head that moves past, not in touch with the ball
        cv2.rectangle(img, (x, 470), (x + 30, 480), 10 + (120 if lit else 0), -1)
        return _fin(img)

    w = TeeWatcher(config())
    states, _, _ = _feed(w, frames, pairs=20)
    assert "placed" not in states


# ---------------------------------------------------------------- m2: ranges


def test_config_values_are_clamped() -> None:
    raw = TeeWatchConfig(
        zones={"a": ZONE},
        still_s=0.0,
        still_px=50.0,
        flash_min_delta=0.0,
        ball_r_min_px=30.0,
        ball_r_max_px=20.0,
        ball_r_ref_px={"a": -3.0, "b": math.nan, "c": 10.0},  # type: ignore[dict-item]
        image_sizes={"a": (1280, 800), "b": (0, 800)},
    )
    cfg, problems = checked_config(raw)
    assert (cfg.still_s, cfg.still_px, cfg.flash_min_delta) == (0.5, 10.0, 1.0)
    assert (cfg.ball_r_min_px, cfg.ball_r_max_px) == (6.0, 60.0)
    assert cfg.ball_r_ref_px == {}
    assert cfg.image_sizes == {"a": (1280, 800)}
    assert len(problems) >= 7
    assert TeeWatcher(raw).config == cfg
    high, _ = checked_config(TeeWatchConfig(still_s=9.0, still_px=0.1))
    assert (high.still_s, high.still_px) == (3.0, 0.5)


def test_a_still_time_of_zero_does_not_give_placed_at_once() -> None:
    w = TeeWatcher(config(still_s=0.0))
    for c in "ab":
        w.feed(c, 0.0, scene([IN_ZONE], lit=True, seed=0), None)
    assert w.status(0.0).state == "moving"


# ---------------------------------------------------------------- m3: image size


def test_a_frame_of_another_size_is_dark_with_the_reason() -> None:
    w = TeeWatcher(config(zones={"a": TeeZone(1900, 1100, 60)}, image_sizes={"a": (1920, 1200)}))
    view = w.feed("a", 0.0, scene([IN_ZONE], lit=True, seed=0), True)
    assert view.state == "dark" and view.flash_seen is None
    status = w.status(0.0)
    assert status.state == "dark"
    assert status.hint == (
        "Camera A gives 1280 x 800 images, but its tee zone is for 1920 x 1200. "
        "Save the tee zones again"
    )


def test_a_frame_of_the_saved_size_is_used() -> None:
    w = TeeWatcher(config(image_sizes={"a": (W, H), "b": (W, H)}))
    states, _, _ = _feed(w, lambda i, lit: scene([IN_ZONE], lit=lit, seed=i))
    assert states[-1] == "placed"
