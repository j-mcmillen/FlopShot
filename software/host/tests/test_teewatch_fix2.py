"""Tee watcher: regression tests of the second app review (re-check findings N1, N3, N4, N5;
verification findings X1, X8). The scenes are those of the reviewers (review-tw/app-recheck
exp/e2_hand.py and exp/e1_light.py, app-verify exp_club.py)."""

from __future__ import annotations

import functools
import math
from collections.abc import Callable

import core_set
import cv2
import numpy as np
import pytest
from tee_scenes import BALL_R, IN_ZONE, config, scene

from flopshot.teewatch import TeeWatchConfig, TeeWatcher, TeeZone
from flopshot.teewatch.hints import HINT_HAND
from flopshot.teewatch.still import StillTimer

#: The scenes of tee_scenes are kept for the module (tests/conftest.py).
pytestmark = pytest.mark.usefixtures("cached_tee_scenes")
#: The scenes of the core set of frames come from their files (tests/core_set.py).
STORED_TEE_SCENES = core_set.tee_image

P = 1 / 19  # watch frames at 19 Hz
#: The scenes made here use smaller frames than tee_scenes (the detector uses only the region
#: of the zone; a smaller frame keeps the tests fast).
H, W = 480, 640
ZONE = TeeZone(320, 240, 40)
BALL = (325.0, 237.0)
TWO = {"a": ZONE, "b": ZONE}
#: Image of one frame: (pair index, lit) -> image. ``lit`` None: a stream frame.
Make = Callable[[int, bool | None], np.ndarray]


def _fin(img: np.ndarray, rng: np.random.Generator, sigma: float) -> np.ndarray:
    """``img`` with camera noise, as 8-bit grey. The operations are in place (fewer large
    temporary arrays); the result is the same as ``clip(rint(img + noise))``."""
    noisy = rng.normal(0.0, sigma, img.shape)
    noisy += img
    np.rint(noisy, out=noisy)
    np.clip(noisy, 0, 255, out=noisy)
    return noisy.astype(np.uint8)


def _ball(
    img: np.ndarray, lit: bool | None, strobe: float = 150.0, at: tuple[float, float] = BALL
) -> None:
    level = 10.0 + (strobe if lit else 0.0) if lit is not None else 160.0
    centre = (round(at[0] * 16), round(at[1] * 16))
    cv2.circle(img, centre, BALL_R * 16, level, -1, cv2.LINE_AA, 4)


def _run(
    w: TeeWatcher, make: Make, pairs: int, *, stream: bool = False, t0: float = 0.0
) -> tuple[list[str], float]:
    """Feed the frames to both cameras; the status after each pair (or stream frame)."""
    t, states = t0, []
    for i in range(pairs):
        for lit in (None,) if stream else (False, True):
            img = make(i, lit)
            for cam in "ab":
                w.feed(cam, t, img, lit)
            t += P
        states.append(w.status(t - P).state)
    return states, t


# ---------------------------------------------------------------- X1: a gap without frames


def test_the_still_timer_starts_again_after_a_gap() -> None:
    timer = StillTimer()
    for k in range(20):
        timer.add(k * 0.1, 10.0, 10.0, 2.0, max_gap_s=0.5)
    assert timer.add(2.0, 10.0, 10.0, 2.0, max_gap_s=0.5) == pytest.approx(2.0)
    assert timer.peek(600.0, 10.0, 10.0, 2.0, max_gap_s=0.5) == 0.0
    assert timer.add(600.0, 10.0, 10.0, 2.0, max_gap_s=0.5) == 0.0
    assert timer.add(600.4, 10.0, 10.0, 2.0, max_gap_s=0.5) == pytest.approx(0.4)


def test_a_ball_is_not_placed_on_the_first_frames_after_a_gap() -> None:
    """X1: arm 1 saw the still ball; 10 min without frames; the first pair of arm 2 gave
    "placed" (still for 600 s). Now the still time starts again."""
    w = TeeWatcher(config())

    def ball(i: int, lit: bool | None) -> np.ndarray:
        return scene([IN_ZONE], lit=bool(lit), seed=i)

    states, _ = _run(w, ball, 25)
    assert states[-1] == "placed"
    states, t = _run(w, ball, 1, t0=600.0)
    status = w.status(t - P)
    assert states == ["moving"] and status.still_for_s < 0.2
    states, _ = _run(w, ball, 25, t0=t)
    assert states[-1] == "placed"


def test_the_scene_reference_is_not_compared_over_a_gap() -> None:
    """X1, the scene reference: a frame more than ``stale_s`` after the last one is not
    compared with it (thus a changed scene after a gap is not a hand)."""
    w = TeeWatcher(TeeWatchConfig(zones=TWO, stale_s=0.3))
    rng = np.random.default_rng(1)

    def ball(i: int, lit: bool | None) -> np.ndarray:
        img = np.full((H, W), 4.0) + (15.0 if lit else 0.0)
        _ball(img, lit)
        return _fin(img, rng, 2.0)

    def with_box(i: int, lit: bool | None) -> np.ndarray:
        img = np.full((H, W), 4.0) + (15.0 if lit else 0.0)
        cv2.rectangle(img, (240, 290), (280, 300), 10.0 + (120.0 if lit else 0.0), -1)
        _ball(img, lit)
        return _fin(img, rng, 2.0)

    _, t = _run(w, ball, 5)
    _, t = _run(w, with_box, 1, t0=t + 0.3)  # lit frames 0.4 s apart: more than stale_s
    assert w.status(t - P).hint != HINT_HAND


# ---------------------------------------------------------------- N3: noise, tee, specks


def _noisy_ball(sigma: float, *, stream: bool) -> Make:
    rng = np.random.default_rng(7)

    def make(i: int, lit: bool | None) -> np.ndarray:
        if stream:
            img = np.full((H, W), 30.0)
            cv2.rectangle(img, (322, 237), (328, 282), 70.0, -1)
        else:
            img = np.full((H, W), 4.0) + (15.0 if lit else 0.0)
            cv2.rectangle(img, (322, 237), (328, 282), 10.0 + (90.0 if lit else 0.0), -1)
        _ball(img, lit)
        return _fin(img, rng, sigma)

    return make


@functools.lru_cache(maxsize=1)
def _noisy_ball_frames(sigma: float, stream: bool) -> tuple[np.ndarray, ...]:
    """The frames of ``_noisy_ball`` for 40 pairs (or 40 stream frames), in the order of
    ``_run``. The two cases of ``ref`` (one after the other) use the same frames."""
    make = _noisy_ball(sigma, stream=stream)
    frames = tuple(
        make(i, lit) for i in range(40) for lit in ((None,) if stream else (False, True))
    )
    for frame in frames:
        frame.flags.writeable = False
    return frames


@pytest.mark.parametrize("ref", [{}, {"a": 18.0}], ids=["global", "reference"])
@pytest.mark.parametrize("stream", [False, True], ids=["lit", "stream"])
@pytest.mark.parametrize("sigma", [2, 6, 8, 10])
def test_a_still_ball_is_placed_with_camera_noise(
    sigma: float, stream: bool, ref: dict[str, float]
) -> None:
    """N3: the fixed scene change level (25) gave "hand" for each frame with a noise sigma of
    5 or more (lit) or 6 or more (stream): never placed."""
    w = TeeWatcher(TeeWatchConfig(zones={"a": ZONE}, ball_r_ref_px=ref, lit=not stream))
    frames = _noisy_ball_frames(sigma, stream)

    def make(i: int, lit: bool | None) -> np.ndarray:
        return frames[i] if stream else frames[2 * i + int(bool(lit))]

    states, _ = _run(w, make, 40, stream=stream)
    first = states.index("placed") if "placed" in states else len(states)
    step = P if stream else 2 * P
    # Placed after the still time (1 s) and the first frames, and placed from then on.
    assert first * step <= 1.3 and set(states[first:]) == {"placed"}, states


@pytest.mark.parametrize("fraction", [0.3, 0.5, 0.7, 0.8, 0.9])
@pytest.mark.parametrize("length", [18, 30, 45])
def test_a_wide_bright_tee_is_not_a_hand(fraction: float, length: int) -> None:
    """N3: a rubber tee 0.7 R or more wide (60 px visible) was a hand: never placed. The
    visible length below the ball is at most 2.5 R (45 px) here: a longer stem is not a tee
    (final check finding F4, tests/test_teewatch_fix3.py)."""
    rng = np.random.default_rng(7)
    half = fraction * BALL_R / 2.0

    def make(i: int, lit: bool | None) -> np.ndarray:
        img = np.full((H, W), 4.0) + (15.0 if lit else 0.0)
        corners = ((round(325 - half), 237), (round(325 + half), 237 + BALL_R + length))
        cv2.rectangle(img, *corners, 10.0 + (90.0 if lit else 0.0), -1)
        _ball(img, lit)
        return _fin(img, rng, 2.0)

    w = TeeWatcher(TeeWatchConfig(zones={"a": ZONE}, ball_r_ref_px={"a": 18.0}))
    states, _ = _run(w, make, 40)
    assert states[-1] == "placed", states


@pytest.mark.parametrize("level", [20, 40, 60, 80])
@pytest.mark.parametrize("density", [0.02, 0.05, 0.15])
def test_bright_mat_specks_do_not_hide_the_ball(level: float, density: float) -> None:
    """N3: specks of the mat that the strobe lights (+60, density 2 % and 5 %) joined the
    ball region: the ring test failed and the view was "no_ball"."""
    rng = np.random.default_rng(7)
    specks = (np.random.default_rng(3).random((H, W)) < density).astype(np.float64)
    specks = cv2.dilate(specks, np.ones((3, 3)))

    def make(i: int, lit: bool | None) -> np.ndarray:
        img = np.full((H, W), 4.0) + ((15.0 + specks * level) if lit else 0.0)
        _ball(img, lit)
        return _fin(img, rng, 2.0)

    w = TeeWatcher(TeeWatchConfig(zones={"a": ZONE}, ball_r_ref_px={"a": 18.0}))
    states, _ = _run(w, make, 40)
    assert states[-1] == "placed", states


def _fingers(n: int, width: int, tremble: bool, sigma: float, *, stream: bool) -> Make:
    """The M3 fingers on the ball (tests/test_teewatch_review.py) with more noise."""
    shake = np.random.default_rng(5).uniform(-3, 3, (80, 2 * n))
    rng = np.random.default_rng(9)
    angles = (-60, -35, 200)

    def make(i: int, lit: bool | None) -> np.ndarray:
        img = np.full((H, W), 30.0 if stream else 4.0) + (15.0 if lit else 0.0)
        bx, by = BALL
        for k in range(n):
            dx, dy = (shake[i, 2 * k], shake[i, 2 * k + 1]) if tremble else (0.0, 0.0)
            a = math.radians(angles[k])
            p0 = (round(bx + 17 * math.cos(a) + dx), round(by + 17 * math.sin(a) + dy))
            p1 = (round(bx + 90 * math.cos(a) + dx), round(by + 90 * math.sin(a) + dy))
            cv2.line(img, p0, p1, 10.0 + (120.0 if lit or stream else 0.0), width)
        _ball(img, lit)
        return _fin(img, rng, sigma)

    return make


HANDS = [(1, 10, True), (2, 10, True), (2, 10, False), (1, 6, True), (2, 16, False)]


@pytest.mark.parametrize("stream", [False, True], ids=["lit", "stream"])
@pytest.mark.parametrize("sigma", [2, 6, 8])
@pytest.mark.parametrize(("n", "width", "tremble"), HANDS)
def test_fingers_on_the_ball_are_not_placed_with_camera_noise(
    n: int, width: int, tremble: bool, sigma: float, stream: bool
) -> None:
    """M3 must stay: with the noise-scaled level, fingers on the ball still stop the still
    time."""
    w = TeeWatcher(TeeWatchConfig(zones=TWO, lit=not stream))
    states, _ = _run(w, _fingers(n, width, tremble, sigma, stream=stream), 30, stream=stream)
    assert "placed" not in states


# ---------------------------------------------------------------- N1, X8: club at address


def _club_scene(club: Callable[[int], tuple[int, int] | None], ball_at=None) -> Make:
    """Stream frames (the scene of exp_club.py): a ball in room light, a club head ellipse."""

    def make(i: int, lit: bool | None) -> np.ndarray:
        at = ball_at(i) if ball_at is not None else IN_ZONE
        img = scene([at] if at is not None else [], lit=False, seed=i, ambient=60, ball_ambient=200)
        head = club(i)
        if head is None:
            return img
        out = img.copy()  # the kept scene is read-only
        cv2.ellipse(out, head, (22, 16), 0, 0, 360, 190, -1)  # a level: no clip needed
        return out

    return make


BX, BY = round(IN_ZONE[0]), round(IN_ZONE[1])
NEAR = (BX - 48, BY + 6)  # beside the ball, not in touch
TOUCH = (BX - 36, BY + 6)  # in touch with the ball: the bright regions join


@pytest.mark.parametrize("head", [NEAR, TOUCH], ids=["near", "touch"])
def test_a_club_at_address_does_not_end_placed(head: tuple[int, int]) -> None:
    """N1 and X8: the scene rule (a club beside the ball) and the ball finder (a club in
    touch) ended "placed"; the core then closed the gate before the swing."""
    w = TeeWatcher(config(lit=False))
    club = _club_scene(lambda i: head if i >= 25 else None)
    states, _ = _run(w, club, 60, stream=True)
    assert states[20] == "placed" and set(states[20:]) == {"placed"}, states


def test_the_takeaway_beside_a_placed_ball_does_not_end_placed() -> None:
    def head(i: int) -> tuple[int, int] | None:
        if i < 25:
            return None
        if i < 40:
            return NEAR
        x = NEAR[0] - round(4 * (i - 40) ** 2)  # the takeaway: slow first
        return (x, NEAR[1]) if x > 0 else None

    w = TeeWatcher(config(lit=False))
    states, _ = _run(w, _club_scene(head), 60, stream=True)
    assert set(states[20:]) == {"placed"}, states


def test_a_club_still_stops_a_ball_that_is_not_placed_yet() -> None:
    """The scene rule still blocks the start: a club that moves beside a ball that is not
    still for ``still_s`` yet."""

    def head(i: int) -> tuple[int, int]:
        return (NEAR[0] - 3 * (i % 7), NEAR[1])

    w = TeeWatcher(config(lit=False))
    states, _ = _run(w, _club_scene(head), 40, stream=True)
    assert "placed" not in states


@pytest.mark.parametrize("head", [None, NEAR, TOUCH], ids=["no club", "near", "touch"])
def test_a_ball_that_moves_or_leaves_ends_placed(head: tuple[int, int] | None) -> None:
    """The ball that moves (pushed 4 px) or leaves still ends "placed", also with a club."""

    def pushed(i: int) -> tuple[float, float]:
        return (IN_ZONE[0] + (4.0 if i >= 30 else 0.0), IN_ZONE[1])

    w = TeeWatcher(config(lit=False))
    club = _club_scene(lambda i: head if i >= 25 else None, ball_at=pushed)
    states, _ = _run(w, club, 34, stream=True)
    assert states[28] == "placed" and states[31] != "placed", states

    w = TeeWatcher(config(lit=False))
    gone = _club_scene(
        lambda i: head if i >= 25 else None, ball_at=lambda i: None if i >= 30 else IN_ZONE
    )
    states, _ = _run(w, gone, 34, stream=True)
    assert states[28] == "placed" and states[30] != "placed", states


def test_a_hand_that_lifts_a_placed_ball_ends_placed() -> None:
    """Fingers on a placed ball: "placed" stays while the ball does not move, and ends when
    the hand lifts the ball."""
    rng = np.random.default_rng(2)

    def make(i: int, lit: bool | None) -> np.ndarray:
        lift = max(0, i - 30) * 3.0  # the hand comes at pair 25 and lifts from pair 31
        img = np.full((H, W), 4.0) + (15.0 if lit else 0.0)
        bx, by = BALL[0], BALL[1] - lift
        if i >= 25:
            for a in (-60, -35):
                r = math.radians(a)
                p0 = (round(bx + 17 * math.cos(r)), round(by + 17 * math.sin(r)))
                p1 = (round(bx + 90 * math.cos(r)), round(by + 90 * math.sin(r)))
                cv2.line(img, p0, p1, 10.0 + (120.0 if lit else 0.0), 10)
        _ball(img, lit, at=(bx, by))
        return _fin(img, rng, 2.0)

    w = TeeWatcher(TeeWatchConfig(zones=TWO))
    states, _ = _run(w, make, 36)
    assert states[24] == "placed" and states[29] == "placed", states
    assert "placed" not in states[32:], states


# ---------------------------------------------------------------- N4, N5: flicker, strobe


def _flicker_frames(room: float, depth: float, freq: float, mat: float, strobe: bool) -> Make:
    noise = [np.random.default_rng(s).normal(0.0, 2.0, (H, W)) for s in range(4)]

    def make(i: int, lit: bool | None) -> np.ndarray:
        t = (2 * i + (1 if lit else 0)) * P
        k = 1.0 - depth * 0.5 * (1.0 + math.cos(2.0 * math.pi * freq * t))
        # The same values as full(room * k) + light + noise, with fewer temporary arrays.
        img = noise[i % 4] + (room * k + (mat if lit and strobe else 0.0))
        np.rint(img, out=img)
        np.clip(img, 0, 255, out=img)
        return img.astype(np.uint8)

    return make


def _seen(make: Make, pairs: int = 60) -> list[bool | None]:
    w = TeeWatcher(TeeWatchConfig(zones={"a": ZONE}, ball_r_ref_px={"a": 18.0}))
    seen: list[bool | None] = []
    t = 0.0
    for i in range(pairs):
        for lit in (False, True):
            view = w.feed("a", t, make(i, lit), lit)
            if lit and i >= 20:
                seen.append(view.flash_seen)
            t += P
    return seen


@pytest.mark.parametrize(
    ("room", "depth", "freq"), [(60, 0.3, 120.0), (60, 0.3, 100.0), (100, 0.1, 100.0)]
)
def test_a_working_strobe_on_an_empty_tee_is_seen_in_flickering_light(
    room: float, depth: float, freq: float
) -> None:
    """N4: an empty tee (mat +15) with room light that flickers: the room light change was
    larger than the strobe light level, and the core stopped a working strobe."""
    seen = _seen(_flicker_frames(room, depth, freq, 15.0, strobe=True))
    assert sum(s is True for s in seen) / len(seen) >= 0.5


@pytest.mark.parametrize("room", [20, 100, 150])
@pytest.mark.parametrize("depth", [0.3, 1.0])
@pytest.mark.parametrize("freq", [100.0, 120.0, 99.7])
def test_flicker_without_strobe_light_is_never_a_flash(
    room: float, depth: float, freq: float
) -> None:
    assert True not in _seen(_flicker_frames(room, depth, freq, 15.0, strobe=False))


def test_a_lamp_that_goes_on_is_not_a_flash() -> None:
    def make(i: int, lit: bool | None) -> np.ndarray:
        t = (2 * i + (1 if lit else 0)) * P
        img = np.random.default_rng(i).normal(0, 2, (H, W))
        img += 10.0 if t < 2.0 else 160.0
        np.clip(img, 0, 255, out=img)
        return img.astype(np.uint8)

    assert True not in _seen(make)
