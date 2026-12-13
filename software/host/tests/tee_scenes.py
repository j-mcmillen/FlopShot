"""Synthetic tee scenes for the tee watcher tests: a mat with noise, a tee, balls, room light
and strobe light. 1280 x 800, 8-bit grey, as the cameras give (850 nm filter)."""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache

import cv2
import numpy as np

from flopshot.teewatch import TeeWatchConfig, TeeZone

H, W = 800, 1280
ZONE = TeeZone(640.0, 420.0, 40.0)
BALL_R = 18
#: mm for each pixel for a ball image of radius BALL_R.
MM_PER_PX = 42.67 / (2 * BALL_R)


@lru_cache(maxsize=4)
def _noise(seed: int) -> np.ndarray:
    noise = np.random.default_rng(seed).normal(0.0, 2.0, (H, W))
    noise.flags.writeable = False
    return noise


def config(**changes: object) -> TeeWatchConfig:
    values: dict[str, object] = {"zones": {"a": ZONE, "b": ZONE}}
    values.update(changes)
    return TeeWatchConfig(**values)  # type: ignore[arg-type]


def scene(
    balls: Sequence[tuple[float, float]] = (),
    *,
    lit: bool,
    ambient: int = 4,
    ball_ambient: int = 10,
    strobe: int = 150,
    mat_strobe: int = 15,
    tee: bool = True,
    dark_zone: bool = False,
    lamp: tuple[int, int] | None = None,
    radius: int = BALL_R,
    seed: int = 0,
) -> np.ndarray:
    """One frame.

    ``ambient``: room light on the mat; the balls get ``ball_ambient`` from room light.
    ``lit``: a watch flash adds ``strobe`` on the balls and the tee and ``mat_strobe`` on the
    mat. ``dark_zone``: the flash does not light the tee zone (and nothing near it).
    ``lamp``: a bright round object lit by room light only (same in lit and unlit frames).
    """
    img = np.full((H, W), float(ambient))
    light = np.zeros((H, W))
    if lit:
        light[:] = mat_strobe
    for x, y in balls:
        sx, sy = round(x * 16), round(y * 16)
        if tee:
            # A thin tee under the ball (6 px wide), lit less than the ball.
            cv2.rectangle(
                img,
                (round(x) - 3, round(y)),
                (round(x) + 3, round(y) + 45),
                float(ball_ambient),
                thickness=-1,
            )
            if lit:
                cv2.rectangle(
                    light,
                    (round(x) - 3, round(y)),
                    (round(x) + 3, round(y) + 45),
                    float(strobe) * 0.6,
                    thickness=-1,
                )
        # Sub-pixel centres (shift 4: 1/16 pixel).
        cv2.circle(
            img,
            (sx, sy),
            radius * 16,
            float(ball_ambient),
            thickness=-1,
            lineType=cv2.LINE_AA,
            shift=4,
        )
        if lit:
            cv2.circle(
                light,
                (sx, sy),
                radius * 16,
                float(strobe),
                thickness=-1,
                lineType=cv2.LINE_AA,
                shift=4,
            )
    if dark_zone:
        reach = round(ZONE.r + 3 * radius + 10)
        cv2.circle(light, (round(ZONE.cx), round(ZONE.cy)), reach, 0.0, thickness=-1)
    if lamp is not None:
        cv2.circle(img, lamp, radius, 200.0, thickness=-1)
    img += light + _noise(seed % 4)
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


IN_ZONE = (ZONE.cx + 5.0, ZONE.cy - 3.0)


def stored_scene(
    balls: Sequence[tuple[float, float]], lit: bool, **changes: object
) -> np.ndarray | None:
    """The frame of ``scene(balls, lit=lit, **changes)`` from the core set of frames
    (``core_set.py``, ``tests/data/core``), read-only, or None if the set does not have this
    scene. The fixture ``cached_tee_scenes`` of conftest.py uses it."""
    import core_set

    return core_set.tee_image(balls, lit, **changes)


PERIOD_S = 0.05  # watch frames at 20 Hz, a watch flash on every 2nd frame


def feed_pairs(
    watcher: object,
    t0: float,
    pairs: int,
    balls: Sequence[tuple[float, float]] | None = None,
    *,
    cameras: str = "ab",
    **scene_args: object,
) -> tuple[float, dict[str, object]]:
    """Feed ``pairs`` (unlit, lit) watch frame pairs to each camera from ``t0``.

    Returns the time of the next frame and the views of the last lit frames by camera.
    ``balls`` None: no balls. Each pair uses a different noise seed.
    """
    feed = watcher.feed  # type: ignore[attr-defined]
    t = t0
    views: dict[str, object] = {}
    for i in range(pairs):
        for lit in (False, True):
            img = scene(balls or (), lit=lit, seed=i, **scene_args)  # type: ignore[arg-type]
            for cam in cameras:
                view = feed(cam, t, img, lit)
                if lit:
                    views[cam] = view
            t += PERIOD_S
    return t, views
