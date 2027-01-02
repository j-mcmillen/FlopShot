"""The time between the only two ball images of a shot (issues #415 and #627, vision-design.md
section 8.4).

The images do not show their flash numbers. With three or more flashes on the path, the distances
between the images show the numbers. With two, another pair of flashes can explain the same images
with another speed, if a ball image between them is lost. In a picture with all the flashes, the
light of the ball at rest can exclude the other pairs: it tells how many flashes came before the
launch. In stream mode only the pictures exclude them: on the real records of 30 December 2026 the
light gave a wrong number of flashes for about half of the balls at rest.

In stream mode, a dark place is also evidence (issue #692): another pair needs a ball image at each
flash between its two flashes, and after them while the ball is in the picture. If the two cameras
show the two images and that place is dark, the ball was not there. This is correct if each flash of
the record gave light: the ball speed is then ``estimated`` only (``FitChecks.spacing_from_dark``).

A flight after a bounce has no known start, thus two flashes are never sufficient.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Literal

import numpy as np

from flopshot.analysis.flight.engine import FULL_MARGIN, Candidate, Check, Shot
from flopshot.analysis.flight.path import shown
from flopshot.analysis.flight.pictures import CAMERAS, FlashFrames, Pictures
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import BallImage, BallObservation, Camera

#: A place without a ball image (``_no_ball_at``): the middle of the ball, as a part of its radius;
#: the distance from the centre of another ball image that has no light of it; the smallest part of
#: the middle that no other ball image covers; and how far after the second image the place can be
#: (the time between the two images is 1).
_MIDDLE, _BESIDE, _OPEN_PART, _FAR = 0.7, 1.15, 0.15, 3.0


def _count_range(
    rest: BallObservation, moving: BallObservation, s: AnalysisSettings
) -> tuple[float, float]:
    """The number of the flashes with the ball at rest that its light permits: the brightness of
    the ball at rest / the brightness of a moving ball, +-0.5. A saturated ball at rest gives only
    the lower limit."""
    if not moving.brightness > 0.0:
        return 0.0, math.inf
    ratio = rest.brightness / moving.brightness
    full = rest.saturated_fraction > s.flight_rest_full_part
    return ratio - 0.5, math.inf if full else ratio + 0.5


def _open_level(
    shot: Shot, cam: str, xy: np.ndarray, r: float, frame: int, balls: Sequence[np.ndarray]
) -> float | None:
    """The grey level (median) of the middle of a ball image at ``xy`` in the picture ``frame``,
    without the part that the ball images ``balls`` (their centres) cover. ``None``: they cover
    almost all of it."""
    soft = shot.picture(cam, frame)
    if soft is None:
        return None
    half = _MIDDLE * r
    x0, x1 = max(0, math.ceil(xy[0] - half)), math.floor(xy[0] + half) + 1
    y0, y1 = max(0, math.ceil(xy[1] - half)), math.floor(xy[1] + half) + 1
    part = soft[y0:y1, x0:x1]
    yy, xx = np.ogrid[y0 : y0 + part.shape[0], x0 : x0 + part.shape[1]]
    place = (xx - xy[0]) ** 2 + (yy - xy[1]) ** 2 <= half**2
    free = place.copy()
    for ball in balls:
        free &= (xx - ball[0]) ** 2 + (yy - ball[1]) ** 2 > (_BESIDE * r) ** 2
    if np.count_nonzero(free) < _OPEN_PART * np.count_nonzero(place):
        return None
    return float(np.median(part[free]))


def _no_ball_at(
    c: Candidate, shot: Shot, images: tuple[list[Check], list[Check]], part: float, f: FlashFrames
) -> bool:
    """True if the flash ``f`` shows that no ball was at the ``part`` of the way from the first
    image (0) to the second one (1; more: after it): the two cameras have the two images, and in a
    camera or more the place is fully in the picture and dark. No camera shows light there."""
    s, path = shot.settings, c.path
    if any({k.camera for k in checks} != set(CAMERAS) for checks in images):
        return False
    a, b = (path.at(checks[0].event.t) for checks in images)
    p = a + part * (b - a)
    dark = False
    for cam in CAMERAS:
        view = shot.scene.views[cam]
        mine = [k for checks in images for k in checks if k.camera == cam]
        events = [e for e in shot.scene.events[cam] if e.key == (f.kind, f.group, f.flash)]
        r = float(view.radius(p))
        xy = shown(view, p, path.down_px)
        if not events or not bool(view.inside(xy, FULL_MARGIN[0] * r + FULL_MARGIN[1])):
            continue
        usual = min(
            shot.level(cam, k.xy, float(view.radius(path.at(k.event.t))), (k.frame,)) for k in mine
        )
        for frame in events[0].frames:
            level = _open_level(shot, cam, xy, r, frame, [k.xy for k in mine if k.frame == frame])
            if level is None or level >= s.flight_dark_part * usual:
                return False
        dark = True
    return dark


def spacing_evidence(
    c: Candidate,
    shot: Shot,
    launches: Sequence[float],
    at_rest: Mapping[Camera, BallImage | None],
    moving: Mapping[Camera, tuple[BallImage, ...]],
    pictures: Pictures,
    zero_us: float,
    s: AnalysisSettings,
    flashes: int,
) -> Literal["certain", "dark"] | None:
    """``None`` if the path has only two flashes and it is a flight after a bounce, or another pair
    of flashes, with another time between them, can explain the images. ``"dark"``: only the dark
    place between the images excludes another pair. ``launches``: the launch
    times of the path (s) that the images permit. ``flashes``: the number of the flashes of the
    path, also with the images that the edge of a picture cuts (``Candidate.flashes``)."""
    if flashes > 2:
        return "certain"
    used = [k for k in c.checks if k.state == "agrees" and k.used]
    times = sorted({k.event.t for k in used})
    if len(times) != 2:
        return "certain"
    if c.rest is not None and not c.path.straight:
        return None
    images: tuple[list[Check], list[Check]] = (
        [k for k in used if k.event.t == times[0]],
        [k for k in used if k.event.t == times[1]],
    )
    gap = times[1] - times[0]
    lists = {cam: pictures.flashes.get(cam, ()) for cam in CAMERAS}
    # The flashes of a camera that saw the ball, and those of its pictures of each image.
    cams = sorted({k.camera for k in used})
    every: dict[tuple[str, int, int], FlashFrames] = {
        (f.kind, f.group, f.flash): f for cam in cams for f in lists[cam]
    }

    def can_be(f: FlashFrames, checks: list[Check]) -> bool:
        return all(
            any(
                (f.kind, f.group, f.flash) == (g.kind, g.group, g.flash) and k.frame in g.frames
                for g in lists[k.camera]
            )
            for k in checks
        )

    first = [f for f in every.values() if can_be(f, images[0])]
    second = [f for f in every.values() if can_be(f, images[1])]
    limits = {}
    for cam in CAMERAS:
        rest = at_rest.get(cam)
        if rest is not None and moving[cam] and not pictures.stream:
            ball = min(moving[cam], key=lambda im: im.t_us or 0.0)
            limits[cam] = _count_range(rest.obs, ball.obs, s)

    def light_permits(launch_s: float) -> bool:
        for cam, (low, high) in limits.items():
            rest = at_rest[cam]
            assert rest is not None
            frame = rest.obs.real_frame
            count = sum(
                1 for f in lists[cam] if frame in f.frames and (f.t_us - zero_us) * 1e-6 < launch_s
            )
            if not low <= count <= high:
                return False
        return True

    # One picture with all the flashes shows the ball at rest: a flash was before the launch.
    seen = c.rest is not None and not pictures.stream
    first_flash = min((f.t_us for f in every.values()), default=zero_us)

    def dark_place(f: FlashFrames, g: FlashFrames) -> bool:
        """The pair ``f``, ``g`` needs one more ball image between the two images or after them,
        and there is none."""
        if not pictures.stream or pictures.not_sure:
            return False
        return any(
            _no_ball_at(c, shot, images, (h.t_us - f.t_us) / (g.t_us - f.t_us), h)
            for h in every.values()
            if h.t_us > f.t_us and h is not g and (h.t_us - f.t_us) < _FAR * (g.t_us - f.t_us)
        )

    if limits and launches and not any(light_permits(t) for t in launches):
        return None
    dark = False
    for f in first:
        for g in second:
            other = (g.t_us - f.t_us) * 1e-6
            if other <= 0.0 or abs(other / gap - 1.0) < s.flight_spacing_same:
                continue
            if dark_place(f, g):
                dark = True
                continue
            if not launches or not (limits or seen):
                return None
            start = (f.t_us - zero_us) * 1e-6 - (times[0] - launches[0]) * other / gap
            if seen and start < (first_flash - zero_us) * 1e-6:
                continue
            if light_permits(start):
                return None
    return "dark" if dark else "certain"


__all__ = ["spacing_evidence"]
